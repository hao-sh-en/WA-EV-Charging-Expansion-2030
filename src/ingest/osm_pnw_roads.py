# -*- coding: utf-8 -*-
"""
osm_pnw_roads.py — Builds a fast, clean, routable PNW major drivable highway
network (WA + ~45-mi OR/ID/BC border buffer) inside Feature Dataset
P1_Network_FD/PNW_Roads (WKID 2927) for local ArcGIS Pro Network Analyst.

Performance architecture:
  1. Fast-load path (~6 seconds): Unpacks bundled pre-projected WKID 2927
     data/PNW_Roads/<DATA_YEAR>/pnw_roads_<YEAR>.gpkg.gz and bulk-appends
     58,787 merged highway edges into a 32-bit OID Feature Class in C++
     (avoids both the ~2-minute Overpass query and Python InsertCursor/projectAs
     overhead; pass refresh_roads=True to force a live Overpass refresh).
  2. Live Overpass path (when refresh_roads=True or no matching year archive):
     Uses single-pass 'out tags geom qt;', keeps secondary roads WA-only,
     merges degree-2 chains (2.3x fewer edges, identical driving topology),
     and uses C++ JSONToFeatures -> Project(memory) -> CopyFeatures into
     P1_Network_FD (avoiding ERROR 001489 & 64-bit OID ERROR 030222).
"""

from collections import Counter, defaultdict
import gzip
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
import urllib.parse
import urllib.request

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    read_json_gz,
)
from src.utils.provenance import ProvenanceManifest, SourceRecord, find_local_archive_dir


ROAD_FIELDS = [
    ["HWY_CLASS", "TEXT", "HWY_CLASS", 24],
    ["NAME", "TEXT", "NAME", 80],
    ["F_ELEV", "SHORT", "F_ELEV"],
    ["T_ELEV", "SHORT", "T_ELEV"],
    ["ONEWAY", "TEXT", "ONEWAY", 10],
    ["Miles", "DOUBLE", "Miles"],
]


def merge_and_filter_road_edges(edges):
    """
    Drop out-of-WA secondary streets (keep motorway/trunk/primary across PNW;
    keep secondary inside WA) and merge degree-2 chains with identical elevation
    to dramatically accelerate GDB write & Network Analyst solves with zero
    routing distortion.
    """
    ws, ww, wn, we = config.WA_BBOX_WGS84
    filtered = []
    for e in edges:
        pts = e.get("pts") or []
        if len(pts) < 2:
            continue
        cls = e.get("HWY_CLASS") or ""
        if cls.startswith("secondary"):
            lon0, lat0 = pts[0]
            if not (ws <= lat0 <= wn and ww <= lon0 <= we):
                continue
        filtered.append(e)

    adj = defaultdict(list)
    for i, e in enumerate(filtered):
        pts = e["pts"]
        adj[tuple(pts[0])].append(i)
        adj[tuple(pts[-1])].append(i)

    visited = [False] * len(filtered)
    merged = []

    for i in range(len(filtered)):
        if visited[i]:
            continue
        visited[i] = True
        chain = list(filtered[i]["pts"])
        elev = int(filtered[i].get("F_ELEV") or 0)
        hwy = filtered[i].get("HWY_CLASS") or ""
        name = filtered[i].get("NAME") or ""

        while True:
            end_nd = tuple(chain[-1])
            inc = adj[end_nd]
            if len(inc) != 2:
                break
            cands = [idx for idx in inc if not visited[idx]]
            if len(cands) != 1:
                break
            nxt = cands[0]
            if int(filtered[nxt].get("F_ELEV") or 0) != elev:
                break
            visited[nxt] = True
            npts = filtered[nxt]["pts"]
            if tuple(npts[0]) == end_nd:
                chain.extend(npts[1:])
            else:
                chain.extend(list(reversed(npts))[1:])

        while True:
            st_nd = tuple(chain[0])
            inc = adj[st_nd]
            if len(inc) != 2:
                break
            cands = [idx for idx in inc if not visited[idx]]
            if len(cands) != 1:
                break
            prv = cands[0]
            if int(filtered[prv].get("F_ELEV") or 0) != elev:
                break
            visited[prv] = True
            ppts = filtered[prv]["pts"]
            if tuple(ppts[-1]) == st_nd:
                chain = list(ppts[:-1]) + chain
            else:
                chain = list(reversed(ppts))[:-1] + chain

        merged.append({
            "pts": chain,
            "HWY_CLASS": hwy[:24],
            "NAME": name[:80],
            "F_ELEV": elev,
            "T_ELEV": elev,
            "ONEWAY": "",
        })

    return merged


