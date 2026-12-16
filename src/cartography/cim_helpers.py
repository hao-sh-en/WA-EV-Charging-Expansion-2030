# -*- coding: utf-8 -*-
"""
cim_helpers.py — Shared ArcGIS Pro 3.7.3 CIM V3 utilities.

Strictly enforces all hard-won ArcGIS Pro 3.7.3 safeguards:
  - blendingMode is ALWAYS "Alpha" (never "Normal")
  - Never constructs bare CIMLabelClass or bare CIMVectorMarker from scratch
  - Replaces circle curveRings with clockwise rings on existing CIMVectorMarker
  - Never calls moveLayer() on basemap layers
  - Matches top-level parent names (longName.split("\\")[0]) for visibility sync
"""

import math
import os

import arcpy

import config


def cim_new(class_name: str):
    return arcpy.cim.CreateCIMObjectFromClassName(class_name, config.CIM_VERSION)


def make_rgb(hex_color: str, alpha: float = 100.0):
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    col = cim_new("CIMRGBColor")
    col.values = [r, g, b, float(alpha)]
    return col


def make_solid_fill(hex_color: str, alpha: float = 100.0, effects=None):
    fill = cim_new("CIMSolidFill")
    fill.enable = True
    fill.color = make_rgb(hex_color, alpha)
    if effects:
        fill.effects = list(effects)
    return fill


def make_solid_stroke(hex_color: str, width_pt: float, alpha: float = 100.0, cap="Round", join="Round", dash_template=None):
    stroke = cim_new("CIMSolidStroke")
    stroke.enable = True
    stroke.color = make_rgb(hex_color, alpha)
    stroke.width = float(width_pt)
    stroke.capStyle = cap
    stroke.joinStyle = join
    if dash_template:
        dash = cim_new("CIMGeometricEffectDashes")
        dash.dashTemplate = [float(x) for x in dash_template]
        dash.lineDashEnding = "HalfPattern"
        stroke.effects = [dash]
    return stroke


def set_polygon_symbol_colors(poly_sym, fill_hex, outline_hex=None, outline_width=0.8,
                              fill_alpha=100, outline_alpha=100, dash_template=None):
    layers = []
    if outline_hex and outline_width and outline_width > 0:
        layers.append(make_solid_stroke(outline_hex, outline_width, outline_alpha, dash_template=dash_template))
    if fill_hex is not None:
        layers.append(make_solid_fill(fill_hex, fill_alpha))
    poly_sym.symbolLayers = layers


def make_square_ring(half_side=5.0):
    h = float(half_side)
    return [[-h, h], [h, h], [h, -h], [-h, -h], [-h, h]]


def make_regular_polygon_ring(n_sides, radius=5.0, start_deg=90.0):
    pts = []
    step = 360.0 / float(n_sides)
    for i in range(n_sides):
        ang = math.radians(start_deg - i * step)
        pts.append([round(radius * math.cos(ang), 4), round(radius * math.sin(ang), 4)])
    pts.append(pts[0])
    return pts


def make_star_ring(n_points=7, outer_r=5.0, inner_ratio=0.50, start_deg=90.0):
    pts = []
    inner_r = outer_r * float(inner_ratio)
    step = 360.0 / float(2 * n_points)
    for i in range(2 * n_points):
        r = outer_r if (i % 2 == 0) else inner_r
        ang = math.radians(start_deg - i * step)
        pts.append([round(r * math.cos(ang), 4), round(r * math.sin(ang), 4)])
    pts.append(pts[0])
    return pts


def make_cross_ring(half_len=5.0, arm_ratio=0.34):
    h = float(half_len)
    t = round(h * float(arm_ratio), 4)
    return [
        [-t, h], [t, h], [t, t],
        [h, t], [h, -t], [t, -t],
        [t, -h], [-t, -h], [-t, -t],
        [-h, -t], [-h, t], [-t, t],
        [-t, h],
    ]


def get_shape_ring(shape_key: str):
    if shape_key == "square":
        return make_square_ring(5.0)
    if shape_key == "pentagon":
        return make_regular_polygon_ring(5, radius=5.0, start_deg=90.0)
    if shape_key == "hexagon":
        return make_regular_polygon_ring(6, radius=5.0, start_deg=90.0)
    if shape_key == "star7":
        return make_star_ring(7, outer_r=5.0, inner_ratio=0.50, start_deg=90.0)
    if shape_key == "diamond":
        return make_regular_polygon_ring(4, radius=5.0, start_deg=90.0)
    if shape_key == "cross":
        return make_cross_ring(5.0, arm_ratio=0.34)
    if shape_key == "circle":
        return make_regular_polygon_ring(24, radius=5.0, start_deg=90.0)
    raise ValueError(f"Unknown shape_key: {shape_key}")


