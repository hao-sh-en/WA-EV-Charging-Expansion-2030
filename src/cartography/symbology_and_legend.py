# -*- coding: utf-8 -*-
"""
symbology_and_legend.py — Strictly read-only V2 executive map symbology +
headless 300 DPI Matplotlib legend generator (Figure + FigureCanvasAgg; ZERO pyplot).

Preserves the locked V1 palette & typography (GEMINI.md Section 4) while adding:
  - V2 Priority 1 Two-Tone Moss/Teal station markers (4-port Diamond #38C9B5 on IS/US,
    2-port Cross #00897B on SR, #0F2F2B 0.85 pt outline) on both Map_Executive_2030
    and Panel 1 of legend_executive_2030.png.
  - Live read-only GDB counts + dynamic DATA_YEAR / Q3 AADT sync from ProvenanceManifest.
"""

import math
import os
import time

import numpy as np
from matplotlib import rcParams
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import matplotlib.patches as mpatches

import config
from src.cartography.cim_helpers import (
    apply_v2_p1_station_marker_in_place,
    cim_new,
    ensure_layer_from_gdb,
    ensure_light_gray_basemap,
    ensure_map,
    ensure_unique_value_renderer,
    make_solid_fill,
    make_solid_stroke,
    mutate_point_marker_in_place,
    reorder_operational_layers,
    set_maplex_obstacle_weight,
    set_polygon_symbol_colors,
)
from src.utils.project_bootstrap import open_and_zoom_map_view, safe_save_aprx
from src.utils.provenance import ProvenanceManifest


COUNTY_ARCADE_EXPR = (
    "var nm = $feature.County;\n"
    "var p = $feature.P3_New_L2_Ports;\n"
    "if (p > 0) {\n"
    '  return nm + TextFormatting.NewLine + "+" + p + " L2";\n'
    "}\n"
    "return nm;"
)


# =============================================================================
# Map_Executive_2030 Layer Stylers (Strictly Read-Only on GDB)
# =============================================================================
def _style_state_shadow(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_STATE_SHADOW)
    lyr.visible = True
    lyr.showLabels = False
    sym = lyr.symbology
    if sym.renderer.type != "SimpleRenderer":
        sym.updateRenderer("SimpleRenderer")
        lyr.symbology = sym

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    fill_layers = []
    for dx, dy, hex_col, alpha in config.SHADOW_FEATHER_PASSES:
        mv = cim_new("CIMGeometricEffectMove")
        mv.offsetX = float(dx)
        mv.offsetY = float(dy)
        fill_layers.append(make_solid_fill(hex_col, alpha, effects=[mv]))
    cim.renderer.symbol.symbol.symbolLayers = fill_layers
    lyr.setDefinition(cim)
    lyr.transparency = 0
    set_maplex_obstacle_weight(lyr, 0)
    return lyr


def _style_p3_counties(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_COUNTIES_L2)
    lyr.visible = True
    lyr.transparency = 0

    # Pitfall #3: EqualInterval first -> mutate Manual breaks in-place on CIM -> read-back verify
    sym = lyr.symbology
    sym.updateRenderer("GraduatedColorsRenderer")
    sym.renderer.classificationField = config.P3_FIELD
    sym.renderer.classificationMethod = "EqualInterval"
    sym.renderer.breakCount = len(config.P3_CLASSES)
    lyr.symbology = sym

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    rend = cim.renderer

    if not getattr(rend, "breaks", None) or len(rend.breaks) != len(config.P3_CLASSES):
        new_breaks = []
        for upper, fill_hex, toc_lbl, _chip in config.P3_CLASSES:
            cb = cim_new("CIMClassBreak")
            cb.upperBound = float(upper)
            cb.label = toc_lbl
            poly = cim_new("CIMPolygonSymbol")
            set_polygon_symbol_colors(poly, fill_hex, config.P3_SEAM_HEX, config.P3_SEAM_WIDTH)
            sref = cim_new("CIMSymbolReference")
            sref.symbol = poly
            cb.symbol = sref
            new_breaks.append(cb)
        rend.breaks = new_breaks
    else:
        for cb, (upper, fill_hex, toc_lbl, _chip) in zip(rend.breaks, config.P3_CLASSES):
            cb.upperBound = float(upper)
            cb.label = toc_lbl
            set_polygon_symbol_colors(cb.symbol.symbol, fill_hex, config.P3_SEAM_HEX, config.P3_SEAM_WIDTH)

    rend.field = config.P3_FIELD
    rend.classificationMethod = "Manual"
    rend.minimumBreak = 0.0
    rend.showInAscendingOrder = True
    rend.heading = "% of 5+ Unit Renters Beyond 400m of Public L2"

    # Option 2B Arcade labels + Maplex callouts
    lcs = getattr(cim, "labelClasses", None) or []
    if lcs:
        lc = lcs[0]
        lc.name = "County_P3_Allocation"
        lc.visibility = True
        lc.expressionEngine = "Arcade"
        lc.expression = COUNTY_ARCADE_EXPR
        lc.priority = 1

        txt = lc.textSymbol.symbol
        txt.fontFamilyName = config.FONT_FAMILY
        txt.fontStyleName = "Semibold"
        txt.height = float(config.P3_LABEL_SIZE)
        txt.horizontalAlignment = "Center"
        txt.verticalAlignment = "Center"
        if getattr(txt, "symbol", None) is not None:
            set_polygon_symbol_colors(txt.symbol, fill_hex=config.P3_LABEL_HEX, outline_hex=None)

        txt.haloSize = float(config.P3_LABEL_HALO_WIDTH)
        halo_poly = getattr(txt, "haloSymbol", None) or cim_new("CIMPolygonSymbol")
        set_polygon_symbol_colors(
            halo_poly, fill_hex=config.P3_LABEL_HALO_HEX, outline_hex=None, fill_alpha=config.P3_LABEL_HALO_ALPHA
        )
        txt.haloSymbol = halo_poly

        callout = cim_new("CIMSimpleLineCallout")
        callout.leaderTolerance = 4.0
        leader_line = cim_new("CIMLineSymbol")
        leader_line.symbolLayers = [make_solid_stroke("#64748B", 0.5, 75)]
        callout.lineSymbol = leader_line
        txt.callout = callout

        mpp = getattr(lc, "maplexLabelPlacementProperties", None)
        if mpp is not None:
            mpp.polygonPlacementMethod = "HorizontalInPolygon"
            mpp.backgroundLabel = False
            mpp.canPlaceLabelOutsidePolygon = True
            mpp.canOverrunFeature = True
            mpp.neverRemoveLabel = True
            mpp.avoidPolygonHoles = True
            mpp.primaryOffset = 2.0
            mpp.primaryOffsetUnit = "Point"
            mpp.featureWeight = 0
            mpp.boundaryWeight = 150

        cim.labelClasses = [lc]
        cim.labelVisibility = True

    lyr.setDefinition(cim)
    lyr.showLabels = True

    # Read-back verification (Pitfall #3)
    v_breaks = [b.upperBound for b in (getattr(lyr.getDefinition(config.CIM_VERSION).renderer, "breaks", None) or [])]
    if len(v_breaks) != len(config.P3_CLASSES):
        raise RuntimeError(f"Expected {len(config.P3_CLASSES)} P3 breaks after setDefinition, got {v_breaks}")
    return lyr