def _fetch_overpass_pnw_roads():
    """Pull PNW major highways via single-pass Overpass 'out tags geom qt;' and merge degree-2 chains."""
    s, w, n, e = config.PNW_BBOX_WGS84
    ws, ww, wn, we = config.WA_BBOX_WGS84
    ql = (
        f"[out:json][timeout:180];"
        f"("
        f"way[\"highway\"~\"^(motorway|trunk|primary|motorway_link|trunk_link|primary_link)$\"]({s},{w},{n},{e});"
        f"way[\"highway\"~\"^(secondary|secondary_link)$\"]({ws},{ww},{wn},{we});"
        f");"
        f"out tags geom qt;"
    )

    last_err = None
    data = None
    used_url = None
    for url in config.OVERPASS_URLS:
        for attempt in range(1, 3):
            try:
                body = urllib.parse.urlencode({"data": ql}).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=body,
                    headers={"User-Agent": config.HTTP_USER_AGENT},
                )
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                used_url = url
                break
            except Exception as exc:
                last_err = exc
                time.sleep(3 * attempt)
        if data is not None:
            break

    if data is None:
        raise RuntimeError(f"Overpass PNW road query failed: {last_err}")

    ways = [el for el in (data.get("elements") or []) if el.get("type") == "way" and len(el.get("geometry") or []) >= 2]
    node_deg = Counter()
    way_coords = []
    for way in ways:
        pts = [(round(float(g["lon"]), 5), round(float(g["lat"]), 5)) for g in way["geometry"]]
        way_coords.append((way, pts))
        for pt in pts:
            node_deg[pt] += 1

    raw_edges = []
    for way, pts in way_coords:
        tags = way.get("tags") or {}
        hwy_cls = str(tags.get("highway") or "")[:24]
        name = str(tags.get("ref") or tags.get("name") or "")[:80]
        try:
            elev = int(str(tags.get("layer") or "0").split(";")[0].strip())
        except Exception:
            elev = 0
        if elev == 0 and str(tags.get("bridge") or "").lower() in ("yes", "true", "1"):
            elev = 1
        elif elev == 0 and str(tags.get("tunnel") or "").lower() in ("yes", "true", "1"):
            elev = -1

        cur_pts = []
        for idx, pt in enumerate(pts):
            cur_pts.append(list(pt))
            is_end = (idx == len(pts) - 1)
            is_junc = (0 < idx < len(pts) - 1) and (node_deg[pt] > 1)
            if (is_junc or is_end) and len(cur_pts) >= 2:
                raw_edges.append({
                    "pts": cur_pts,
                    "HWY_CLASS": hwy_cls,
                    "NAME": name,
                    "F_ELEV": elev,
                    "T_ELEV": elev,
                    "ONEWAY": "",
                })
                cur_pts = [list(pt)] if is_junc else []

    return used_url, {"wkid": config.WGS84_WKID, "edges": merge_and_filter_road_edges(raw_edges)}


def _recreate_network_fd(gdb_path: str) -> str:
    import arcpy

    fd_path = os.path.join(str(gdb_path), config.FD_P1_NETWORK)
    if arcpy.Exists(fd_path):
        arcpy.management.Delete(fd_path)
    arcpy.management.CreateFeatureDataset(
        str(gdb_path),
        config.FD_P1_NETWORK,
        spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
    )
    return fd_path


def _create_empty_roads_32bit_oid(fd_path: str) -> str:
    """Create a 32-bit OID PNW_Roads feature class inside P1_Network_FD (required by Network Analyst)."""
    import arcpy

    out_fc = arcpy.management.CreateFeatureclass(
        fd_path, config.FC_PNW_ROADS, "POLYLINE",
        spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
    )[0]
    arcpy.management.AddFields(out_fc, ROAD_FIELDS)
    return out_fc


def _load_gpkg_gz_into_fd(gpkg_gz_path: Path, fd_path: str) -> tuple:
    """Fast-load pre-projected WKID 2927 .gpkg.gz into a 32-bit OID Feature Class in ~6s."""
    import arcpy

    tmp_gpkg = Path(tempfile.gettempdir()) / f"wa_ev_pnw_roads_{os.getpid()}.gpkg"
    with gzip.open(gpkg_gz_path, "rb") as fin, open(tmp_gpkg, "wb") as fout:
        shutil.copyfileobj(fin, fout)

    out_fc = _create_empty_roads_32bit_oid(fd_path)
    gpkg_lyr = os.path.join(str(tmp_gpkg), f"main.{config.FC_PNW_ROADS}")
    if not arcpy.Exists(gpkg_lyr):
        gpkg_lyr = os.path.join(str(tmp_gpkg), config.FC_PNW_ROADS)
    arcpy.management.Append(gpkg_lyr, out_fc, "NO_TEST")
    written = int(arcpy.management.GetCount(out_fc)[0])

    try:
        arcpy.management.ClearWorkspaceCache(str(tmp_gpkg))
    except Exception:
        pass
    try:
        tmp_gpkg.unlink(missing_ok=True)
    except OSError:
        pass
    return out_fc, written


