# -*- coding: utf-8 -*-
"""
intermediate_frames.py — Goal 3 Process-Oriented Intermediate Methodology Maps.

Builds three standalone ArcGIS Pro maps (and exports 300 DPI PNG + PDF plates
into exports/methodology_frames/) showing HOW each priority tier's results are
derived — never insets on the final 11" x 17" sheet:
  1. Map_Method_P1_NetworkRange     (30-mi/15-mi Service Area subtraction -> gaps + V2 siting)
  2. Map_Method_P2_CongestionAADT   (1-mi clusters + WSDOT mainline AADT sensors + spider links)
  3. Map_Method_P3_DasymetricWalkshed (400 m L2 walksheds vs. DOR Code 13 apartments & ACS tracts)
"""

import csv
import os
import time

import arcpy

import config
from src.analysis.p1_network_coverage import compute_new_stations_service_area
from src.analysis.p2_congestion_relief import compute_q3_aadt
from src.cartography.cim_helpers import (
    apply_v2_p1_station_marker_in_place,
    ensure_graduated_point_renderer,
    ensure_layer_from_gdb,
    ensure_light_gray_basemap,
    ensure_map,
    ensure_unique_value_renderer,
    line_polyline,
    make_solid_fill,
    make_solid_stroke,
    mutate_point_marker_in_place,
    rect_polygon,
    reorder_operational_layers,
    set_polygon_symbol_colors,
)
from src.snapshots.p1_method_chart import render_p1_methodology_chart
from src.snapshots.p2_q3_chart import (
    partition_wsdot_aadt_rainbow,
    render_p2_q3_cutoff_chart,
)
from src.snapshots.p3_method_chart import render_p3_methodology_chart
from src.utils.project_bootstrap import close_layout_views, open_and_zoom_map_view, safe_save_aprx
from src.utils.provenance import ProvenanceManifest


def _style_simple_polygon(lyr, fill_hex, fill_alpha, outline_hex, outline_w, dash_template=None):
    sym = lyr.symbology
    sym.updateRenderer("SimpleRenderer")
    lyr.symbology = sym
    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    set_polygon_symbol_colors(
        cim.renderer.symbol.symbol,
        fill_hex=fill_hex,
        fill_alpha=fill_alpha,
        outline_hex=outline_hex,
        outline_width=outline_w,
        dash_template=dash_template,
    )
    lyr.setDefinition(cim)
    lyr.showLabels = False


def _style_simple_point(lyr, shape_key, size_pt, fill_hex, outline_hex, outline_w=0.5, fill_alpha=100):
    sym = lyr.symbology
    sym.updateRenderer("SimpleRenderer")
    lyr.symbology = sym
    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    mutate_point_marker_in_place(
        cim.renderer.symbol.symbol,
        shape_key=shape_key,
        size_pt=size_pt,
        fill_hex=fill_hex,
        outline_hex=outline_hex,
        outline_width=outline_w,
        fill_alpha=fill_alpha,
    )
    lyr.setDefinition(cim)
    lyr.showLabels = False


def _style_muted_highways(lyr):
    lyr.transparency = 40
    ensure_unique_value_renderer(lyr, "RT_TYPEA")
    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]) if uvc.values else ""
            if val in config.HWY_STYLES:
                lbl, hx, w_pt = config.HWY_STYLES[val]
                uvc.label = lbl
                uvc.symbol.symbol.symbolLayers = [make_solid_stroke(hx, w_pt)]
    lyr.setDefinition(cim)
    lyr.showLabels = False


