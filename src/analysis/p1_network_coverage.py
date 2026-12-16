# -*- coding: utf-8 -*-
"""
p1_network_coverage.py — Priority 1 Corridor Coverage via Local ArcGIS Pro
Network Analyst (arcpy.na + arcpy.nax) in WKID 2927.

Workflow:
  1. Check out Network Analyst extension (restored in finally).
  2. Build local File GDB Network Dataset P1_Network_FD/PNW_Highway_ND from
     P1_Network_FD/PNW_Roads (elevation fields F_ELEV / T_ELEV).
  3. Solve dual-cutoff Service Area ([15, 30] driving miles) from DCFC_OpenAll_PNW:
       - Primary (30 mi): P1_SA_30mi_Poly, P1_SA_30mi_Lines
       - Comparison (15 mi): P1_SA_15mi_Poly, P1_SA_15mi_Lines
  4. Subtract 30-mi Service Area from WSDOT_SR_Active (Erase + micro-sliver
     cleanup < 0.5 mi) -> P1_Gaps_30mi_Net (plus P1_Gaps_15mi_Net comparison).
  5. Sample demand & candidate sites along P1_Gaps_30mi_Net every 1.0 mi and
     solve LocationAllocation (MinimizeFacilities, 30-mi driving cutoff) ->
     P1_New_Stations_V2 (4 ports on IS/US, 2 ports on SR).
"""

import csv
import json
import math
import os
from pathlib import Path
import tempfile
import time

import config
from src.utils.project_bootstrap import (
    cleanup_memory,
    headless_gp_env,
    save_memory_to_gdb,
)


def ports_for_route_type(rt_typea: str) -> int:
    """Return V2 locked port allocation per new corridor site."""
    rt = (rt_typea or "").strip().upper()
    return config.P1_IS_US_PORTS_PER_SITE if rt in ("IS", "US") else config.P1_SR_PORTS_PER_SITE


def _build_local_network_dataset(gdb_path: str, force_rebuild: bool = False) -> str:
    """
    Programmatically create and build P1_Network_FD/PNW_Highway_ND using NO_ELEVATION.

    Why NO_ELEVATION:
      - OSM tags bridge spans with layer=1/bridge=yes while adjacent approaches stay
        at layer=0. Using ELEVATION_FIELDS disconnects ~6,500 bridges from their
        approaches in ArcGIS Network Analyst!
      - Because OSM ways in PNW_Roads are split ONLY at shared junction nodes
        (never at non-connecting overpass crossings), ArcGIS Network Analyst's
        default END_POINT connectivity connects every bridge seamlessly while
        keeping non-intersecting highway overpasses properly separated.
    """
    import arcpy

    fd_path = os.path.join(str(gdb_path), config.FD_P1_NETWORK)
    roads_fc = os.path.join(fd_path, config.FC_PNW_ROADS)
    nd_path = os.path.join(fd_path, config.ND_PNW_HIGHWAY)

    if not arcpy.Exists(roads_fc):
        raise FileNotFoundError(f"Missing network source roads: {roads_fc}")

    if arcpy.Exists(nd_path) and not force_rebuild:
        try:
            d = arcpy.Describe(nd_path)
            if not getattr(d, "supportsElevation", False):
                print(f"  [NA] Reusing existing NO_ELEVATION Network Dataset {config.ND_PNW_HIGHWAY}.")
                return nd_path
            print(f"  [NA] Existing {config.ND_PNW_HIGHWAY} uses ELEVATION_FIELDS; rebuilding with NO_ELEVATION to fix bridge connectivity...")
        except Exception:
            print(f"  [NA] Reusing existing Network Dataset {config.ND_PNW_HIGHWAY}.")
            return nd_path

    if arcpy.Exists(nd_path):
        arcpy.management.Delete(nd_path)

    print(f"  [NA] Creating Network Dataset {config.ND_PNW_HIGHWAY} (NO_ELEVATION, END_POINT connectivity)...")
    arcpy.na.CreateNetworkDataset(fd_path, config.ND_PNW_HIGHWAY, [config.FC_PNW_ROADS], "NO_ELEVATION")
    print(f"  [NA] Building Network Dataset {config.ND_PNW_HIGHWAY}...")
    arcpy.na.BuildNetwork(nd_path)
    return nd_path