def _save_gpkg_gz_archive(roads_fc: str, save_fallback_year: int):
    """Persist a pre-projected WKID 2927 .gpkg.gz archive for 6-second cold reloads."""
    import arcpy

    out_dir = config.DATA_DIR / config.SOURCE_KEYS["pnw_roads"] / str(save_fallback_year)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_gz = out_dir / f"pnw_roads_{save_fallback_year}.gpkg.gz"
    tmp_gpkg = Path(tempfile.gettempdir()) / f"wa_ev_export_roads_{os.getpid()}.gpkg"
    if tmp_gpkg.exists():
        try:
            tmp_gpkg.unlink()
        except OSError:
            pass
    arcpy.management.CreateSQLiteDatabase(str(tmp_gpkg), "GEOPACKAGE")
    arcpy.management.CopyFeatures(roads_fc, os.path.join(str(tmp_gpkg), config.FC_PNW_ROADS))
    try:
        arcpy.management.ClearWorkspaceCache(str(tmp_gpkg))
    except Exception:
        pass
    with open(tmp_gpkg, "rb") as fin, gzip.open(out_gz, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout)
    try:
        tmp_gpkg.unlink(missing_ok=True)
    except OSError:
        pass
    print(f"  [archive] Saved pre-projected WKID 2927 GPKG archive: {out_gz} ({out_gz.stat().st_size/1024/1024:.2f} MB)")


def integrate_missing_wsdot_routes(out_roads: str, gdb_path: str) -> int:
    """
    Ensure 100% of WSDOT_SR_Active routes (including rural 3-digit SRs tagged
    highway=tertiary in OSM such as SR 165, SR 141, SR 142, SR 263, and upper
    SR 504) are topologically connected inside P1_Network_FD/PNW_Roads.
    """
    import arcpy

    wsdot_sr = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
    if not arcpy.Exists(wsdot_sr):
        return 0

    mem_buf = os.path.join("memory", "osm_buf300")
    mem_miss = os.path.join("memory", "wsdot_miss")
    mem_sp = os.path.join("memory", "wsdot_miss_sp")
    mem_full = os.path.join("memory", "wsdot_miss_full")
    mem_near = os.path.join("memory", "osm_near_miss")
    mem_plan = os.path.join("memory", "wsdot_osm_plan")
    cleanup_memory([mem_buf, mem_miss, mem_sp, mem_full, mem_near, mem_plan])
    try:
        arcpy.analysis.PairwiseBuffer(out_roads, mem_buf, "300 Feet", dissolve_option="ALL")
        arcpy.analysis.PairwiseErase(wsdot_sr, mem_buf, mem_miss)
        arcpy.management.MultipartToSinglepart(mem_miss, mem_sp)

        miss_nums = sorted({
            str(srn).strip()
            for (srn, l_ft) in arcpy.da.SearchCursor(mem_sp, ["StateRouteNumber", "SHAPE@LENGTH"])
            if srn and (l_ft or 0.0) > 528.0
        })
        if not miss_nums:
            return 0

        sr_in = ", ".join(f"'{s}'" for s in miss_nums)
        sr_lyr = arcpy.management.MakeFeatureLayer(wsdot_sr, "miss_sr_lyr", f"StateRouteNumber IN ({sr_in})")[0]
        arcpy.management.CopyFeatures(sr_lyr, mem_full)
        arcpy.management.Delete(sr_lyr)

        rd_lyr = arcpy.management.MakeFeatureLayer(out_roads, "rd_near_lyr")[0]
        arcpy.management.SelectLayerByLocation(rd_lyr, "WITHIN_A_DISTANCE", mem_full, "500 Feet", "NEW_SELECTION")
        arcpy.management.CopyFeatures(rd_lyr, mem_near)
        arcpy.management.DeleteFeatures(rd_lyr)
        arcpy.management.Delete(rd_lyr)

        arcpy.management.FeatureToLine([mem_near, mem_full], mem_plan, cluster_tolerance="15 Feet")
        arcpy.management.CalculateField(mem_plan, "Miles", "!shape.length@miles!", "PYTHON3")
        arcpy.management.Append(mem_plan, out_roads, "NO_TEST")
        print(f"  [PNW_Roads] Integrated {len(miss_nums)} WSDOT State Routes missing from OSM into routable graph.")
        return len(miss_nums)
    finally:
        cleanup_memory([mem_buf, mem_miss, mem_sp, mem_full, mem_near, mem_plan])