def _export_methodology_plate(aprx, m, plate_layout_name, title, subtitle, caption, base_filename,
                              is_current_pro: bool = False, bottom_chart_png: str = None,
                              bottom_chart_height: float = 2.04, credits_line: str = None,
                              camera_center_scale=None):
    """
    Create/refresh a clean 11" x 8.5" landscape plate layout and export 300 DPI PNG + PDF.
    Preserves Plate_MapFrame & Plate_Chart in-place (with BOTTOM_LEFT_CORNER anchor lock)
    when updating an existing layout (ArcGIS Pro 3.7 Pitfall #8 safe).
    """
    # Close this layout tab if currently open in Pro GUI to avoid WPF/createPictureElement deadlocks
    close_layout_views(aprx, plate_layout_name, is_current_pro=is_current_pro)
    print(f"  [plate] Updating '{plate_layout_name}'...", flush=True)

    W, H = 11.0, 8.5
    existing = [l for l in aprx.listLayouts() if l.name == plate_layout_name]
    preserved_mf = None
    preserved_chart = None
    if existing:
        lyt = existing[0]
        for el in list(lyt.listElements()):
            ename = getattr(el, "name", "")
            if ename == "Plate_MapFrame":
                preserved_mf = el
                continue
            if ename == "Plate_Chart" and bottom_chart_png and os.path.exists(bottom_chart_png):
                preserved_chart = el
                continue
            try:
                lyt.deleteElement(el)
            except Exception:
                pass
    else:
        lyt = aprx.createLayout(W, H, "INCH", plate_layout_name)

    def _add_rect(name, x, y, w, h, fill_hex, outline_hex=None, outline_w=0.6):
        el = aprx.createGraphicElement(lyt, rect_polygon(x, y, w, h), name=name)
        cim = el.getDefinition(config.CIM_VERSION)
        layers = []
        if outline_hex and outline_w > 0:
            layers.append(make_solid_stroke(outline_hex, outline_w))
        if fill_hex is not None:
            layers.append(make_solid_fill(fill_hex, 100))
        cim.graphic.symbol.symbol.symbolLayers = layers
        el.setDefinition(cim)

    def _add_txt(name, x, y, w, h, text, sz, style="Regular", hex_col=config.C_INK):
        el = aprx.createTextElement(lyt, rect_polygon(x, y, w, h), "POLYGON", text, sz, config.FONT_FAMILY, style, name=name)
        cim = el.getDefinition(config.CIM_VERSION)
        ts = cim.graphic.symbol.symbol
        if getattr(ts, "symbol", None) is not None:
            ts.symbol.symbolLayers = [make_solid_fill(hex_col, 100)]
        ts.horizontalAlignment = "Left"
        ts.verticalAlignment = "Top"
        if hasattr(ts, "haloSize"):
            ts.haloSize = 0.0
        el.setDefinition(cim)

    # Header card
    _add_rect("Plate_Hdr", 0.30, 7.62, 10.40, 0.62, config.C_CARD_BG, config.C_BORDER, 0.7)
    _add_rect("Plate_Accent", 0.30, 7.62, 0.08, 0.62, config.C_HDR_ACCENT, None, 0)
    _add_txt("Plate_Title", 0.48, 7.92, 10.10, 0.28, title, 13.0, "Bold", config.C_INK)
    _add_txt("Plate_Sub", 0.48, 7.67, 10.10, 0.22, subtitle, 8.5, "Regular", config.C_MUTED)

    # Geometry: full map frame, or map frame + bottom chart strip (e.g., Plate 1/2/3 detail charts)
    if bottom_chart_png and os.path.exists(bottom_chart_png):
        chart_y = 0.94
        chart_h = float(bottom_chart_height)
        mf_y = chart_y + chart_h + 0.08
        mf_h = 7.54 - mf_y
    else:
        chart_y = None
        chart_h = 0.0
        mf_y = 0.94
        mf_h = 6.60

    xmin, ymin, xmax, ymax = config.WA_EXTENT_2927
    dx, dy = (xmax - xmin) * 0.05, (ymax - ymin) * 0.05
    ext = arcpy.Extent(xmin - dx, ymin - dy, xmax + dx, ymax + dy)
    ext.spatialReference = m.spatialReference

    def _apply_plate_camera(mf_obj):
        if camera_center_scale is not None:
            cx, cy, sc = camera_center_scale
            # Ensure spatial reference & center before setting target scale
            mf_obj.camera.setExtent(ext)
            mf_obj.camera.X = float(cx)
            mf_obj.camera.Y = float(cy)
            mf_obj.camera.scale = float(sc)
        else:
            mf_obj.camera.setExtent(ext)

    # Map frame (preserved in-place on re-runs to prevent UI deadlock)
    if preserved_mf is not None:
        mf = preserved_mf
        if getattr(mf, "map", None) is None or getattr(mf.map, "name", None) != m.name:
            mf.map = m
        try:
            mf.setAnchor("BOTTOM_LEFT_CORNER")
            if (
                abs(float(mf.elementPositionY) - mf_y) > 0.02
                or abs(float(mf.elementHeight) - mf_h) > 0.02
            ):
                mf.elementPositionX = 0.30
                mf.elementPositionY = mf_y
                mf.elementWidth = 10.40
                mf.elementHeight = mf_h
            _apply_plate_camera(mf)
        except Exception:
            pass
    else:
        mf = lyt.createMapFrame(rect_polygon(0.30, mf_y, 10.40, mf_h), m, "Plate_MapFrame")
        _apply_plate_camera(mf)
        mf_cim = mf.getDefinition(config.CIM_VERSION)
        frame = getattr(mf_cim, "graphicFrame", None)
        if frame is not None and getattr(frame, "borderSymbol", None) is not None:
            frame.borderSymbol.symbol.symbolLayers = [make_solid_stroke(config.C_MAP_BORDER, 0.8)]
            mf.setDefinition(mf_cim)

    if bottom_chart_png and os.path.exists(bottom_chart_png):
        pic = preserved_chart
        if pic is not None:
            try:
                pic.sourceImage = bottom_chart_png
            except Exception:
                try:
                    lyt.deleteElement(pic)
                except Exception:
                    pass
                pic = None
        if pic is None:
            pic = aprx.createPictureElement(
                lyt,
                rect_polygon(0.30, chart_y, 10.40, chart_h),
                bottom_chart_png,
                name="Plate_Chart",
                lock_aspect_ratio=True,
            )
        # CRITICAL: lock anchor to BOTTOM_LEFT_CORNER before setting X/Y so re-runs never shift chart off-page!
        try:
            pic.setAnchor("BOTTOM_LEFT_CORNER")
            pic.elementPositionX = 0.30
            pic.elementPositionY = chart_y
            pic.elementWidth = 10.40
            pic.elementHeight = chart_h
        except Exception:
            pass
        _add_rect("Plate_Chart_Border", 0.30, chart_y, 10.40, chart_h, None, config.C_BORDER, 0.65)

    # Bottom methodology legend / explanation & credits strip
    _add_rect("Plate_Footer", 0.30, 0.20, 10.40, 0.68, config.C_CARD_BG, config.C_BORDER, 0.65)
    if credits_line:
        _add_txt("Plate_Caption", 0.44, 0.46, 10.12, 0.39, caption, 8.0, "Regular", config.C_BODY)
        div = aprx.createGraphicElement(lyt, line_polyline(0.44, 0.43, 10.56, 0.43), name="Plate_Credits_Divider")
        div_cim = div.getDefinition(config.CIM_VERSION)
        div_cim.graphic.symbol.symbol.symbolLayers = [make_solid_stroke(config.C_BORDER, 0.55)]
        div.setDefinition(div_cim)
        _add_txt("Plate_Credits", 0.44, 0.22, 10.12, 0.19, credits_line, 8.0, "Regular", config.C_MUTED)
    else:
        _add_txt("Plate_Caption", 0.44, 0.26, 10.12, 0.56, caption, 8.0, "Regular", config.C_BODY)

    config.FRAMES_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    png_path = str(config.FRAMES_EXPORT_DIR / f"{base_filename}.png")
    pdf_path = str(config.FRAMES_EXPORT_DIR / f"{base_filename}.pdf")
    print(f"  [plate] Exporting 300 DPI PNG/PDF for '{plate_layout_name}'...", flush=True)
    lyt.exportToPNG(png_path, resolution=300)
    try:
        lyt.exportToPDF(pdf_path, resolution=300, image_quality="BEST", embed_fonts=True)
    except OSError:
        alt_pdf = str(config.FRAMES_EXPORT_DIR / f"{base_filename}_updated.pdf")
        lyt.exportToPDF(alt_pdf, resolution=300, image_quality="BEST", embed_fonts=True)
        pdf_path = alt_pdf
    return {"map": m.name, "layout": lyt.name, "png": png_path, "pdf": pdf_path}