def _style_secondary_highways(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_SR_ACTIVE)
    lyr.visible = True
    lyr.transparency = config.HWY_TRANSPARENCY

    ensure_unique_value_renderer(lyr, "RT_TYPEA")

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        grp.heading = "WSDOT State Route Network"
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]) if uvc.values else ""
            if val in config.HWY_STYLES:
                lbl, hex_col, w_pt = config.HWY_STYLES[val]
                uvc.label = lbl
                uvc.visible = True
                uvc.symbol.symbol.symbolLayers = [make_solid_stroke(hex_col, w_pt)]
    lyr.setDefinition(cim)
    set_maplex_obstacle_weight(lyr, config.HWY_OBS_WEIGHT)
    return lyr


def _style_p1_gaps(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_GAPS_30MI)
    lyr.visible = True
    lyr.transparency = 0

    ensure_unique_value_renderer(lyr, "RT_TYPEA")

    p1_spec = {
        "IS": ("U.S. Interstate (4 ports/site)", config.P1_IS_US_HEX, config.P1_IS_US_WIDTH, config.P1_IS_US_CASING_WIDTH),
        "US": ("U.S. Highway (4 ports/site)",    config.P1_IS_US_HEX, config.P1_IS_US_WIDTH, config.P1_IS_US_CASING_WIDTH),
        "SR": ("State Route (2 ports/site)",     config.P1_SR_HEX,    config.P1_SR_WIDTH,    config.P1_SR_CASING_WIDTH),
    }

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        grp.heading = f"Priority 1 · Corridor Coverage (>{config.P1_PRIMARY_DRIVE_MI:.0f} mi Driving Gaps)"
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]) if uvc.values else ""
            if val in p1_spec:
                lbl, core_hex, core_pt, case_pt = p1_spec[val]
                uvc.label = lbl
                uvc.visible = True
                uvc.symbol.symbol.symbolLayers = [
                    make_solid_stroke(core_hex, core_pt, alpha=100),
                    make_solid_stroke(config.P1_CASING_HEX, case_pt, alpha=config.P1_CASING_ALPHA),
                ]
    lyr.setDefinition(cim)
    set_maplex_obstacle_weight(lyr, config.P1_LINE_OBS_WEIGHT)
    return lyr


def _style_p1_v2_stations(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_NEW_STATIONS)
    lyr.visible = True
    lyr.transparency = 0

    ensure_unique_value_renderer(lyr, "New_Ports")

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        grp.heading = "Priority 1 · V2 Sited Corridor Stations"
        for uvc in (grp.classes or []):
            val_str = str(uvc.values[0].fieldValues[0]).strip() if uvc.values else "2"
            try:
                p_cnt = int(float(val_str))
            except Exception:
                p_cnt = 2
            uvc.label = "4-port IS/US Station" if p_cnt >= 4 else "2-port SR Station"
            uvc.visible = True
            apply_v2_p1_station_marker_in_place(uvc.symbol.symbol, ports_per_site=p_cnt)
    lyr.setDefinition(cim)
    set_maplex_obstacle_weight(lyr, config.P1_SITE_OBS_WEIGHT)
    return lyr


def _style_p2_upgrades(m, gdb_path):
    lyr = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_UPGRADES_Q3)
    lyr.visible = True
    lyr.transparency = 0

    ensure_unique_value_renderer(lyr, "Upgrade_Ports")

    spec_by_val = {str(up): (lbl, hx, sz, sh) for up, lbl, hx, sz, sh in config.P2_SPECS}
    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        grp.heading = "Priority 2 · Congestion Relief (to 8 ports)"
        try:
            grp.classes.sort(key=lambda c: int(c.values[0].fieldValues[0]) if c.values else 999)
        except Exception:
            pass
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]).strip() if uvc.values else ""
            if val not in spec_by_val:
                continue
            toc_lbl, fill_hex, size_pt, shape_key = spec_by_val[val]
            uvc.label = toc_lbl
            uvc.visible = True
            mutate_point_marker_in_place(
                uvc.symbol.symbol,
                shape_key=shape_key,
                size_pt=size_pt,
                fill_hex=fill_hex,
                outline_hex=config.P2_OUTLINE_HEX,
                outline_width=config.P2_OUTLINE_WIDTH,
            )
    lyr.setDefinition(cim)
    set_maplex_obstacle_weight(lyr, config.P2_OBS_WEIGHT)
    return lyr


