# -*- coding: utf-8 -*-
"""
parcels_and_census.py — Keyless live pull of WaTech Current_Parcels (DOR Codes 13, 16)
and Esri Living Atlas ACS 5-Year Tracts (B25024 & B25032) into WKID 2927, with
automatic fallback to bundled data/WaTech_Parcels/<YEAR>/ and data/ACS_B25032/<YEAR>/.
"""

import concurrent.futures
import os
from pathlib import Path
import re
import time

import arcpy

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


def _clean_str(val, max_len):
    if val is None:
        return None
    s = " ".join(str(val).split())
    return s[:max_len] if s else None


def _to_int(val):
    if val is None or val == "":
        return None
    try:
        v = int(round(float(val)))
        return v if v >= 0 else None
    except Exception:
        return None


def _round_rings(rings, decimals=1):
    return [
        [[round(float(pt[0]), decimals), round(float(pt[1]), decimals)] for pt in ring]
        for ring in rings
    ]


def _make_polygon(rings, wkid=config.OUT_WKID):
    if not rings:
        return None
    try:
        shp = arcpy.AsShape({"rings": rings, "spatialReference": {"wkid": wkid}}, True)
        if shp is None or shp.area <= 0:
            return None
        return shp
    except Exception:
        return None


def _create_mem_polygon_fc(fc_name, schema):
    mem_path = os.path.join("memory", fc_name)
    cleanup_memory([mem_path])
    mem_fc = arcpy.management.CreateFeatureclass(
        "memory",
        fc_name,
        "POLYGON",
        spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
    )[0]
    field_defs = [
        [fname, ftype, fname, flen] if flen is not None else [fname, ftype, fname]
        for fname, ftype, flen in schema
    ]
    arcpy.management.AddFields(mem_fc, field_defs)
    return mem_fc


# =============================================================================
# WaTech Statewide Current Parcels (DOR Codes 13 & 16)
# =============================================================================
PARCELS_SCHEMA = [
    ("SRC_OID", "LONG", None),
    ("County", "TEXT", 30),
    ("FIPS_NR", "TEXT", 10),
    ("LANDUSE_CD", "SHORT", None),
    ("PARCEL_ID_NR", "TEXT", 50),
    ("SITUS_ADDRESS", "TEXT", 150),
    ("SUB_ADDRESS", "TEXT", 50),
    ("SITUS_CITY_NM", "TEXT", 60),
    ("ORIG_LANDUSE_CD", "TEXT", 40),
    ("Area_Acres", "DOUBLE", None),
]


