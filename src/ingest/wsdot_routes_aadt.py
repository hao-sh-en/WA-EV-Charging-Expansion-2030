# -*- coding: utf-8 -*-
"""
wsdot_routes_aadt.py — Keyless live pull of:
  1. WSDOT State Routes 1:500K (WSDOT_SR_500K_All -> WSDOT_SR_Active)
  2. WSDOT Annual Traffic Report AADT (WSDOT_AADT_All -> WSDOT_AADT_Mainline,
     with automatic prior-year fallback from DATA_YEAR)
  3. WA DNR County Boundaries (WA_Counties -> dissolved WA_State_Shadow)

All projected to WKID 2927 with automatic fallback to bundled data/<SOURCE>/<YEAR>/.
"""

import os
import re
import time

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    http_post_json,
    norm_county_name,
    read_json_gz,
    save_memory_to_gdb,
    write_json_gz,
)
from src.utils.provenance import ProvenanceManifest, SourceRecord, find_local_archive_dir


def _s(val, max_len):
    if val is None:
        return None
    out = " ".join(str(val).split())
    return out[:max_len] if out else None


def _to_int(val):
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except Exception:
        return None


def _to_float(val):
    if val is None or val == "":
        return None
    try:
        return float(val)
    except Exception:
        return None


def _paginated_rest_query(url, where="1=1", out_fields="*", return_geometry=True, max_allowable_offset=None):
    """Query an ArcGIS REST layer cleanly in OBJECTID chunks (WKID 2927)."""
    meta = http_post_json(url, {"f": "json"})
    max_rec = int(meta.get("maxRecordCount") or 1000)
    batch = min(max_rec, 800)

    id_res = http_post_json(
        url + "/query",
        {"where": where, "returnIdsOnly": "true", "f": "json"},
    )
    oids = sorted(id_res.get("objectIds") or [])
    feats = []
    for i in range(0, len(oids), batch):
        sub = oids[i : i + batch]
        params = {
            "objectIds": ",".join(str(x) for x in sub),
            "outFields": out_fields,
            "returnGeometry": "true" if return_geometry else "false",
            "outSR": str(config.OUT_WKID),
            "f": "json",
        }
        if max_allowable_offset is not None and return_geometry:
            params["maxAllowableOffset"] = str(max_allowable_offset)
        data = http_post_json(url + "/query", params)
        feats.extend(data.get("features") or [])
    return meta, feats


def _round_paths(paths, dec=1):
    return [
        [[round(float(pt[0]), dec), round(float(pt[1]), dec)] for pt in part]
        for part in paths
    ]


def _round_rings(rings, dec=1):
    return [
        [[round(float(pt[0]), dec), round(float(pt[1]), dec)] for pt in ring]
        for ring in rings
    ]


# =============================================================================
# 1. WSDOT State Routes 1:500K
# =============================================================================
SR_SCHEMA = [
    ("BARM", "DOUBLE", None),
    ("EARM", "DOUBLE", None),
    ("REGION", "TEXT", 20),
    ("DISPLAY", "TEXT", 40),
    ("RT_TYPEA", "TEXT", 10),
    ("RT_TYPEB", "SHORT", None),
    ("LRS_Date", "TEXT", 20),
    ("RouteID", "TEXT", 40),
    ("StateRouteNumber", "TEXT", 20),
    ("RelRouteType", "TEXT", 10),
    ("RelRouteQual", "TEXT", 20),
]

ACTIVE_RT_TYPES = {"IS", "US", "SR"}
ACTIVE_REL_TYPES = {"", "SP", "AR"}