# =============================================================================
# Read-Only GDB Stats & Headless 300 DPI Legend Renderer
# =============================================================================
def read_live_allocation_stats(gdb_path: str, manifest: ProvenanceManifest = None, q3_aadt: int = None) -> dict:
    """Read live P1/P2/P3 counts strictly read-only from GDB."""
    import arcpy

    p1_sites_fc = os.path.join(str(gdb_path), config.FC_P1_NEW_STATIONS)
    p2_fc = os.path.join(str(gdb_path), config.FC_P2_UPGRADES_Q3)
    p3_fc = os.path.join(str(gdb_path), config.FC_P3_COUNTIES_L2)
    aadt_fc = os.path.join(str(gdb_path), config.FC_WSDOT_AADT_MAINLINE)

    isus_sites = isus_ports = sr_sites = sr_ports = 0
    if arcpy.Exists(p1_sites_fc):
        with arcpy.da.SearchCursor(p1_sites_fc, ["RT_TYPEA", "New_Ports"]) as cur:
            for rt, np_ in cur:
                p = int(np_ or 0)
                if str(rt or "").upper() in ("IS", "US"):
                    isus_sites += 1
                    isus_ports += p
                else:
                    sr_sites += 1
                    sr_ports += p

    p2_counts = {up: [0, 0] for up, *_ in config.P2_SPECS}
    if arcpy.Exists(p2_fc):
        with arcpy.da.SearchCursor(p2_fc, ["Upgrade_Ports"]) as cur:
            for (up,) in cur:
                u = int(up or 0)
                if u in p2_counts:
                    p2_counts[u][0] += 1
                    p2_counts[u][1] += u

    p2_rows = []
    for up, _toc, hx, _sz, sh in config.P2_SPECS:
        leg_lbl = f"+{up} ({config.P2_TARGET_UPGRADE_PORTS - up}→{config.P2_TARGET_UPGRADE_PORTS})"
        p2_rows.append((up, p2_counts[up][1], p2_counts[up][0], sh, hx, leg_lbl))

    p3_all = []
    tot_renters = srv_renters = uns_renters = 0
    zero_uns_renters = 0
    if arcpy.Exists(p3_fc):
        with arcpy.da.SearchCursor(
            p3_fc, ["County", "P3_New_L2_Ports", "Pct_Uns_MF5R", "MF5_Renter_Tot", "MF5_Renter_Srv", "MF5_Renter_Uns"]
        ) as cur:
            for cty, pts, pct, r_tot, r_srv, r_uns in cur:
                p_v = int(pts or 0)
                s_v = int(r_srv or 0)
                u_v = int(r_uns or 0)
                p3_all.append((str(cty), p_v, float(pct or 0.0), u_v, s_v))
                tot_renters += int(r_tot or 0)
                srv_renters += s_v
                uns_renters += u_v
                if p_v == 0:
                    zero_uns_renters += u_v

    p3_all.sort(key=lambda r: (r[1], r[3]), reverse=True)
    # Each entry: (County, P3_New_L2_Ports, Pct_Uns_MF5R, MF5_Renter_Srv, MF5_Renter_Uns)
    top_n = [(r[0], r[1], r[2], r[4], r[3]) for r in p3_all[:6]]
    rest = p3_all[6:]
    other_funded = [r for r in rest if r[1] > 0]
    zero_ctys = [r for r in p3_all if r[1] == 0]

    pct_srv = (srv_renters / float(tot_renters) * 100.0) if tot_renters > 0 else 0.0
    pct_uns = (uns_renters / float(tot_renters) * 100.0) if tot_renters > 0 else 0.0
    zero_uns_pct = (zero_uns_renters / float(uns_renters) * 100.0) if uns_renters > 0 else 0.0

    if q3_aadt is None and arcpy.Exists(aadt_fc):
        vals = [v for (v,) in arcpy.da.SearchCursor(aadt_fc, ["AADT"]) if v is not None and v > 0]
        if vals:
            q3_aadt = int(round(float(np.percentile(vals, config.P2_AADT_QUANTILE * 100.0))))

    if manifest is None:
        manifest = ProvenanceManifest.load_json()
    baseline_ports = manifest.baseline_wa_public_ports if (manifest and manifest.baseline_wa_public_ports > 0) else 0
    if baseline_ports <= 0:
        grand = isus_ports + sr_ports + sum(r[1] for r in p2_rows) + sum(r[1] for r in p3_all)
        baseline_ports = int(round(grand / config.EXPANSION_RATE)) if grand > 0 else 0

    return {
        "baseline_ports": baseline_ports,
        "q3_aadt": q3_aadt or 29000,
        "p1_isus_ports": isus_ports,
        "p1_isus_sites": isus_sites,
        "p1_sr_ports": sr_ports,
        "p1_sr_sites": sr_sites,
        "p2_rows": p2_rows,
        "p3_top": top_n,
        "p3_total_ports": sum(r[1] for r in p3_all),
        "p3_other_funded_counties": len(other_funded),
        "p3_other_funded_ports": sum(r[1] for r in other_funded),
        "p3_zero_counties": len(zero_ctys),
        "p3_zero_uns_pct": zero_uns_pct,
        "p3_pct_srv_state": pct_srv,
        "p3_pct_uns_state": pct_uns,
    }


