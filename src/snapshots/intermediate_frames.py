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

import os
import time

import arcpy

import config
from src.analysis.p1_network_coverage import compute_new_stations_service_area
from src.cartography.cim_helpers import (
    apply_v2_p1_station_marker_in_place,
    ensure_layer_from_gdb,
    ensure_light_gray_basemap,
    ensure_map,
    make_solid_fill,
    make_solid_stroke,
    mutate_point_marker_in_place,
    rect_polygon,
    reorder_operational_layers,
    set_polygon_symbol_colors,
)
from src.utils.project_bootstrap import open_and_zoom_map_view, safe_save_aprx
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
    sym = lyr.symbology
    sym.updateRenderer("UniqueValueRenderer")
    sym.renderer.fields = ["RT_TYPEA"]
    sym.renderer.useDefaultSymbol = False
    lyr.symbology = sym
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
                              is_current_pro: bool = False):
    """
    Create/refresh a clean 11" x 8.5" landscape plate layout and export 300 DPI PNG + PDF.
    Preserves Plate_MapFrame in-place when updating an existing layout (ArcGIS Pro 3.7 Pitfall #8 safe).
    """
    W, H = 11.0, 8.5
    existing = [l for l in aprx.listLayouts() if l.name == plate_layout_name]
    preserved_mf = None
    if existing:
        lyt = existing[0]
        for el in list(lyt.listElements()):
            if getattr(el, "name", "") == "Plate_MapFrame":
                preserved_mf = el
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

    # Map frame (full WA statewide extent; preserved in-place on re-runs to prevent UI deadlock)
    if preserved_mf is not None:
        mf = preserved_mf
        mf.map = m
    else:
        mf = lyt.createMapFrame(rect_polygon(0.30, 0.92, 10.40, 6.58), m, "Plate_MapFrame")
        xmin, ymin, xmax, ymax = config.WA_EXTENT_2927
        dx, dy = (xmax - xmin) * 0.06, (ymax - ymin) * 0.06
        ext = arcpy.Extent(xmin - dx, ymin - dy, xmax + dx, ymax + dy)
        ext.spatialReference = m.spatialReference
        mf.camera.setExtent(ext)
        mf_cim = mf.getDefinition(config.CIM_VERSION)
        frame = getattr(mf_cim, "graphicFrame", None)
        if frame is not None and getattr(frame, "borderSymbol", None) is not None:
            frame.borderSymbol.symbol.symbolLayers = [make_solid_stroke(config.C_MAP_BORDER, 0.8)]
            mf.setDefinition(mf_cim)

    # Bottom methodology legend / explanation strip
    _add_rect("Plate_Footer", 0.30, 0.28, 10.40, 0.54, config.C_CARD_BG, config.C_BORDER, 0.65)
    _add_txt("Plate_Caption", 0.44, 0.32, 10.12, 0.46, caption, 8.0, "Regular", config.C_BODY)

    config.FRAMES_EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    png_path = str(config.FRAMES_EXPORT_DIR / f"{base_filename}.png")
    pdf_path = str(config.FRAMES_EXPORT_DIR / f"{base_filename}.pdf")
    lyt.exportToPNG(png_path, resolution=300)
    lyt.exportToPDF(pdf_path, resolution=300, image_quality="BEST", embed_fonts=True)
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
    sym = lyr_gaps.symbology
    sym.updateRenderer("UniqueValueRenderer")
    sym.renderer.fields = ["RT_TYPEA"]
    sym.renderer.useDefaultSymbol = False
    lyr_gaps.symbology = sym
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
    sym_s = lyr_sites.symbology
    sym_s.updateRenderer("UniqueValueRenderer")
    sym_s.renderer.fields = ["New_Ports"]
    sym_s.renderer.useDefaultSymbol = False
    lyr_sites.symbology = sym_s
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
    )
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


