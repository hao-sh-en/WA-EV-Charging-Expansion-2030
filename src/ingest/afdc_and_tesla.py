# -*- coding: utf-8 -*-
"""
afdc_and_tesla.py — Ingests bundled AFDC PNW station CSV (zero API key) and
live keyless supercharge.info open-to-all Tesla Superchargers (with local
data/supercharge/<YEAR>/ fallback) into WKID 2927 feature classes.
"""

from datetime import datetime
import math
import os
from pathlib import Path
import time

import arcpy

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    http_get_json,
    read_csv_rows,
    read_json_gz,
    save_memory_to_gdb,
    write_json_gz,
)
from src.utils.provenance import ProvenanceManifest, SourceRecord, find_local_archive_dir


PNW_STATE_NORM = {
    "WA": "WA", "WASHINGTON": "WA",
    "OR": "OR", "OREGON": "OR",
    "ID": "ID", "IDAHO": "ID",
    "BC": "BC", "BRITISH COLUMBIA": "BC",
}
VALID_COUNTRIES = {"US", "USA", "UNITED STATES", "CA", "CAN", "CANADA"}


def parse_ymd(val):
    if not val:
        return None
    s = str(val).strip()[:10]
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


def _to_int(val, default=0):
    if val is None or val == "":
        return default
    try:
        return int(round(float(val)))
    except Exception:
        return default


def _to_float(val, default=None):
    if val is None or val == "":
        return default
    try:
        return float(val)
    except Exception:
        return default


def _s(val, max_len):
    if val is None:
        return None
    out = " ".join(str(val).split())
    return out[:max_len] if out else None


def _in_pnw_bbox(lat, lon):
    s, w, n, e = config.PNW_BBOX_WGS84
    return lat is not None and lon is not None and (s <= lat <= n) and (w <= lon <= e)