def build_p1_methodology_map(
    aprx,
    gdb_path: str,
    manifest: ProvenanceManifest,
    is_current_pro: bool = False,
    recompute_new_sa: bool = False,
) -> dict:
    """
    Map_Method_P1_NetworkRange:
      - Existing open-to-all PNW DCFC 30-mi coverage in cool blue (15-mi dashed blue contour)
      - Newly sited V2 stations' 30-mi coverage in teal-green (showing expanded gap coverage)
      - Uncovered gaps in Crimson-Berry + sited V2 Two-Tone Moss station markers
    """
    new_sa_path = os.path.join(str(gdb_path), config.FC_P1_NEW_SA_30MI_POLY)
    if recompute_new_sa or not arcpy.Exists(new_sa_path):
        compute_new_stations_service_area(gdb_path)

    m = ensure_map(aprx, config.MAP_METHOD_P1)
    ensure_light_gray_basemap(m, transparency=45)

    lyr_cty = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_COUNTIES)
    _style_simple_polygon(lyr_cty, None, 0, "#94A3B8", 0.65)

    lyr_hwy = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_SR_ACTIVE)
    _style_muted_highways(lyr_hwy)

    # Existing DCFC 30-mi & 15-mi coverage polygons -> Cool Blue (clearly distinct from green new coverage)
    lyr_sa30 = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_SA_30MI_POLY)
    _style_simple_polygon(lyr_sa30, "#3B82F6", 18, "#1D4ED8", 0.75)

    lyr_sa15 = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_SA_15MI_POLY)
    _style_simple_polygon(lyr_sa15, None, 0, "#1E40AF", 0.85, dash_template=[4.0, 3.0])

    # New V2 station 30-mi coverage polygons -> Current Teal-Green (shows newly gained coverage over gaps)
    lyr_new_sa30 = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_NEW_SA_30MI_POLY)
    _style_simple_polygon(lyr_new_sa30, "#0D9488", 28, "#0F766E", 0.90)

    lyr_dcfc = ensure_layer_from_gdb(m, gdb_path, config.FC_DCFC_OPENALL_PNW)
    _style_simple_point(lyr_dcfc, "circle", 4.0, "#1E293B", "#FFFFFF", outline_w=0.45)

    lyr_gaps = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_GAPS_30MI)
    ensure_unique_value_renderer(lyr_gaps, "RT_TYPEA")
    cim = lyr_gaps.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    for grp in (cim.renderer.groups or []):
        for uvc in (grp.classes or []):
            v = str(uvc.values[0].fieldValues[0]) if uvc.values else ""
            if v in ("IS", "US"):
                uvc.symbol.symbol.symbolLayers = [
                    make_solid_stroke(config.P1_IS_US_HEX, config.P1_IS_US_WIDTH),
                    make_solid_stroke("#FFFFFF", config.P1_IS_US_CASING_WIDTH, alpha=88),
                ]
            else:
                uvc.symbol.symbol.symbolLayers = [
                    make_solid_stroke(config.P1_SR_HEX, config.P1_SR_WIDTH),
                    make_solid_stroke("#FFFFFF", config.P1_SR_CASING_WIDTH, alpha=88),
                ]
    lyr_gaps.setDefinition(cim)

    lyr_sites = ensure_layer_from_gdb(m, gdb_path, config.FC_P1_NEW_STATIONS)
    ensure_unique_value_renderer(lyr_sites, "New_Ports")
    cim_s = lyr_sites.getDefinition(config.CIM_VERSION)
    cim_s.blendingMode = "Alpha"
    for grp in (cim_s.renderer.groups or []):
        for uvc in (grp.classes or []):
            p_cnt = int(float(uvc.values[0].fieldValues[0])) if uvc.values else 2
            apply_v2_p1_station_marker_in_place(uvc.symbol.symbol, ports_per_site=p_cnt)
    lyr_sites.setDefinition(cim_s)

    reorder_operational_layers(m, [
        config.FC_P1_NEW_STATIONS,
        config.FC_P1_GAPS_30MI,
        config.FC_DCFC_OPENALL_PNW,
        config.FC_P1_NEW_SA_30MI_POLY,
        config.FC_P1_SA_15MI_POLY,
        config.FC_P1_SA_30MI_POLY,
        config.FC_WSDOT_SR_ACTIVE,
        config.FC_WA_COUNTIES,
    ])
    open_and_zoom_map_view(m, is_current_pro=is_current_pro)

    # Read live P1 coverage & siting stats from GDB for the Plate 1 detail chart
    p1_stats = {
        "total_sr_miles": 0.0,
        "gaps_15mi_count": 0,
        "gaps_15mi_miles": 0.0,
        "gaps_30mi_count": 0,
        "gaps_30mi_miles": 0.0,
        "isus_gap_miles": 0.0,
        "sr_gap_miles": 0.0,
        "isus_sites": 0,
        "sr_sites": 0,
        "isus_ports": 0,
        "sr_ports": 0,
    }
    sr_fc = os.path.join(str(gdb_path), config.FC_WSDOT_SR_ACTIVE)
    if arcpy.Exists(sr_fc):
        with arcpy.da.SearchCursor(sr_fc, ["SHAPE@LENGTH"]) as cur:
            p1_stats["total_sr_miles"] = sum(float(r[0] or 0.0) / 5280.0 for r in cur)
    g15_fc = os.path.join(str(gdb_path), config.FC_P1_GAPS_15MI)
    if arcpy.Exists(g15_fc):
        with arcpy.da.SearchCursor(g15_fc, ["Gap_Miles"]) as cur:
            for (mi,) in cur:
                p1_stats["gaps_15mi_count"] += 1
                p1_stats["gaps_15mi_miles"] += float(mi or 0.0)
    g30_fc = os.path.join(str(gdb_path), config.FC_P1_GAPS_30MI)
    if arcpy.Exists(g30_fc):
        with arcpy.da.SearchCursor(g30_fc, ["RT_TYPEA", "Gap_Miles"]) as cur:
            for rt, mi in cur:
                m_val = float(mi or 0.0)
                p1_stats["gaps_30mi_count"] += 1
                p1_stats["gaps_30mi_miles"] += m_val
                if str(rt or "").upper() in ("IS", "US"):
                    p1_stats["isus_gap_miles"] += m_val
                else:
                    p1_stats["sr_gap_miles"] += m_val
    sites_fc = os.path.join(str(gdb_path), config.FC_P1_NEW_STATIONS)
    if arcpy.Exists(sites_fc):
        with arcpy.da.SearchCursor(sites_fc, ["New_Ports"]) as cur:
            for (np_val,) in cur:
                p_cnt = int(np_val or 2)
                if p_cnt >= 4:
                    p1_stats["isus_sites"] += 1
                    p1_stats["isus_ports"] += p_cnt
                else:
                    p1_stats["sr_sites"] += 1
                    p1_stats["sr_ports"] += p_cnt

    config.FRAMES_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    p1_chart_out = render_p1_methodology_chart(
        stats=p1_stats,
        data_year=manifest.requested_data_year,
        standalone_png=str(config.FRAMES_EXPORT_DIR / "Chart_P1_Network_Coverage_Siting.png"),
        standalone_pdf=str(config.FRAMES_EXPORT_DIR / "Chart_P1_Network_Coverage_Siting.pdf"),
        panel_png=str(config.FRAMES_EXPORT_DIR / "Chart_P1_Network_Coverage_Siting_panel.png"),
    )

    res = _export_methodology_plate(
        aprx, m,
        "Plate_Method_P1_NetworkRange",
        f"Methodology Plate 1: Priority 1 Road-Network Service Area & Gap Coverage Expansion ({manifest.requested_data_year})",
        "Existing 30-mi DCFC coverage (blue) subtracted from WSDOT highways + new 30-mi coverage (teal-green) from Minimize-Facilities sites",
        "Key: Dark slate dots = existing open-to-all PNW DCFC | Shaded blue zone = existing 30-mi driving Service Area (dashed blue = 15-mi ring) | "
        "Crimson-berry lines = uncovered highway gaps >30 driving mi | Shaded teal-green zone = added 30-mi driving coverage from new V2 stations "
        "(Jade-Moss Diamonds = 4-port IS/US; Moss Crosses = 2-port SR).",
        "Method_Plate_P1_NetworkRange",
        is_current_pro=is_current_pro,
        bottom_chart_png=p1_chart_out.get("panel_png"),
        bottom_chart_height=2.04,
        credits_line=manifest.format_plate_credits_line(),
    )
    res.update(p1_chart_out)
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