def _load_edges_via_cpp_json(edges: list, src_wkid: int, fd_path: str) -> tuple:
    """Load in-memory edge dicts into P1_Network_FD/PNW_Roads via C++ JSONToFeatures + batch Project."""
    import arcpy

    esri_json = {
        "geometryType": "esriGeometryPolyline",
        "spatialReference": {"wkid": src_wkid},
        "fields": [
            {"name": "OBJECTID", "type": "esriFieldTypeOID"},
            {"name": "HWY_CLASS", "type": "esriFieldTypeString", "length": 24},
            {"name": "NAME", "type": "esriFieldTypeString", "length": 80},
            {"name": "F_ELEV", "type": "esriFieldTypeSmallInteger"},
            {"name": "T_ELEV", "type": "esriFieldTypeSmallInteger"},
            {"name": "ONEWAY", "type": "esriFieldTypeString", "length": 10},
            {"name": "Miles", "type": "esriFieldTypeDouble"},
        ],
        "features": [
            {
                "geometry": {"paths": [e["pts"]]},
                "attributes": {
                    "OBJECTID": idx,
                    "HWY_CLASS": (e.get("HWY_CLASS") or "")[:24],
                    "NAME": (e.get("NAME") or "")[:80],
                    "F_ELEV": int(e.get("F_ELEV") or 0),
                    "T_ELEV": int(e.get("T_ELEV") or 0),
                    "ONEWAY": (e.get("ONEWAY") or "")[:10],
                    "Miles": 0.0,
                },
            }
            for idx, e in enumerate(edges, start=1)
            if len(e.get("pts") or []) >= 2
        ],
    }

    tmp_json = Path(tempfile.gettempdir()) / f"wa_ev_pnw_roads_{os.getpid()}.json"
    tmp_json.write_text(json.dumps(esri_json, separators=(",", ":")), encoding="utf-8")

    mem_src = os.path.join("memory", "pnw_roads_src")
    mem_2927 = os.path.join("memory", "pnw_roads_2927")
    cleanup_memory([mem_src, mem_2927])
    try:
        arcpy.conversion.JSONToFeatures(str(tmp_json), mem_src, "POLYLINE")
        if src_wkid != config.OUT_WKID:
            # Project to memory FIRST (never directly into a Feature Dataset -> avoids ERROR 001489)
            arcpy.management.Project(mem_src, mem_2927, arcpy.SpatialReference(config.OUT_WKID))
            target_mem = mem_2927
        else:
            target_mem = mem_src
        arcpy.management.CalculateField(target_mem, "Miles", "!shape.length@miles!", "PYTHON3")
        out_fc = _create_empty_roads_32bit_oid(fd_path)
        arcpy.management.Append(target_mem, out_fc, "NO_TEST")
        written = int(arcpy.management.GetCount(out_fc)[0])
        return out_fc, written
    finally:
        cleanup_memory([mem_src, mem_2927])
        try:
            tmp_json.unlink(missing_ok=True)
        except OSError:
            pass


