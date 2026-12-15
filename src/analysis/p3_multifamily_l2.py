# -*- coding: utf-8 -*-
"""
p3_multifamily_l2.py — Priority 3 Multifamily L2 Access analysis with dynamic
budget cascade (P3_budget = Total_Expansion_Ports - P1_ports - P2_ports).

Methodology (WKID 2927):
  - Dissolved 400 m (~5-min walk) walkshed around unrestricted public L2 stations.
  - Binary dasymetric anchoring of ACS B25032 5+ unit renter households onto
    dissolved WaTech DOR Code 13 apartment footprints (excluding Code 14 condos
    per RCW 64.90.513 and Code 16 hotels due to rural resort parcel-area bias),
    with tract-area fallback only where MF5_Renter > 0 and 0 Code 13 parcels.
  - Proportional integer port allocation via Hamilton (Largest Remainder) method.
"""

import csv
import math
import os
import time

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    norm_county_name,
    save_memory_to_gdb,
)


def allocate_hamilton(weights_by_county: dict, total_ports: int) -> dict:
    """Proportional integer allocation via Largest Remainder (Hamilton) method."""
    total_w = sum(max(0.0, float(v)) for v in weights_by_county.values())
    if total_w <= 0 or total_ports <= 0:
        return {k: 0 for k in weights_by_county}
    exact = {k: (max(0.0, float(v)) / total_w) * total_ports for k, v in weights_by_county.items()}
    floors = {k: int(math.floor(val)) for k, val in exact.items()}
    rem = int(total_ports - sum(floors.values()))
    order = sorted(exact.keys(), key=lambda k: (exact[k] - floors[k], exact[k], k), reverse=True)
    for k in order[:rem]:
        floors[k] += 1
    return floors