def set_marker_frame_and_ring(vm, mg, ring):
    cur_frame = getattr(vm, "frame", None)
    cur_geom = getattr(mg, "geometry", None)

    if isinstance(cur_frame, dict) or cur_frame is None:
        vm.frame = {"xmin": -5.0, "ymin": -5.0, "xmax": 5.0, "ymax": 5.0}
    elif hasattr(cur_frame, "xmin") and hasattr(cur_frame, "xmax"):
        cur_frame.xmin = -5.0
        cur_frame.ymin = -5.0
        cur_frame.xmax = 5.0
        cur_frame.ymax = 5.0
    elif hasattr(cur_frame, "XMin") and hasattr(cur_frame, "XMax"):
        vm.frame = arcpy.Extent(-5.0, -5.0, 5.0, 5.0)
    else:
        vm.frame = {"xmin": -5.0, "ymin": -5.0, "xmax": 5.0, "ymax": 5.0}

    if isinstance(cur_geom, dict) or cur_geom is None:
        new_geom = {"rings": [ring]}
        if isinstance(cur_geom, dict) and "spatialReference" in cur_geom:
            new_geom["spatialReference"] = cur_geom["spatialReference"]
        mg.geometry = new_geom
    elif hasattr(cur_geom, "rings"):
        if hasattr(cur_geom, "curveRings"):
            try:
                cur_geom.curveRings = None
            except Exception:
                pass
        cur_geom.rings = [ring]
    else:
        arr = arcpy.Array([arcpy.Point(x, y) for x, y in ring])
        mg.geometry = arcpy.Polygon(arr)


def mutate_point_marker_in_place(pt_sym, shape_key: str, size_pt: float, fill_hex: str,
                                 outline_hex: str, outline_width: float = 0.70, fill_alpha: float = 100.0):
    """Mutate an existing CIMVectorMarker in-place (never constructs bare markers)."""
    vm = None
    for sl in (getattr(pt_sym, "symbolLayers", None) or []):
        if type(sl).__name__ == "CIMVectorMarker":
            vm = sl
            break
    if vm is None:
        raise RuntimeError("No CIMVectorMarker found on target point symbol.")

    vm.enable = True
    vm.size = float(size_pt)
    vm.respectFrame = True
    vm.scaleSymbolsProportionally = True
    vm.colorLocked = False
    mg = vm.markerGraphics[0]
    set_polygon_symbol_colors(
        mg.symbol,
        fill_hex=fill_hex,
        outline_hex=outline_hex,
        outline_width=outline_width,
        fill_alpha=fill_alpha,
    )
    set_marker_frame_and_ring(vm, mg, get_shape_ring(shape_key))


def apply_v2_p1_station_marker_in_place(pt_sym, ports_per_site=4):
    """Mutate a point symbol into Two-Tone Moss/Teal V2 P1 station marker."""
    is_4port = int(ports_per_site) >= 4
    shape_key = "diamond" if is_4port else "cross"
    size_pt = config.P1_SITE_4P_SIZE if is_4port else config.P1_SITE_2P_SIZE
    fill_hex = config.P1_SITE_4P_HEX if is_4port else config.P1_SITE_2P_HEX
    mutate_point_marker_in_place(
        pt_sym,
        shape_key=shape_key,
        size_pt=size_pt,
        fill_hex=fill_hex,
        outline_hex=config.P1_SITE_OUTLINE_HEX,
        outline_width=config.P1_SITE_OUTLINE_WIDTH,
    )


def ensure_unique_value_renderer(lyr, field_name: str):
    """
    Safely (re)build a schema-complete UniqueValueRenderer on `field_name`.

    In ArcGIS Pro 3.7.3, calling sym.updateRenderer('UniqueValueRenderer') on a
    layer that ALREADY has a CIM-mutated UniqueValueRenderer causes
    `NameError: The attribute 'fields' is not supported on this instance of UniqueValueRenderer`.
    Transitioning cleanly through SimpleRenderer first forces Pro to regenerate
    fresh, writable UniqueValueRenderer classes matching current GDB values.
    """
    sym = lyr.symbology
    if sym.renderer.type == "UniqueValueRenderer":
        sym.updateRenderer("SimpleRenderer")
        lyr.symbology = sym
        sym = lyr.symbology
    sym.updateRenderer("UniqueValueRenderer")
    sym.renderer.fields = [field_name]
    sym.renderer.useDefaultSymbol = False
    lyr.symbology = sym