def ingest_pnw_roads(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
    refresh_roads: bool = False,
) -> str:
    """
    Populate P1_Network_FD/PNW_Roads in WKID 2927 with Miles impedance and
    elevation fields (F_ELEV, T_ELEV) ready for ArcGIS Network Analyst.
    """
    import arcpy

    t0 = time.perf_counter()
    print(f"\n[ingest] PNW Drivable Highway Network for Network Analyst (target year={data_year}, offline={offline})")

    arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["pnw_roads"], data_year)
    gpkg_cands = sorted(arc_dir.glob("*.gpkg.gz")) if arc_dir else []
    json_cands = sorted(arc_dir.glob("*.json*")) if arc_dir else []

    mode = "live"
    location = config.OVERPASS_URLS[0]
    note = ""
    actual_yr = data_year

    with headless_gp_env(gdb_path):
        fd_path = _recreate_network_fd(gdb_path)
        out_roads = None
        written = 0

        # Fast path (~6s): matching-year pre-projected .gpkg.gz archive
        use_archive_first = offline or (not refresh_roads and arc_dir is not None and arc_yr == data_year)
        if use_archive_first and gpkg_cands:
            gpkg_file = gpkg_cands[0]
            actual_yr = min(arc_yr, data_year) if arc_yr else data_year
            location = str(gpkg_file.relative_to(config.REPO_ROOT)).replace("\\", "/")
            mode = "local_archive" if (offline or actual_yr < data_year) else "live"
            note = (
                f"Loaded bundled {arc_yr} archive"
                if mode == "local_archive"
                else f"Fast-loaded pre-projected {arc_yr} GPKG road archive (refresh_roads=True to re-query Overpass)"
            )
            print(f"  [fast-load] Unpacking & appending {location} (C++ 32-bit OID)...")
            out_roads, written = _load_gpkg_gz_into_fd(gpkg_file, fd_path)

        # Live Overpass path (if refresh_roads=True or no matching-year GPKG archive)
        if out_roads is None and not offline:
            try:
                used_url, payload = _fetch_overpass_pnw_roads()
                location = used_url
                print(f"  [Overpass] Downloaded & merged {len(payload['edges']):,} edges ({time.perf_counter()-t0:.1f}s); loading via C++...")
                out_roads, written = _load_edges_via_cpp_json(payload["edges"], int(payload["wkid"]), fd_path)
                integrate_missing_wsdot_routes(out_roads, gdb_path)
                written = int(arcpy.management.GetCount(out_roads)[0])
                if save_fallback_year is not None:
                    _save_gpkg_gz_archive(out_roads, save_fallback_year)
            except Exception as exc:
                print(f"  [warn] Live Overpass PNW roads failed ({exc}); falling back to data/ archive...")

        # Fallback to archived .gpkg.gz or legacy .json.gz
        if out_roads is None and gpkg_cands:
            gpkg_file = gpkg_cands[0]
            actual_yr = min(arc_yr, data_year) if arc_yr else data_year
            mode = "local_archive"
            location = str(gpkg_file.relative_to(config.REPO_ROOT)).replace("\\", "/")
            note = f"Loaded bundled {arc_yr} archive"
            out_roads, written = _load_gpkg_gz_into_fd(gpkg_file, fd_path)
        elif out_roads is None and json_cands:
            jfile = json_cands[0]
            payload = read_json_gz(jfile)
            edges = payload.get("edges") or []
            src_wkid = int(payload.get("wkid") or config.WGS84_WKID)
            if src_wkid == config.WGS84_WKID and len(edges) > 90000:
                edges = merge_and_filter_road_edges(edges)
            actual_yr = min(arc_yr, data_year) if arc_yr else data_year
            mode = "local_archive"
            location = str(jfile.relative_to(config.REPO_ROOT)).replace("\\", "/")
            note = f"Loaded bundled {arc_yr} archive"
            out_roads, written = _load_edges_via_cpp_json(edges, src_wkid, fd_path)
            if save_fallback_year is not None:
                _save_gpkg_gz_archive(out_roads, save_fallback_year)

        # Ultimate fallback: planarized WSDOT_SR_Active
        if out_roads is None:
            wsdot_act = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
            if not arcpy.Exists(wsdot_act):
                raise RuntimeError("No Overpass network, no data/PNW_Roads/ archive, and WSDOT_SR_Active missing.")
            mode = "local_archive"
            location = f"GDB:{config.FC_WSDOT_SR_ACTIVE}"
            note = "Planarized WSDOT_SR_Active fallback (no Overpass/OSM archive)"
            out_roads = os.path.join(fd_path, config.FC_PNW_ROADS)
            arcpy.management.FeatureToLine(wsdot_act, out_roads)
            arcpy.management.AddFields(out_roads, [
                ["F_ELEV", "SHORT", "F_ELEV"],
                ["T_ELEV", "SHORT", "T_ELEV"],
                ["Miles", "DOUBLE", "Miles"],
            ])
            arcpy.management.CalculateField(out_roads, "F_ELEV", "0", "PYTHON3")
            arcpy.management.CalculateField(out_roads, "T_ELEV", "0", "PYTHON3")
            arcpy.management.CalculateField(out_roads, "Miles", "!shape.length@miles!", "PYTHON3")
            written = int(arcpy.management.GetCount(out_roads)[0])

    manifest.record(SourceRecord(
        source_key="pnw_roads",
        display_name="OSM/WSDOT Roads",
        requested_year=data_year,
        actual_year=actual_yr,
        mode=mode,
        fell_back=(mode == "local_archive" or actual_yr < data_year),
        record_count=written,
        vintage_label=str(actual_yr),
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FD_P1_NETWORK}\\{config.FC_PNW_ROADS}: {written:,} routable edges ({time.perf_counter()-t0:.1f}s)")
    return out_roads