def _legend_poly_verts(shape_key, cx, cy, r_in):
    if shape_key == "square":
        h = r_in * 0.78
        pts = [(-h, h), (h, h), (h, -h), (-h, -h)]
    elif shape_key == "diamond":
        pts = [(0, r_in), (r_in, 0), (0, -r_in), (-r_in, 0)]
    elif shape_key == "cross":
        h = r_in * 0.96
        t = h * 0.34
        pts = [(-t, h), (t, h), (t, t), (h, t), (h, -t), (t, -t), (t, -h), (-t, -h), (-t, -t), (-h, -t), (-h, t), (-t, t)]
    elif shape_key == "pentagon":
        pts = [(r_in * math.cos(math.radians(90 - i * 72)), r_in * math.sin(math.radians(90 - i * 72))) for i in range(5)]
    elif shape_key == "hexagon":
        pts = [(r_in * math.cos(math.radians(90 - i * 60)), r_in * math.sin(math.radians(90 - i * 60))) for i in range(6)]
    elif shape_key == "star7":
        outer = r_in * 1.18
        inner = outer * 0.50
        pts = [
            ((outer if i % 2 == 0 else inner) * math.cos(math.radians(90 - i * (360.0 / 14.0))),
             (outer if i % 2 == 0 else inner) * math.sin(math.radians(90 - i * (360.0 / 14.0))))
            for i in range(14)
        ]
    else:
        raise ValueError(f"Unsupported swatch shape: {shape_key}")
    return [(cx + x, cy + y) for x, y in pts]


def _p3_color_for_pct(pct):
    for upper, hx, _toc, _chip in config.P3_CLASSES:
        if pct <= upper:
            return hx
    return config.P3_CLASSES[-1][1]


def _compute_axis_scale(max_bar_val):
    if max_bar_val <= 160:
        return 160.0, (0, 50, 100, 150)
    step = 50 if max_bar_val <= 250 else 100
    top_tick = int(math.ceil(max_bar_val / float(step)) * step)
    return float(top_tick) * 1.04, tuple(range(0, top_tick + 1, step))


