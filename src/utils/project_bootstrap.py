# -*- coding: utf-8 -*-
"""
project_bootstrap.py — ArcGIS Pro project & GDB bootstrap, memory staging,
ERROR 000496 lock handling, and compact .geojson.gz / .csv.gz snapshot I/O.
"""

from contextlib import contextmanager
import csv
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import time
import urllib.parse
import urllib.request

import config


# Active ArcGISProject reference (set by open_or_bootstrap_project) so
# save_memory_to_gdb can safely detach stale map layers on interactive re-runs.
_ACTIVE_APRX = None


WA_COUNTY_MAP = {
    "1": "Adams", "01": "Adams", "001": "Adams",
    "3": "Asotin", "03": "Asotin", "003": "Asotin",
    "5": "Benton", "05": "Benton", "005": "Benton",
    "7": "Chelan", "07": "Chelan", "007": "Chelan",
    "9": "Clallam", "09": "Clallam", "009": "Clallam",
    "11": "Clark", "011": "Clark",
    "13": "Columbia", "013": "Columbia",
    "15": "Cowlitz", "015": "Cowlitz",
    "17": "Douglas", "017": "Douglas",
    "19": "Ferry", "019": "Ferry",
    "21": "Franklin", "021": "Franklin",
    "23": "Garfield", "023": "Garfield",
    "25": "Grant", "025": "Grant",
    "27": "Grays Harbor", "027": "Grays Harbor", "graysharbor": "Grays Harbor", "grays harbor": "Grays Harbor",
    "29": "Island", "029": "Island",
    "31": "Jefferson", "031": "Jefferson",
    "33": "King", "033": "King",
    "35": "Kitsap", "035": "Kitsap",
    "37": "Kittitas", "037": "Kittitas",
    "39": "Klickitat", "039": "Klickitat",
    "41": "Lewis", "041": "Lewis",
    "43": "Lincoln", "043": "Lincoln",
    "45": "Mason", "045": "Mason",
    "47": "Okanogan", "047": "Okanogan",
    "49": "Pacific", "049": "Pacific",
    "51": "Pend Oreille", "051": "Pend Oreille", "pendoreille": "Pend Oreille", "pend oreille": "Pend Oreille",
    "53": "Pierce", "053": "Pierce",
    "55": "San Juan", "055": "San Juan", "sanjuan": "San Juan", "san juan": "San Juan",
    "57": "Skagit", "057": "Skagit",
    "59": "Skamania", "059": "Skamania",
    "61": "Snohomish", "061": "Snohomish",
    "63": "Spokane", "063": "Spokane",
    "65": "Stevens", "065": "Stevens",
    "67": "Thurston", "067": "Thurston",
    "69": "Wahkiakum", "069": "Wahkiakum",
    "71": "Walla Walla", "071": "Walla Walla", "wallawalla": "Walla Walla", "walla walla": "Walla Walla",
    "73": "Whatcom", "073": "Whatcom",
    "75": "Whitman", "075": "Whitman",
    "77": "Yakima", "077": "Yakima",
}


def norm_county_name(raw_val, fips_val=None):
    """Normalize Washington county names or 2/3/5-digit FIPS strings."""
    for val in (raw_val, fips_val):
        if val is None:
            continue
        s = " ".join(str(val).split()).strip()
        if not s:
            continue
        s_clean = re.sub(r"\s+County$", "", s, flags=re.IGNORECASE).strip()
        hit = WA_COUNTY_MAP.get(s_clean) or WA_COUNTY_MAP.get(s_clean.lower())
        if hit:
            return hit
        if len(s_clean) == 5 and s_clean.startswith("53") and s_clean.isdigit():
            tail = s_clean[2:]
            hit = WA_COUNTY_MAP.get(tail) or WA_COUNTY_MAP.get(str(int(tail)))
            if hit:
                return hit
    return re.sub(r"\s+County$", "", " ".join(str(raw_val or "").split()), flags=re.IGNORECASE).strip()