def _normalize_afdc_row(raw):
    """Support both pre-cleaned afdc_pnw_*.csv and raw AFDC download headers."""
    def g(*names):
        for nm in names:
            if nm in raw and raw[nm] not in (None, ""):
                return raw[nm]
        return None

    lat = _to_float(g("Latitude", "latitude"))
    lon = _to_float(g("Longitude", "longitude"))
    state_raw = str(g("State", "state") or "").strip().upper()
    state = PNW_STATE_NORM.get(state_raw, state_raw[:2])
    country = str(g("Country", "country") or ("CA" if state == "BC" else "US")).strip().upper()

    l1 = _to_int(g("EV_Level1_EVSE_Num", "EV Level1 EVSE Num"))
    l2 = _to_int(g("EV_Level2_EVSE_Num", "EV Level2 EVSE Num"))
    dc = _to_int(g("EV_DC_Fast_Count", "EV DC Fast Count"))
    tot = _to_int(g("Total_Ports"), default=(l1 + l2 + dc))
    if tot <= 0:
        tot = l1 + l2 + dc

    conn = str(g("EV_Connector_Types", "EV Connector Types") or "")
    net = str(g("EV_Network", "EV Network") or "")
    access_code = str(g("Access_Code", "Groups With Access Code") or "public").lower()
    access_detail = str(g("Access_Detail_Code", "Access Detail Code") or "")
    restricted = _to_int(g("Restricted_Access"), default=-1)
    if restricted == -1:
        restricted = 1 if ("private" in access_code or "restricted" in str(g("Restricted Access") or "").lower() or "CALL" in access_detail.upper()) else 0

    has_ccs = _to_int(g("Has_CCS"), default=(1 if "J1772COMBO" in conn.upper() or "CCS" in conn.upper() else 0))
    has_nacs = _to_int(g("Has_NACS"), default=(1 if "TESLA" in conn.upper() or "NACS" in conn.upper() else 0))
    is_tesla = _to_int(g("Is_Tesla_Network"), default=(1 if "TESLA" in net.upper() else 0))
    is_magic = _to_int(g("Is_Magic_Dock"), default=(1 if (is_tesla == 1 and has_ccs == 1 and dc > 0) else 0))

    p1_elig = _to_int(g("P1_DCFC_Eligible"), default=-1)
    if p1_elig == -1:
        p1_elig = 1 if (restricted == 0 and dc > 0 and is_tesla == 0 and (has_ccs == 1 or has_nacs == 1)) else 0

    p3_elig = _to_int(g("P3_L2_Eligible"), default=-1)
    if p3_elig == -1:
        p3_elig = 1 if (restricted == 0 and l2 > 0 and "public" in access_code) else 0

    return {
        "ID": _to_int(g("ID", "id")),
        "Station_Name": _s(g("Station_Name", "Station Name"), 180),
        "Street_Address": _s(g("Street_Address", "Street Address"), 180),
        "City": _s(g("City", "city"), 80),
        "State": _s(state, 10),
        "ZIP": _s(g("ZIP", "zip"), 20),
        "Country": _s(country, 10),
        "Latitude": lat,
        "Longitude": lon,
        "Geocode_Status": _s(g("Geocode_Status", "Geocode Status"), 30),
        "EV_Level1_EVSE_Num": l1,
        "EV_Level2_EVSE_Num": l2,
        "EV_DC_Fast_Count": dc,
        "Total_Ports": tot,
        "EV_Connector_Types": _s(conn, 120),
        "EV_Network": _s(net, 80),
        "Facility_Type": _s(g("Facility_Type", "Facility Type"), 80),
        "Access_Code": _s("public" if "public" in access_code else access_code, 30),
        "Access_Detail_Code": _s(access_detail, 60),
        "Restricted_Access": restricted,
        "Has_CCS": has_ccs,
        "Has_NACS": has_nacs,
        "Is_Tesla_Network": is_tesla,
        "Is_Magic_Dock": is_magic,
        "P1_DCFC_Eligible": p1_elig,
        "P3_L2_Eligible": p3_elig,
        "Access_Days_Time": _s(g("Access_Days_Time", "Access Days Time"), 180),
        "EV_Pricing": _s(g("EV_Pricing", "EV Pricing"), 180),
        "EV_Power_Sharing": _s(g("EV_Power_Sharing", "EV Power Sharing"), 40),
        "Owner_Type_Code": _s(g("Owner_Type_Code", "Owner Type Code"), 20),
        "Open_Date": _s(g("Open_Date", "Open Date"), 20),
        "Date_Last_Confirmed": _s(g("Date_Last_Confirmed", "Date Last Confirmed"), 20),
    }


def _load_afdc_rows(data_year: int):
    arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["afdc"], data_year)
    if not arc_dir:
        raise FileNotFoundError(
            f"No bundled AFDC archive found under {config.DATA_DIR / config.SOURCE_KEYS['afdc']}/<YEAR>/. "
            "Place 2025 AFDC CSV(s) under data/AFDC/2025/."
        )
    csv_files = sorted(list(arc_dir.glob("*.csv")) + list(arc_dir.glob("*.csv.gz")))
    if not csv_files:
        raise FileNotFoundError(f"No .csv/.csv.gz files found in {arc_dir}")

    cutoff = datetime(data_year, 12, 31)
    seen_ids = set()
    rows = []
    max_year_seen = 0
    for fpath in csv_files:
        for raw in read_csv_rows(fpath):
            rec = _normalize_afdc_row(raw)
            if rec["Latitude"] is None or rec["Longitude"] is None:
                continue
            if rec["State"] not in config.PNW_STATES:
                continue
            dt = parse_ymd(rec["Open_Date"])
            if dt is not None:
                if dt > cutoff:
                    continue
                max_year_seen = max(max_year_seen, dt.year)
            sid = rec["ID"]
            if sid and sid in seen_ids:
                continue
            if sid:
                seen_ids.add(sid)
            rows.append(rec)

    actual_year = min(arc_yr, data_year) if arc_yr else (max_year_seen or data_year)
    rel_loc = str(arc_dir.relative_to(config.REPO_ROOT)).replace("\\", "/")
    return rows, actual_year, rel_loc, arc_yr