def refresh_p1_method_map(
    recompute_new_sa: bool = True,
    rebuild_p1: bool = False,
    open_plate: bool = True,
    aprx_path: str = None,
):
    """
    Quick single-map refresh for Map_Method_P1_NetworkRange (designed for
    ArcGIS Pro's Python Window without running the full pipeline).

    Set rebuild_p1=True to reload the upgraded PNW_Roads archive (with all
    missing WSDOT SRs integrated), rebuild PNW_Highway_ND with NO_ELEVATION
    (fixing disconnected bridges), re-solve Priority 1 + IS/US junction promotion,
    and update Map_Method_P1_NetworkRange live in Pro (~35–45 seconds).
    """
    from src.analysis.p1_network_coverage import run_p1_network_coverage
    from src.ingest.osm_pnw_roads import ingest_pnw_roads
    from src.utils.project_bootstrap import open_layout_view, open_or_bootstrap_project

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)
    if rebuild_p1:
        ingest_pnw_roads(gdb_path, manifest.requested_data_year, manifest, offline=True)
        run_p1_network_coverage(gdb_path)
        recompute_new_sa = False  # already solved inside run_p1_network_coverage

    res = build_p1_methodology_map(
        aprx, gdb_path, manifest, is_current_pro=is_current, recompute_new_sa=recompute_new_sa
    )
    if open_plate and is_current:
        lyts = [l for l in aprx.listLayouts() if l.name == res["layout"]]
        if lyts:
            open_layout_view(lyts[0], is_current_pro=is_current)
    print(f"[ok] Updated '{res['map']}', plate: {res['png']}, chart: {res.get('chart_png')}")
    return None