def render_legend_png_headless(out_png: str, data: dict, fig_w=5.30, fig_h=6.75, dpi=300) -> str:
    """Headless Figure + FigureCanvasAgg 300 DPI legend (NEVER imports pyplot)."""
    p1_tot = data["p1_isus_ports"] + data["p1_sr_ports"]
    p1_sites = data["p1_isus_sites"] + data["p1_sr_sites"]
    p2_tot = sum(r[1] for r in data["p2_rows"])
    p2_sites = sum(r[2] for r in data["p2_rows"])
    p3_tot = data["p3_total_ports"]
    grand_tot = max(1, p1_tot + p2_tot + p3_tot)
    dcfc_tot = p1_tot + p2_tot

    p1_pct = p1_tot / grand_tot * 100.0
    p2_pct = p2_tot / grand_tot * 100.0
    p3_pct = p3_tot / grand_tot * 100.0
    dcfc_pct = dcfc_tot / grand_tot * 100.0
    l2_pct = p3_tot / grand_tot * 100.0
    pct_of_base = (grand_tot / float(data["baseline_ports"]) * 100.0) if data["baseline_ports"] else 10.0

    top_n_cnt = len(data["p3_top"])
    top_n_sum = sum(r[1] for r in data["p3_top"])
    top_n_pct = (top_n_sum / p3_tot * 100.0) if p3_tot else 0.0
    pct_srv_st = data.get("p3_pct_srv_state", 0.0)
    pct_uns_st = data.get("p3_pct_uns_state", 0.0)
    q3_k = int(round(data.get("q3_aadt", 29000) / 1000.0))

    max_bar_val = max(
        [data["p1_isus_ports"], data["p1_sr_ports"]]
        + [r[1] for r in data["p2_rows"]]
        + [1]
    )
    axis_max, axis_ticks = _compute_axis_scale(max_bar_val)

    # P3 stacked county bars use 5+ unit renter households (Served + Unserved) in thousands
    p3_top_norm = []
    for item in data["p3_top"]:
        if len(item) >= 5:
            cty, pts, pct_u, r_srv, r_uns = item[:5]
        else:
            # Backward-compatible fallback if only (cty, pts, pct_u) provided
            cty, pts, pct_u = item[:3]
            r_uns = int(pts) * 1000
            r_srv = int(round(r_uns * (100.0 - pct_u) / max(1.0, pct_u)))
        p3_top_norm.append((cty, int(pts), float(pct_u), int(r_srv), int(r_uns)))

    max_renter_k = max([(s + u) / 1000.0 for _, _, _, s, u in p3_top_norm] + [100.0])
    p3_axis_max = float(math.ceil(max_renter_k / 100.0) * 100.0)
    p3_axis_ticks = tuple(int(v) for v in np.arange(0, p3_axis_max + 1, 100))

    prev_family = rcParams.get("font.family")
    prev_sans = rcParams.get("font.sans-serif")
    prev_minus = rcParams.get("axes.unicode_minus")
    rcParams["font.family"] = "sans-serif"
    rcParams["font.sans-serif"] = config.LEGEND_FONT_STACK
    rcParams["axes.unicode_minus"] = False

    try:
        W, H = 5.30, 6.75
        fig = Figure(figsize=(float(fig_w), float(fig_h)), dpi=dpi, facecolor="#FFFFFF")
        canvas = FigureCanvasAgg(fig)
        ax = fig.add_axes([0.0, 0.0, 1.0, 1.0])
        ax.set_xlim(0.0, W)
        ax.set_ylim(0.0, H)
        ax.axis("off")

        ax.add_patch(mpatches.FancyBboxPatch(
            (0.03, 0.03), W - 0.06, H - 0.06,
            boxstyle="round,pad=0.0,rounding_size=0.06",
            facecolor="#FFFFFF", edgecolor="#CBD5E1", linewidth=0.9, zorder=0,
        ))

        ax.text(
            0.14, 6.62,
            f"2030 Capital Allocation & Map Legend: +{grand_tot:,} Ports",
            ha="left", va="top", fontsize=config.FS_TITLE, fontweight="bold", color="#0F172A", zorder=3,
        )
        ax.text(
            0.14, 6.38,
            f"+{pct_of_base:.0f}% over {data['baseline_ports']:,} baseline · Budget stack & map key",
            ha="left", va="top", fontsize=config.FS_SUBTITLE, color="#475569", zorder=3,
        )
        ax.plot([0.14, W - 0.14], [6.15, 6.15], color="#E2E8F0", linewidth=0.8, zorder=2)

        stack_x0, stack_w = 0.14, 1.04
        card_x0, card_x1 = 1.26, W - 0.14
        card_w = card_x1 - card_x0
        bar_x0, bar_x1 = 2.84, 4.04

        def x_port(val):
            return bar_x0 + (float(val) / axis_max) * (bar_x1 - bar_x0)

        gap_v = 0.075
        usable_h = 4.90 - 2 * gap_v
        raw_shares = [p1_tot / grand_tot, p2_tot / grand_tot, p3_tot / grand_tot]
        min_h = [1.06, 1.34, 2.08]
        heights = [usable_h * s for s in raw_shares]
        if any(h < mh for h, mh in zip(heights, min_h)):
            rem = usable_h - sum(min_h)
            heights = [mh + max(0.0, rem) * s for mh, s in zip(min_h, raw_shares)]
        h_p1, h_p2, h_p3 = heights

        y_p3_bot = 0.88
        y_p3_top = y_p3_bot + h_p3
        y_p2_bot = y_p3_top + gap_v
        y_p2_top = y_p2_bot + h_p2
        y_p1_bot = y_p2_top + gap_v
        y_p1_top = y_p1_bot + h_p1

        ax.text(
            stack_x0 + stack_w / 2.0, y_p1_top + 0.045, f"{grand_tot:,} Ports",
            ha="center", va="bottom", fontsize=config.FS_SECTION, fontweight="bold", color="#334155", zorder=3,
        )

        def draw_tier_pair(y0, y1, color, name_lines, ports_n, pct_val):
            h = y1 - y0
            ym = (y0 + y1) / 2.0
            ax.add_patch(mpatches.FancyBboxPatch(
                (stack_x0, y0), stack_w, h,
                boxstyle="round,pad=0.0,rounding_size=0.038",
                facecolor=color, edgecolor="none", zorder=2,
            ))
            ax.text(stack_x0 + stack_w / 2.0, ym + 0.27, name_lines,
                    ha="center", va="center", fontsize=config.FS_BODY, fontweight="bold",
                    color="#FFFFFF", linespacing=1.15, zorder=4)
            ax.text(stack_x0 + stack_w / 2.0, ym - 0.06, f"{ports_n:,}",
                    ha="center", va="center", fontsize=config.FS_KPI_BIG, fontweight="bold",
                    color="#FFFFFF", zorder=4)
            ax.text(stack_x0 + stack_w / 2.0, ym - 0.28, f"ports ({pct_val:.1f}%)",
                    ha="center", va="center", fontsize=config.FS_BODY, fontweight="semibold",
                    color="#FFFFFF", zorder=4)
            ax.add_patch(mpatches.FancyBboxPatch(
                (card_x0, y0), card_w, h,
                boxstyle="round,pad=0.0,rounding_size=0.042",
                facecolor="#FAFBFD", edgecolor="#E2E8F0", linewidth=0.78, zorder=1,
            ))
            ax.add_patch(mpatches.Rectangle((card_x0, y0), 0.052, h, facecolor=color, edgecolor="none", zorder=3))

        draw_tier_pair(y_p1_bot, y_p1_top, config.C_P1, "CORRIDOR\nCOVERAGE", p1_tot, p1_pct)
        draw_tier_pair(y_p2_bot, y_p2_top, config.C_P2, "CONGESTION\nRELIEF", p2_tot, p2_pct)
        draw_tier_pair(y_p3_bot, y_p3_top, config.C_P3, "MULTIFAMILY\nL2 ACCESS", p3_tot, p3_pct)

        ax.text(
            stack_x0, 0.70,
            f"DCFC: {dcfc_tot:,} ({dcfc_pct:.1f}%)\nL2: {p3_tot:,} ({l2_pct:.1f}%)",
            ha="left", va="center", fontsize=config.FS_BODY, fontweight="semibold",
            color="#334155", linespacing=1.22, zorder=3,
        )

        def draw_gridlines(y_lo, y_hi):
            ax.plot([bar_x0, bar_x0], [y_lo, y_hi], color="#94A3B8", linewidth=0.75, zorder=2)
            for tick in axis_ticks:
                if tick == 0:
                    continue
                tx = x_port(tick)
                ax.plot([tx, tx], [y_lo, y_hi], color="#E2E8F0", linewidth=0.55, linestyle="--", zorder=1.5)

        # PANEL 1: Priority 1 — Crimson-Berry Corridors + V2 Two-Tone Moss Station Swatches
        ax.text(
            card_x0 + 0.11, y_p1_top - 0.06,
            f"Priority 1 · Corridor Coverage ({p1_sites} V2 sites)",
            ha="left", va="top", fontsize=config.FS_SECTION, fontweight="bold", color=config.C_P1, zorder=4,
        )
        ax.text(
            card_x0 + 0.11, y_p1_top - 0.25,
            f"Gaps >{config.P1_PRIMARY_DRIVE_MI:.0f} driving mi from open DCFC + sited hubs",
            ha="left", va="top", fontsize=config.FS_BODY, color="#475569", zorder=4,
        )
        p1_bar_top = y_p1_top - 0.48
        p1_bar_bot = y_p1_bot + 0.07
        draw_gridlines(p1_bar_bot, p1_bar_top)

        p1_items = [
            ("IS/US (4/site)", data["p1_isus_ports"], data["p1_isus_sites"],
             config.P1_IS_US_HEX, config.P1_IS_US_WIDTH, config.P1_IS_US_CASING_WIDTH,
             "diamond", config.P1_SITE_4P_HEX),
            ("SR (2/site)", data["p1_sr_ports"], data["p1_sr_sites"],
             config.P1_SR_HEX, config.P1_SR_WIDTH, config.P1_SR_CASING_WIDTH,
             "cross", config.P1_SITE_2P_HEX),
        ]
        p1_ys = [p1_bar_top - 0.14, p1_bar_bot + 0.14]
        bar_h_p1 = 0.18

        for (lbl, pts, sites, col, core_lw, case_lw, m_shape, m_hex), y_c in zip(p1_items, p1_ys):
            # Corridor swatch
            ax.add_patch(mpatches.FancyBboxPatch(
                (card_x0 + 0.11, y_c - 0.060), 0.28, 0.120,
                boxstyle="round,pad=0.0,rounding_size=0.024",
                facecolor=config.P3_CLASSES[2][1], edgecolor="#94A3B8", linewidth=0.38, zorder=3,
            ))
            ax.plot([card_x0 + 0.14, card_x0 + 0.36], [y_c, y_c],
                    color=config.P1_CASING_HEX, linewidth=case_lw, solid_capstyle="round",
                    alpha=config.P1_CASING_ALPHA / 100.0, zorder=4)
            ax.plot([card_x0 + 0.14, card_x0 + 0.36], [y_c, y_c],
                    color=col, linewidth=core_lw, solid_capstyle="round", zorder=5)
            # V2 Moss/Teal station swatch right next to corridor line
            verts = _legend_poly_verts(m_shape, card_x0 + 0.50, y_c, 0.056)
            ax.add_patch(mpatches.Polygon(
                verts, closed=True, facecolor=m_hex, edgecolor=config.P1_SITE_OUTLINE_HEX,
                linewidth=0.85, joinstyle="round", zorder=6,
            ))
            ax.text(card_x0 + 0.61, y_c, lbl, ha="left", va="center",
                    fontsize=config.FS_BODY, color="#1E293B", zorder=4)

            bw = max(0.0, x_port(pts) - bar_x0)
            ax.add_patch(mpatches.Rectangle(
                (bar_x0, y_c - bar_h_p1 / 2.0), bw, bar_h_p1,
                facecolor=col, edgecolor="none", zorder=4,
            ))
            ax.text(x_port(pts) + 0.05, y_c, f"{pts} ({sites} sites)",
                    ha="left", va="center", fontsize=config.FS_BODY, fontweight="semibold", color="#1E293B", zorder=5)

        # PANEL 2: Priority 2 — Vermilion -> Gold Shapes & Bars
        ax.text(
            card_x0 + 0.11, y_p2_top - 0.06,
            f"Priority 2 · Congestion Relief ({p2_sites} sites → {config.P2_TARGET_UPGRADE_PORTS} ports)",
            ha="left", va="top", fontsize=config.FS_SECTION, fontweight="bold", color=config.C_P2, zorder=4,
        )
        ax.text(
            card_x0 + 0.11, y_p2_top - 0.25,
            f"1–4 port bottlenecks on ≥{q3_k}k AADT corridors (Q3)",
            ha="left", va="top", fontsize=config.FS_BODY, color="#475569", zorder=4,
        )
        p2_bar_top = y_p2_top - 0.45
        p2_bar_bot = y_p2_bot + 0.25
        draw_gridlines(p2_bar_bot, p2_bar_top)

        p2_ys = np.linspace(p2_bar_top - 0.080, p2_bar_bot + 0.080, len(data["p2_rows"]))
        bar_h_p2 = 0.120
        for (_up, pts, sites, shape_key, fill_hex, lbl), y_c in zip(data["p2_rows"], p2_ys):
            verts = _legend_poly_verts(shape_key, card_x0 + 0.25, y_c, 0.052)
            ax.add_patch(mpatches.Polygon(
                verts, closed=True, facecolor=fill_hex, edgecolor=config.P2_OUTLINE_HEX,
                linewidth=0.85, joinstyle="round", zorder=6,
            ))
            ax.text(card_x0 + 0.43, y_c, lbl, ha="left", va="center",
                    fontsize=config.FS_BODY, color="#1E293B", zorder=4)

            bw = max(0.0, x_port(pts) - bar_x0)
            ax.add_patch(mpatches.Rectangle(
                (bar_x0, y_c - bar_h_p2 / 2.0), bw, bar_h_p2,
                facecolor=fill_hex, edgecolor=config.P2_OUTLINE_HEX, linewidth=0.45, zorder=4,
            ))
            ax.text(x_port(pts) + 0.05, y_c, f"{pts} ({sites} sites)",
                    ha="left", va="center", fontsize=config.FS_BODY, fontweight="semibold", color="#1E293B", zorder=5)

        # Shared DCFC New Ports axis ticks along bottom of Panel 2 (aligned with Panel 1 & Panel 2 bars)
        ax.plot([bar_x0, bar_x1], [p2_bar_bot, p2_bar_bot], color="#CBD5E1", linewidth=0.65, zorder=2)
        for tick in axis_ticks:
            tx = x_port(tick)
            ax.plot([tx, tx], [p2_bar_bot - 0.025, p2_bar_bot], color="#94A3B8", linewidth=0.70, zorder=3)
            ax.text(tx, p2_bar_bot - 0.045, str(tick), ha="center", va="top", fontsize=config.FS_BODY, color="#475569", zorder=4)
        ax.text(card_x0 + 0.11, p2_bar_bot - 0.045, "New DCFC Ports:", ha="left", va="top",
                fontsize=config.FS_BODY, fontweight="semibold", color="#475569", zorder=4)

        # PANEL 3: Priority 3 — Multifamily L2 Access (Monochromatic Slate-Blue Served vs. Unserved Bars)
        ax.text(
            card_x0 + 0.11, y_p3_top - 0.055,
            f"Priority 3 · Top {top_n_cnt} Counties ({top_n_pct:.0f}% of {p3_tot:,} L2)",
            ha="left", va="top", fontsize=config.FS_SECTION, fontweight="bold", color="#3A5F85", zorder=4,
        )

        # Inline monochromatic shade key (Option C slate-blue family only — zero new hue)
        col_srv_shade = "#DCE7F2"   # Light slate-blue tint = Served <=400 m
        col_uns_shade = "#4E749C"   # Deep slate-blue shade = Unserved >400 m (targeted by +L2)
        key_y = y_p3_top - 0.285
        ax.add_patch(mpatches.Rectangle(
            (card_x0 + 0.11, key_y - 0.045), 0.14, 0.095,
            facecolor=col_srv_shade, edgecolor="#64748B", linewidth=0.55, zorder=4,
        ))
        ax.text(card_x0 + 0.28, key_y, f"Served ≤400 m ({pct_srv_st:.0f}%)",
                ha="left", va="center", fontsize=config.FS_BODY, color="#334155", zorder=4)
        ax.add_patch(mpatches.Rectangle(
            (card_x0 + 1.92, key_y - 0.045), 0.14, 0.095,
            facecolor=col_uns_shade, edgecolor="#334155", linewidth=0.55, zorder=4,
        ))
        ax.text(card_x0 + 2.09, key_y, f"Unserved >400 m ({pct_uns_st:.0f}%)",
                ha="left", va="center", fontsize=config.FS_BODY, fontweight="semibold", color="#1E293B", zorder=4)

        p3_bar_x0, p3_bar_x1 = 2.48, 3.84

        def x_rent(val_k):
            return p3_bar_x0 + (float(val_k) / p3_axis_max) * (p3_bar_x1 - p3_bar_x0)

        p3_bar_top = y_p3_top - 0.44
        p3_bar_bot = y_p3_bot + 0.66
        ax.plot([p3_bar_x0, p3_bar_x0], [p3_bar_bot, p3_bar_top], color="#94A3B8", linewidth=0.75, zorder=2)
        for tick_k in p3_axis_ticks:
            if tick_k == 0:
                continue
            tx = x_rent(tick_k)
            ax.plot([tx, tx], [p3_bar_bot, p3_bar_top], color="#E2E8F0", linewidth=0.55, linestyle="--", zorder=1.5)

        p3_ys = np.linspace(p3_bar_top - 0.075, p3_bar_bot + 0.075, max(1, top_n_cnt))
        bar_h_p3 = 0.116
        for (cty, pts, pct_uns, r_srv, r_uns), y_c in zip(p3_top_norm, p3_ys):
            ax.text(p3_bar_x0 - 0.08, y_c, cty, ha="right", va="center",
                    fontsize=config.FS_BODY, fontweight="semibold", color="#0F172A", zorder=4)
            srv_w = max(0.0, x_rent(r_srv / 1000.0) - p3_bar_x0)
            uns_w = max(0.0, x_rent((r_srv + r_uns) / 1000.0) - (p3_bar_x0 + srv_w))
            tot_w = srv_w + uns_w
            # Light shade = served <=400 m; Deep shade = unserved >400 m (same Option C slate-blue hue)
            if srv_w > 0.002:
                ax.add_patch(mpatches.Rectangle(
                    (p3_bar_x0, y_c - bar_h_p3 / 2.0), srv_w, bar_h_p3,
                    facecolor=col_srv_shade, edgecolor="none", zorder=4,
                ))
            if uns_w > 0.002:
                ax.add_patch(mpatches.Rectangle(
                    (p3_bar_x0 + srv_w, y_c - bar_h_p3 / 2.0), uns_w, bar_h_p3,
                    facecolor=col_uns_shade, edgecolor="none", zorder=4,
                ))
            if srv_w > 0.004 and uns_w > 0.004:
                ax.plot([p3_bar_x0 + srv_w, p3_bar_x0 + srv_w],
                        [y_c - bar_h_p3 / 2.0, y_c + bar_h_p3 / 2.0],
                        color="#FFFFFF", linewidth=0.70, zorder=4.5)
            ax.add_patch(mpatches.Rectangle(
                (p3_bar_x0, y_c - bar_h_p3 / 2.0), tot_w, bar_h_p3,
                facecolor="none", edgecolor="#475569", linewidth=0.55, zorder=5,
            ))
            ax.text(p3_bar_x0 + tot_w + 0.05, y_c, f"+{pts} L2 ({pct_uns:.0f}% uns.)",
                    ha="left", va="center", fontsize=config.FS_BODY,
                    fontweight="bold" if pts >= 50 else "semibold", color="#1E293B", zorder=5)

        # P3 Renter Households X-axis ticks right below county bars
        ax.plot([p3_bar_x0, p3_bar_x1], [p3_bar_bot, p3_bar_bot], color="#CBD5E1", linewidth=0.65, zorder=2)
        for tick_k in p3_axis_ticks:
            tx = x_rent(tick_k)
            ax.plot([tx, tx], [p3_bar_bot - 0.025, p3_bar_bot], color="#94A3B8", linewidth=0.70, zorder=3)
            tlbl = "0" if tick_k == 0 else f"{tick_k}k"
            ax.text(tx, p3_bar_bot - 0.045, tlbl, ha="center", va="top", fontsize=config.FS_BODY, color="#475569", zorder=4)
        ax.text(card_x0 + 0.11, p3_bar_bot - 0.045, "5+ Unit Renters:", ha="left", va="top",
                fontsize=config.FS_BODY, fontweight="semibold", color="#475569", zorder=4)

        ax.text(
            card_x0 + 0.11, y_p3_bot + 0.365,
            f"+{data['p3_other_funded_ports']:,} L2 ports in {data['p3_other_funded_counties']} other counties "
            f"({data['p3_zero_counties']} rural = 0)",
            ha="left", va="center", fontsize=config.FS_BODY, color="#475569", style="italic", zorder=4,
        )

        # 5-Class Option C Ramp Strip
        ramp_y0, ramp_h = y_p3_bot + 0.065, 0.205
        ax.text(card_x0 + 0.11, ramp_y0 + ramp_h / 2.0, "% Uns.:",
                ha="left", va="center", fontsize=config.FS_BODY, fontweight="bold", color="#334155", zorder=4)
        rx_start = card_x0 + 0.67
        rx_end = card_x1 - 0.08
        n_cls = len(config.P3_CLASSES)
        rgap = 0.030
        sw_w = (rx_end - rx_start - (n_cls - 1) * rgap) / n_cls
        for idx, (_u, hx, _toc, chip) in enumerate(config.P3_CLASSES):
            sx = rx_start + idx * (sw_w + rgap)
            ax.add_patch(mpatches.Rectangle(
                (sx, ramp_y0), sw_w, ramp_h, facecolor=hx, edgecolor="#64748B", linewidth=0.55, zorder=4
            ))
            tcol = "#FFFFFF" if idx == n_cls - 1 else "#1E293B"
            ax.text(sx + sw_w / 2.0, ramp_y0 + ramp_h / 2.0, chip,
                    ha="center", va="center", fontsize=config.FS_BODY, fontweight="semibold", color=tcol, zorder=5)

        # Note line aligned beneath Panel 3 card
        ax.text(
            card_x0 + 0.11, 0.70,
            "Map choropleth shades counties by % unserved (Option C ramp above)",
            ha="left", va="center", fontsize=config.FS_BODY, color="#475569", zorder=4,
        )

        # Reference strip (ROADS / LABELS)
        ref_y0, ref_h = 0.10, 0.45
        ax.add_patch(mpatches.FancyBboxPatch(
            (0.14, ref_y0), W - 0.28, ref_h,
            boxstyle="round,pad=0.0,rounding_size=0.042",
            facecolor="#F8FAFC", edgecolor="#E2E8F0", linewidth=0.78, zorder=2,
        ))
        y_r1, y_r2 = ref_y0 + 0.31, ref_y0 + 0.125
        hwy_alpha = (100.0 - config.HWY_TRANSPARENCY) / 100.0
        ax.text(0.24, y_r1, "ROADS:", ha="left", va="center", fontsize=config.FS_BODY, fontweight="bold", color="#475569", zorder=4)
        for hx, key, hlbl in [(0.92, "IS", "Interstate"), (2.14, "US", "U.S. Hwy"), (3.38, "SR", "State Rte")]:
            _, hcol, hlw = config.HWY_STYLES[key]
            ax.plot([hx, hx + 0.25], [y_r1, y_r1], color=hcol, linewidth=hlw, alpha=hwy_alpha, solid_capstyle="round", zorder=4)
            ax.text(hx + 0.31, y_r1, hlbl, ha="left", va="center", fontsize=config.FS_BODY, color="#334155", zorder=4)

        ax.text(0.24, y_r2, "LABELS:", ha="left", va="center", fontsize=config.FS_BODY, fontweight="bold", color="#475569", zorder=4)
        ax.text(0.92, y_r2, "County / +N L2", ha="left", va="center", fontsize=config.FS_BODY, fontweight="bold", color="#1E293B", zorder=4)
        ax.text(2.14, y_r2, "= Priority 3 County L2 Grant Ports", ha="left", va="center", fontsize=config.FS_BODY, color="#475569", zorder=4)

        os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
        canvas.draw()
        fig.savefig(out_png, dpi=dpi, facecolor="#FFFFFF")
        print(f"  [ok] Rendered 300 DPI legend: {out_png}")
        return out_png
    finally:
        rcParams["font.family"] = prev_family
        rcParams["font.sans-serif"] = prev_sans
        rcParams["axes.unicode_minus"] = prev_minus