def run_p3_multifamily_l2(gdb_path: str, p3_port_budget: int) -> dict:
    """
    Execute Priority 3 walkshed + binary dasymetric ACS B25032 analysis and
    allocate `p3_port_budget` ports across Washington's 39 counties.
    """
    import arcpy

    t0 = time.perf_counter()
    if p3_port_budget < 0:
        raise ValueError(
            f"Priority 3 dynamic port budget is negative ({p3_port_budget}). "
            "Check P1 + P2 totals against the 10% statewide expansion target."
        )
    print(f"\n[P3] Running Priority 3 · Multifamily L2 Access (dynamic budget={p3_port_budget:,} ports)...")

    l2_path = os.path.join(str(gdb_path), config.FC_L2_PUBLIC_WA)
    parcels_path = os.path.join(str(gdb_path), config.FC_P3_PARCELS)
    tracts_path = os.path.join(str(gdb_path), config.FC_P3_ACS_TRACTS)
    counties_path = os.path.join(str(gdb_path), config.FC_WA_COUNTIES)

    for p in (l2_path, parcels_path, tracts_path, counties_path):
        if not arcpy.Exists(p):
            raise FileNotFoundError(f"Missing required P3 input feature class: {p}")

    mem_temps = []

    def mpath(name):
        p = os.path.join("memory", name)
        cleanup_memory([p])
        mem_temps.append(p)
        return p

    with headless_gp_env(gdb_path):
        try:
            # 1. Dissolved 400 m walkshed around L2_Public_WA
            mem_buf = mpath("p3_buf400m")
            arcpy.analysis.PairwiseBuffer(
                l2_path, mem_buf, f"{config.P3_WALKSHED_METERS} Meters", dissolve_option="ALL"
            )

            # 2. Approach 2A: Flattened Parcel Count (Codes 13 + 16, comparison audit)
            c_cnt_tot, c_cnt_srv = {}, {}
            seen_fp = set()
            mem_pts = mpath("p3_flat_pts")
            arcpy.management.CreateFeatureclass(
                "memory", "p3_flat_pts", "POINT",
                spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
            )
            arcpy.management.AddField(mem_pts, "County", "TEXT", field_length=30)
            arcpy.management.AddField(mem_pts, "LANDUSE_CD", "SHORT")

            with arcpy.da.InsertCursor(mem_pts, ["SHAPE@", "County", "LANDUSE_CD"]) as icur, \
                 arcpy.da.SearchCursor(parcels_path, ["SHAPE@", "County", "LANDUSE_CD"]) as scur:
                for shp, cty, cd in scur:
                    if shp is None:
                        continue
                    cty_n = norm_county_name(cty)
                    pt = shp.trueCentroid
                    fp_key = (cty_n, int(cd or 0), round(pt.X / 5.0), round(pt.Y / 5.0), round(shp.area / 50.0))
                    if fp_key in seen_fp:
                        continue
                    seen_fp.add(fp_key)
                    icur.insertRow((arcpy.PointGeometry(pt, shp.spatialReference), cty_n, int(cd or 0)))
                    c_cnt_tot[cty_n] = c_cnt_tot.get(cty_n, 0) + 1

            pts_lyr = arcpy.management.MakeFeatureLayer(mem_pts, "p3_flat_pts_lyr")[0]
            arcpy.management.SelectLayerByLocation(pts_lyr, "INTERSECT", mem_buf, selection_type="NEW_SELECTION")
            with arcpy.da.SearchCursor(pts_lyr, ["County"]) as scur:
                for (cty_n,) in scur:
                    c_cnt_srv[cty_n] = c_cnt_srv.get(cty_n, 0) + 1
            arcpy.management.Delete(pts_lyr)

            # 3. Approach 2B: Dissolved 13+16 Parcel Area (comparison audit)
            mem_p_diss = mpath("p3_parcels_diss_cty")
            arcpy.analysis.PairwiseDissolve(parcels_path, mem_p_diss, dissolve_field=["County"])
            c_area_tot = {}
            with arcpy.da.SearchCursor(mem_p_diss, ["County", "SHAPE@AREA"]) as scur:
                for cty, area_sqft in scur:
                    cty_n = norm_county_name(cty)
                    c_area_tot[cty_n] = c_area_tot.get(cty_n, 0.0) + (area_sqft or 0.0) / 43560.0

            mem_p_srv = mpath("p3_parcels_diss_srv")
            arcpy.analysis.PairwiseIntersect([mem_p_diss, mem_buf], mem_p_srv)
            c_area_srv = {}
            with arcpy.da.SearchCursor(mem_p_srv, ["County", "SHAPE@AREA"]) as scur:
                for cty, area_sqft in scur:
                    cty_n = norm_county_name(cty)
                    c_area_srv[cty_n] = c_area_srv.get(cty_n, 0.0) + (area_sqft or 0.0) / 43560.0

            # 4. Approach 3 (Primary): Dasymetric ACS B25032 on dissolved Code 13 apartments
            p13_lyr = arcpy.management.MakeFeatureLayer(
                parcels_path, "p3_c13_lyr", f"LANDUSE_CD = {config.P3_APT_LANDUSE_CODE}"
            )[0]
            mem_c13_mask = mpath("p3_c13_mask")
            arcpy.analysis.PairwiseDissolve(p13_lyr, mem_c13_mask)
            arcpy.management.Delete(p13_lyr)

            mem_tr_c13 = mpath("p3_tracts_c13")
            arcpy.analysis.PairwiseIntersect([tracts_path, mem_c13_mask], mem_tr_c13)
            tr_c13_tot = {}
            with arcpy.da.SearchCursor(mem_tr_c13, ["GEOID", "SHAPE@AREA"]) as scur:
                for geoid, a_sqft in scur:
                    tr_c13_tot[geoid] = tr_c13_tot.get(geoid, 0.0) + (a_sqft or 0.0)

            mem_tr_c13_srv = mpath("p3_tracts_c13_srv")
            arcpy.analysis.PairwiseIntersect([mem_tr_c13, mem_buf], mem_tr_c13_srv)
            tr_c13_srv = {}
            with arcpy.da.SearchCursor(mem_tr_c13_srv, ["GEOID", "SHAPE@AREA"]) as scur:
                for geoid, a_sqft in scur:
                    tr_c13_srv[geoid] = tr_c13_srv.get(geoid, 0.0) + (a_sqft or 0.0)

            mem_tr_srv = mpath("p3_tracts_plain_srv")
            arcpy.analysis.PairwiseIntersect([tracts_path, mem_buf], mem_tr_srv)
            tr_plain_srv = {}
            with arcpy.da.SearchCursor(mem_tr_srv, ["GEOID", "SHAPE@AREA"]) as scur:
                for geoid, a_sqft in scur:
                    tr_plain_srv[geoid] = tr_plain_srv.get(geoid, 0.0) + (a_sqft or 0.0)

            c_mf5r_tot, c_mf5r_srv_dasy, c_mf5r_srv_plain = {}, {}, {}
            c_fb_tracts, c_fb_renters = {}, {}
            tot_fb_tracts, tot_fb_renters = 0, 0

            with arcpy.da.SearchCursor(tracts_path, ["GEOID", "County", "MF5_Renter", "SHAPE@AREA"]) as scur:
                for geoid, cty, mf5r, tr_area in scur:
                    cty_n = norm_county_name(cty)
                    r_val = float(mf5r or 0)
                    tr_a = float(tr_area or 0.0)
                    plain_share = min(1.0, max(0.0, tr_plain_srv.get(geoid, 0.0) / tr_a)) if tr_a > 0 else 0.0
                    c13_a = tr_c13_tot.get(geoid, 0.0)
                    if c13_a > 0:
                        dasy_share = min(1.0, max(0.0, tr_c13_srv.get(geoid, 0.0) / c13_a))
                    else:
                        dasy_share = plain_share
                        if r_val > 0:
                            tot_fb_tracts += 1
                            tot_fb_renters += int(round(r_val))
                            c_fb_tracts[cty_n] = c_fb_tracts.get(cty_n, 0) + 1
                            c_fb_renters[cty_n] = c_fb_renters.get(cty_n, 0) + int(round(r_val))

                    c_mf5r_tot[cty_n] = c_mf5r_tot.get(cty_n, 0.0) + r_val
                    c_mf5r_srv_dasy[cty_n] = c_mf5r_srv_dasy.get(cty_n, 0.0) + (r_val * dasy_share)
                    c_mf5r_srv_plain[cty_n] = c_mf5r_srv_plain.get(cty_n, 0.0) + (r_val * plain_share)

            # 5. Hamilton allocation across all 39 counties
            all_counties = sorted(set(c_mf5r_tot.keys()) | set(c_cnt_tot.keys()) | set(c_area_tot.keys()))
            uns_cnt = {c: max(0, c_cnt_tot.get(c, 0) - c_cnt_srv.get(c, 0)) for c in all_counties}
            uns_area = {c: max(0.0, c_area_tot.get(c, 0.0) - c_area_srv.get(c, 0.0)) for c in all_counties}
            uns_dasy = {c: max(0.0, c_mf5r_tot.get(c, 0.0) - c_mf5r_srv_dasy.get(c, 0.0)) for c in all_counties}
            uns_plain = {c: max(0.0, c_mf5r_tot.get(c, 0.0) - c_mf5r_srv_plain.get(c, 0.0)) for c in all_counties}

            z_cnt = allocate_hamilton(uns_cnt, p3_port_budget)
            z_area = allocate_hamilton(uns_area, p3_port_budget)
            z_dasy = allocate_hamilton(uns_dasy, p3_port_budget)
            z_plain = allocate_hamilton(uns_plain, p3_port_budget)

            # Write comparison audit CSV under exports/
            config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            cmp_csv = config.EXPORTS_DIR / "P3_Method_Comparison_39Counties.csv"
            with open(cmp_csv, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow([
                    "County",
                    "A2A_Sites_Tot", "A2A_Sites_Uns", "A2A_Pct_Uns", "A2A_Z_Ports",
                    "A2B_Acres_Tot", "A2B_Acres_Uns", "A2B_Pct_Uns", "A2B_Z_Ports",
                    "A3_MF5R_Tot", "A3_MF5R_Srv", "A3_MF5R_Uns", "A3_Pct_Uns", "A3_Z_Ports",
                    "A3_Plain_Pct_Uns", "A3_Plain_Z_Ports",
                    "A3_FB_Tracts", "A3_FB_Renters",
                ])
                for c in all_counties:
                    st, su = c_cnt_tot.get(c, 0), uns_cnt[c]
                    at, au = c_area_tot.get(c, 0.0), uns_area[c]
                    rt, rs, ru = c_mf5r_tot.get(c, 0.0), c_mf5r_srv_dasy.get(c, 0.0), uns_dasy[c]
                    pu = uns_plain[c]
                    w.writerow([
                        c,
                        st, su, round((su / st * 100.0) if st > 0 else 0.0, 2), z_cnt[c],
                        round(at, 2), round(au, 2), round((au / at * 100.0) if at > 0 else 0.0, 2), z_area[c],
                        int(round(rt)), int(round(rs)), int(round(ru)), round((ru / rt * 100.0) if rt > 0 else 0.0, 2), z_dasy[c],
                        round((pu / rt * 100.0) if rt > 0 else 0.0, 2), z_plain[c],
                        c_fb_tracts.get(c, 0), c_fb_renters.get(c, 0),
                    ])

            # Join results onto WA_Counties -> P3_Counties_L2
            mem_cty = mpath("p3_counties_l2")
            arcpy.management.CopyFeatures(counties_path, mem_cty)
            existing_flds = {f.name.upper(): f.name for f in arcpy.ListFields(mem_cty)}
            join_col = (
                existing_flds.get("COUNTY")
                or existing_flds.get("JURISDICT_LABEL_NM")
                or existing_flds.get("JURISDICT_NM")
                or existing_flds.get("COUNTY_NM")
            )

            add_specs = [
                ["County", "TEXT", "County", 30],
                ["MF5_Renter_Tot", "LONG", "5+ Unit Renter Households (ACS)"],
                ["MF5_Renter_Srv", "LONG", "5+ Unit Renters Within 400m of Public L2"],
                ["MF5_Renter_Uns", "LONG", "5+ Unit Renters Beyond 400m of Public L2"],
                ["Pct_Uns_MF5R", "DOUBLE", "% of 5+ Unit Renters Beyond 400m of Public L2"],
                ["Pct_Srv_MF5R", "DOUBLE", "% of 5+ Unit Renters Within 400m of Public L2"],
                ["P3_New_L2_Ports", "LONG", "Recommended P3 New L2 Ports (Dasymetric ACS)"],
                ["Sites_13_16_Tot", "LONG", "Apt & Hotel Parcels (Flattened)"],
                ["Pct_Uns_Sites", "DOUBLE", "% Apt & Hotel Parcels Beyond 400m"],
                ["P3_Ports_Sites", "LONG", "Alt P3 Ports (Parcel Count)"],
                ["Acres_13_16_Tot", "DOUBLE", "Apt & Hotel Acres (Dissolved)"],
                ["Pct_Uns_Acres", "DOUBLE", "% Apt & Hotel Area Beyond 400m"],
                ["P3_Ports_Acres", "LONG", "Alt P3 Ports (Parcel Area)"],
            ]
            to_add = [s for s in add_specs if s[0].upper() not in existing_flds]
            if to_add:
                arcpy.management.AddFields(mem_cty, to_add)

            upd_cols = [join_col] + [s[0] for s in add_specs]
            with arcpy.da.UpdateCursor(mem_cty, upd_cols) as ucur:
                for row in ucur:
                    c = norm_county_name(row[0])
                    rt = c_mf5r_tot.get(c, 0.0)
                    rs = c_mf5r_srv_dasy.get(c, 0.0)
                    ru = uns_dasy.get(c, 0.0)
                    rp_uns = (ru / rt * 100.0) if rt > 0 else 0.0
                    rp_srv = 100.0 - rp_uns if rt > 0 else 0.0
                    st, su = c_cnt_tot.get(c, 0), uns_cnt.get(c, 0)
                    at, au = c_area_tot.get(c, 0.0), uns_area.get(c, 0.0)

                    row[1] = c
                    row[2] = int(round(rt))
                    row[3] = int(round(rs))
                    row[4] = int(round(ru))
                    row[5] = round(rp_uns, 2)
                    row[6] = round(rp_srv, 2)
                    row[7] = int(z_dasy.get(c, 0))
                    row[8] = int(st)
                    row[9] = round((su / st * 100.0) if st > 0 else 0.0, 2)
                    row[10] = int(z_cnt.get(c, 0))
                    row[11] = round(at, 2)
                    row[12] = round((au / at * 100.0) if at > 0 else 0.0, 2)
                    row[13] = int(z_area.get(c, 0))
                    ucur.updateRow(row)

            save_memory_to_gdb(mem_buf, gdb_path, config.FC_P3_L2_BUF400M)
            save_memory_to_gdb(mem_cty, gdb_path, config.FC_P3_COUNTIES_L2)
        finally:
            cleanup_memory(mem_temps)

    st_tot = sum(c_mf5r_tot.values())
    st_srv = sum(c_mf5r_srv_dasy.values())
    st_uns = st_tot - st_srv
    funded_ctys = sum(1 for v in z_dasy.values() if v > 0)
    zero_ctys = sum(1 for v in z_dasy.values() if v == 0)
    print(
        f"  [ok] P3 Renters={st_tot:,.0f} (served={st_srv/st_tot*100:.1f}%, unserved={st_uns/st_tot*100:.1f}%) | "
        f"Allocated={sum(z_dasy.values()):,} ports across {funded_ctys} counties ({zero_ctys} rural zero-port, {time.perf_counter()-t0:.1f}s)"
    )
    return {
        "mf5_renter_total": int(round(st_tot)),
        "mf5_renter_served": int(round(st_srv)),
        "mf5_renter_unserved": int(round(st_uns)),
        "pct_served": round(st_srv / st_tot * 100.0, 2) if st_tot > 0 else 0.0,
        "pct_unserved": round(st_uns / st_tot * 100.0, 2) if st_tot > 0 else 0.0,
        "fallback_pct": round(tot_fb_renters / st_tot * 100.0, 2) if st_tot > 0 else 0.0,
        "p3_allocated_ports": int(sum(z_dasy.values())),
        "funded_counties": funded_ctys,
        "zero_port_counties": zero_ctys,
        "comparison_csv": str(cmp_csv),
    }