def build_p2_methodology_map(aprx, gdb_path: str, manifest: ProvenanceManifest, q3_aadt: int = None, is_current_pro: bool = False) -> dict:
    """
    Map_Method_P2_CongestionAADT:
      - 1-mi clusters matched to closest WSDOT mainline AADT sensors
      - AADT_Mainline_BelowQ3 & AADT_Mainline_Q3Plus preserve WSDOT's original
        rainbow graduated color/size spectrum (#0000FF -> #D90000) split cleanly at Q3
      - Generates standalone + plate-embedded Q3 cutoff bar graph showing how Q3 was selected
    """
    # Read live mainline AADT distribution from GDB for dynamic Q3 & bar chart
    aadt_main_fc = os.path.join(str(gdb_path), config.FC_WSDOT_AADT_MAINLINE)
    aadt_vals = []
    if arcpy.Exists(aadt_main_fc):
        with arcpy.da.SearchCursor(aadt_main_fc, ["AADT"]) as cur:
            for (val,) in cur:
                if val is not None and val > 0:
                    aadt_vals.append(int(val))
    if q3_aadt is None:
        q3_aadt = compute_q3_aadt(aadt_vals) if aadt_vals else 29000
    q3_aadt = int(q3_aadt)

    # Read cluster eligibility counts (optional annotation on Q3 bar graph)
    elig_cnt, total_cnt = None, None
    clusters_fc = os.path.join(str(gdb_path), config.FC_P2_CLUSTERS_AADT)
    if arcpy.Exists(clusters_fc):
        total_cnt, elig_cnt = 0, 0
        with arcpy.da.SearchCursor(clusters_fc, ["P2_Eligible"]) as cur:
            for (el,) in cur:
                total_cnt += 1
                if int(el or 0) == 1:
                    elig_cnt += 1

    below_specs, q3plus_specs = partition_wsdot_aadt_rainbow(q3_aadt)

    m = ensure_map(aprx, config.MAP_METHOD_P2)
    ensure_light_gray_basemap(m, transparency=45)

    lyr_cty = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_COUNTIES)
    _style_simple_polygon(lyr_cty, None, 0, "#94A3B8", 0.65)

    lyr_hwy = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_SR_ACTIVE)
    _style_muted_highways(lyr_hwy)

    # WSDOT original rainbow graduated symbols split cleanly at Q3:
    #   Below Q3: cool rainbow (deep blue -> azure -> cyan -> green -> yellow-green)
    #   Q3+:      warm rainbow (bright yellow -> amber-orange -> red-orange -> deep red)
    lyr_aadt_lo = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_AADT_MAINLINE, layer_name="AADT_Mainline_BelowQ3")
    lyr_aadt_lo.definitionQuery = f"AADT < {q3_aadt}"
    ensure_graduated_point_renderer(lyr_aadt_lo, "AADT", below_specs)

    lyr_aadt_hi = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_AADT_MAINLINE, layer_name="AADT_Mainline_Q3Plus")
    lyr_aadt_hi.definitionQuery = f"AADT >= {q3_aadt}"
    ensure_graduated_point_renderer(lyr_aadt_hi, "AADT", q3plus_specs)

    lyr_cpoly = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_CLUSTERS_POLY)
    _style_simple_polygon(lyr_cpoly, "#F97316", 20, "#C2410C", 0.65)

    lyr_links = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_SENSOR_LINKS)
    ensure_unique_value_renderer(lyr_links, "Match_Type")
    cim_l = lyr_links.getDefinition(config.CIM_VERSION)
    cim_l.blendingMode = "Alpha"
    for grp in (cim_l.renderer.groups or []):
        for uvc in (grp.classes or []):
            v = str(uvc.values[0].fieldValues[0]) if uvc.values else ""
            if "Fallback" in v:
                uvc.symbol.symbol.symbolLayers = [make_solid_stroke("#9333EA", 1.4, dash_template=[4.0, 2.5])]
            else:
                uvc.symbol.symbol.symbolLayers = [make_solid_stroke("#0284C7", 1.1)]
    lyr_links.setDefinition(cim_l)

    lyr_inelig = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_CLUSTERS_AADT, layer_name="P2_Clusters_Ineligible")
    lyr_inelig.definitionQuery = "P2_Eligible = 0"
    _style_simple_point(lyr_inelig, "circle", 3.8, "#E2E8F0", "#475569", outline_w=0.65, fill_alpha=85)

    # Shaded grey-to-black ramp (with crisp white halo outline) on Map_Method_P2_CongestionAADT
    # so upgrade markers stand out clearly against the warm rainbow Q3+ AADT sensors underneath.
    # (Map_Executive_2030 keeps the locked Vermilion-to-Gold ramp since AADT sensors are not shown there.)
    p2_method_gray_specs = {
        "4": ("+4 ports (4→8)", "#6B7280", 10.0, "square"),
        "5": ("+5 ports (3→8)", "#4B5563", 10.0, "pentagon"),
        "6": ("+6 ports (2→8)", "#27272A", 10.0, "hexagon"),
        "7": ("+7 ports (1→8)", "#09090B", 10.0, "star7"),
    }
    lyr_elig = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_UPGRADES_Q3)
    ensure_unique_value_renderer(lyr_elig, "Upgrade_Ports")
    cim_e = lyr_elig.getDefinition(config.CIM_VERSION)
    cim_e.blendingMode = "Alpha"
    for grp in (cim_e.renderer.groups or []):
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]).strip() if uvc.values else ""
            if val in p2_method_gray_specs:
                lbl, hx, sz, sh = p2_method_gray_specs[val]
                uvc.label = lbl
                mutate_point_marker_in_place(uvc.symbol.symbol, sh, sz, hx, "#FFFFFF", 0.95)
    lyr_elig.setDefinition(cim_e)

    reorder_operational_layers(m, [
        config.FC_P2_UPGRADES_Q3,
        "P2_Clusters_Ineligible",
        config.FC_P2_SENSOR_LINKS,
        config.FC_P2_CLUSTERS_POLY,
        "AADT_Mainline_Q3Plus",
        "AADT_Mainline_BelowQ3",
        config.FC_WSDOT_SR_ACTIVE,
        config.FC_WA_COUNTIES,
    ])
    open_and_zoom_map_view(m, is_current_pro=is_current_pro, camera_center_scale=config.P2_PLATE_CAMERA_2927)
    config.FRAMES_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    chart_out = {}
    if aadt_vals:
        chart_out = render_p2_q3_cutoff_chart(
            aadt_values=aadt_vals,
            q3_aadt=q3_aadt,
            data_year=manifest.requested_data_year,
            standalone_png=str(config.FRAMES_EXPORT_DIR / "Chart_P2_AADT_Q3_Cutoff.png"),
            standalone_pdf=str(config.FRAMES_EXPORT_DIR / "Chart_P2_AADT_Q3_Cutoff.pdf"),
            panel_png=str(config.FRAMES_EXPORT_DIR / "Chart_P2_AADT_Q3_Cutoff_panel.png"),
            eligible_clusters=elig_cnt,
            total_clusters=total_cnt,
        )

    res = _export_methodology_plate(
        aprx, m,
        "Plate_Method_P2_CongestionAADT",
        f"Methodology Plate 2: Priority 2 Highway Cluster & Mainline AADT Sensor Matching ({manifest.requested_data_year})",
        f"South Puget Sound detail (1:500,000) · 1-mi dissolved DCFC clusters joined to WSDOT mainline AADT sensors (Statewide Q3 = {q3_aadt:,})",
        "Key: Graduated rainbow dots = WSDOT mainline AADT sensors (cool blue–yellow-green < Q3; warm yellow–red ≥ Q3, sized by volume) | "
        "Orange halos = 1-mi DCFC clusters | Blue/purple lines = ≤1.5-mi / fallback sensor links | "
        "Shaded grey-to-black shapes (white outline) = eligible small (≤4 port) high-AADT upgrades to 8 ports (+4 grey → +7 black); light slate dots = ineligible clusters.",
        "Method_Plate_P2_CongestionAADT",
        is_current_pro=is_current_pro,
        bottom_chart_png=chart_out.get("panel_png"),
        bottom_chart_height=2.04,
        credits_line=manifest.format_plate_credits_line(),
        camera_center_scale=config.P2_PLATE_CAMERA_2927,
    )
    res.update(chart_out)
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