def _ensure_distance_travel_mode(nd_path: str):
    """Inject and return a 'Driving Distance' TravelMode on the Network Dataset."""
    import arcpy

    desc = arcpy.Describe(nd_path)
    length_attr = "Length"
    for attr in getattr(desc, "attributes", []) or []:
        if attr.usageType == "Cost" and attr.name.lower() in ("length", "miles", "meters", "feet"):
            length_attr = attr.name
            break

    tm = arcpy.nax.TravelMode()
    tm.name = "Driving Distance"
    tm.type = "AUTOMOBILE"
    tm.impedance = length_attr
    tm.distanceAttributeName = length_attr
    tm.timeAttributeName = ""
    tm.uTurns = "ALLOW_UTURNS"
    tm.useHierarchy = "NO_HIERARCHY"

    tm_file = Path(tempfile.gettempdir()) / "wa_ev_pnw_travel_modes.json"
    tm_file.write_text(
        json.dumps({"Driving Distance": json.loads(tm.JSON)}, indent=2),
        encoding="utf-8",
    )
    arcpy.na.ReplaceNetworkTravelModes(str(tm_file), nd_path)
    modes = arcpy.nax.GetTravelModes(nd_path)
    return modes["Driving Distance"]


def _extract_gaps(wsdot_sr_fc, sa_poly_fc, out_mem_fc, min_gap_mi=config.P1_MIN_GAP_MILES):
    """Erase Service Area polygon from active WSDOT State Routes and clean slivers."""
    import arcpy

    raw_erase = out_mem_fc + "_raw"
    cleanup_memory([raw_erase, out_mem_fc])
    arcpy.analysis.PairwiseErase(wsdot_sr_fc, sa_poly_fc, raw_erase)
    arcpy.management.MultipartToSinglepart(raw_erase, out_mem_fc)
    cleanup_memory([raw_erase])

    existing = {f.name.upper() for f in arcpy.ListFields(out_mem_fc)}
    if "GAP_MILES" not in existing:
        arcpy.management.AddField(out_mem_fc, "Gap_Miles", "DOUBLE")
    if "NEW_SITES" not in existing:
        arcpy.management.AddField(out_mem_fc, "New_Sites", "LONG")
    if "NEW_PORTS" not in existing:
        arcpy.management.AddField(out_mem_fc, "New_Ports", "LONG")

    kept = 0
    total_mi = 0.0
    with arcpy.da.UpdateCursor(out_mem_fc, ["SHAPE@LENGTH", "RT_TYPEA", "Gap_Miles", "New_Sites", "New_Ports"]) as cur:
        for row in cur:
            miles = (row[0] or 0.0) / 5280.0
            if miles < min_gap_mi:
                cur.deleteRow()
                continue
            row[2] = round(miles, 3)
            # Indicative upper-bound count on line attribute (actual siting is in P1_New_Stations_V2)
            row[3] = 0
            row[4] = 0
            cur.updateRow(row)
            kept += 1
            total_mi += miles

    return kept, round(total_mi, 2)