def apply_executive_symbology_and_legend(
    aprx,
    gdb_path: str,
    manifest: ProvenanceManifest = None,
    q3_aadt: int = None,
    is_current_pro: bool = False,
) -> dict:
    """Build/style Map_Executive_2030 (strictly read-only on GDB), open live in Pro UI, and export legend PNG."""
    t0 = time.perf_counter()
    print(f"\n[cartography] Styling '{config.MAP_EXECUTIVE}' & generating 300 DPI legend...")

    m = ensure_map(aprx, config.MAP_EXECUTIVE)
    ensure_light_gray_basemap(m, transparency=config.BASE_CANVAS_TRANSPARENCY)

    _style_state_shadow(m, gdb_path)
    _style_p3_counties(m, gdb_path)
    _style_secondary_highways(m, gdb_path)
    _style_p1_gaps(m, gdb_path)
    _style_p1_v2_stations(m, gdb_path)
    _style_p2_upgrades(m, gdb_path)

    top_to_bottom = [
        config.FC_P2_UPGRADES_Q3,
        config.FC_P1_NEW_STATIONS,
        config.FC_P1_GAPS_30MI,
        config.FC_WSDOT_SR_ACTIVE,
        config.FC_P3_COUNTIES_L2,
        config.FC_WA_STATE_SHADOW,
    ]
    reorder_operational_layers(m, top_to_bottom)
    open_and_zoom_map_view(m, is_current_pro=is_current_pro)

    stats = read_live_allocation_stats(gdb_path, manifest=manifest, q3_aadt=q3_aadt)
    legend_png = render_legend_png_headless(str(config.LEGEND_PNG_PATH), stats)
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    print(f"  [ok] Executive symbology & legend complete ({time.perf_counter()-t0:.1f}s)")
    return {"map_name": m.name, "legend_png": legend_png, "stats": stats}