def refresh_p1_method_map(
    recompute_new_sa: bool = True,
    rebuild_p1: bool = False,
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
    from src.utils.project_bootstrap import open_or_bootstrap_project

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)
    if rebuild_p1:
        ingest_pnw_roads(gdb_path, manifest.requested_data_year, manifest, offline=True)
        run_p1_network_coverage(gdb_path)
        recompute_new_sa = False  # already solved inside run_p1_network_coverage

    res = build_p1_methodology_map(
        aprx, gdb_path, manifest, is_current_pro=is_current, recompute_new_sa=recompute_new_sa
    )
    print(f"[ok] Updated '{res['map']}' and exported plate: {res['png']}")
    return None


def build_p2_methodology_map(aprx, gdb_path: str, manifest: ProvenanceManifest, q3_aadt: int, is_current_pro: bool = False) -> dict:
    """Map_Method_P2_CongestionAADT: 1-mi clusters matched to closest WSDOT mainline AADT sensors."""
    m = ensure_map(aprx, config.MAP_METHOD_P2)
    ensure_light_gray_basemap(m, transparency=45)

    lyr_cty = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_COUNTIES)
    _style_simple_polygon(lyr_cty, None, 0, "#94A3B8", 0.65)

    lyr_hwy = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_SR_ACTIVE)
    _style_muted_highways(lyr_hwy)

    # Split WSDOT mainline AADT visually into below-Q3 (muted gray) vs >=Q3 (vivid crimson)
    lyr_aadt_lo = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_AADT_MAINLINE, layer_name="AADT_Mainline_BelowQ3")
    lyr_aadt_lo.definitionQuery = f"AADT < {int(q3_aadt)}"
    _style_simple_point(lyr_aadt_lo, "circle", 2.6, "#94A3B8", "#FFFFFF", outline_w=0.25, fill_alpha=70)

    lyr_aadt_hi = ensure_layer_from_gdb(m, gdb_path, config.FC_WSDOT_AADT_MAINLINE, layer_name="AADT_Mainline_Q3Plus")
    lyr_aadt_hi.definitionQuery = f"AADT >= {int(q3_aadt)}"
    _style_simple_point(lyr_aadt_hi, "circle", 4.2, "#DC2626", "#7F1D1D", outline_w=0.35, fill_alpha=85)

    lyr_cpoly = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_CLUSTERS_POLY)
    _style_simple_polygon(lyr_cpoly, "#F97316", 20, "#C2410C", 0.65)

    lyr_links = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_SENSOR_LINKS)
    sym_l = lyr_links.symbology
    sym_l.updateRenderer("UniqueValueRenderer")
    sym_l.renderer.fields = ["Match_Type"]
    sym_l.renderer.useDefaultSymbol = False
    lyr_links.symbology = sym_l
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
    _style_simple_point(lyr_inelig, "circle", 4.2, "#64748B", "#FFFFFF", outline_w=0.50, fill_alpha=85)

    lyr_elig = ensure_layer_from_gdb(m, gdb_path, config.FC_P2_UPGRADES_Q3)
    sym_e = lyr_elig.symbology
    sym_e.updateRenderer("UniqueValueRenderer")
    sym_e.renderer.fields = ["Upgrade_Ports"]
    sym_e.renderer.useDefaultSymbol = False
    lyr_elig.symbology = sym_e
    spec_by_val = {str(up): (hx, sz, sh) for up, _lbl, hx, sz, sh in config.P2_SPECS}
    cim_e = lyr_elig.getDefinition(config.CIM_VERSION)
    cim_e.blendingMode = "Alpha"
    for grp in (cim_e.renderer.groups or []):
        for uvc in (grp.classes or []):
            val = str(uvc.values[0].fieldValues[0]).strip() if uvc.values else ""
            if val in spec_by_val:
                hx, sz, sh = spec_by_val[val]
                mutate_point_marker_in_place(uvc.symbol.symbol, sh, sz, hx, config.P2_OUTLINE_HEX, config.P2_OUTLINE_WIDTH)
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
    open_and_zoom_map_view(m, is_current_pro=is_current_pro)

    res = _export_methodology_plate(
        aprx, m,
        "Plate_Method_P2_CongestionAADT",
        f"Methodology Plate 2: Priority 2 Highway Cluster & Mainline AADT Sensor Matching ({manifest.requested_data_year})",
        f"1-mi dissolved DCFC clusters joined to WSDOT mainline AADT sensors (1.5-mi max AADT + closest-sensor fallback; Statewide Q3 = {q3_aadt:,})",
        "Key: Red dots = mainline AADT sensors >= Q3 threshold (gray dots < Q3) | Orange halos = 1-mi DCFC cluster footprints | "
        "Blue lines = direct <=1.5-mi sensor links (purple dashed = closest-sensor fallback) | "
        "Vermilion-to-Gold shapes = eligible small (<=4 port) high-AADT bottlenecks upgraded to 8 ports; slate dots = ineligible clusters.",
        "Method_Plate_P2_CongestionAADT",
        is_current_pro=is_current_pro,
    )
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