def refresh_p2_method_map(
    rebuild_p2: bool = False,
    open_plate: bool = True,
    aprx_path: str = None,
):
    """
    Quick single-map refresh for Map_Method_P2_CongestionAADT + Q3 cutoff bar graph
    (designed for ArcGIS Pro's Python Window without running the full pipeline).
    """
    from src.analysis.p2_congestion_relief import run_p2_congestion_relief
    from src.utils.project_bootstrap import open_layout_view, open_or_bootstrap_project

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)
    q3_aadt = None
    if rebuild_p2:
        p2_res = run_p2_congestion_relief(gdb_path)
        q3_aadt = p2_res.get("q3_aadt_threshold")

    res = build_p2_methodology_map(aprx, gdb_path, manifest, q3_aadt=q3_aadt, is_current_pro=is_current)
    if open_plate and is_current:
        lyts = [l for l in aprx.listLayouts() if l.name == res["layout"]]
        if lyts:
            open_layout_view(lyts[0], is_current_pro=is_current)
    print(f"[ok] Updated '{res['map']}', plate: {res['png']}, Q3 chart: {res.get('chart_png')}")
    return None


def build_p3_methodology_map(aprx, gdb_path: str, manifest: ProvenanceManifest, is_current_pro: bool = False) -> dict:
    """
    Map_Method_P3_DasymetricWalkshed:
      - 400 m public L2 walkshed buffers in blue (#3B82F6 / #1D4ED8), consistent with
        Map_Method_P1_NetworkRange where blue represents existing charging coverage
      - WaTech DOR Code 13 apartment footprints in rose-red vs. light neutral ACS tracts
    """
    m = ensure_map(aprx, config.MAP_METHOD_P3)
    ensure_light_gray_basemap(m, transparency=45)

    lyr_tracts = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_ACS_TRACTS)
    _style_simple_polygon(lyr_tracts, "#F1F5F9", 30, "#94A3B8", 0.35)

    lyr_cty = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_COUNTIES)
    _style_simple_polygon(lyr_cty, None, 0, "#334155", 0.75)

    lyr_apt = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_PARCELS, layer_name="WaTech_Code13_Apartments")
    lyr_apt.definitionQuery = f"LANDUSE_CD = {config.P3_APT_LANDUSE_CODE}"
    _style_simple_polygon(lyr_apt, "#E11D48", 75, "#9F1239", 0.35)

    # Existing public L2 400 m walkshed buffers -> Cool Blue (consistent with P1 existing coverage)
    lyr_walk = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_L2_BUF400M)
    _style_simple_polygon(lyr_walk, "#3B82F6", 32, "#1D4ED8", 0.65)

    lyr_l2 = ensure_layer_from_gdb(m, gdb_path, config.FC_L2_PUBLIC_WA)
    _style_simple_point(lyr_l2, "circle", 2.8, "#1E3A8A", "#FFFFFF", outline_w=0.35, fill_alpha=92)

    reorder_operational_layers(m, [
        config.FC_L2_PUBLIC_WA,
        config.FC_P3_L2_BUF400M,
        "WaTech_Code13_Apartments",
        config.FC_WA_COUNTIES,
        config.FC_P3_ACS_TRACTS,
    ])
    open_and_zoom_map_view(m, is_current_pro=is_current_pro, camera_center_scale=config.P3_PLATE_CAMERA_2927)

    # Read live P3 county dasymetric & Hamilton allocation metrics from GDB
    p3_county_rows = []
    p3_fc = os.path.join(str(gdb_path), config.FC_P3_COUNTIES_L2)
    if arcpy.Exists(p3_fc):
        with arcpy.da.SearchCursor(
            p3_fc,
            ["County", "MF5_Renter_Tot", "MF5_Renter_Srv", "MF5_Renter_Uns", "Pct_Uns_MF5R", "P3_New_L2_Ports"],
        ) as cur:
            for cty, tot, srv, uns, pct_u, ports in cur:
                p3_county_rows.append({
                    "County": cty or "",
                    "MF5_Renter_Tot": int(tot or 0),
                    "MF5_Renter_Srv": int(srv or 0),
                    "MF5_Renter_Uns": int(uns or 0),
                    "Pct_Uns_MF5R": float(pct_u or 0.0),
                    "P3_New_L2_Ports": int(ports or 0),
                })

    # Compute exact tract-area fallback % from P3_Method_Comparison_39Counties.csv if present
    fallback_pct = 0.77
    comp_csv = config.EXPORTS_DIR / "P3_Method_Comparison_39Counties.csv"
    if comp_csv.exists():
        try:
            with open(comp_csv, "r", encoding="utf-8") as fh:
                fb_sum = 0
                tot_sum = 0
                for row in csv.DictReader(fh):
                    fb_sum += int(float(row.get("A3_FB_Renters") or 0))
                    tot_sum += int(float(row.get("A3_MF5R_Tot") or 0))
                if tot_sum > 0:
                    fallback_pct = round(fb_sum / float(tot_sum) * 100.0, 2)
        except Exception:
            pass

    config.FRAMES_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    p3_chart_out = {}
    if p3_county_rows:
        p3_chart_out = render_p3_methodology_chart(
            county_rows=p3_county_rows,
            fallback_pct=fallback_pct,
            data_year=manifest.requested_data_year,
            standalone_png=str(config.FRAMES_EXPORT_DIR / "Chart_P3_Dasymetric_Allocation.png"),
            standalone_pdf=str(config.FRAMES_EXPORT_DIR / "Chart_P3_Dasymetric_Allocation.pdf"),
            panel_png=str(config.FRAMES_EXPORT_DIR / "Chart_P3_Dasymetric_Allocation_panel.png"),
        )

    res = _export_methodology_plate(
        aprx, m,
        "Plate_Method_P3_DasymetricWalkshed",
        f"Methodology Plate 3: Priority 3 Binary Dasymetric Walkshed Anchoring ({manifest.requested_data_year})",
        "Seattle / Bellevue detail (1:100,000) · 400 m existing public Level 2 walksheds (blue) vs. WaTech DOR Code 13 apartments & ACS B25032 tracts",
        "Key: Neutral polygons = ACS B25032 5+ unit renter tracts | Rose-red footprints = WaTech DOR Code 13 apartments "
        "(excludes Code 14 condos per RCW 64.90.513 & Code 16 hotels) | Blue circles & halos = existing public L2 stations & 400 m walksheds "
        "(consistent with Plate 1); renters anchored proportionally by Code 13 area inside/outside walkshed.",
        "Method_Plate_P3_DasymetricWalkshed",
        is_current_pro=is_current_pro,
        bottom_chart_png=p3_chart_out.get("panel_png"),
        bottom_chart_height=2.04,
        credits_line=manifest.format_plate_credits_line(),
        camera_center_scale=config.P3_PLATE_CAMERA_2927,
    )
    res.update(p3_chart_out)
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


