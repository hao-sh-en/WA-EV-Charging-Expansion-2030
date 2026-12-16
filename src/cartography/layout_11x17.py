# -*- coding: utf-8 -*-
"""
layout_11x17.py — Strictly read-only 11" x 17" (Tabloid Landscape) Executive
Layout builder and 300 DPI PDF exporter.

Fixes all V1 layout polish items:
  - Zero [OVERFLOW!] in Z5_Caveats_Body (8.5 pt Segoe UI, tightened copy)
  - Synced Option B Crimson-Berry (#A61C58) & 'Congestion Relief' naming
  - Dynamic DATA_YEAR + automatic prior-year/archive fallback notes from ProvenanceManifest
  - Clean scale bar divisions (no colliding numbers)
  - No inset map; preserves MapFrame/NorthArrow/ScaleBar when updating an open layout
"""

import os
import time

import arcpy

import config
from src.cartography.cim_helpers import (
    line_polyline,
    make_solid_fill,
    make_solid_stroke,
    rect_polygon,
)
from src.cartography.symbology_and_legend import (
    read_live_allocation_stats,
    render_legend_png_headless,
)
from src.utils.project_bootstrap import open_layout_view, safe_save_aprx
from src.utils.provenance import ProvenanceManifest


PRESERVED_MAP_ELEMENTS = {"Z2_Main_Map_Frame", "Z2_North_Arrow", "Z2_Scale_Bar"}


def _style_rect(el, fill_hex=None, outline_hex=None, outline_width=0.75, fill_alpha=100):
    cim = el.getDefinition(config.CIM_VERSION)
    layers = []
    if outline_hex and outline_width > 0:
        layers.append(make_solid_stroke(outline_hex, outline_width))
    if fill_hex is not None:
        layers.append(make_solid_fill(fill_hex, fill_alpha))
    cim.graphic.symbol.symbol.symbolLayers = layers
    el.setDefinition(cim)


def _style_line(el, stroke_hex, width_pt=0.75):
    cim = el.getDefinition(config.CIM_VERSION)
    cim.graphic.symbol.symbol.symbolLayers = [make_solid_stroke(stroke_hex, width_pt)]
    el.setDefinition(cim)


def _style_text(el, text_hex=config.C_INK, h_align="Left", v_align="Top", line_spacing=None):
    try:
        cim = el.getDefinition(config.CIM_VERSION)
        ts = cim.graphic.symbol.symbol
        if getattr(ts, "symbol", None) is not None:
            ts.symbol.symbolLayers = [make_solid_fill(text_hex, 100)]
        ts.horizontalAlignment = h_align
        ts.verticalAlignment = v_align
        if hasattr(ts, "haloSize"):
            ts.haloSize = 0.0
        if hasattr(ts, "haloSymbol"):
            ts.haloSymbol = None
        if line_spacing is not None and hasattr(ts, "lineGap"):
            ts.lineGap = float(line_spacing)
        el.setDefinition(cim)
    except Exception as exc:
        print(f"  [note] Text CIM styling skipped for '{el.name}': {exc}")


def _add_rect(aprx, lyt, name, x, y, w, h, fill_hex=None, outline_hex=None, outline_width=0.75):
    el = aprx.createGraphicElement(lyt, rect_polygon(x, y, w, h), name=name)
    _style_rect(el, fill_hex=fill_hex, outline_hex=outline_hex, outline_width=outline_width)
    return el


def _add_line(aprx, lyt, name, x1, y1, x2, y2, stroke_hex=config.C_BORDER, width_pt=0.75):
    el = aprx.createGraphicElement(lyt, line_polyline(x1, y1, x2, y2), name=name)
    _style_line(el, stroke_hex=stroke_hex, width_pt=width_pt)
    return el


def _add_text(aprx, lyt, name, x, y, w, h, text, size_pt=9.0, font_style="Regular",
              text_hex=config.C_BODY, h_align="Left", v_align="Top", line_spacing=None):
    el = aprx.createTextElement(
        lyt, rect_polygon(x, y, w, h), "POLYGON", text,
        size_pt, config.FONT_FAMILY, font_style, name=name,
    )
    _style_text(el, text_hex=text_hex, h_align=h_align, v_align=v_align, line_spacing=line_spacing)
    return el


