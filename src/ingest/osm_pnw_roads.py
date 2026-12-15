# -*- coding: utf-8 -*-
"""
osm_pnw_roads.py — Builds a clean, routable PNW major drivable highway network
(WA + ~45-mi OR/ID/BC border buffer) inside Feature Dataset P1_Network_FD/PNW_Roads
(WKID 2927) for local ArcGIS Pro Network Analyst.

Resolution order:
  1. Live keyless Overpass API (motorway, trunk, primary, secondary + links)
  2. Bundled repo archive data/PNW_Roads/<YEAR>/pnw_roads_<YEAR>.json.gz
  3. Ultimate fallback: planarized WSDOT_SR_Active already in GDB
"""

from collections import Counter
import json
import os
import time
import urllib.parse
import urllib.request

import arcpy

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    read_json_gz,
    write_json_gz,
)
from src.utils.provenance import ProvenanceManifest, SourceRecord, find_local_archive_dir


def _fetch_overpass_pnw_roads():
    """
    Pull PNW major highways (motorway, trunk, primary, secondary + links) via
    Overpass API and split ways cleanly at shared junction nodes while preserving
    bridge/tunnel elevation levels (F_ELEV, T_ELEV).
    """
    s, w, n, e = config.PNW_BBOX_WGS84
    hwys = "motorway|trunk|primary|secondary|motorway_link|trunk_link|primary_link|secondary_link"
    ql = (
        f"[out:json][timeout:180];"
        f"(way[\"highway\"~\"^({hwys})$\"]({s},{w},{n},{e}););"
        f"(._;>;);"
        f"out body;"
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

    nodes = {}
    ways = []
    for el in data.get("elements") or []:
        etype = el.get("type")
        if etype == "node":
            nodes[el["id"]] = (round(float(el["lon"]), 5), round(float(el["lat"]), 5))
        elif etype == "way":
            nds = el.get("nodes") or []
            if len(nds) >= 2:
                ways.append(el)

    # Count node incidence across ways so every intersection becomes an exact split point
    node_deg = Counter()
    for way in ways:
        nds = way["nodes"]
        for nid in nds:
            node_deg[nid] += 1

    # Split ways at shared junction nodes
    edges = []
    for way in ways:
        tags = way.get("tags") or {}
        hwy_cls = str(tags.get("highway") or "")[:24]
        name = str(tags.get("ref") or tags.get("name") or "")[:80]
        oneway = str(tags.get("oneway") or "")[:10]
        try:
            elev = int(str(tags.get("layer") or "0").split(";")[0].strip())
        except Exception:
            elev = 0
        if elev == 0 and str(tags.get("bridge") or "").lower() in ("yes", "true", "1"):
            elev = 1
        elif elev == 0 and str(tags.get("tunnel") or "").lower() in ("yes", "true", "1"):
            elev = -1

        nds = way["nodes"]
        cur_pts = []
        for idx, nid in enumerate(nds):
            xy = nodes.get(nid)
            if xy is None:
                continue
            cur_pts.append(xy)
            is_end = (idx == len(nds) - 1)
            is_junction = (0 < idx < len(nds) - 1) and (node_deg[nid] > 1)
            if (is_junction or is_end) and len(cur_pts) >= 2:
                edges.append({
                    "pts": cur_pts,
                    "HWY_CLASS": hwy_cls,
                    "NAME": name,
                    "F_ELEV": elev,
                    "T_ELEV": elev,
                    "ONEWAY": oneway,
                })
                cur_pts = [xy] if is_junction else []

    return used_url, {
        "wkid": config.WGS84_WKID,
        "edges": edges,
    }


def _recreate_network_fd(gdb_path: str) -> str:
    """Create (or cleanly rebuild) Feature Dataset P1_Network_FD in WKID 2927."""
    fd_path = os.path.join(str(gdb_path), config.FD_P1_NETWORK)
    if arcpy.Exists(fd_path):
        arcpy.management.Delete(fd_path)
    arcpy.management.CreateFeatureDataset(
        str(gdb_path),
        config.FD_P1_NETWORK,
        spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
    )
    return fd_path


def ingest_pnw_roads(
    gdb_path: str,
    data_year: int,
    manifest: ProvenanceManifest,
    offline: bool = False,
    save_fallback_year: int = None,
) -> str:
    """
    Populate P1_Network_FD/PNW_Roads in WKID 2927 with Miles impedance and
    elevation fields (F_ELEV, T_ELEV) ready for ArcGIS Network Analyst.
    """
    t0 = time.perf_counter()
    print(f"\n[ingest] PNW Drivable Highway Network for Network Analyst (target year={data_year}, offline={offline})")
    payload = None
    mode = "live"
    location = config.OVERPASS_URLS[0]
    note = ""
    actual_yr = data_year

    if not offline:
        try:
            used_url, payload = _fetch_overpass_pnw_roads()
            location = used_url
            print(f"  [Overpass] Downloaded {len(payload['edges']):,} split highway edges ({time.perf_counter()-t0:.1f}s)")
            if save_fallback_year is not None:
                out_arc = (
                    config.DATA_DIR / config.SOURCE_KEYS["pnw_roads"]
                    / str(save_fallback_year) / f"pnw_roads_{save_fallback_year}.json.gz"
                )
                write_json_gz(out_arc, {"actual_year": save_fallback_year, **payload})
                print(f"  [archive] Saved fallback snapshot: {out_arc} ({out_arc.stat().st_size/1024/1024:.2f} MB)")
        except Exception as exc:
            print(f"  [warn] Live Overpass PNW roads failed ({exc}); falling back to data/ archive...")

    if payload is None:
        arc_dir, arc_yr = find_local_archive_dir(config.SOURCE_KEYS["pnw_roads"], data_year)
        if arc_dir:
            cand = sorted(arc_dir.glob("*.json*"))
            if cand:
                payload = read_json_gz(cand[0])
                mode = "local_archive"
                actual_yr = min(arc_yr, data_year) if arc_yr else data_year
                location = str(cand[0].relative_to(config.REPO_ROOT)).replace("\\", "/")
                note = f"Loaded bundled {arc_yr} archive"

    with headless_gp_env(gdb_path):
        fd_path = _recreate_network_fd(gdb_path)
        out_roads = os.path.join(fd_path, config.FC_PNW_ROADS)

        if payload is not None:
            src_wkid = int(payload.get("wkid") or config.WGS84_WKID)
            sr_src = arcpy.SpatialReference(src_wkid)
            sr_out = arcpy.SpatialReference(config.OUT_WKID)

            mem_roads = os.path.join("memory", "pnw_roads_tmp")
            cleanup_memory([mem_roads])
            arcpy.management.CreateFeatureclass("memory", "pnw_roads_tmp", "POLYLINE", spatial_reference=sr_out)
            arcpy.management.AddFields(mem_roads, [
                ["HWY_CLASS", "TEXT", "HWY_CLASS", 24],
                ["NAME", "TEXT", "NAME", 80],
                ["F_ELEV", "SHORT", "F_ELEV"],
                ["T_ELEV", "SHORT", "T_ELEV"],
                ["ONEWAY", "TEXT", "ONEWAY", 10],
                ["Miles", "DOUBLE", "Miles"],
            ])

            written = 0
            try:
                with arcpy.da.InsertCursor(mem_roads, ["SHAPE@", "HWY_CLASS", "NAME", "F_ELEV", "T_ELEV", "ONEWAY", "Miles"]) as cur:
                    for e in payload.get("edges") or []:
                        pts = e.get("pts") or []
                        if len(pts) < 2:
                            continue
                        arr = arcpy.Array([arcpy.Point(p[0], p[1]) for p in pts])
                        geom = arcpy.Polyline(arr, sr_src)
                        if src_wkid != config.OUT_WKID:
                            geom = geom.projectAs(sr_out)
                        if geom is None or geom.length <= 0:
                            continue
                        miles = geom.length / 5280.0
                        cur.insertRow((
                            geom,
                            (e.get("HWY_CLASS") or "")[:24],
                            (e.get("NAME") or "")[:80],
                            int(e.get("F_ELEV") or 0),
                            int(e.get("T_ELEV") or 0),
                            (e.get("ONEWAY") or "")[:10],
                            miles,
                        ))
                        written += 1

                arcpy.management.CopyFeatures(mem_roads, out_roads)
            finally:
                cleanup_memory([mem_roads])
        else:
            # Ultimate offline fallback: planarize WSDOT_SR_Active already in GDB
            wsdot_act = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
            if not arcpy.Exists(wsdot_act):
                raise RuntimeError("No Overpass network, no data/PNW_Roads/ archive, and WSDOT_SR_Active missing.")
            mode = "local_archive"
            location = f"GDB:{config.FC_WSDOT_SR_ACTIVE}"
            note = "Planarized WSDOT_SR_Active fallback (no Overpass/OSM archive)"
            arcpy.management.FeatureToLine(wsdot_act, out_roads)
            arcpy.management.AddFields(out_roads, [
                ["F_ELEV", "SHORT", "F_ELEV"],
                ["T_ELEV", "SHORT", "T_ELEV"],
                ["Miles", "DOUBLE", "Miles"],
            ])
            written = 0
            with arcpy.da.UpdateCursor(out_roads, ["SHAPE@LENGTH", "F_ELEV", "T_ELEV", "Miles"]) as cur:
                for row in cur:
                    row[1] = 0
                    row[2] = 0
                    row[3] = (row[0] or 0.0) / 5280.0
                    cur.updateRow(row)
                    written += 1

    manifest.record(SourceRecord(
        source_key="pnw_roads",
        display_name="OSM/WSDOT Roads",
        requested_year=data_year,
        actual_year=actual_yr,
        mode=mode,
        fell_back=(mode != "live"),
        record_count=written,
        vintage_label=str(actual_yr),
        location=location,
        note=note,
    ))
    print(f"  [ok] {config.FD_P1_NETWORK}\\{config.FC_PNW_ROADS}: {written:,} routable edges ({time.perf_counter()-t0:.1f}s)")
    return out_roads