def ensure_dirs():
    """Ensure working output/cache directories exist."""
    for d in (config.EXPORTS_DIR, config.FRAMES_EXPORT_DIR, config.RAW_CACHE_DIR, config.DATA_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _is_template_aprx(path_str) -> bool:
    if not path_str:
        return False
    try:
        return Path(path_str).resolve() == config.TEMPLATE_APRX_PATH.resolve()
    except Exception:
        return False


def open_or_bootstrap_project(aprx_path=None):
    """
    Open the active ArcGIS Pro project ('CURRENT') when running inside ArcGIS Pro's
    Python Window (primary interactive workflow), or open/bootstrap a standalone
    .aprx from template/blank.aprx when running from the CLI.

    If the user opened template/blank.aprx directly in ArcGIS Pro (or opened a
    project whose default .gdb does not exist yet), automatically creates/points
    the default geodatabase at <repo_root>/WA-EV-Charging-Expansion-2030.gdb
    (never creating a .gdb inside the tracked template/ folder).

    Returns (aprx, gdb_path_str, is_current_pro_session).
    """
    global _ACTIVE_APRX
    import arcpy

    ensure_dirs()

    if aprx_path is None:
        try:
            aprx = arcpy.mp.ArcGISProject("CURRENT")
            aprx_file = Path(aprx.filePath).resolve() if aprx.filePath else None
            gdb = aprx.defaultGeodatabase

            if _is_template_aprx(aprx.filePath):
                # Keep tracked template/ clean: route default GDB to gitignored repo root
                gdb_path = config.DEFAULT_GDB_PATH
                if not gdb_path.exists():
                    arcpy.management.CreateFileGDB(str(gdb_path.parent), gdb_path.name)
                    print(f"[bootstrap] Created default File Geodatabase: {gdb_path}")
                aprx.defaultGeodatabase = str(gdb_path)
                gdb = str(gdb_path)
            elif not gdb or not arcpy.Exists(gdb):
                proj_dir = aprx_file.parent if aprx_file else config.REPO_ROOT
                gdb_name = f"{aprx_file.stem}.gdb" if aprx_file else f"{config.PROJECT_NAME}.gdb"
                gdb_path = proj_dir / gdb_name
                if not gdb_path.exists():
                    arcpy.management.CreateFileGDB(str(proj_dir), gdb_path.name)
                    print(f"[bootstrap] Created default File Geodatabase: {gdb_path}")
                aprx.defaultGeodatabase = str(gdb_path)
                gdb = str(gdb_path)

            _ACTIVE_APRX = aprx
            return aprx, str(gdb), True
        except Exception:
            aprx_path = config.DEFAULT_APRX_PATH

    aprx_file = Path(aprx_path).resolve()
    if not aprx_file.exists():
        if not config.TEMPLATE_APRX_PATH.exists():
            raise FileNotFoundError(
                f"Target APRX '{aprx_file}' does not exist and starter template "
                f"'{config.TEMPLATE_APRX_PATH}' is missing."
            )
        aprx_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(config.TEMPLATE_APRX_PATH, aprx_file)
        print(f"[bootstrap] Created {aprx_file.name} from {config.TEMPLATE_APRX_PATH.name}")

    aprx = arcpy.mp.ArcGISProject(str(aprx_file))
    _ACTIVE_APRX = aprx
    existing_gdb = Path(aprx.defaultGeodatabase) if aprx.defaultGeodatabase else None
    if existing_gdb and existing_gdb.exists():
        return aprx, str(existing_gdb), False

    gdb_file = aprx_file.with_suffix(".gdb")
    if not gdb_file.exists():
        arcpy.management.CreateFileGDB(str(gdb_file.parent), gdb_file.name)
        print(f"[bootstrap] Created default File Geodatabase: {gdb_file}")
    aprx.defaultGeodatabase = str(gdb_file)
    try:
        aprx.save()
    except OSError:
        pass
    return aprx, str(gdb_file), False


def open_and_zoom_map_view(m, is_current_pro: bool = False, camera_center_scale=None):
    """
    When running inside ArcGIS Pro's Python Window, open the map tab in the UI
    in real time and frame Washington State (or an explicit (cx, cy, scale) in WKID 2927).
    No-op in headless CLI.
    """
    if not is_current_pro:
        return None
    import arcpy

    try:
        mv = m.openView()
        if mv is not None and getattr(mv, "camera", None) is not None:
            if camera_center_scale is not None:
                cx, cy, sc = camera_center_scale
                mv.camera.X = float(cx)
                mv.camera.Y = float(cy)
                mv.camera.scale = float(sc)
            else:
                xmin, ymin, xmax, ymax = config.WA_EXTENT_2927
                dx, dy = (xmax - xmin) * 0.06, (ymax - ymin) * 0.06
                ext = arcpy.Extent(xmin - dx, ymin - dy, xmax + dx, ymax + dy)
                ext.spatialReference = arcpy.SpatialReference(config.OUT_WKID)
                mv.camera.setExtent(ext)
        print(f"  [UI] Opened '{m.name}' live in ArcGIS Pro.")
        return mv
    except Exception as exc:
        print(f"  [note] Could not auto-open view for '{m.name}': {exc}")
        return None


def close_layout_views(aprx, wildcard: str = None, is_current_pro: bool = False):
    """
    Close open Layout tabs before mutating/exporting layouts inside ArcGIS Pro GUI.
    Prevents ArcGIS Pro 3.7.3 UI-thread deadlocks on MapFrame rebinding and
    createPictureElement() while leaving all Map views open. No-op in headless CLI.
    """
    if not is_current_pro or aprx is None:
        return
    try:
        if wildcard:
            aprx.closeViews("LAYOUTS", wildcard)
        else:
            aprx.closeViews("LAYOUTS")
    except Exception:
        pass


def open_layout_view(lyt, is_current_pro: bool = False):
    """
    When running inside ArcGIS Pro's Python Window, open the finished layout tab
    in the UI AFTER all MapFrame creation is complete (Pitfall #8 safe).
    """
    if not is_current_pro:
        return None
    try:
        lv = lyt.openView()
        print(f"  [UI] Opened layout '{lyt.name}' live in ArcGIS Pro.")
        return lv
    except Exception as exc:
        print(f"  [note] Could not auto-open layout '{lyt.name}': {exc}")
        return None


def _detach_open_map_layers(fc_name: str):
    """Remove any open map layers referencing fc_name so GDB overwrites never hit schema locks."""
    if _ACTIVE_APRX is None:
        return
    target = fc_name.lower()
    try:
        for m in _ACTIVE_APRX.listMaps():
            for lyr in list(m.listLayers()):
                try:
                    ds_match = (
                        lyr.supports("DATASOURCE")
                        and os.path.basename(str(lyr.dataSource or "")).lower() == target
                    )
                    if (getattr(lyr, "name", "") or "").lower() == target or ds_match:
                        m.removeLayer(lyr)
                except Exception:
                    pass
    except Exception:
        pass


@contextmanager
def headless_gp_env(gdb_path, overwrite=True):
    """
    Context manager for safe geoprocessing: disables addOutputsToMap and
    restores previous arcpy.env state in finally (prevents ERROR 000496).
    """
    import arcpy

    prev_add = arcpy.env.addOutputsToMap
    prev_overwrite = arcpy.env.overwriteOutput
    prev_ws = arcpy.env.workspace
    prev_sr = arcpy.env.outputCoordinateSystem
    try:
        arcpy.env.addOutputsToMap = False
        arcpy.env.overwriteOutput = overwrite
        arcpy.env.workspace = str(gdb_path)
        arcpy.env.outputCoordinateSystem = arcpy.SpatialReference(config.OUT_WKID)
        yield
    finally:
        arcpy.env.addOutputsToMap = prev_add
        arcpy.env.overwriteOutput = prev_overwrite
        arcpy.env.workspace = prev_ws
        arcpy.env.outputCoordinateSystem = prev_sr


def save_memory_to_gdb(mem_path, gdb_path, out_name, is_table=False):
    """
    Copy a memory-staged feature class or table into the File GDB with clear
    ArcGIS Pro 3.7.3 edit-session lock diagnostics (ERROR 000496 / 000464).
    """
    import arcpy

    _detach_open_map_layers(out_name)
    out_path = os.path.join(str(gdb_path), out_name)
    try:
        if arcpy.Exists(out_path):
            arcpy.management.Delete(out_path)
        if is_table:
            arcpy.management.CopyRows(mem_path, out_path)
        else:
            arcpy.management.CopyFeatures(mem_path, out_path)
    except arcpy.ExecuteError as exc:
        msg = str(exc)
        if "000496" in msg or "000464" in msg:
            raise RuntimeError(
                f"Could not write '{out_name}' because '{os.path.basename(str(gdb_path))}' "
                "is locked by an active edit session or open map/table view.\n"
                "Fix: Save/Discard edits in ArcGIS Pro (or close Pro when running standalone) and re-run."
            ) from exc
        raise
    return out_path


def safe_save_aprx(aprx, is_current_pro: bool = False) -> str:
    """
    Save the ArcGIS Pro project cleanly:
      - If the user opened tracked template/blank.aprx directly, NEVER overwrite
        template/blank.aprx in Git; save a working copy to <repo_root>/WA-EV-Charging-Expansion-2030.aprx.
      - Inside an interactive ArcGIS Pro session on any other .aprx, save in-place.
      - In standalone mode when the target .aprx is locked by an open Pro window,
        save a copy to exports/WA-EV-Charging-Expansion-2030_built.aprx.
    """
    if _is_template_aprx(getattr(aprx, "filePath", None)):
        working_copy = config.DEFAULT_APRX_PATH
        try:
            aprx.saveACopy(str(working_copy))
            print(
                f"  [note] Keeping tracked template/blank.aprx clean; saved working project copy to: {working_copy}"
            )
            return str(working_copy)
        except OSError:
            config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            alt_path = config.EXPORTS_DIR / f"{config.PROJECT_NAME}_built.aprx"
            aprx.saveACopy(str(alt_path))
            print(f"  [note] Saved working project copy to: {alt_path}")
            return str(alt_path)

    try:
        aprx.save()
        return str(aprx.filePath)
    except OSError:
        config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        alt_path = config.EXPORTS_DIR / f"{config.PROJECT_NAME}_built.aprx"
        aprx.saveACopy(str(alt_path))
        print(
            f"  [note] '{Path(aprx.filePath).name}' is open/locked in ArcGIS Pro; "
            f"saved updated project copy to: {alt_path}"
        )
        return str(alt_path)


def cleanup_memory(paths):
    """Best-effort cleanup of memory/ scratch datasets."""
    import arcpy

    for p in paths:
        if not p:
            continue
        try:
            if arcpy.Exists(p):
                arcpy.management.Delete(p)
        except Exception:
            pass


def http_get_json(url, params=None, retries=config.HTTP_MAX_RETRIES, timeout=config.HTTP_TIMEOUT_SEC):
    """GET JSON with retries and explicit user-agent."""
    full_url = url
    if params:
        sep = "&" if "?" in url else "?"
        full_url = f"{url}{sep}{urllib.parse.urlencode(params)}"
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(full_url, headers={"User-Agent": config.HTTP_USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and "error" in data:
                raise RuntimeError(f"REST API error from {url}: {data['error']}")
            return data
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"GET {url} failed after {retries} tries: {last_err}")


def http_post_json(url, params, retries=config.HTTP_MAX_RETRIES, timeout=config.HTTP_TIMEOUT_SEC):
    """POST form-encoded params and return parsed JSON with retries."""
    body = urllib.parse.urlencode(params).encode("utf-8")
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                url,
                data=body,
                headers={"User-Agent": config.HTTP_USER_AGENT},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, dict) and "error" in data:
                raise RuntimeError(f"REST API error from {url}: {data['error']}")
            return data
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"POST {url} failed after {retries} tries: {last_err}")


def write_json_gz(path, obj):
    """Write a JSON object to a compact .json.gz / .geojson.gz file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(obj, f, separators=(",", ":"))
    return path


def read_json_gz(path):
    """Read a .json.gz / .geojson.gz (or plain .json) file."""
    path = Path(path)
    if path.suffix.lower() == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def write_csv_rows(path, fieldnames, rows, compress=False):
    """Write list of dicts to .csv or .csv.gz."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    opener = (lambda p: gzip.open(p, "wt", encoding="utf-8", newline="")) if compress else (
        lambda p: open(p, "w", encoding="utf-8", newline="")
    )
    with opener(path) as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def read_csv_rows(path):
    """Read list of dicts from .csv or .csv.gz (UTF-8 / BOM-safe)."""
    path = Path(path)
    if path.suffix.lower() == ".gz":
        with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))