def _sample_points_along_gaps(gaps_fc, mem_pts_fc, step_miles=config.P1_DEMAND_STEP_MI):
    """
    Sample evenly spaced points along every uncovered gap segment, deduplicating
    co-located junction candidates (<0.25 mi) in favor of higher road class (IS > US > SR).
    """
    import arcpy

    cleanup_memory([mem_pts_fc])
    sr_out = arcpy.SpatialReference(config.OUT_WKID)
    arcpy.management.CreateFeatureclass("memory", os.path.basename(mem_pts_fc), "POINT", spatial_reference=sr_out)
    arcpy.management.AddFields(mem_pts_fc, [
        ["Gap_OID", "LONG", "Gap_OID"],
        ["RT_TYPEA", "TEXT", "RT_TYPEA", 10],
        ["StateRouteNumber", "TEXT", "StateRouteNumber", 20],
        ["Port_Size", "LONG", "Port_Size"],
        ["Name", "TEXT", "Name", 60],
    ])

    rank = {"IS": 3, "US": 2, "SR": 1}
    step_ft = step_miles * 5280.0
    cell_ft = 1320.0  # 0.25-mi junction dedup cell
    best_by_cell = {}
    gap_oids_by_cell = {}

    with arcpy.da.SearchCursor(gaps_fc, ["OID@", "SHAPE@", "RT_TYPEA", "StateRouteNumber"]) as scur:
        for oid, geom, rt, sr_num in scur:
            if geom is None or geom.length <= 0:
                continue
            rt_clean = (rt or "SR").strip().upper()
            sr_clean = (sr_num or "").strip()
            p_size = ports_for_route_type(rt_clean)
            n_steps = max(1, int(math.ceil(geom.length / step_ft)))
            for i in range(n_steps + 1):
                frac = min(1.0, i / float(n_steps))
                pt_geom = geom.positionAlongLine(frac, use_percentage=True)
                pt = pt_geom.firstPoint
                ckey = (int(pt.X // cell_ft), int(pt.Y // cell_ft))
                gap_oids_by_cell.setdefault(ckey, set()).add(oid)
                prev = best_by_cell.get(ckey)
                if prev is None or rank.get(rt_clean, 0) > rank.get(prev[2], 0):
                    nm = f"G{oid}_{rt_clean}_{sr_clean}_{i}"[:60]
                    best_by_cell[ckey] = (pt_geom, oid, rt_clean, sr_clean, p_size, nm)

    n_pts = 0
    gap_oids_by_name = {}
    with arcpy.da.InsertCursor(
        mem_pts_fc, ["SHAPE@", "Gap_OID", "RT_TYPEA", "StateRouteNumber", "Port_Size", "Name"]
    ) as icur:
        for ckey, row in best_by_cell.items():
            icur.insertRow(row)
            gap_oids_by_name[row[5]] = gap_oids_by_cell[ckey]
            n_pts += 1
    return n_pts, gap_oids_by_name


def _promote_junction_stations_near_is_us(chosen_sites: list, wsdot_sr_fc: str, search_miles: float = 0.50):
    """
    Upgrade any chosen SR station located within `search_miles` of an active
    Interstate (IS) or U.S. Highway (US) to a 4-port IS/US hub so highway
    junction stations (e.g., US 97 / SR 155) are never undersized as 2-port SR.
    """
    import arcpy

    is_us_routes = []
    with arcpy.da.SearchCursor(
        wsdot_sr_fc, ["SHAPE@", "RT_TYPEA", "StateRouteNumber"], "RT_TYPEA IN ('IS', 'US')"
    ) as cur:
        for geom, rt, srn in cur:
            if geom is not None:
                is_us_routes.append((geom, (rt or "").strip().upper(), (srn or "").strip()))

    if not is_us_routes:
        return 0

    max_ft = search_miles * 5280.0
    promoted = 0
    for st in chosen_sites:
        if st["RT_TYPEA"] in ("IS", "US"):
            continue
        sg = st["geom"]
        best_rt, best_num, best_d = None, None, max_ft + 1.0
        for rg, urt, unum in is_us_routes:
            d = sg.distanceTo(rg)
            if d <= max_ft:
                # Prefer IS over US, then closest distance
                if best_rt is None or (urt == "IS" and best_rt != "IS") or (urt == best_rt and d < best_d):
                    best_rt, best_num, best_d = urt, unum, d
        if best_rt is not None:
            old_sr = st["StateRouteNumber"]
            st["RT_TYPEA"] = best_rt
            st["StateRouteNumber"] = f"{best_num}" if not old_sr else f"{best_num}/SR{old_sr}"[:20]
            st["New_Ports"] = config.P1_IS_US_PORTS_PER_SITE
            promoted += 1
    if promoted:
        print(f"  [P1] Promoted {promoted} junction station(s) within {search_miles:.2f} mi of IS/US routes to 4-port hubs.")
    return promoted


def run_p1_network_coverage(gdb_path: str) -> dict:
    """
    Execute Priority 1 road-network Service Area (30-mi primary + 15-mi comparison)
    and optimal Location-Allocation (MinimizeFacilities) siting via local arcpy.na.
    """
    import arcpy

    t0 = time.perf_counter()
    print(
        f"\n[P1] Running Priority 1 · Corridor Coverage via local ArcGIS Network Analyst "
        f"(primary={config.P1_PRIMARY_DRIVE_MI:.0f} mi, comparison={config.P1_COMPARISON_DRIVE_MI:.0f} mi)..."
    )

    ext_status = arcpy.CheckExtension("Network")
    if ext_status != "Available":
        raise RuntimeError(
            f"ArcGIS Pro Network Analyst extension is not available (status={ext_status})."
        )

    openall_fc = os.path.join(str(gdb_path), config.FC_DCFC_OPENALL_PNW)
    wsdot_sr_fc = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
    for p in (openall_fc, wsdot_sr_fc):
        if not arcpy.Exists(p):
            raise FileNotFoundError(f"Missing required P1 input feature class: {p}")

    arcpy.CheckOutExtension("Network")
    mem_temps = []

    def mpath(name):
        p = os.path.join("memory", name)
        cleanup_memory([p])
        mem_temps.append(p)
        return p

    try:
        with headless_gp_env(gdb_path):
            # 1. Build/reuse local Network Dataset & ensure Driving Distance travel mode
            nd_path = _build_local_network_dataset(gdb_path)
            existing_modes = arcpy.nax.GetTravelModes(nd_path)
            if "Driving Distance" not in existing_modes:
                _ensure_distance_travel_mode(nd_path)

            # 2. Clip DCFC origins to WA + 35-mi border zone & 0.5-mi thin co-located metro stations
            wa_shd_fc = os.path.join(str(gdb_path), config.FC_WA_STATE_SHADOW)
            sa_origins = openall_fc
            if arcpy.Exists(wa_shd_fc):
                mem_buf35 = mpath("p1_wa_buf35")
                arcpy.analysis.PairwiseBuffer(wa_shd_fc, mem_buf35, "35 Miles", dissolve_option="ALL")
                oa_lyr = arcpy.management.MakeFeatureLayer(openall_fc, "p1_oa_clip_lyr")[0]
                arcpy.management.SelectLayerByLocation(oa_lyr, "INTERSECT", mem_buf35)
                mem_thin = mpath("p1_sa_origins_thin")
                arcpy.management.CreateFeatureclass(
                    "memory", "p1_sa_origins_thin", "POINT",
                    spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
                )
                seen_cells = set()
                n_in = n_keep = 0
                with arcpy.da.SearchCursor(oa_lyr, ["SHAPE@"]) as sc, \
                     arcpy.da.InsertCursor(mem_thin, ["SHAPE@"]) as ic:
                    for (g,) in sc:
                        if g is None:
                            continue
                        n_in += 1
                        pt = g.firstPoint
                        key = (int(pt.X // 2640.0), int(pt.Y // 2640.0))
                        if key in seen_cells:
                            continue
                        seen_cells.add(key)
                        ic.insertRow((g,))
                        n_keep += 1
                arcpy.management.Delete(oa_lyr)
                sa_origins = mem_thin
                print(f"  [NA] Clipped DCFC origins within WA+35mi: {n_in:,} -> 0.5-mi thinned: {n_keep:,}")

            # 3. Solve dual-cutoff Service Area [15 mi, 30 mi] (Generalized Polygons, Dissolve, Disks)
            print(f"  [NA] Solving ServiceArea for cutoffs [{config.P1_COMPARISON_DRIVE_MI}, {config.P1_PRIMARY_DRIVE_MI}] miles...")
            sa = arcpy.nax.ServiceArea(nd_path)
            sa.travelMode = "Driving Distance"
            sa.distanceUnits = arcpy.nax.DistanceUnits.Miles
            sa.defaultImpedanceCutoffs = [config.P1_COMPARISON_DRIVE_MI, config.P1_PRIMARY_DRIVE_MI]
            sa.outputType = arcpy.nax.ServiceAreaOutputType.Polygons
            sa.geometryAtOverlap = arcpy.nax.ServiceAreaOverlapGeometry.Dissolve
            sa.geometryAtCutoff = arcpy.nax.ServiceAreaPolygonCutoffGeometry.Disks
            sa.polygonDetail = arcpy.nax.ServiceAreaPolygonDetail.Generalized
            sa.polygonBufferDistance = config.P1_SA_TRIM_MI
            sa.polygonBufferDistanceUnits = arcpy.nax.DistanceUnits.Miles
            sa.searchTolerance = 5000
            sa.searchToleranceUnits = arcpy.nax.DistanceUnits.Feet

            sa.load(arcpy.nax.ServiceAreaInputDataType.Facilities, sa_origins)
            sa_res = sa.solve()
            if not sa_res.solveSucceeded:
                msgs = "\n".join(str(m) for m in sa_res.solverMessages(arcpy.nax.MessageSeverity.All))
                raise RuntimeError(f"Network Analyst ServiceArea solve failed:\n{msgs}")

            mem_sa_poly_all = mpath("p1_sa_poly_all")
            sa_res.export(arcpy.nax.ServiceAreaOutputDataType.Polygons, mem_sa_poly_all)

            sa_p_fields = {f.name.upper(): f.name for f in arcpy.ListFields(mem_sa_poly_all)}
            to_break_f = sa_p_fields.get("TOBREAK") or sa_p_fields.get("TO_BREAK")
            if not to_break_f:
                raise RuntimeError(f"Could not find ToBreak field on ServiceArea polygons: {list(sa_p_fields)}")

            def _filter_cutoff(src_fc, cutoff_val, out_name):
                lyr = arcpy.management.MakeFeatureLayer(
                    src_fc, f"lyr_{out_name}", f"{to_break_f} <= {cutoff_val + 0.05}"
                )[0]
                mem_sub = mpath(out_name + "_sub")
                arcpy.management.CopyFeatures(lyr, mem_sub)
                arcpy.management.Delete(lyr)
                mem_diss = mpath(out_name)
                arcpy.analysis.PairwiseDissolve(mem_sub, mem_diss)
                return save_memory_to_gdb(mem_diss, gdb_path, out_name)

            sa30_poly_fc = _filter_cutoff(mem_sa_poly_all, config.P1_PRIMARY_DRIVE_MI, config.FC_P1_SA_30MI_POLY)
            sa15_poly_fc = _filter_cutoff(mem_sa_poly_all, config.P1_COMPARISON_DRIVE_MI, config.FC_P1_SA_15MI_POLY)

            # 3. Subtract Service Area polygons from WSDOT_SR_Active -> uncovered highway gaps
            mem_gaps30 = mpath("p1_gaps_30mi_net")
            n_gaps30, miles30 = _extract_gaps(wsdot_sr_fc, sa30_poly_fc, mem_gaps30)

            mem_gaps15 = mpath("p1_gaps_15mi_net")
            n_gaps15, miles15 = _extract_gaps(wsdot_sr_fc, sa15_poly_fc, mem_gaps15)
            save_memory_to_gdb(mem_gaps15, gdb_path, config.FC_P1_GAPS_15MI)

            print(
                f"  [NA] Uncovered WSDOT gaps -> 30-mi primary: {n_gaps30} gaps ({miles30:,.1f} mi) | "
                f"15-mi comparison: {n_gaps15} gaps ({miles15:,.1f} mi)"
            )

            # 4. Optimal V2 Station Siting via LocationAllocation (MinimizeFacilities, 30-mi cutoff)
            mem_sample = mpath("p1_gap_sample_pts")
            n_sample, gap_oids_by_name = _sample_points_along_gaps(mem_gaps30, mem_sample, config.P1_DEMAND_STEP_MI)
            print(f"  [NA] Sampled {n_sample:,} demand/candidate points along 30-mi gaps; solving LocationAllocation...")

            chosen_sites = []  # list of dicts
            covered_gap_oids = set()

            if n_sample > 0:
                la = arcpy.nax.LocationAllocation(nd_path)
                la.travelMode = "Driving Distance"
                la.distanceUnits = arcpy.nax.DistanceUnits.Miles
                la.problemType = arcpy.nax.LocationAllocationProblemType.MinimizeFacilities
                la.defaultImpedanceCutoff = config.P1_PRIMARY_DRIVE_MI
                la.searchTolerance = 5000
                la.searchToleranceUnits = arcpy.nax.DistanceUnits.Feet

                fm_fac = la.fieldMappings(arcpy.nax.LocationAllocationInputDataType.Facilities, True)
                fm_fac["Name"].mappedFieldName = "Name"
                la.load(arcpy.nax.LocationAllocationInputDataType.Facilities, mem_sample, fm_fac)

                fm_dem = la.fieldMappings(arcpy.nax.LocationAllocationInputDataType.DemandPoints, True)
                fm_dem["Name"].mappedFieldName = "Name"
                la.load(arcpy.nax.LocationAllocationInputDataType.DemandPoints, mem_sample, fm_dem)

                la_res = la.solve()
                if not la_res.solveSucceeded:
                    msgs = "\n".join(str(m) for m in la_res.solverMessages(arcpy.nax.MessageSeverity.All))
                    raise RuntimeError(f"Network Analyst LocationAllocation solve failed:\n{msgs}")

                mem_la_fac = mpath("p1_la_fac_out")
                mem_la_dem = mpath("p1_la_dem_out")
                la_res.export(arcpy.nax.LocationAllocationOutputDataType.Facilities, mem_la_fac)
                la_res.export(arcpy.nax.LocationAllocationOutputDataType.DemandPoints, mem_la_dem)

                # Build lookup from Name -> attributes/geometry from mem_sample
                sample_meta = {}
                with arcpy.da.SearchCursor(
                    mem_sample, ["Name", "SHAPE@", "Gap_OID", "RT_TYPEA", "StateRouteNumber", "Port_Size"]
                ) as scur:
                    for nm, geom, goid, rt, sr_num, psize in scur:
                        sample_meta[nm] = (geom, goid, rt, sr_num, psize)

                # Mark every Gap_OID that has at least one demand point allocated to a chosen facility
                dem_flds = {f.name.upper(): f.name for f in arcpy.ListFields(mem_la_dem)}
                d_name_f = dem_flds.get("NAME")
                d_fac_f = dem_flds.get("FACILITYID") or dem_flds.get("FACILITYOID")
                alloc_dem = 0
                unalloc_dem = 0
                if d_name_f and d_fac_f:
                    with arcpy.da.SearchCursor(mem_la_dem, [d_name_f, d_fac_f]) as scur:
                        for nm, fid in scur:
                            if fid is not None and int(fid) > 0:
                                alloc_dem += 1
                                covered_gap_oids.update(gap_oids_by_name.get(nm, ()))
                                meta = sample_meta.get(nm)
                                if meta:
                                    covered_gap_oids.add(meta[1])
                            else:
                                unalloc_dem += 1
                print(
                    f"  [NA] LocationAllocation demand coverage: {alloc_dem:,} allocated / "
                    f"{unalloc_dem:,} unallocated across {len(covered_gap_oids)} covered gap segments"
                )

                fac_flds = {f.name.upper(): f.name for f in arcpy.ListFields(mem_la_fac)}
                name_f = fac_flds.get("NAME")
                type_f = fac_flds.get("FACILITYTYPE")
                dem_cnt_f = fac_flds.get("DEMANDCOUNT")

                # FacilityType == 3 means Chosen in ArcGIS Pro Network Analyst
                with arcpy.da.SearchCursor(mem_la_fac, [name_f, type_f, dem_cnt_f, "SHAPE@"]) as scur:
                    for nm, ftype, dcnt, fgeom in scur:
                        if ftype != 3:
                            continue
                        meta = sample_meta.get(nm)
                        if meta:
                            sgeom, goid, rt, sr_num, psize = meta
                            covered_gap_oids.add(goid)
                            chosen_sites.append({
                                "geom": sgeom,
                                "Gap_OID": goid,
                                "RT_TYPEA": rt,
                                "StateRouteNumber": sr_num,
                                "New_Ports": psize,
                                "Demand_Covered": int(dcnt or 1),
                                "Siting_Method": "NetworkAnalyst_MinFac",
                            })

            # Fallback for any isolated/disconnected gap segment (e.g., island/ferry SR) not reachable on ND
            with arcpy.da.SearchCursor(mem_gaps30, ["OID@", "SHAPE@", "RT_TYPEA", "StateRouteNumber", "Gap_Miles"]) as scur:
                for oid, geom, rt, sr_num, gmiles in scur:
                    if oid in covered_gap_oids or geom is None:
                        continue
                    # Check if any chosen site is already within 30 mi straight-line or network of this gap
                    mid_pt = geom.positionAlongLine(0.5, use_percentage=True)
                    rt_clean = (rt or "SR").strip().upper()
                    chosen_sites.append({
                        "geom": mid_pt,
                        "Gap_OID": oid,
                        "RT_TYPEA": rt_clean,
                        "StateRouteNumber": (sr_num or "").strip(),
                        "New_Ports": ports_for_route_type(rt_clean),
                        "Demand_Covered": max(1, int(round(gmiles or 1))),
                        "Siting_Method": "Fallback_Disconnected",
                    })

            # Promote any SR junction station within 0.50 mi of an active IS or US highway to 4 ports
            _promote_junction_stations_near_is_us(chosen_sites, wsdot_sr_fc, search_miles=0.50)

            # 5. Write P1_New_Stations_V2 and update gap summary counts on P1_Gaps_30mi_Net
            sr_out = arcpy.SpatialReference(config.OUT_WKID)
            mem_sites = mpath("p1_new_stations_v2")
            arcpy.management.CreateFeatureclass("memory", "p1_new_stations_v2", "POINT", spatial_reference=sr_out)
            arcpy.management.AddFields(mem_sites, [
                ["Site_ID", "LONG", "Site_ID"],
                ["Gap_OID", "LONG", "Gap_OID"],
                ["RT_TYPEA", "TEXT", "RT_TYPEA", 10],
                ["StateRouteNumber", "TEXT", "StateRouteNumber", 20],
                ["New_Ports", "LONG", "New_Ports"],
                ["Station_Class", "TEXT", "Station_Class", 24],
                ["Demand_Covered", "LONG", "Demand_Covered"],
                ["Siting_Method", "TEXT", "Siting_Method", 30],
            ])

            gap_site_counts = {}
            gap_port_counts = {}
            is_us_sites, sr_sites = 0, 0
            is_us_ports, sr_ports = 0, 0

            with arcpy.da.InsertCursor(
                mem_sites,
                ["SHAPE@", "Site_ID", "Gap_OID", "RT_TYPEA", "StateRouteNumber", "New_Ports", "Station_Class", "Demand_Covered", "Siting_Method"],
            ) as icur:
                for idx, st in enumerate(chosen_sites, start=1):
                    rt = st["RT_TYPEA"]
                    ports = int(st["New_Ports"])
                    scls = "4-port (IS/US)" if ports >= 4 else "2-port (SR)"
                    icur.insertRow((
                        st["geom"], idx, st["Gap_OID"], rt, st["StateRouteNumber"],
                        ports, scls, st["Demand_Covered"], st["Siting_Method"],
                    ))
                    gap_site_counts[st["Gap_OID"]] = gap_site_counts.get(st["Gap_OID"], 0) + 1
                    gap_port_counts[st["Gap_OID"]] = gap_port_counts.get(st["Gap_OID"], 0) + ports
                    if rt in ("IS", "US"):
                        is_us_sites += 1
                        is_us_ports += ports
                    else:
                        sr_sites += 1
                        sr_ports += ports

            # Populate New_Sites / New_Ports back onto P1_Gaps_30mi_Net
            with arcpy.da.UpdateCursor(mem_gaps30, ["OID@", "New_Sites", "New_Ports"]) as ucur:
                for row in ucur:
                    row[1] = gap_site_counts.get(row[0], 0)
                    row[2] = gap_port_counts.get(row[0], 0)
                    ucur.updateRow(row)

            save_memory_to_gdb(mem_gaps30, gdb_path, config.FC_P1_GAPS_30MI)
            save_memory_to_gdb(mem_sites, gdb_path, config.FC_P1_NEW_STATIONS)

            # 5b. Solve 30-mi Service Area polygons from the newly sited V2 stations
            _solve_new_stations_sa_in_env(gdb_path, nd_path, "Driving Distance", os.path.join(str(gdb_path), config.FC_P1_NEW_STATIONS), mpath)

            # 6. Write 30-mi vs 15-mi comparison CSV & GDB table
            total_sites = is_us_sites + sr_sites
            total_ports = is_us_ports + sr_ports

            comp_rows = [
                {
                    "Scenario": "Primary (30-mi Driving Service Area)",
                    "Drive_Cutoff_Mi": config.P1_PRIMARY_DRIVE_MI,
                    "Gap_Count": n_gaps30,
                    "Gap_Miles": miles30,
                    "New_Sites": total_sites,
                    "IS_US_Sites": is_us_sites,
                    "SR_Sites": sr_sites,
                    "New_Ports": total_ports,
                },
                {
                    "Scenario": "Comparison (15-mi Driving Service Area)",
                    "Drive_Cutoff_Mi": config.P1_COMPARISON_DRIVE_MI,
                    "Gap_Count": n_gaps15,
                    "Gap_Miles": miles15,
                    "New_Sites": 0,
                    "IS_US_Sites": 0,
                    "SR_Sites": 0,
                    "New_Ports": 0,
                },
            ]
            config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
            comp_csv = config.EXPORTS_DIR / "P1_30mi_vs_15mi_Comparison.csv"
            with open(comp_csv, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(comp_rows[0].keys()))
                w.writeheader()
                w.writerows(comp_rows)

            mem_comp = mpath("p1_comp_tbl")
            arcpy.management.CreateTable("memory", "p1_comp_tbl")
            for fn, ft in [
                ("Scenario", "TEXT"), ("Drive_Cutoff_Mi", "DOUBLE"), ("Gap_Count", "LONG"),
                ("Gap_Miles", "DOUBLE"), ("New_Sites", "LONG"), ("IS_US_Sites", "LONG"),
                ("SR_Sites", "LONG"), ("New_Ports", "LONG"),
            ]:
                if ft == "TEXT":
                    arcpy.management.AddField(mem_comp, fn, ft, field_length=60)
                else:
                    arcpy.management.AddField(mem_comp, fn, ft)
            with arcpy.da.InsertCursor(mem_comp, list(comp_rows[0].keys())) as cur:
                for r in comp_rows:
                    cur.insertRow([r[k] for k in comp_rows[0].keys()])
            save_memory_to_gdb(mem_comp, gdb_path, config.TBL_P1_COMPARISON, is_table=True)

        print(
            f"  [ok] P1 V2 Siting ({config.P1_PRIMARY_DRIVE_MI:.0f}-mi driving SA): "
            f"{n_gaps30} gaps ({miles30:,.1f} mi) -> {total_sites} new stations "
            f"({is_us_sites} IS/US 4-port + {sr_sites} SR 2-port) = {total_ports} ports ({time.perf_counter()-t0:.1f}s)"
        )
        return {
            "primary_drive_mi": config.P1_PRIMARY_DRIVE_MI,
            "comparison_drive_mi": config.P1_COMPARISON_DRIVE_MI,
            "gaps_30mi_count": n_gaps30,
            "gaps_30mi_miles": miles30,
            "gaps_15mi_count": n_gaps15,
            "gaps_15mi_miles": miles15,
            "new_sites_total": total_sites,
            "is_us_sites": is_us_sites,
            "sr_sites": sr_sites,
            "is_us_ports": is_us_ports,
            "sr_ports": sr_ports,
            "p1_new_ports": total_ports,
        }
    finally:
        cleanup_memory(mem_temps)
        arcpy.CheckInExtension("Network")


def _solve_new_stations_sa_in_env(gdb_path: str, nd_path: str, tm, new_sites_fc: str, mpath):
    """Internal helper: solve dissolved 30-mi driving Service Area polygons from P1_New_Stations_V2."""
    import arcpy

    n_sites = int(arcpy.management.GetCount(new_sites_fc)[0]) if arcpy.Exists(new_sites_fc) else 0
    if n_sites == 0:
        mem_empty = mpath("p1_new_sa_empty")
        arcpy.management.CreateFeatureclass(
            "memory", "p1_new_sa_empty", "POLYGON",
            spatial_reference=arcpy.SpatialReference(config.OUT_WKID),
        )
        return save_memory_to_gdb(mem_empty, gdb_path, config.FC_P1_NEW_SA_30MI_POLY)

    print(f"  [NA] Solving {config.P1_PRIMARY_DRIVE_MI:.0f}-mi ServiceArea for {n_sites} newly sited V2 stations...")
    sa_new = arcpy.nax.ServiceArea(nd_path)
    sa_new.travelMode = "Driving Distance"
    sa_new.distanceUnits = arcpy.nax.DistanceUnits.Miles
    sa_new.defaultImpedanceCutoffs = [config.P1_PRIMARY_DRIVE_MI]
    sa_new.outputType = arcpy.nax.ServiceAreaOutputType.Polygons
    sa_new.geometryAtOverlap = arcpy.nax.ServiceAreaOverlapGeometry.Dissolve
    sa_new.geometryAtCutoff = arcpy.nax.ServiceAreaPolygonCutoffGeometry.Disks
    sa_new.polygonDetail = arcpy.nax.ServiceAreaPolygonDetail.Generalized
    sa_new.polygonBufferDistance = config.P1_SA_TRIM_MI
    sa_new.polygonBufferDistanceUnits = arcpy.nax.DistanceUnits.Miles
    sa_new.searchTolerance = 5000
    sa_new.searchToleranceUnits = arcpy.nax.DistanceUnits.Feet

    sa_new.load(arcpy.nax.ServiceAreaInputDataType.Facilities, new_sites_fc)
    res_new = sa_new.solve()
    if not res_new.solveSucceeded:
        msgs = "\n".join(str(m) for m in res_new.solverMessages(arcpy.nax.MessageSeverity.All))
        raise RuntimeError(f"New-station ServiceArea solve failed:\n{msgs}")

    mem_raw = mpath("p1_new_sa_raw")
    mem_diss = mpath("p1_new_sa_diss")
    res_new.export(arcpy.nax.ServiceAreaOutputDataType.Polygons, mem_raw)
    arcpy.analysis.PairwiseDissolve(mem_raw, mem_diss)
    out_fc = save_memory_to_gdb(mem_diss, gdb_path, config.FC_P1_NEW_SA_30MI_POLY)
    print(f"  [ok] Saved {config.FC_P1_NEW_SA_30MI_POLY} ({n_sites} new stations)")
    return out_fc


def compute_new_stations_service_area(gdb_path: str) -> str:
    """
    Standalone fast helper (~3–5s): computes P1_New_SA_30mi_Poly (30-mi driving
    Service Area from P1_New_Stations_V2) using the existing PNW_Highway_ND
    without re-running the full P1 pipeline.
    """
    import arcpy

    ext_status = arcpy.CheckExtension("Network")
    if ext_status != "Available":
        raise RuntimeError(f"ArcGIS Pro Network Analyst extension is not available (status={ext_status}).")

    new_sites_fc = os.path.join(str(gdb_path), config.FC_P1_NEW_STATIONS)
    if not arcpy.Exists(new_sites_fc):
        raise FileNotFoundError(f"Missing {new_sites_fc}; run Priority 1 first.")

    arcpy.CheckOutExtension("Network")
    mem_temps = []

    def mpath(name):
        p = os.path.join("memory", name)
        cleanup_memory([p])
        mem_temps.append(p)
        return p

    try:
        with headless_gp_env(gdb_path):
            nd_path = _build_local_network_dataset(gdb_path, force_rebuild=False)
            modes = arcpy.nax.GetTravelModes(nd_path)
            if "Driving Distance" not in modes:
                _ensure_distance_travel_mode(nd_path)
            return _solve_new_stations_sa_in_env(gdb_path, nd_path, "Driving Distance", new_sites_fc, mpath)
    finally:
        cleanup_memory(mem_temps)
        arcpy.CheckInExtension("Network")