def refresh_p3_method_map(open_plate: bool = True, aprx_path: str = None):
    """
    Quick single-map refresh for Map_Method_P3_DasymetricWalkshed
    (designed for ArcGIS Pro's Python Window without running the full pipeline).
    """
    from src.utils.project_bootstrap import open_layout_view, open_or_bootstrap_project

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)
    res = build_p3_methodology_map(aprx, gdb_path, manifest, is_current_pro=is_current)
    if open_plate and is_current:
        lyts = [l for l in aprx.listLayouts() if l.name == res["layout"]]
        if lyts:
            open_layout_view(lyts[0], is_current_pro=is_current)
    print(f"[ok] Updated '{res['map']}', plate: {res['png']}, chart: {res.get('chart_png')}")
    return None


def build_all_intermediate_frames(aprx, gdb_path: str, manifest: ProvenanceManifest = None, q3_aadt: int = 29000, is_current_pro: bool = False) -> dict:
    """Build and export all three Goal 3 process-oriented methodology map plates."""
    t0 = time.perf_counter()
    print("\n[frames] Building Goal 3 process-oriented intermediate methodology maps...")
    if manifest is None:
        manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)

    out = {
        "p1_plate": build_p1_methodology_map(aprx, gdb_path, manifest, is_current_pro=is_current_pro),
        "p2_plate": build_p2_methodology_map(aprx, gdb_path, manifest, q3_aadt=q3_aadt, is_current_pro=is_current_pro),
        "p3_plate": build_p3_methodology_map(aprx, gdb_path, manifest, is_current_pro=is_current_pro),
    }
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    print(f"  [ok] Exported all 3 methodology plates to {config.FRAMES_EXPORT_DIR} ({time.perf_counter()-t0:.1f}s)")
    return out