def ensure_graduated_point_renderer(lyr, field_name: str, class_specs: list):
    """
    Safely apply manual graduated-color + graduated-size point circles on `field_name`.

    Follows ArcGIS Pro 3.7.3 Pitfall #3 & #4:
      1. Reset via SimpleRenderer if already graduated/unique so re-runs stay clean.
      2. Generate schema-complete breaks via EqualInterval first (never ManualInterval via arcpy.mp).
      3. Mutate classificationMethod='Manual', upperBound, label, and CIMVectorMarker in-place.
    """
    if not class_specs:
        return
    sym = lyr.symbology
    if sym.renderer.type != "SimpleRenderer":
        sym.updateRenderer("SimpleRenderer")
        lyr.symbology = sym
        sym = lyr.symbology

    if len(class_specs) == 1:
        sp = class_specs[0]
        cim = lyr.getDefinition(config.CIM_VERSION)
        cim.blendingMode = "Alpha"
        mutate_point_marker_in_place(
            cim.renderer.symbol.symbol,
            shape_key="circle",
            size_pt=sp["size_pt"],
            fill_hex=sp["hex"],
            outline_hex=sp.get("outline_hex", "#1E293B"),
            outline_width=sp.get("outline_w", 0.35),
            fill_alpha=sp.get("fill_alpha", 85),
        )
        lyr.setDefinition(cim)
        lyr.showLabels = False
        return

    sym.updateRenderer("GraduatedColorsRenderer")
    sym.renderer.classificationField = field_name
    sym.renderer.classificationMethod = "EqualInterval"
    sym.renderer.breakCount = len(class_specs)
    lyr.symbology = sym

    cim = lyr.getDefinition(config.CIM_VERSION)
    cim.blendingMode = "Alpha"
    cim.renderer.classificationMethod = "Manual"
    breaks = list(getattr(cim.renderer, "breaks", None) or [])
    for brk, sp in zip(breaks, class_specs):
        brk.upperBound = float(sp["upper_incl"])
        brk.label = str(sp["label"])
        mutate_point_marker_in_place(
            brk.symbol.symbol,
            shape_key="circle",
            size_pt=sp["size_pt"],
            fill_hex=sp["hex"],
            outline_hex=sp.get("outline_hex", "#1E293B"),
            outline_width=sp.get("outline_w", 0.35),
            fill_alpha=sp.get("fill_alpha", 85),
        )
    lyr.setDefinition(cim)
    lyr.showLabels = False


def is_top_level_layer(lyr) -> bool:
    lname = getattr(lyr, "longName", None) or getattr(lyr, "name", "") or ""
    return "\\" not in lname


def top_level_name(lyr) -> str:
    lname = getattr(lyr, "longName", None) or getattr(lyr, "name", "") or ""
    return lname.split("\\")[0]


def find_top_layers(m, name=None, ds_substring=None):
    matches = []
    name_lo = name.lower() if name else None
    ds_lo = ds_substring.lower() if ds_substring else None
    for lyr in m.listLayers():
        if not is_top_level_layer(lyr):
            continue
        hit_name = name_lo is not None and (getattr(lyr, "name", "") or "").lower() == name_lo
        hit_ds = False
        if ds_lo is not None:
            try:
                if lyr.supports("DATASOURCE"):
                    hit_ds = ds_lo in str(lyr.dataSource or "").lower()
            except Exception:
                pass
        if hit_name or hit_ds:
            matches.append(lyr)
    return matches


def set_maplex_obstacle_weight(lyr, weight: int):
    cim = lyr.getDefinition(config.CIM_VERSION)
    for lc in (getattr(cim, "labelClasses", None) or []):
        mpp = getattr(lc, "maplexLabelPlacementProperties", None)
        if mpp is not None:
            mpp.featureWeight = int(weight)
    cim.labelVisibility = False
    lyr.setDefinition(cim)
    lyr.showLabels = False


def ensure_map(aprx, map_name: str):
    """Idempotently fetch or create a WKID 2927 Map with Maplex Best + white ground."""
    matches = [m for m in aprx.listMaps() if m.name == map_name]
    if matches:
        m = matches[0]
    else:
        m = aprx.createMap(map_name, "MAP")

    m.spatialReference = arcpy.SpatialReference(config.OUT_WKID)
    m_cim = m.getDefinition(config.CIM_VERSION)
    m_cim.backgroundColor = make_rgb(config.MAP_BG_HEX, 100)
    gpp = getattr(m_cim, "generalPlacementProperties", None)
    if gpp is not None and type(gpp).__name__ == "CIMMaplexGeneralPlacementProperties":
        gpp.placementQuality = "Best"
        gpp.allowBorderOverlap = False
    m.setDefinition(m_cim)
    return m