def build_p3_methodology_map(aprx, gdb_path: str, manifest: ProvenanceManifest, is_current_pro: bool = False) -> dict:
    """Map_Method_P3_DasymetricWalkshed: 400 m public L2 walksheds vs. Code 13 apartments & ACS tracts."""
    m = ensure_map(aprx, config.MAP_METHOD_P3)
    ensure_light_gray_basemap(m, transparency=45)

    lyr_tracts = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_ACS_TRACTS)
    _style_simple_polygon(lyr_tracts, "#DBEAFE", 28, "#64748B", 0.35)

    lyr_cty = ensure_layer_from_gdb(m, gdb_path, config.FC_WA_COUNTIES)
    _style_simple_polygon(lyr_cty, None, 0, "#334155", 0.75)

    lyr_apt = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_PARCELS, layer_name="WaTech_Code13_Apartments")
    lyr_apt.definitionQuery = f"LANDUSE_CD = {config.P3_APT_LANDUSE_CODE}"
    _style_simple_polygon(lyr_apt, "#E11D48", 75, "#9F1239", 0.35)

    lyr_walk = ensure_layer_from_gdb(m, gdb_path, config.FC_P3_L2_BUF400M)
    _style_simple_polygon(lyr_walk, "#14B8A6", 35, "#0F766E", 0.50)

    lyr_l2 = ensure_layer_from_gdb(m, gdb_path, config.FC_L2_PUBLIC_WA)
    _style_simple_point(lyr_l2, "circle", 2.8, "#0F766E", "#FFFFFF", outline_w=0.30, fill_alpha=90)

    reorder_operational_layers(m, [
        config.FC_L2_PUBLIC_WA,
        config.FC_P3_L2_BUF400M,
        "WaTech_Code13_Apartments",
        config.FC_WA_COUNTIES,
        config.FC_P3_ACS_TRACTS,
    ])
    open_and_zoom_map_view(m, is_current_pro=is_current_pro)

    res = _export_methodology_plate(
        aprx, m,
        "Plate_Method_P3_DasymetricWalkshed",
        f"Methodology Plate 3: Priority 3 Binary Dasymetric Walkshed Anchoring ({manifest.requested_data_year})",
        "400 m (~5-min walk) dissolved public Level 2 walksheds intersected with WaTech DOR Code 13 apartment footprints & ACS B25032 tracts",
        "Key: Pale blue polygons = ACS B25032 5+ unit renter Census tracts | Rose-red footprints = WaTech DOR Code 13 apartment parcels "
        "(excludes Code 14 condos per RCW 64.90.513 & Code 16 hotels) | Teal circles/halos = unrestricted public L2 stations & 400 m walksheds. "
        "Renters inside each tract are anchored proportionally to Code 13 apartment area inside vs. outside the 400 m walkshed.",
        "Method_Plate_P3_DasymetricWalkshed",
        is_current_pro=is_current_pro,
    )
    safe_save_aprx(aprx, is_current_pro=is_current_pro)
    return res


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