def _fetch_watech_parcels_live():
    t0 = time.perf_counter()
    url = config.WATECH_PARCELS_URL
    meta = http_post_json(url, {"f": "json"})
    svc_name = str(meta.get("name") or "")
    m_yr = re.search(r"(20\d\d)", svc_name)
    actual_year = int(m_yr.group(1)) if m_yr else config.DEFAULT_DATA_YEAR

    max_rec = int(meta.get("maxRecordCount") or 2000)
    oid_field = meta.get("objectIdField") or "OBJECTID"
    batch_size = min(max_rec, 1000)

    id_res = http_post_json(
        url + "/query",
        {"where": config.WATECH_PARCELS_WHERE, "returnIdsOnly": "true", "f": "json"},
    )
    oids = sorted(id_res.get("objectIds") or [])
    if not oids:
        raise RuntimeError("No WaTech parcel OBJECTIDs returned.")

    out_fields = [
        oid_field, "FIPS_NR", "COUNTY_NM", "PARCEL_ID_NR",
        "SITUS_ADDRESS", "SUB_ADDRESS", "SITUS_CITY_NM",
        "LANDUSE_CD", "ORIG_LANDUSE_CD",
    ]
    chunks = []
    for i in range(0, len(oids), batch_size):
        sub = oids[i : i + batch_size]
        chunks.append((i // batch_size + 1, sub[0], sub[-1], sub))

    def fetch_chunk(ch):
        idx, lo, hi, sub_ids = ch
        params = {
            "where": f"({config.WATECH_PARCELS_WHERE}) AND {oid_field} >= {lo} AND {oid_field} <= {hi}",
            "outFields": ",".join(out_fields),
            "returnGeometry": "true",
            "outSR": str(config.OUT_WKID),
            "f": "json",
        }
        data = http_post_json(url + "/query", params)
        feats = data.get("features") or []
        if data.get("exceededTransferLimit") or len(feats) != len(sub_ids):
            feats = []
            half = max(1, batch_size // 2)
            for j in range(0, len(sub_ids), half):
                p2 = dict(params)
                p2.pop("where", None)
                p2["objectIds"] = ",".join(str(x) for x in sub_ids[j : j + half])
                d2 = http_post_json(url + "/query", p2)
                feats.extend(d2.get("features") or [])
        return idx, feats

    records = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=config.HTTP_MAX_WORKERS) as pool:
        futs = [pool.submit(fetch_chunk, ch) for ch in chunks]
        for fut in concurrent.futures.as_completed(futs):
            _idx, feats = fut.result()
            for ft in feats:
                geom = ft.get("geometry") or {}
                rings = geom.get("rings")
                if not rings:
                    continue
                a = ft.get("attributes") or {}
                fips = _clean_str(a.get("FIPS_NR"), 10)
                records.append({
                    "rings": _round_rings(rings, 1),
                    "SRC_OID": int(a.get(oid_field) or 0),
                    "County": norm_county_name(a.get("COUNTY_NM"), fips),
                    "FIPS_NR": fips,
                    "LANDUSE_CD": int(a.get("LANDUSE_CD") or 0),
                    "PARCEL_ID_NR": _clean_str(a.get("PARCEL_ID_NR"), 50),
                    "SITUS_ADDRESS": _clean_str(a.get("SITUS_ADDRESS"), 150),
                    "SUB_ADDRESS": _clean_str(a.get("SUB_ADDRESS"), 50),
                    "SITUS_CITY_NM": _clean_str(a.get("SITUS_CITY_NM"), 60),
                    "ORIG_LANDUSE_CD": _clean_str(a.get("ORIG_LANDUSE_CD"), 40),
                })
            done += 1
            if done % 6 == 0 or done == len(chunks):
                print(f"  [WaTech Parcels] {done}/{len(chunks)} chunks | {len(records):,} polygons ({time.perf_counter()-t0:.1f}s)")

    return {
        "wkid": config.OUT_WKID,
        "actual_year": actual_year,
        "vintage_label": str(actual_year),
        "service_name": svc_name,
        "records": records,
    }


def ingest_watech_parcels(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> str:
    """Ingest WaTech Code 13/16 apartment & hotel parcel polygons into WKID 2927."""
    print(f"\n[ingest] WaTech Current_Parcels (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.WATECH_PARCELS_URL
    note = ""

    if not offline:
        try:
            payload = _fetch_watech_parcels_live()
            if save_fallback_year is not None:
                out_arc = config.DATA_DIR / config.SOURCE_KEYS["watech_parcels"] / str(save_fallback_year) / f"watech_parcels_{save_fallback_year}.json.gz"
                write_json_gz(out_arc, payload)
                print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024/1024:.2f} MB)")
        except Exception as exc:
            print(f"  [warn] Live WaTech Parcels failed ({exc}); falling back to data/ archive...")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["watech_parcels"], data_year)
        if not arc_dir:
            raise RuntimeError("WaTech Parcels live pull failed and no local data/WaTech_Parcels/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        if not cand:
            raise RuntimeError(f"No parcel snapshot file found in {arc_dir}")
        payload = read_json_gz(cand[0])
        mode = "local_archive"
        location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        note = f"Loaded bundled {arc_yr} archive"

    actual_year = int(payload.get("actual_year") or data_year)
    vintage_label = str(payload.get("vintage_label") or actual_year)
    fell_back = (mode == "local_archive") or (actual_year != data_year)
    if mode == "live" and actual_year != data_year:
        mode = "live_prior_year" if actual_year < data_year else "live"
        note = f"WaTech Current_Parcels live layer reports {payload.get('service_name') or actual_year}"

    records = payload.get("records") or []
    with headless_gp_env(gdb_path):
        mem_fc = _create_mem_polygon_fc(config.FC_P3_PARCELS, PARCELS_SCHEMA)
        cols = ["SHAPE@"] + [s[0] for s in PARCELS_SCHEMA]
        written = 0
        try:
            with arcpy.da.InsertCursor(mem_fc, cols) as cur:
                for rec in records:
                    shp = _make_polygon(rec.get("rings"), wkid=int(payload.get("wkid") or config.OUT_WKID))
                    if shp is None:
                        continue
                    cur.insertRow((
                        shp,
                        int(rec.get("SRC_OID") or 0),
                        rec.get("County") or "",
                        rec.get("FIPS_NR"),
                        int(rec.get("LANDUSE_CD") or 0),
                        rec.get("PARCEL_ID_NR"),
                        rec.get("SITUS_ADDRESS"),
                        rec.get("SUB_ADDRESS"),
                        rec.get("SITUS_CITY_NM"),
                        rec.get("ORIG_LANDUSE_CD"),
                        shp.area / 43560.0,
                    ))
                    written += 1
            out_fc = save_memory_to_gdb(mem_fc, gdb_path, config.FC_P3_PARCELS)
        finally:
            cleanup_memory([mem_fc])

    manifest.record(SourceRecord(
        source_key="watech_parcels",
        display_name="WaTech Parcels",
        requested_year=data_year,
        actual_year=actual_year,
        mode=mode,
        fell_back=fell_back,
        record_count=written,
        vintage_label=vintage_label,
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FC_P3_PARCELS}: {written:,} polygons (vintage={vintage_label}, mode={mode})")
    return out_fc


# =============================================================================
# Esri Living Atlas ACS 5-Year Tracts (B25024 & B25032)
# =============================================================================
ACS_SCHEMA = [
    ("GEOID", "TEXT", 20),
    ("Tract_Name", "TEXT", 80),
    ("County", "TEXT", 30),
    ("Total_HU", "LONG", None),
    ("HU_5to9", "LONG", None),
    ("HU_10to19", "LONG", None),
    ("HU_20to49", "LONG", None),
    ("HU_50plus", "LONG", None),
    ("MF5_Total", "LONG", None),
    ("Renter_Total", "LONG", None),
    ("MF5_Renter", "LONG", None),
    ("Tract_Acres", "DOUBLE", None),
]


def _fetch_acs_tracts_live():
    url = config.ACS_TRACTS_URL
    svc_root = url.rsplit("/", 1)[0]
    svc_meta = http_post_json(svc_root, {"f": "json"})
    meta = http_post_json(url, {"f": "json"})

    copyright_txt = str(svc_meta.get("copyrightText") or "") + " " + str(meta.get("description") or "")
    m_span = re.search(r"(20\d\d)\s*[-–]\s*(20\d\d)", copyright_txt)
    if m_span:
        vintage_label = f"{m_span.group(1)}–{m_span.group(2)}"
        actual_year = int(m_span.group(2))
    else:
        vintage_label = "5-Year"
        actual_year = 2022

    max_rec = int(meta.get("maxRecordCount") or 1000)
    oid_field = meta.get("objectIdField") or "OBJECTID"
    field_map = {f["name"].upper(): f["name"] for f in (meta.get("fields") or [])}

    if "STATE" in field_map:
        where_wa = f"{field_map['STATE']} = 'Washington'"
    elif "GEOID" in field_map:
        where_wa = f"{field_map['GEOID']} LIKE '53%'"
    else:
        where_wa = f"{field_map['STATEFP']} = '53'"

    wanted_24 = ["B25024_001E", "B25024_006E", "B25024_007E", "B25024_008E", "B25024_009E"]
    wanted_32 = ["B25032_001E", "B25032_013E", "B25032_018E", "B25032_019E", "B25032_020E", "B25032_021E"]
    avail = [field_map[k] for k in wanted_24 + wanted_32 if k in field_map]

    geoid_f = field_map.get("GEOID") or field_map.get("FIPS")
    name_f = field_map.get("NAME")
    county_f = field_map.get("COUNTY")
    req_fields = list(dict.fromkeys([f for f in [oid_field, geoid_f, name_f, county_f] if f] + avail))

    id_res = http_post_json(url + "/query", {"where": where_wa, "returnIdsOnly": "true", "f": "json"})
    oids = sorted(id_res.get("objectIds") or [])
    if not oids:
        raise RuntimeError(f"0 WA tracts returned from ACS service ({where_wa})")

    batch_size = min(max_rec, 500)
    chunks = [oids[i : i + batch_size] for i in range(0, len(oids), batch_size)]

    def fetch_chunk(sub_ids):
        data = http_post_json(url + "/query", {
            "objectIds": ",".join(str(x) for x in sub_ids),
            "outFields": ",".join(req_fields),
            "returnGeometry": "true",
            "outSR": str(config.OUT_WKID),
            "f": "json",
        })
        return data.get("features") or []

    def gval(attrs, key_u):
        real = field_map.get(key_u)
        return _to_int(attrs.get(real)) if real else None

    has_r5 = all(k in field_map for k in ("B25032_018E", "B25032_019E", "B25032_020E", "B25032_021E"))
    records = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=config.HTTP_MAX_WORKERS) as pool:
        for feats in pool.map(fetch_chunk, chunks):
            for ft in feats:
                rings = (ft.get("geometry") or {}).get("rings")
                if not rings:
                    continue
                a = ft.get("attributes") or {}
                geoid = _clean_str(a.get(geoid_f), 20) if geoid_f else None
                fips5 = geoid[:5] if geoid and len(geoid) >= 5 else None
                cty = norm_county_name(a.get(county_f) if county_f else None, fips5)
                tname = _clean_str(a.get(name_f), 80) if name_f else geoid

                tot_hu = gval(a, "B25024_001E")
                u5, u10, u20, u50 = (
                    gval(a, "B25024_006E"), gval(a, "B25024_007E"),
                    gval(a, "B25024_008E"), gval(a, "B25024_009E"),
                )
                mf5_tot = sum([u5, u10, u20, u50]) if all(v is not None for v in (u5, u10, u20, u50)) else None
                renter_tot = gval(a, "B25032_013E")
                if has_r5:
                    rparts = [gval(a, k) for k in ("B25032_018E", "B25032_019E", "B25032_020E", "B25032_021E")]
                    mf5_rent = sum(rparts) if all(v is not None for v in rparts) else None
                else:
                    mf5_rent = None

                records.append({
                    "rings": _round_rings(rings, 1),
                    "GEOID": geoid,
                    "Tract_Name": tname,
                    "County": cty,
                    "Total_HU": tot_hu,
                    "HU_5to9": u5,
                    "HU_10to19": u10,
                    "HU_20to49": u20,
                    "HU_50plus": u50,
                    "MF5_Total": mf5_tot,
                    "Renter_Total": renter_tot,
                    "MF5_Renter": mf5_rent,
                })

    return {
        "wkid": config.OUT_WKID,
        "actual_year": actual_year,
        "vintage_label": vintage_label,
        "records": records,
    }


def ingest_acs_tracts(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> str:
    """Ingest ACS 5-Year B25032 WA Census Tracts into WKID 2927."""
    print(f"\n[ingest] ACS 5-Year B25032 WA Tracts (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.ACS_TRACTS_URL
    note = ""

    if not offline:
        try:
            payload = _fetch_acs_tracts_live()
            if save_fallback_year is not None:
                out_arc = config.DATA_DIR / config.SOURCE_KEYS["acs_b25032"] / str(save_fallback_year) / f"acs_tracts_wa_{save_fallback_year}.json.gz"
                write_json_gz(out_arc, payload)
                print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024/1024:.2f} MB)")
        except Exception as exc:
            print(f"  [warn] Live ACS Tracts failed ({exc}); falling back to data/ archive...")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["acs_b25032"], data_year)
        if not arc_dir:
            raise RuntimeError("ACS Tracts live pull failed and no local data/ACS_B25032/ archive found.")
        cand = sorted(arc_dir.glob("*.json*"))
        if not cand:
            raise RuntimeError(f"No ACS snapshot file found in {arc_dir}")
        payload = read_json_gz(cand[0])
        mode = "local_archive"
        location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
        note = f"Loaded bundled {arc_yr} archive"

    actual_year = int(payload.get("actual_year") or 2022)
    vintage_label = str(payload.get("vintage_label") or actual_year)
    fell_back = (mode == "local_archive") or (actual_year < data_year)
    if mode == "live" and actual_year < data_year:
        mode = "live_prior_year"
        note = f"Latest keyless Esri Living Atlas ACS 5-Year release is {vintage_label}"

    records = payload.get("records") or []
    with headless_gp_env(gdb_path):
        mem_fc = _create_mem_polygon_fc(config.FC_P3_ACS_TRACTS, ACS_SCHEMA)
        cols = ["SHAPE@"] + [s[0] for s in ACS_SCHEMA]
        written = 0
        try:
            with arcpy.da.InsertCursor(mem_fc, cols) as cur:
                for rec in records:
                    shp = _make_polygon(rec.get("rings"), wkid=int(payload.get("wkid") or config.OUT_WKID))
                    if shp is None:
                        continue
                    cur.insertRow((
                        shp,
                        rec.get("GEOID"),
                        rec.get("Tract_Name"),
                        rec.get("County"),
                        rec.get("Total_HU"),
                        rec.get("HU_5to9"),
                        rec.get("HU_10to19"),
                        rec.get("HU_20to49"),
                        rec.get("HU_50plus"),
                        rec.get("MF5_Total"),
                        rec.get("Renter_Total"),
                        rec.get("MF5_Renter"),
                        shp.area / 43560.0,
                    ))
                    written += 1
            out_fc = save_memory_to_gdb(mem_fc, gdb_path, config.FC_P3_ACS_TRACTS)
        finally:
            cleanup_memory([mem_fc])

    manifest.record(SourceRecord(
        source_key="acs_b25032",
        display_name="ACS 5-Yr B25032",
        requested_year=data_year,
        actual_year=actual_year,
        mode=mode,
        fell_back=fell_back,
        record_count=written,
        vintage_label=vintage_label,
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FC_P3_ACS_TRACTS}: {written:,} tracts (vintage={vintage_label}, mode={mode})")
    return out_fc