def _fetch_supercharge_live():
    raw_list = http_get_json(config.SUPERCHARGE_ALL_URL)
    pnw = []
    for s in raw_list:
        addr = s.get("address") or {}
        gps = s.get("gps") or {}
        country = str(addr.get("country") or "").strip().upper()
        state_raw = str(addr.get("state") or "").strip().upper()
        state = PNW_STATE_NORM.get(state_raw)
        lat = _to_float(gps.get("latitude"))
        lon = _to_float(gps.get("longitude"))
        if country not in VALID_COUNTRIES:
            continue
        if state not in config.PNW_STATES and not _in_pnw_bbox(lat, lon):
            continue
        stalls = s.get("stalls") or {}
        plugs = s.get("plugs") or {}
        pnw.append({
            "id": _to_int(s.get("id")),
            "name": _s(s.get("name"), 160),
            "status": _s(s.get("status"), 30),
            "city": _s(addr.get("city"), 80),
            "state": state or _s(state_raw, 10),
            "country": _s(country, 20),
            "latitude": lat,
            "longitude": lon,
            "dateOpened": _s(s.get("dateOpened"), 20),
            "stallCount": _to_int(s.get("stallCount")),
            "powerKilowatt": _to_int(s.get("powerKilowatt")),
            "otherEVs": bool(s.get("otherEVs")) or (_to_int(stalls.get("magicDock")) > 0) or (_to_int(plugs.get("ccs1")) > 0),
            "v3": _to_int(stalls.get("v3")),
            "v4": _to_int(stalls.get("v4")),
        })
    return pnw


def _create_point_fc_2927(mem_name, schema):
    mem_path = os.path.join("memory", mem_name)
    cleanup_memory([mem_path])
    fc = arcpy.management.CreateFeatureclass(
        "memory", mem_name, "POINT", spatial_reference=arcpy.SpatialReference(config.OUT_WKID)
    )[0]
    field_defs = [
        [fname, ftype, fname, flen] if flen is not None else [fname, ftype, fname]
        for fname, ftype, flen in schema
    ]
    arcpy.management.AddFields(fc, field_defs)
    return fc


AFDC_SCHEMA = [
    ("ID", "LONG", None),
    ("Station_Name", "TEXT", 180),
    ("Street_Address", "TEXT", 180),
    ("City", "TEXT", 80),
    ("State", "TEXT", 10),
    ("ZIP", "TEXT", 20),
    ("Country", "TEXT", 10),
    ("Latitude", "DOUBLE", None),
    ("Longitude", "DOUBLE", None),
    ("Geocode_Status", "TEXT", 30),
    ("EV_Level1_EVSE_Num", "LONG", None),
    ("EV_Level2_EVSE_Num", "LONG", None),
    ("EV_DC_Fast_Count", "LONG", None),
    ("Total_Ports", "LONG", None),
    ("EV_Connector_Types", "TEXT", 120),
    ("EV_Network", "TEXT", 80),
    ("Facility_Type", "TEXT", 80),
    ("Access_Code", "TEXT", 30),
    ("Access_Detail_Code", "TEXT", 60),
    ("Restricted_Access", "SHORT", None),
    ("Has_CCS", "SHORT", None),
    ("Has_NACS", "SHORT", None),
    ("Is_Tesla_Network", "SHORT", None),
    ("Is_Magic_Dock", "SHORT", None),
    ("P1_DCFC_Eligible", "SHORT", None),
    ("P3_L2_Eligible", "SHORT", None),
    ("Access_Days_Time", "TEXT", 180),
    ("EV_Pricing", "TEXT", 180),
    ("EV_Power_Sharing", "TEXT", 40),
    ("Owner_Type_Code", "TEXT", 20),
    ("Open_Date", "TEXT", 20),
    ("Date_Last_Confirmed", "TEXT", 20),
]