def ensure_light_gray_basemap(m, transparency=config.BASE_CANVAS_TRANSPARENCY):
    """Ensure World Light Gray Canvas Base is present (45% trans.) and Reference/Hillshade OFF."""
    base_hits = find_top_layers(m, name=config.BASEMAP_LIGHT_GRAY_NAME, ds_substring="world_light_gray_base")
    if not base_hits:
        try:
            m.addBasemap("Light Gray Canvas")
            base_hits = find_top_layers(m, name=config.BASEMAP_LIGHT_GRAY_NAME, ds_substring="world_light_gray_base")
        except Exception:
            try:
                lyr = m.addDataFromPath(config.BASEMAP_LIGHT_GRAY_URL)
                lyr.name = config.BASEMAP_LIGHT_GRAY_NAME
                base_hits = [lyr]
            except Exception as exc:
                print(f"  [note] Basemap load skipped (offline?): {exc}")

    for b in base_hits:
        b.visible = True
        try:
            b.transparency = transparency
        except Exception:
            pass

    for ref in find_top_layers(m, ds_substring="world_light_gray_reference"):
        ref.visible = False
    for hs in find_top_layers(m, ds_substring="world_hillshade"):
        hs.visible = False
    for topo in find_top_layers(m, ds_substring="world_topo_map"):
        topo.visible = False


def ensure_layer_from_gdb(m, gdb_path: str, fc_name: str, layer_name: str = None):
    """Idempotently add or reuse a top-level layer pointing to gdb_path\\fc_name (read-only)."""
    target_name = layer_name or fc_name
    src_path = os.path.join(str(gdb_path), fc_name)
    if not arcpy.Exists(src_path):
        raise FileNotFoundError(f"Expected GDB feature class not found: {src_path}")

    existing = find_top_layers(m, name=target_name)
    if existing:
        lyr = existing[0]
        for dup in existing[1:]:
            m.removeLayer(dup)
        # Re-point datasource if stale
        try:
            if lyr.supports("DATASOURCE") and os.path.normcase(str(lyr.dataSource)) != os.path.normcase(src_path):
                m.removeLayer(lyr)
                lyr = m.addDataFromPath(src_path)
                lyr.name = target_name
        except Exception:
            pass
    else:
        lyr = m.addDataFromPath(src_path)
        lyr.name = target_name

    try:
        if lyr.getSelectionSet():
            arcpy.management.SelectLayerByAttribute(lyr, "CLEAR_SELECTION")
    except Exception:
        pass
    return lyr


def reorder_operational_layers(m, top_to_bottom_names, keep_visible_basemaps=(config.BASEMAP_LIGHT_GRAY_NAME,)):
    """Safely enforce visibility and draw order WITHOUT ever calling moveLayer on basemap layers."""
    keep_vis = {n.lower() for n in top_to_bottom_names} | {b.lower() for b in keep_visible_basemaps}

    for lyr in m.listLayers():
        root_nm = top_level_name(lyr).lower()
        try:
            lyr.visible = (root_nm in keep_vis)
        except Exception:
            pass

    ordered = []
    for name in top_to_bottom_names:
        hits = [l for l in find_top_layers(m, name=name) if not getattr(l, "isBasemapLayer", False)]
        if hits:
            ordered.append(hits[0])

    if len(ordered) < 2:
        return

    non_basemaps = [
        l for l in m.listLayers()
        if is_top_level_layer(l) and not getattr(l, "isBasemapLayer", False)
    ]
    if non_basemaps and non_basemaps[0].name != ordered[0].name:
        m.moveLayer(non_basemaps[0], ordered[0], "BEFORE")

    for prev_lyr, curr_lyr in zip(ordered[:-1], ordered[1:]):
        if prev_lyr.name != curr_lyr.name:
            m.moveLayer(prev_lyr, curr_lyr, "AFTER")


def rect_polygon(x: float, y: float, w: float, h: float):
    pts = [
        arcpy.Point(x, y),
        arcpy.Point(x, y + h),
        arcpy.Point(x + w, y + h),
        arcpy.Point(x + w, y),
        arcpy.Point(x, y),
    ]
    return arcpy.Polygon(arcpy.Array(pts))


def line_polyline(x1: float, y1: float, x2: float, y2: float):
    return arcpy.Polyline(arcpy.Array([arcpy.Point(x1, y1), arcpy.Point(x2, y2)]))
