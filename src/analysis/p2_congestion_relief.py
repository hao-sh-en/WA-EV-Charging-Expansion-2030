# -*- coding: utf-8 -*-
"""
p2_congestion_relief.py — Automated Priority 2 Highway Congestion Relief analysis.

Steps:
  1. Filter WA non-Tesla DCFC within 1.0 mi of active WSDOT State Routes.
  2. Buffer 0.5 mi & dissolve into 1-mi clusters (DCFC_NonTesla_WA_Clusters -> centroids).
  3. Merge open-to-all Tesla Superchargers within 1.0 mi (P2_Clusters_WithTesla).
  4. Match WSDOT mainline AADT sensors within 1.5 mi (Max_AADT_1p5Mi), with
     closest-sensor fallback (Next_AADT) for nulls, AND write spider connector
     lines (P2_AADT_Sensor_Links) for Goal 3 Map_Method_P2_CongestionAADT.
  5. Compute Statewide Q3 (75th percentile) mainline AADT dynamically; flag
     eligible small clusters (<=4 open-all ports & Best_Est_AADT >= Q3) for
     upgrade to 8-port hubs (+4..+7) -> P2_Upgrades_Q3.
"""

import math
import os
import time

import numpy as np

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    save_memory_to_gdb,
)


def compute_q3_aadt(aadt_values, quantile=config.P2_AADT_QUANTILE):
    """Pure-Python/NumPy Q3 mainline AADT threshold (rounded to nearest 1000 if exact, else int)."""
    clean = [float(v) for v in aadt_values if v is not None and float(v) > 0]
    if not clean:
        raise ValueError("No valid positive AADT values available to compute Q3 threshold.")
    return int(round(float(np.percentile(clean, quantile * 100.0))))


def evaluate_p2_cluster(
    nontesla_ports: int,
    tesla_ports: int,
    max_aadt_1p5mi,
    next_aadt,
    q3_threshold: int,
    max_eligible_ports: int = config.P2_ELIGIBLE_MAX_PORTS,
    target_ports: int = config.P2_TARGET_UPGRADE_PORTS,
) -> dict:
    """Pure-Python P2 eligibility & upgrade port calculator (unit-testable)."""
    nt = int(nontesla_ports or 0)
    ts = int(tesla_ports or 0)
    total_open = nt + ts
    best_aadt = int(max_aadt_1p5mi) if (max_aadt_1p5mi is not None and max_aadt_1p5mi > 0) else int(next_aadt or 0)
    cap_tier = f"Small (1-{max_eligible_ports})" if total_open <= max_eligible_ports else (
        "Medium (5-7)" if total_open < target_ports else "Hub (8+)"
    )
    aadt_per_port = round(best_aadt / total_open, 1) if total_open > 0 else 0.0
    eligible = 1 if (0 < total_open <= max_eligible_ports and best_aadt >= q3_threshold) else 0
    upgrade_ports = max(0, target_ports - total_open) if eligible else 0
    return {
        "Total_OpenAll_Ports": total_open,
        "Best_Est_AADT": best_aadt,
        "Cap_Tier": cap_tier,
        "AADT_Per_Port": aadt_per_port,
        "P2_Eligible": eligible,
        "Upgrade_Ports": upgrade_ports,
    }