TESLA_SCHEMA = [
    ("SC_ID", "LONG", None),
    ("Station_Name", "TEXT", 160),
    ("status", "TEXT", 30),
    ("City", "TEXT", 80),
    ("State", "TEXT", 10),
    ("Country", "TEXT", 20),
    ("Latitude", "DOUBLE", None),
    ("Longitude", "DOUBLE", None),
    ("Open_Date", "TEXT", 20),
    ("stallCount", "LONG", None),
    ("powerKilowatt", "LONG", None),
    ("otherEVs", "TEXT", 10),
    ("v3", "LONG", None),
    ("v4", "LONG", None),
]

OPENALL_SCHEMA = [
    ("Source", "TEXT", 20),
    ("Station_ID", "LONG", None),
    ("Station_Name", "TEXT", 180),
    ("City", "TEXT", 80),
    ("State", "TEXT", 10),
    ("EV_Network", "TEXT", 80),
    ("OpenAll_DCFC_Ports", "LONG", None),
    ("Is_Tesla_OpenAll", "SHORT", None),
    ("Open_Date", "TEXT", 20),
]


def _project_wgs84_point(lat, lon, sr_wgs, sr_out):
    pt_geom = arcpy.PointGeometry(arcpy.Point(lon, lat), sr_wgs)
    return pt_geom.projectAs(sr_out)