def ingest_wsdot_state_routes(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> dict:
    t0 = time.perf_counter()
    print(f"\n[ingest] WSDOT State Routes 1:500K (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.WSDOT_SR_500K_URL
    note = ""

    if not offline:
        for url in [config.WSDOT_SR_500K_URL] + list(config.WSDOT_SR_500K_FALLBACK_URLS):
            try:
                _meta, feats = _paginated_rest_query(url, where="1=1", out_fields="*", return_geometry=True)
                if not feats:
                    continue
                recs = []
                years_seen = []
                for ft in feats:
                    paths = (ft.get("geometry") or {}).get("paths")
                    if not paths:
                        continue
                    a = ft.get("attributes") or {}
                    lrs = _s(a.get("LRS_Date"), 20) or ""
                    m_yr = re.match(r"(20\d\d)", lrs)
                    if m_yr:
                        years_seen.append(int(m_yr.group(1)))
                    recs.append({
                        "paths": _round_paths(paths, 1),
                        "BARM": _to_float(a.get("BARM")),
                        "EARM": _to_float(a.get("EARM")),
                        "REGION": _s(a.get("REGION"), 20),
                        "DISPLAY": _s(a.get("DISPLAY"), 40),
                        "RT_TYPEA": _s(a.get("RT_TYPEA"), 10),
                        "RT_TYPEB": _to_int(a.get("RT_TYPEB")),
                        "LRS_Date": lrs,
                        "RouteID": _s(a.get("RouteID"), 40),
                        "StateRouteNumber": _s(a.get("StateRouteNumber"), 20),
                        "RelRouteType": _s(a.get("RelRouteType"), 10) or "",
                        "RelRouteQual": _s(a.get("RelRouteQual"), 20) or "",
                    })
                actual_yr = max(years_seen) if years_seen else data_year
                payload = {"wkid": config.OUT_WKID, "actual_year": actual_yr, "records": recs}
                location = url
                if save_fallback_year is not None:
                    out_arc = (
                        config.DATA_DIR / config.SOURCE_KEYS["wsdot_sr"]
                        / str(save_fallback_year) / f"wsdot_sr_500k_{save_fallback_year}.json.gz"
                    )
                    write_json_gz(out_arc, payload)
                    print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024:.1f} KB)")
                break
            except Exception as exc:
                print(f"  [warn] WSDOT SR URL failed ({url}): {exc}")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["wsdot_sr"], data_year)
        if not arc_dir:
            raise RuntimeError("WSDOT State Routes live pull failed and no data/WSDOT_SR/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        payload = read_json_gz(cand[0])
        mode = "local_archive"
        location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        note = f"Loaded bundled {arc_yr} archive"

    actual_yr = int(payload.get("actual_year") or data_year)
    fell_back = (mode == "local_archive") or (actual_yr < data_year)
    if mode == "live" and actual_yr < data_year:
        mode = "live_prior_year"
        note = f"Latest WSDOT LRS_Date year is {actual_yr}"

    sr_wkid = int(payload.get("wkid") or config.OUT_WKID)
    records = payload.get("records") or []

    with headless_gp_env(gdb_path):
        import arcpy
        mem_all = os.path.join("memory", config.FC_WSDOT_SR_ALL)
        mem_act = os.path.join("memory", config.FC_WSDOT_SR_ACTIVE)
        cleanup_memory([mem_all, mem_act])
        sr_obj = arcpy.SpatialReference(config.OUT_WKID)
        field_defs = [
            [fn, ft, fn, fl] if fl else [fn, ft, fn] for fn, ft, fl in SR_SCHEMA
        ]
        arcpy.management.CreateFeatureclass("memory", config.FC_WSDOT_SR_ALL, "POLYLINE", spatial_reference=sr_obj)
        arcpy.management.AddFields(mem_all, field_defs)
        arcpy.management.CreateFeatureclass("memory", config.FC_WSDOT_SR_ACTIVE, "POLYLINE", spatial_reference=sr_obj)
        arcpy.management.AddFields(mem_act, field_defs)

        cols = ["SHAPE@"] + [f[0] for f in SR_SCHEMA]
        n_all = 0
        n_act = 0
        try:
            with arcpy.da.InsertCursor(mem_all, cols) as c_all, \
                 arcpy.da.InsertCursor(mem_act, cols) as c_act:
                for rec in records:
                    paths = rec.get("paths")
                    if not paths:
                        continue
                    try:
                        shp = arcpy.AsShape({"paths": paths, "spatialReference": {"wkid": sr_wkid}}, True)
                    except Exception:
                        continue
                    if shp is None or shp.length <= 0:
                        continue
                    vals = [shp] + [rec.get(f[0]) for f in SR_SCHEMA]
                    c_all.insertRow(vals)
                    n_all += 1

                    rt = (rec.get("RT_TYPEA") or "").strip().upper()
                    rel = (rec.get("RelRouteType") or "").strip().upper()
                    if rt in ACTIVE_RT_TYPES and rel in ACTIVE_REL_TYPES:
                        c_act.insertRow(vals)
                        n_act += 1

            save_memory_to_gdb(mem_all, gdb_path, config.FC_WSDOT_SR_ALL)
            save_memory_to_gdb(mem_act, gdb_path, config.FC_WSDOT_SR_ACTIVE)
        finally:
            cleanup_memory([mem_all, mem_act])

    manifest.record(SourceRecord(
        source_key="wsdot_sr",
        display_name="WSDOT SR 1:500K",
        requested_year=data_year,
        actual_year=actual_yr,
        mode=mode,
        fell_back=fell_back,
        record_count=n_act,
        vintage_label=str(actual_yr),
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FC_WSDOT_SR_ALL}={n_all:,} -> {config.FC_WSDOT_SR_ACTIVE}={n_act:,} ({time.perf_counter()-t0:.1f}s)")
    return {"all": n_all, "active": n_act, "actual_year": actual_yr}


# =============================================================================
# 2. WSDOT Annual Traffic Report (AADT) with automatic prior-year fallback
# =============================================================================
AADT_SCHEMA = [
    ("RouteIdentifier", "TEXT", 40),
    ("Location", "TEXT", 160),
    ("DirectionOfTravel", "TEXT", 20),
    ("StateRouteNumber", "TEXT", 20),
    ("RelatedRouteType", "TEXT", 10),
    ("RelatedRouteQualifier", "TEXT", 20),
    ("SingleUnitTruckPct", "DOUBLE", None),
    ("DoubleUnitTruckPct", "DOUBLE", None),
    ("TripleUnitTruckPct", "DOUBLE", None),
    ("AADT", "LONG", None),
    ("AccumulatedRouteMile", "DOUBLE", None),
    ("ReportingYear", "SHORT", None),
]


def select_best_available_year(available_years, target_year):
    """Pure helper: pick target_year if present, else highest prior year <= target_year."""
    clean = sorted({int(y) for y in available_years if y is not None})
    if not clean:
        return None, False
    if int(target_year) in clean:
        return int(target_year), False
    prior = [y for y in clean if y <= int(target_year)]
    if prior:
        return max(prior), True
    return min(clean), True


def ingest_wsdot_aadt(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> dict:
    t0 = time.perf_counter()
    print(f"\n[ingest] WSDOT AADT Traffic Counts (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.WSDOT_AADT_URL
    note = ""
    fell_back = False

    if not offline:
        for url in [config.WSDOT_AADT_URL] + list(config.WSDOT_AADT_FALLBACK_URLS):
            try:
                yr_resp = http_post_json(
                    url + "/query",
                    {
                        "where": "1=1",
                        "outFields": "ReportingYear",
                        "returnDistinctValues": "true",
                        "returnGeometry": "false",
                        "f": "json",
                    },
                )
                avail_yrs = [
                    (f.get("attributes") or {}).get("ReportingYear")
                    for f in (yr_resp.get("features") or [])
                ]
                chosen_yr, yr_fallback = select_best_available_year(avail_yrs, data_year)
                if chosen_yr is None:
                    continue
                where = f"ReportingYear = {chosen_yr}"
                _meta, feats = _paginated_rest_query(url, where=where, out_fields="*", return_geometry=True)
                if not feats:
                    continue
                recs = []
                for ft in feats:
                    g = ft.get("geometry") or {}
                    x, y = _to_float(g.get("x")), _to_float(g.get("y"))
                    if x is None or y is None:
                        continue
                    a = ft.get("attributes") or {}
                    recs.append({
                        "x": round(x, 1),
                        "y": round(y, 1),
                        "RouteIdentifier": _s(a.get("RouteIdentifier"), 40),
                        "Location": _s(a.get("Location"), 160),
                        "DirectionOfTravel": _s(a.get("DirectionOfTravel"), 20),
                        "StateRouteNumber": _s(a.get("StateRouteNumber"), 20),
                        "RelatedRouteType": _s(a.get("RelatedRouteType"), 10) or "",
                        "RelatedRouteQualifier": _s(a.get("RelatedRouteQualifier"), 20) or "",
                        "SingleUnitTruckPct": _to_float(a.get("SingleUnitTruckPct")),
                        "DoubleUnitTruckPct": _to_float(a.get("DoubleUnitTruckPct")),
                        "TripleUnitTruckPct": _to_float(a.get("TripleUnitTruckPct")),
                        "AADT": _to_int(a.get("AADT")),
                        "AccumulatedRouteMile": _to_float(a.get("AccumulatedRouteMile")),
                        "ReportingYear": _to_int(a.get("ReportingYear")) or chosen_yr,
                    })
                payload = {"wkid": config.OUT_WKID, "actual_year": chosen_yr, "records": recs}
                location = url
                if yr_fallback:
                    mode = "live_prior_year"
                    fell_back = True
                    note = f"ReportingYear {data_year} unavailable; fell back to {chosen_yr}"
                if save_fallback_year is not None:
                    out_arc = (
                        config.DATA_DIR / config.SOURCE_KEYS["wsdot_aadt"]
                        / str(save_fallback_year) / f"wsdot_aadt_{save_fallback_year}.json.gz"
                    )
                    write_json_gz(out_arc, payload)
                    print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024:.1f} KB)")
                break
            except Exception as exc:
                print(f"  [warn] WSDOT AADT URL failed ({url}): {exc}")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["wsdot_aadt"], data_year)
        if not arc_dir:
            raise RuntimeError("WSDOT AADT live pull failed and no data/WSDOT_AADT/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        payload = read_json_gz(cand[0])
        mode = "local_archive"
        fell_back = True
        location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        note = f"Loaded bundled {arc_yr} archive"

    actual_yr = int(payload.get("actual_year") or data_year)
    aadt_wkid = int(payload.get("wkid") or config.OUT_WKID)
    records = payload.get("records") or []

    with headless_gp_env(gdb_path):
        import arcpy
        mem_all = os.path.join("memory", config.FC_WSDOT_AADT_ALL)
        mem_main = os.path.join("memory", config.FC_WSDOT_AADT_MAINLINE)
        cleanup_memory([mem_all, mem_main])
        sr_obj = arcpy.SpatialReference(config.OUT_WKID)
        sr_src = arcpy.SpatialReference(aadt_wkid)
        field_defs = [[fn, ft, fn, fl] if fl else [fn, ft, fn] for fn, ft, fl in AADT_SCHEMA]

        arcpy.management.CreateFeatureclass("memory", config.FC_WSDOT_AADT_ALL, "POINT", spatial_reference=sr_obj)
        arcpy.management.AddFields(mem_all, field_defs)
        arcpy.management.CreateFeatureclass("memory", config.FC_WSDOT_AADT_MAINLINE, "POINT", spatial_reference=sr_obj)
        arcpy.management.AddFields(mem_main, field_defs)

        cols = ["SHAPE@"] + [f[0] for f in AADT_SCHEMA]
        n_all = 0
        n_main = 0
        try:
            with arcpy.da.InsertCursor(mem_all, cols) as c_all, \
                 arcpy.da.InsertCursor(mem_main, cols) as c_main:
                for rec in records:
                    x, y = rec.get("x"), rec.get("y")
                    if x is None or y is None:
                        continue
                    pt = arcpy.PointGeometry(arcpy.Point(x, y), sr_src)
                    if aadt_wkid != config.OUT_WKID:
                        pt = pt.projectAs(sr_obj)
                    vals = [pt] + [rec.get(f[0]) for f in AADT_SCHEMA]
                    c_all.insertRow(vals)
                    n_all += 1

                    # Mainline highway stations: exclude ramps/couplers/HOV/ferry/etc.
                    rel = (rec.get("RelatedRouteType") or "").strip().upper()
                    aadt_val = rec.get("AADT")
                    if rel in ("", "AR", "SP") and aadt_val is not None and aadt_val > 0:
                        c_main.insertRow(vals)
                        n_main += 1

            save_memory_to_gdb(mem_all, gdb_path, config.FC_WSDOT_AADT_ALL)
            save_memory_to_gdb(mem_main, gdb_path, config.FC_WSDOT_AADT_MAINLINE)
        finally:
            cleanup_memory([mem_all, mem_main])

    manifest.record(SourceRecord(
        source_key="wsdot_aadt",
        display_name="WSDOT AADT",
        requested_year=data_year,
        actual_year=actual_yr,
        mode=mode,
        fell_back=fell_back,
        record_count=n_main,
        vintage_label=str(actual_yr),
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FC_WSDOT_AADT_ALL}={n_all:,} -> {config.FC_WSDOT_AADT_MAINLINE}={n_main:,} (year={actual_yr}, {time.perf_counter()-t0:.1f}s)")
    return {"all": n_all, "mainline": n_main, "actual_year": actual_yr}


# =============================================================================
# 3. WA DNR County Boundaries + Dissolved State Shadow
# =============================================================================
COUNTIES_SCHEMA = [
    ("JURISDICT_LABEL_NM", "TEXT", 40),
    ("JURISDICT_NM", "TEXT", 60),
    ("County", "TEXT", 30),
]


def ingest_wa_counties(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> dict:
    t0 = time.perf_counter()
    print(f"\n[ingest] WA DNR County Boundaries (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.WA_COUNTIES_URL
    note = ""

    if not offline:
        for url in [config.WA_COUNTIES_URL] + list(config.WA_COUNTIES_FALLBACK_URLS):
            try:
                # 25-ft generalization in WKID 2927 cuts DNR 1:24K shoreline pull from ~5 min to ~3 sec
                _meta, feats = _paginated_rest_query(
                    url, where="1=1", out_fields="*", return_geometry=True, max_allowable_offset=25
                )
                if not feats:
                    continue
                recs = []
                for ft in feats:
                    rings = (ft.get("geometry") or {}).get("rings")
                    if not rings:
                        continue
                    a = ft.get("attributes") or {}
                    lbl = _s(a.get("JURISDICT_LABEL_NM") or a.get("COUNTY_NM") or a.get("NAME"), 40)
                    full_nm = _s(a.get("JURISDICT_NM") or lbl, 60)
                    recs.append({
                        "rings": _round_rings(rings, 1),
                        "JURISDICT_LABEL_NM": lbl,
                        "JURISDICT_NM": full_nm,
                        "County": norm_county_name(lbl or full_nm),
                    })
                payload = {"wkid": config.OUT_WKID, "actual_year": data_year, "records": recs}
                location = url
                if save_fallback_year is not None:
                    out_arc = (
                        config.DATA_DIR / config.SOURCE_KEYS["wa_counties"]
                        / str(save_fallback_year) / f"wa_counties_{save_fallback_year}.json.gz"
                    )
                    write_json_gz(out_arc, payload)
                    print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024:.1f} KB)")
                break
            except Exception as exc:
                print(f"  [warn] WA Counties URL failed ({url}): {exc}")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["wa_counties"], data_year)
        if not arc_dir:
            raise RuntimeError("WA Counties live pull failed and no data/WA_Counties/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        payload = read_json_gz(cand[0])
        mode = "local_archive"
        location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        note = f"Loaded bundled {arc_yr} archive"

    actual_yr = int(payload.get("actual_year") or data_year)
    wkid = int(payload.get("wkid") or config.OUT_WKID)
    records = payload.get("records") or []

    with headless_gp_env(gdb_path):
        import arcpy
        mem_cty = os.path.join("memory", config.FC_WA_COUNTIES)
        mem_shd = os.path.join("memory", config.FC_WA_STATE_SHADOW)
        cleanup_memory([mem_cty, mem_shd])
        sr_obj = arcpy.SpatialReference(config.OUT_WKID)
        arcpy.management.CreateFeatureclass("memory", config.FC_WA_COUNTIES, "POLYGON", spatial_reference=sr_obj)
        arcpy.management.AddFields(mem_cty, [[fn, ft, fn, fl] for fn, ft, fl in COUNTIES_SCHEMA])

        written = 0
        try:
            with arcpy.da.InsertCursor(mem_cty, ["SHAPE@"] + [f[0] for f in COUNTIES_SCHEMA]) as cur:
                for rec in records:
                    rings = rec.get("rings")
                    if not rings:
                        continue
                    try:
                        shp = arcpy.AsShape({"rings": rings, "spatialReference": {"wkid": wkid}}, True)
                    except Exception:
                        continue
                    if shp is None or shp.area <= 0:
                        continue
                    cur.insertRow([shp, rec.get("JURISDICT_LABEL_NM"), rec.get("JURISDICT_NM"), rec.get("County")])
                    written += 1

            arcpy.analysis.PairwiseDissolve(mem_cty, mem_shd)
            save_memory_to_gdb(mem_cty, gdb_path, config.FC_WA_COUNTIES)
            save_memory_to_gdb(mem_shd, gdb_path, config.FC_WA_STATE_SHADOW)
        finally:
            cleanup_memory([mem_cty, mem_shd])

    manifest.record(SourceRecord(
        source_key="wa_counties",
        display_name="WA DNR Counties",
        requested_year=data_year,
        actual_year=actual_yr,
        mode=mode,
        fell_back=(mode != "live"),
        record_count=written,
        vintage_label=str(actual_yr),
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FC_WA_COUNTIES}={written} counties + {config.FC_WA_STATE_SHADOW} ({time.perf_counter()-t0:.1f}s)")
    return {"counties": written}