def build_executive_layout_11x17(
    aprx,
    gdb_path: str,
    manifest: ProvenanceManifest = None,
    q3_aadt: int = None,
    rebuild_map_frame: bool = False,
    export_pdf: bool = True,
    is_current_pro: bool = False,
) -> dict:
    """Build or update WA_EV_Expansion_2030_11x17 (no inset), open live in Pro UI, and export 300 DPI PDF."""
    t0 = time.perf_counter()
    # Hard safeguard (Pitfall #8): never delete/recreate an existing MapFrame inside an interactive Pro session
    if is_current_pro and rebuild_map_frame:
        print("  [guard] Ignoring rebuild_map_frame=True inside live ArcGIS Pro session (Pitfall #8 safety).")
        rebuild_map_frame = False
    print(f"\n[layout] Building 11\" x 17\" Executive Layout '{config.LAYOUT_EXECUTIVE}'...", flush=True)

    maps = [m for m in aprx.listMaps() if m.name == config.MAP_EXECUTIVE]
    if not maps:
        raise RuntimeError(f"Map '{config.MAP_EXECUTIVE}' not found; run symbology first.")
    target_map = maps[0]

    if manifest is None:
        manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)

    print("  [layout 1/5] Reading live allocation statistics from GDB...", flush=True)
    stats = read_live_allocation_stats(gdb_path, manifest=manifest, q3_aadt=q3_aadt)
    p1_ports = stats["p1_isus_ports"] + stats["p1_sr_ports"]
    p1_sites = stats["p1_isus_sites"] + stats["p1_sr_sites"]
    p2_ports = sum(r[1] for r in stats["p2_rows"])
    p2_clusters = sum(r[2] for r in stats["p2_rows"])
    p3_ports = stats["p3_total_ports"]
    tot_ports = p1_ports + p2_ports + p3_ports
    dcfc_ports = p1_ports + p2_ports
    dcfc_pct = (dcfc_ports / float(max(1, tot_ports))) * 100.0
    l2_pct = (p3_ports / float(max(1, tot_ports))) * 100.0
    pct_exp = (tot_ports / float(stats["baseline_ports"]) * 100.0) if stats["baseline_ports"] else 10.0
    q3_val = stats["q3_aadt"]
    aadt_rec = manifest.sources.get("wsdot_aadt")
    aadt_yr = aadt_rec.actual_year if aadt_rec else manifest.requested_data_year

    # Ensure legend PNG is fresh
    legend_png = str(config.LEGEND_PNG_PATH)
    if not os.path.isfile(legend_png):
        render_legend_png_headless(legend_png, stats)

    # Idempotent layout preparation (Pitfall #8: keep MapFrame by default)
    existing = [l for l in aprx.listLayouts() if l.name == config.LAYOUT_EXECUTIVE]
    preserved = set()
    if existing:
        lyt = existing[0]
        if abs(float(lyt.pageWidth) - config.PAGE_W) > 1e-3 or abs(float(lyt.pageHeight) - config.PAGE_H) > 1e-3:
            lyt.changePageSize(config.PAGE_W, config.PAGE_H, False)
        for el in list(lyt.listElements()):
            ename = getattr(el, "name", "")
            if (not rebuild_map_frame) and (ename in PRESERVED_MAP_ELEMENTS):
                preserved.add(ename)
                continue
            try:
                lyt.deleteElement(el)
            except Exception:
                pass
    else:
        lyt = aprx.createLayout(config.PAGE_W, config.PAGE_H, "INCH", config.LAYOUT_EXECUTIVE)

    # Zone 1: Map-Aligned Header Banner
    x, y, w, h = config.Z_HDR
    _add_rect(aprx, lyt, "Z1_Header_Card", x, y, w, h, fill_hex=config.C_CARD_BG, outline_hex=config.C_BORDER, outline_width=0.75)
    _add_rect(aprx, lyt, "Z1_Header_Accent", x, y, 0.10, h, fill_hex=config.C_HDR_ACCENT, outline_hex=None, outline_width=0)
    _add_text(
        aprx, lyt, "Z1_Title_Text", x + 0.22, y + 0.42, 10.35, 0.36,
        f"2030 Washington EV Charging Network Expansion: +{tot_ports:,} New Public Ports (+{pct_exp:.0f}%)",
        size_pt=17.5, font_style="Bold", text_hex=config.C_INK,
    )
    _add_text(
        aprx, lyt, "Z1_Subtitle_Text", x + 0.22, y + 0.08, 10.35, 0.30,
        f"WSDOT Capital-Allocation Briefing for the WA Governor ({manifest.requested_data_year} Baseline) · "
        "Corridor Coverage, Highway Congestion Relief & Multifamily Level 2 Access",
        size_pt=10.5, font_style="Regular", text_hex=config.C_MUTED,
    )

    # Zone 2: Main Statewide Map Frame (NO inset map)
    print("  [layout 2/5] Configuring map frame & cards...", flush=True)
    mx, my, mw, mh = config.Z_MAP
    if "Z2_Main_Map_Frame" in preserved:
        mf = [e for e in lyt.listElements("MAPFRAME_ELEMENT") if e.name == "Z2_Main_Map_Frame"][0]
        # Pitfall #8: never re-bind mf.map when already pointed at target_map (can deadlock an open Layout tab)
        if getattr(mf, "map", None) is None or getattr(mf.map, "name", None) != target_map.name:
            mf.map = target_map
    else:
        mf = lyt.createMapFrame(rect_polygon(mx, my, mw, mh), target_map, "Z2_Main_Map_Frame")
        xmin, ymin, xmax, ymax = config.WA_EXTENT_2927
        dx, dy = (xmax - xmin) * 0.05, (ymax - ymin) * 0.05
        ext = arcpy.Extent(xmin - dx, ymin - dy, xmax + dx, ymax + dy)
        ext.spatialReference = target_map.spatialReference
        mf.camera.setExtent(ext)
        mf.camera.scale = config.INITIAL_MAP_SCALE

        mf_cim = mf.getDefinition(config.CIM_VERSION)
        frame = getattr(mf_cim, "graphicFrame", None)
        if frame is not None and getattr(frame, "borderSymbol", None) is not None:
            frame.borderSymbol.symbol.symbolLayers = [make_solid_stroke(config.C_MAP_BORDER, 0.85)]
            mf.setDefinition(mf_cim)

        # Pitfall #8: avoid aprx.listStyleItems() if a Layout view is currently active in Pro GUI
        active_is_layout = False
        if is_current_pro:
            try:
                av = getattr(aprx, "activeView", None)
                active_is_layout = (av is not None and getattr(av, "map", None) is None)
            except Exception:
                active_is_layout = False

        if active_is_layout:
            print("  [guard] Skipping listStyleItems (North Arrow/Scale Bar) while a Layout tab is active (Pitfall #8).", flush=True)
        else:
            if "Z2_North_Arrow" not in preserved:
                try:
                    na_items = aprx.listStyleItems("ArcGIS 2D", "NORTH_ARROW", "ArcGIS North 1") or aprx.listStyleItems("ArcGIS 2D", "NORTH_ARROW")
                    if na_items:
                        na = lyt.createMapSurroundElement(arcpy.Point(mx + 0.35, my + 0.62), "NORTH_ARROW", mf, na_items[0], "Z2_North_Arrow")
                        na.elementHeight = 0.42
                except Exception as exc:
                    print(f"  [note] North Arrow skipped: {exc}")

            if "Z2_Scale_Bar" not in preserved:
                try:
                    sb_items = aprx.listStyleItems("ArcGIS 2D", "SCALE_BAR", "Alternating Scale Bar 1") or aprx.listStyleItems("ArcGIS 2D", "SCALE_BAR")
                    if sb_items:
                        sb = lyt.createMapSurroundElement(arcpy.Point(mx + 0.72, my + 0.36), "SCALE_BAR", mf, sb_items[0], "Z2_Scale_Bar")
                        sb.elementWidth = 2.25
                        try:
                            sb_cim = sb.getDefinition(config.CIM_VERSION)
                            sb_cim.divisions = 2
                            sb_cim.subdivisions = 2
                            sb_cim.division = 25.0
                            sb.setDefinition(sb_cim)
                        except Exception:
                            pass
                except Exception as exc:
                    print(f"  [note] Scale Bar skipped: {exc}")

    # Zone 3: Operational Definition of "Underserved" + Dynamic Provenance Credits
    bx, by, bw, bh = config.Z_BL
    _add_rect(aprx, lyt, "Z3_Underserved_Card", bx, by, bw, bh, fill_hex=config.C_CARD_BG, outline_hex=config.C_BORDER, outline_width=0.75)

    cols = [
        (
            "P1", config.C_P1,
            f"Priority 1 · Corridor Coverage ({p1_ports:,} Ports)",
            f"Active WSDOT State Routes >{config.P1_PRIMARY_DRIVE_MI:.0f} driving mi from any open-to-all DCFC "
            f"(Network Analyst Service Area, incl. OR/ID/BC & open Tesla). Sited at 4/site on IS/US & 2/site on SR ({p1_sites} sites).",
        ),
        (
            "P2", config.C_P2,
            f"Priority 2 · Congestion Relief ({p2_ports:,} Ports)",
            f"1-mi highway DCFC clusters (non-Tesla + open Tesla) with ≤{config.P2_ELIGIBLE_MAX_PORTS} existing ports "
            f"and {aadt_yr} mainline AADT ≥{q3_val:,} (Statewide Q3), upgraded to {config.P2_TARGET_UPGRADE_PORTS}-port hubs ({p2_clusters} clusters).",
        ),
        (
            "P3", config.C_P3,
            f"Priority 3 · Multifamily L2 Access ({p3_ports:,} Ports)",
            "ACS B25032 5+ unit renter households >400 m (~5-min walk) from public L2, anchored to WaTech "
            "DOR Code 13 apartment footprints. Remaining ports allocated proportionally via Hamilton method.",
        ),
    ]

    pad_x, col_gap = 0.16, 0.16
    col_w = (bw - 2 * pad_x - 2 * col_gap) / 3.0
    col_y, col_h = by + 0.44, 0.94

    _add_text(
        aprx, lyt, "Z3_Section_Header", bx + pad_x, by + bh - 0.28, bw - 2 * pad_x, 0.20,
        'OPERATIONAL DEFINITION OF "UNDERSERVED" ACROSS THE THREE PRIORITY TIERS',
        size_pt=9.5, font_style="Bold", text_hex=config.C_INK,
    )
    for idx, (tag, col_hex, heading, body) in enumerate(cols):
        cx = bx + pad_x + idx * (col_w + col_gap)
        _add_rect(aprx, lyt, f"Z3_Accent_{tag}", cx, col_y, 0.055, col_h, fill_hex=col_hex, outline_hex=None, outline_width=0)
        _add_text(aprx, lyt, f"Z3_Head_{tag}", cx + 0.11, col_y + col_h - 0.19, col_w - 0.12, 0.19,
                  heading, size_pt=9.0, font_style="Bold", text_hex=col_hex)
        _add_text(aprx, lyt, f"Z3_Body_{tag}", cx + 0.11, col_y, col_w - 0.12, col_h - 0.20,
                  body, size_pt=8.2, font_style="Regular", text_hex=config.C_BODY)

    _add_line(aprx, lyt, "Z3_Credits_Divider", bx + pad_x, by + 0.37, bx + bw - pad_x, by + 0.37, stroke_hex=config.C_BORDER, width_pt=0.65)
    _add_text(
        aprx, lyt, "Z3_Sources_Credits", bx + pad_x, by + 0.02, bw - 2 * pad_x, 0.33,
        manifest.format_sources_strip(),
        size_pt=8.0, font_style="Regular", text_hex=config.C_MUTED,
    )

    # Zone 4: Integrated Budget Stack & Map Legend Picture
    lx, ly, lw, lh = config.Z_LEG
    pic = aprx.createPictureElement(lyt, rect_polygon(lx, ly, lw, lh), legend_png, name="Z4_Integrated_Budget_Legend", lock_aspect_ratio=True)
    try:
        pic.setAnchor("BOTTOM_LEFT_CORNER")
        pic.elementPositionX = lx
        pic.elementPositionY = ly
        pic.elementWidth = lw
        pic.elementHeight = lh
    except Exception:
        pass

    # Zone 5: Executive Caveats & Implementation Notes (8.0–8.5 pt, zero [OVERFLOW!])
    cx, cy, cw, ch = config.Z_BR
    _add_rect(aprx, lyt, "Z5_Caveats_Card", cx, cy, cw, ch, fill_hex=config.C_CAVEAT_BG, outline_hex=config.C_P2, outline_width=0.90)
    _add_rect(aprx, lyt, "Z5_Caveats_Accent", cx, cy + ch - 0.055, cw, 0.055, fill_hex=config.C_P2, outline_hex=None, outline_width=0)
    pad = 0.14
    _add_text(
        aprx, lyt, "Z5_Caveats_Header", cx + pad, cy + ch - 0.30, cw - 2 * pad, 0.20,
        "EXECUTIVE CAVEATS & IMPLEMENTATION NOTES",
        size_pt=9.5, font_style="Bold", text_hex=config.C_INK,
    )

    caveats_body = (
        f"• Road-Network Siting & Utility Grid: Priority 1 uses local Network Analyst {config.P1_PRIMARY_DRIVE_MI:.0f}-mi driving "
        "Service Areas and Minimize-Facilities siting (15-mi ring saved for comparison); exact interchange buildout still requires utility transformer screening.\n"
        f"• Ports ≠ Dollars: DC Fast stalls (Priority 1 + 2 = {dcfc_ports:,} ports, {dcfc_pct:.1f}%) carry substantially higher "
        f"civil and electrical costs per port than Level 2 grants (Priority 3 = {p3_ports:,} ports, {l2_pct:.1f}%).\n"
        "• Public Access & Statutory Scope: Excludes private, dealership, and non-open Tesla sites; excludes condos "
        "(DOR Code 14, RCW 64.90.513) and hotels (Code 16, rural resort parcel-area bias).\n"
        "• Funding Coordination & Rural Note: Coordinate awards with WSDOT NEVI and WA Commerce WAEVCP. "
        f"{stats['p3_zero_counties']} low-renter rural counties receive 0 Priority 3 L2 ports ({stats['p3_zero_uns_pct']:.2f}% of unserved renters) "
        "and are served via Priority 1 corridor grants.\n"
        + manifest.format_fallback_caveat()
    )
    _add_text(
        aprx, lyt, "Z5_Caveats_Body", cx + pad, cy + 0.08, cw - 2 * pad, ch - 0.40,
        caveats_body, size_pt=8.0, font_style="Regular", text_hex=config.C_BODY, line_spacing=0.8,
    )

    print("  [layout 3/5] Saving project & exporting 300 DPI PDF...", flush=True)
    safe_save_aprx(aprx, is_current_pro=is_current_pro)

    # Export PDF BEFORE opening/activating the Layout view in Pro UI so exportToPDF
    # does not contend with the live UI redraw thread on the same Layout tab.
    pdf_out = None
    if export_pdf:
        config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
        pdf_out = str(config.EXECUTIVE_PDF_PATH)
        lyt.exportToPDF(pdf_out, resolution=300, image_quality="BEST", embed_fonts=True)
        print(f"  [layout 4/5] Exported 300 DPI executive PDF: {pdf_out} ({time.perf_counter()-t0:.1f}s)", flush=True)

    print("  [layout 5/5] Opening layout tab in ArcGIS Pro...", flush=True)
    open_layout_view(lyt, is_current_pro=is_current_pro)

    return {"layout_name": lyt.name, "pdf_path": pdf_out, "stats": stats}


def refresh_executive_layout(export_pdf: bool = True, aprx_path: str = None):
    """Quick single-step refresh for WA_EV_Expansion_2030_11x17 inside ArcGIS Pro's Python Window."""
    from src.utils.project_bootstrap import open_or_bootstrap_project

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    manifest = ProvenanceManifest.load_json() or ProvenanceManifest(requested_data_year=config.DEFAULT_DATA_YEAR)
    res = build_executive_layout_11x17(
        aprx, gdb_path, manifest=manifest, rebuild_map_frame=False, export_pdf=export_pdf, is_current_pro=is_current
    )
    print(f"[ok] Updated layout '{res['layout_name']}' -> {res['pdf_path']}")
    return None