def run_p2_congestion_relief(gdb_path: str, q3_override: int = None) -> dict:
    """Execute full Priority 2 analysis in WKID 2927 and write GDB outputs."""
    import arcpy

    t0 = time.perf_counter()
    print("\n[P2] Running Priority 2 · Congestion Relief analysis...")

    dcfc_nt_fc = os.path.join(str(gdb_path), config.FC_DCFC_NONTESLA_PNW)
    tesla_fc = os.path.join(str(gdb_path), config.FC_TESLA_OPEN_PNW)
    sr_act_fc = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
    aadt_main_fc = os.path.join(str(gdb_path), config.FC_WSDOT_AADT_MAINLINE)

    for req in (dcfc_nt_fc, tesla_fc, sr_act_fc, aadt_main_fc):
        if not arcpy.Exists(req):
            raise FileNotFoundError(f"Missing required P2 input feature class: {req}")

    # Compute Statewide Q3 AADT dynamically from mainline sensors
    aadt_vals = []
    with arcpy.da.SearchCursor(aadt_main_fc, ["AADT"]) as cur:
        for (val,) in cur:
            if val is not None and val > 0:
                aadt_vals.append(val)
    q3_aadt = int(q3_override) if q3_override is not None else compute_q3_aadt(aadt_vals)
    print(f"  Statewide Mainline AADT sensors={len(aadt_vals):,} | Q3 threshold={q3_aadt:,}")

    mem_temps = []

    def mpath(name):
        p = os.path.join("memory", name)
        cleanup_memory([p])
        mem_temps.append(p)
        return p

    with headless_gp_env(gdb_path):
        try:
            sr_out = arcpy.SpatialReference(config.OUT_WKID)

            # 1. Select WA non-Tesla DCFC within highway proximity (NEW_SELECTION respects the where_clause)
            nt_lyr = arcpy.management.MakeFeatureLayer(dcfc_nt_fc, "p2_nt_wa_lyr", "State = 'WA'")[0]
            arcpy.management.SelectLayerByLocation(
                nt_lyr, "WITHIN_A_DISTANCE", sr_act_fc,
                search_distance=f"{config.P2_HIGHWAY_SEARCH_MI} Miles",
                selection_type="NEW_SELECTION",
            )
            mem_hwy_sites = mpath("p2_hwy_sites_wa")
            arcpy.management.CopyFeatures(nt_lyr, mem_hwy_sites)
            arcpy.management.Delete(nt_lyr)
            n_hwy_sites = int(arcpy.management.GetCount(mem_hwy_sites)[0])
            save_memory_to_gdb(mem_hwy_sites, gdb_path, config.FC_DCFC_NONTESLA_HWY_WA)

            # 2. Buffer 0.5 mi & dissolve into 1-mi diameter clusters
            mem_buf = mpath("p2_buf05mi")
            arcpy.analysis.PairwiseBuffer(
                mem_hwy_sites, mem_buf,
                f"{config.P2_CLUSTER_RADIUS_MI} Miles",
                dissolve_option="ALL",
            )
            mem_clusters = mpath("p2_clusters_poly")
            arcpy.management.MultipartToSinglepart(mem_buf, mem_clusters)
            n_clusters = int(arcpy.management.GetCount(mem_clusters)[0])
            save_memory_to_gdb(mem_clusters, gdb_path, config.FC_P2_CLUSTERS_POLY)

            # 3. Aggregate non-Tesla sites/ports per cluster polygon -> centroids
            mem_sj_nt = mpath("p2_clusters_sj_nt")
            arcpy.analysis.SpatialJoin(
                mem_clusters, mem_hwy_sites, mem_sj_nt,
                join_operation="JOIN_ONE_TO_MANY",
                match_option="INTERSECT",
            )
            cluster_agg = {}
            with arcpy.da.SearchCursor(
                mem_sj_nt, ["TARGET_FID", "Station_Name", "City", "EV_DC_Fast_Count"]
            ) as cur:
                for tid, sname, city, dc in cur:
                    if tid is None:
                        continue
                    rec = cluster_agg.setdefault(tid, {
                        "NonTesla_Sites": 0,
                        "NonTesla_Ports": 0,
                        "Station_Name": sname or "",
                        "City": city or "",
                    })
                    rec["NonTesla_Sites"] += 1
                    rec["NonTesla_Ports"] += int(dc or 0)
                    if not rec["Station_Name"] and sname:
                        rec["Station_Name"] = sname
                    if not rec["City"] and city:
                        rec["City"] = city

            mem_pts = mpath("p2_cluster_pts")
            arcpy.management.FeatureToPoint(mem_clusters, mem_pts, point_location="INSIDE")
            arcpy.management.AddFields(mem_pts, [
                ["Cluster_ID", "LONG", "Cluster_ID"],
                ["NonTesla_Sites", "LONG", "NonTesla_Sites"],
                ["NonTesla_Ports", "LONG", "NonTesla_Ports"],
                ["Station_Name", "TEXT", "Station_Name", 180],
                ["City", "TEXT", "City", 80],
            ])
            cluster_xy = {}
            with arcpy.da.UpdateCursor(
                mem_pts, ["OID@", "ORIG_FID", "SHAPE@XY", "Cluster_ID", "NonTesla_Sites", "NonTesla_Ports", "Station_Name", "City"]
            ) as cur:
                for row in cur:
                    oid = row[0]
                    orig_fid = row[1] if row[1] is not None else oid
                    agg = cluster_agg.get(orig_fid, {})
                    row[3] = oid
                    row[4] = int(agg.get("NonTesla_Sites", 0))
                    row[5] = int(agg.get("NonTesla_Ports", 0))
                    row[6] = (agg.get("Station_Name") or f"Cluster {oid}")[:180]
                    row[7] = (agg.get("City") or "")[:80]
                    cur.updateRow(row)
                    cluster_xy[oid] = row[2]
            save_memory_to_gdb(mem_pts, gdb_path, config.FC_P2_CLUSTERS_PTS)

            # 4. Merge open-to-all Tesla Superchargers within 1.0 mi
            mem_nt_tesla = mpath("p2_near_tesla")
            arcpy.analysis.GenerateNearTable(
                mem_pts, tesla_fc, mem_nt_tesla,
                search_radius=f"{config.P2_TESLA_MERGE_MI} Miles",
                closest="ALL",
            )
            tesla_stalls = {}
            with arcpy.da.SearchCursor(tesla_fc, ["OID@", "stallCount"]) as cur:
                for toid, st in cur:
                    tesla_stalls[toid] = int(st or 0)

            cluster_tesla = {}
            with arcpy.da.SearchCursor(mem_nt_tesla, ["IN_FID", "NEAR_FID"]) as cur:
                for cid, toid in cur:
                    rec = cluster_tesla.setdefault(cid, {"Tesla_Sites": 0, "Tesla_Ports": 0})
                    rec["Tesla_Sites"] += 1
                    rec["Tesla_Ports"] += tesla_stalls.get(toid, 0)

            # 5. Match mainline AADT within 1.5 mi (max AADT) + closest-sensor fallback
            aadt_lookup = {}
            with arcpy.da.SearchCursor(aadt_main_fc, ["OID@", "AADT", "SHAPE@XY", "StateRouteNumber"]) as cur:
                for aoid, a_val, xy, sr_num in cur:
                    aadt_lookup[aoid] = (int(a_val or 0), xy, sr_num or "")

            mem_near_1p5 = mpath("p2_near_aadt_1p5")
            arcpy.analysis.GenerateNearTable(
                mem_pts, aadt_main_fc, mem_near_1p5,
                search_radius=f"{config.P2_AADT_JOIN_MI} Miles",
                location="LOCATION",
                closest="ALL",
            )
            best_1p5 = {}  # cid -> (max_aadt, dist_mi, near_xy, sr_num)
            with arcpy.da.SearchCursor(mem_near_1p5, ["IN_FID", "NEAR_FID", "NEAR_DIST"]) as cur:
                for cid, aoid, dist_ft in cur:
                    a_val, a_xy, sr_num = aadt_lookup.get(aoid, (0, None, ""))
                    dist_mi = (dist_ft or 0.0) / 5280.0
                    prev = best_1p5.get(cid)
                    if prev is None or a_val > prev[0]:
                        best_1p5[cid] = (a_val, dist_mi, a_xy, sr_num)

            mem_near_closest = mpath("p2_near_aadt_closest")
            arcpy.analysis.GenerateNearTable(
                mem_pts, aadt_main_fc, mem_near_closest,
                location="LOCATION",
                closest="CLOSEST",
            )
            closest_fb = {}  # cid -> (aadt, dist_mi, near_xy, sr_num)
            with arcpy.da.SearchCursor(mem_near_closest, ["IN_FID", "NEAR_FID", "NEAR_DIST"]) as cur:
                for cid, aoid, dist_ft in cur:
                    a_val, a_xy, sr_num = aadt_lookup.get(aoid, (0, None, ""))
                    closest_fb[cid] = (a_val, (dist_ft or 0.0) / 5280.0, a_xy, sr_num)

            # 6. Populate master cluster table + spider sensor links
            mem_master = mpath("p2_master_clusters")
            arcpy.management.CopyFeatures(mem_pts, mem_master)
            arcpy.management.AddFields(mem_master, [
                ["Tesla_Sites", "LONG", "Tesla_Sites"],
                ["Tesla_Ports", "LONG", "Tesla_Ports"],
                ["Max_AADT_1p5Mi", "LONG", "Max_AADT_1p5Mi"],
                ["Next_AADT", "LONG", "Next_AADT"],
                ["Closest_Dist_Mi", "DOUBLE", "Closest_Dist_Mi"],
                ["Best_Est_AADT", "LONG", "Best_Est_AADT"],
                ["Total_OpenAll_Ports", "LONG", "Total_OpenAll_Ports"],
                ["Cap_Tier", "TEXT", "Cap_Tier", 24],
                ["AADT_Per_Port", "DOUBLE", "AADT_Per_Port"],
                ["P2_Eligible", "SHORT", "P2_Eligible"],
                ["Upgrade_Ports", "LONG", "Upgrade_Ports"],
                ["Match_Type", "TEXT", "Match_Type", 24],
            ])

            mem_links = mpath("p2_sensor_links")
            arcpy.management.CreateFeatureclass("memory", "p2_sensor_links", "POLYLINE", spatial_reference=sr_out)
            arcpy.management.AddFields(mem_links, [
                ["Cluster_ID", "LONG", "Cluster_ID"],
                ["Station_Name", "TEXT", "Station_Name", 180],
                ["Match_Type", "TEXT", "Match_Type", 24],
                ["Dist_Miles", "DOUBLE", "Dist_Miles"],
                ["Matched_AADT", "LONG", "Matched_AADT"],
                ["P2_Eligible", "SHORT", "P2_Eligible"],
            ])

            eligible_count = 0
            total_upgrade_ports = 0
            fallback_used = 0
            tier_counts = {4: 0, 5: 0, 6: 0, 7: 0}

            upd_cols = [
                "Cluster_ID", "NonTesla_Ports", "Station_Name", "SHAPE@XY",
                "Tesla_Sites", "Tesla_Ports", "Max_AADT_1p5Mi", "Next_AADT",
                "Closest_Dist_Mi", "Best_Est_AADT", "Total_OpenAll_Ports",
                "Cap_Tier", "AADT_Per_Port", "P2_Eligible", "Upgrade_Ports", "Match_Type",
            ]
            with arcpy.da.UpdateCursor(mem_master, upd_cols) as ucur, \
                 arcpy.da.InsertCursor(mem_links, ["SHAPE@", "Cluster_ID", "Station_Name", "Match_Type", "Dist_Miles", "Matched_AADT", "P2_Eligible"]) as lcur:
                for row in ucur:
                    cid = row[0]
                    nt_ports = int(row[1] or 0)
                    sname = row[2] or ""
                    c_xy = row[3]

                    t_info = cluster_tesla.get(cid, {})
                    t_sites = int(t_info.get("Tesla_Sites", 0))
                    t_ports = int(t_info.get("Tesla_Ports", 0))

                    hit_1p5 = best_1p5.get(cid)
                    fb = closest_fb.get(cid)

                    if hit_1p5 is not None and hit_1p5[0] > 0:
                        max_1p5 = hit_1p5[0]
                        next_a = None
                        dist_mi = hit_1p5[1]
                        sensor_xy = hit_1p5[2]
                        match_type = "Within 1.5 mi"
                    else:
                        max_1p5 = None
                        next_a = fb[0] if fb else 0
                        dist_mi = fb[1] if fb else 0.0
                        sensor_xy = fb[2] if fb else None
                        match_type = "Closest Fallback"
                        fallback_used += 1

                    ev = evaluate_p2_cluster(nt_ports, t_ports, max_1p5, next_a, q3_aadt)
                    row[4] = t_sites
                    row[5] = t_ports
                    row[6] = max_1p5
                    row[7] = next_a
                    row[8] = round(dist_mi, 3)
                    row[9] = ev["Best_Est_AADT"]
                    row[10] = ev["Total_OpenAll_Ports"]
                    row[11] = ev["Cap_Tier"]
                    row[12] = ev["AADT_Per_Port"]
                    row[13] = ev["P2_Eligible"]
                    row[14] = ev["Upgrade_Ports"]
                    row[15] = match_type
                    ucur.updateRow(row)

                    if ev["P2_Eligible"] == 1:
                        eligible_count += 1
                        up = ev["Upgrade_Ports"]
                        total_upgrade_ports += up
                        if up in tier_counts:
                            tier_counts[up] += 1

                    if c_xy and sensor_xy:
                        line = arcpy.Polyline(
                            arcpy.Array([arcpy.Point(c_xy[0], c_xy[1]), arcpy.Point(sensor_xy[0], sensor_xy[1])]),
                            sr_out,
                        )
                        if line.length > 0:
                            lcur.insertRow([
                                line, cid, sname[:180], match_type, round(dist_mi, 3),
                                ev["Best_Est_AADT"], ev["P2_Eligible"],
                            ])

            # 7. Save master, links, and eligible upgrades subset
            save_memory_to_gdb(mem_master, gdb_path, config.FC_P2_CLUSTERS_AADT)
            save_memory_to_gdb(mem_links, gdb_path, config.FC_P2_SENSOR_LINKS)

            elig_lyr = arcpy.management.MakeFeatureLayer(mem_master, "p2_elig_lyr", "P2_Eligible = 1")[0]
            mem_elig = mpath("p2_upgrades_q3")
            arcpy.management.CopyFeatures(elig_lyr, mem_elig)
            arcpy.management.Delete(elig_lyr)
            save_memory_to_gdb(mem_elig, gdb_path, config.FC_P2_UPGRADES_Q3)

        finally:
            cleanup_memory(mem_temps)

    print(
        f"  [ok] P2 Highway Sites={n_hwy_sites:,} -> Clusters={n_clusters:,} "
        f"(fallback AADT={fallback_used}) -> Eligible Upgrades={eligible_count:,} "
        f"clusters / {total_upgrade_ports:,} ports (Q3={q3_aadt:,}, {time.perf_counter()-t0:.1f}s)"
    )
    return {
        "highway_sites_wa": n_hwy_sites,
        "total_clusters": n_clusters,
        "fallback_aadt_clusters": fallback_used,
        "q3_aadt_threshold": q3_aadt,
        "eligible_clusters": eligible_count,
        "p2_upgrade_ports": total_upgrade_ports,
        "tier_counts": tier_counts,
    }