def ingest_afdc_and_tesla(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> dict:
    """
    Ingest AFDC (from bundled data/AFDC/<YEAR>/) and supercharge.info (live keyless
    with data/supercharge/<YEAR>/ fallback) into WKID 2927 GDB feature classes.
    Returns summary dict with WA baseline ports and 10% expansion target.
    """
    t0 = time.perf_counter()
    print(f"\n[ingest] AFDC + supercharge.info (target year={data_year}, offline={offline})")

    # 1. AFDC (always loaded from repo data/AFDC/<YEAR>/, zero API key)
    afdc_rows, afdc_actual_yr, afdc_loc, afdc_arc_yr = _load_afdc_rows(data_year)
    afdc_fell_back = afdc_actual_yr < data_year
    manifest.record(SourceRecord(
        source_key="afdc",
        display_name="DOE AFDC",
        requested_year=data_year,
        actual_year=afdc_actual_yr,
        mode="local_archive" if afdc_fell_back else "live",
        fell_back=afdc_fell_back,
        record_count=len(afdc_rows),
        vintage_label=str(afdc_actual_yr),
        location=afdc_loc,
        note=f"Bundled repo CSV snapshot ({afdc_arc_yr}) filtered to <= {data_year}-12-31 (no API key)",
    ))

    # 2. supercharge.info (live keyless -> data/supercharge/<YEAR>/ fallback)
    sc_all = None
    sc_mode = "live"
    sc_loc = config.SUPERCHARGE_ALL_URL
    sc_note = ""
    sc_actual_yr = data_year

    if not offline:
        try:
            sc_all = _fetch_supercharge_live()
            if save_fallback_year is not None:
                cutoff_sv = datetime(save_fallback_year, 12, 31)
                sc_sv = [
                    r for r in sc_all
                    if parse_ymd(r.get("dateOpened")) is None or parse_ymd(r.get("dateOpened")) <= cutoff_sv
                ]
                out_arc = (
                    config.DATA_DIR / config.SOURCE_KEYS["supercharge"]
                    / str(save_fallback_year) / f"supercharge_pnw_{save_fallback_year}.json.gz"
                )
                write_json_gz(out_arc, {"actual_year": save_fallback_year, "records": sc_sv})
                print(f"  [archive] Saved fallback snapshot: {out_arc} ({len(sc_sv)} sites)")
        except Exception as exc:
            print(f"  [warn] Live supercharge.info failed ({exc}); falling back to data/ archive...")

    if sc_all is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["supercharge"], data_year)
        if not arc_dir:
            raise RuntimeError("supercharge.info failed and no local data/supercharge/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        payload = read_json_gz(cand[0])
        sc_all = payload.get("records") if isinstance(payload, dict) else payload
        sc_mode = "local_archive"
        sc_actual_yr = min(arc_yr, data_year) if arc_yr else data_year
        sc_loc = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        sc_note = f"Loaded bundled {arc_yr} archive"

    cutoff_dt = datetime(data_year, 12, 31)
    sc_open_all = []
    max_sc_yr = 0
    for s in sc_all:
        if str(s.get("status") or "").upper() != "OPEN":
            continue
        if not s.get("otherEVs"):
            continue
        dt = parse_ymd(s.get("dateOpened"))
        if dt is not None:
            if dt > cutoff_dt:
                continue
            max_sc_yr = max(max_sc_yr, dt.year)
        if s.get("latitude") is None or s.get("longitude") is None:
            continue
        sc_open_all.append(s)

    if sc_mode == "live" and max_sc_yr > 0 and max_sc_yr < data_year:
        sc_actual_yr = max_sc_yr
        sc_mode = "live_prior_year"
        sc_note = f"Latest open PNW site dateOpened year is {max_sc_yr}"

    manifest.record(SourceRecord(
        source_key="supercharge",
        display_name="supercharge.info",
        requested_year=data_year,
        actual_year=sc_actual_yr,
        mode=sc_mode,
        fell_back=(sc_mode != "live"),
        record_count=len(sc_open_all),
        vintage_label=str(sc_actual_yr),
        location=sc_loc,
        note=sc_note,
    ))

    # 3. Project to WKID 2927 & write all station feature classes
    sr_wgs = arcpy.SpatialReference(config.WGS84_WKID)
    sr_out = arcpy.SpatialReference(config.OUT_WKID)

    with headless_gp_env(gdb_path):
        mem_afdc = _create_point_fc_2927(config.FC_AFDC_PNW, AFDC_SCHEMA)
        mem_dcfc_nt = _create_point_fc_2927(config.FC_DCFC_NONTESLA_PNW, AFDC_SCHEMA)
        mem_l2_wa = _create_point_fc_2927(config.FC_L2_PUBLIC_WA, AFDC_SCHEMA)
        mem_tesla = _create_point_fc_2927(config.FC_TESLA_OPEN_PNW, TESLA_SCHEMA)
        mem_openall = _create_point_fc_2927(config.FC_DCFC_OPENALL_PNW, OPENALL_SCHEMA)

        afdc_cols = ["SHAPE@"] + [f[0] for f in AFDC_SCHEMA]
        tesla_cols = ["SHAPE@"] + [f[0] for f in TESLA_SCHEMA]
        openall_cols = ["SHAPE@"] + [f[0] for f in OPENALL_SCHEMA]

        wa_public_ports = 0
        wa_station_count = 0
        nt_count = 0
        l2_wa_count = 0
        tesla_pts_xy = []

        try:
            # First write Tesla open-to-all points so we can deduplicate AFDC Magic Dock
            with arcpy.da.InsertCursor(mem_tesla, tesla_cols) as tcur, \
                 arcpy.da.InsertCursor(mem_openall, openall_cols) as ocur:
                for s in sc_open_all:
                    shp = _project_wgs84_point(s["latitude"], s["longitude"], sr_wgs, sr_out)
                    pt = shp.firstPoint
                    tesla_pts_xy.append((pt.X, pt.Y))
                    tcur.insertRow([
                        shp,
                        s["id"], s["name"], s["status"], s["city"], s["state"], s["country"],
                        s["latitude"], s["longitude"], s.get("dateOpened"),
                        s["stallCount"], s["powerKilowatt"], "True", s["v3"], s["v4"],
                    ])
                    ocur.insertRow([
                        shp, "supercharge.info", s["id"], s["name"], s["city"], s["state"],
                        "Tesla (Open-to-All)", max(1, s["stallCount"]), 1, s.get("dateOpened"),
                    ])

            dedup_magic = 0
            with arcpy.da.InsertCursor(mem_afdc, afdc_cols) as acur, \
                 arcpy.da.InsertCursor(mem_dcfc_nt, afdc_cols) as dcur, \
                 arcpy.da.InsertCursor(mem_l2_wa, afdc_cols) as lcur, \
                 arcpy.da.InsertCursor(mem_openall, openall_cols) as ocur:
                for r in afdc_rows:
                    shp = _project_wgs84_point(r["Latitude"], r["Longitude"], sr_wgs, sr_out)
                    row_vals = [shp] + [r[f[0]] for f in AFDC_SCHEMA]
                    acur.insertRow(row_vals)

                    if r["State"] == "WA" and r["Restricted_Access"] == 0:
                        wa_station_count += 1
                        wa_public_ports += int(r["Total_Ports"] or 0)

                    if r["P1_DCFC_Eligible"] == 1:
                        dcur.insertRow(row_vals)
                        nt_count += 1
                        # Check Magic Dock overlap with supercharge.info (within 820 ft ~ 250 m)
                        pt = shp.firstPoint
                        is_dup = (
                            r["Is_Magic_Dock"] == 1
                            and any(math.hypot(pt.X - tx, pt.Y - ty) <= 820.0 for tx, ty in tesla_pts_xy)
                        )
                        if is_dup:
                            dedup_magic += 1
                        else:
                            ocur.insertRow([
                                shp, "AFDC", r["ID"], r["Station_Name"], r["City"], r["State"],
                                r["EV_Network"], max(1, int(r["EV_DC_Fast_Count"] or 1)), 0, r["Open_Date"],
                            ])

                    if r["State"] == "WA" and r["P3_L2_Eligible"] == 1:
                        lcur.insertRow(row_vals)
                        l2_wa_count += 1

            save_memory_to_gdb(mem_afdc, gdb_path, config.FC_AFDC_PNW)
            save_memory_to_gdb(mem_dcfc_nt, gdb_path, config.FC_DCFC_NONTESLA_PNW)
            save_memory_to_gdb(mem_l2_wa, gdb_path, config.FC_L2_PUBLIC_WA)
            save_memory_to_gdb(mem_tesla, gdb_path, config.FC_TESLA_OPEN_PNW)
            save_memory_to_gdb(mem_openall, gdb_path, config.FC_DCFC_OPENALL_PNW)
        finally:
            cleanup_memory([mem_afdc, mem_dcfc_nt, mem_l2_wa, mem_tesla, mem_openall])

    expansion_target = int(round(wa_public_ports * config.EXPANSION_RATE))
    manifest.baseline_wa_public_ports = wa_public_ports
    manifest.expansion_target_ports = expansion_target

    print(
        f"  [ok] AFDC={len(afdc_rows):,} PNW | Non-Tesla DCFC={nt_count:,} | "
        f"Tesla OpenAll={len(sc_open_all):,} (dedup MagicDock={dedup_magic}) | "
        f"WA L2={l2_wa_count:,} | WA Baseline Public Ports={wa_public_ports:,} -> "
        f"+10% Target={expansion_target:,} ({time.perf_counter()-t0:.1f}s)"
    )
    return {
        "afdc_pnw_rows": len(afdc_rows),
        "wa_public_stations": wa_station_count,
        "baseline_wa_public_ports": wa_public_ports,
        "expansion_target_ports": expansion_target,
        "dcfc_nontesla_pnw": nt_count,
        "tesla_openall_pnw": len(sc_open_all),
        "l2_public_wa": l2_wa_count,
    }
