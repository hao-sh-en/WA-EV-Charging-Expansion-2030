# Project Rules — WA EV Charging Expansion 2030 (V2)

> Always-on workspace rules for Google Antigravity in VS Code. For full analytical specs, schemas, and V1 benchmarks, reference `@docs/V2_HANDOVER_EXTENDED.md`.

## 1. Environment & Spatial Standards
- **Platform:** ArcGIS Pro **3.7.3** (Advanced license), Python **3.13.13** on Windows.
- **Coordinate System:** All working/output layers MUST be projected in **WKID 2927** (`NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet`).
- **Local V1 Reference Project:** `C:\Users\blueh\Local_Documents\ArcGIS\Projects\WA_EV_Project\WA_EV_Charging_Expansion_2030\WA_EV_Charging_Expansion_2030.aprx` (`WA_EV_Charging_Expansion_2030.gdb`).
- **State Verification Tool:** `arcgis_pro_state_reporter` (repo `hao-sh-en/arcgis-pro-state-reporter`, installed locally at `C:\Users\blueh\Local_Documents\ArcGIS\Packages\arcgis-pro-state-reporter\`). Always validate ArcGIS Pro changes with a state report snapshot.

## 2. Safety, Reproducibility & Git Hygiene
- **Never commit GIS binaries or secrets:** `.gitignore` MUST exclude `*.gdb/`, `*.aprx`, `*.atbx`, `*.lock`, `*.pdf`, raw data downloads, `.env`, API keys (AFDC/Census), and generated `*state_report*.txt` files.
- **Strict read-only separation:** Symbology and layout scripts MUST NEVER mutate `.gdb` feature classes, schemas, or rows.
- **Idempotency:** Every ingestion, analysis, symbology, legend, and layout script MUST be safe to re-run repeatedly without duplicating layers, layouts, or elements.
- **Sandbox isolation:** Symbology scripts target only their designated map (`Map_auto_symbology` in V1) and never touch backup maps (`Map - before symbology`).
- **No silent assumptions:** Discuss major modeling or cartographic decisions (e.g., 15-mi vs. 30-mi road service area radius, routing engine choice) before coding them.

## 3. Hard-Won ArcGIS Pro 3.7.3 Pitfalls (Never Regress)
1. **Geoprocessing locks (`ERROR 000496`):** Stage intermediate GP outputs in `"memory"`, restore `arcpy.env.addOutputsToMap` in `finally`, and catch `ERROR 000496` with a clear edit-session prompt.
2. **CIM V3 `blendingMode`:** Default enum is **`"Alpha"`** — NEVER `"Normal"` (breaks `setDefinition`).
3. **Manual class breaks via Python:** Setting `classificationMethod = "ManualInterval"` via `arcpy.mp` wipes `classBreaks`. Always generate breaks via `"EqualInterval"` first, then mutate `classificationMethod = "Manual"`, `upperBound`, labels, and symbols in-place on CIM, and verify via `getDefinition("V3")` read-back.
4. **In-place CIM mutation:** Use `lyr.symbology.updateRenderer(...)` first so Pro generates schema-complete V3 renderers/markers, then mutate properties in-place. Never construct bare `CIMLabelClass` or bare `CIMVectorMarker` objects from scratch.
5. **Vector marker shapes:** Replace default circle `curveRings` with clockwise `rings` on existing `CIMVectorMarker.markerGraphics[0].geometry`.
6. **Basemap & sublayer ordering:** Never call `moveLayer()` on basemap layers (`isBasemapLayer=True`). Match top-level parent names (`longName.split("\\")[0]`) when toggling visibility so child sublayers stay synced.
7. **Headless Matplotlib inside ArcGIS Pro:** ALWAYS use `matplotlib.figure.Figure` + `FigureCanvasAgg` — NEVER import `matplotlib.pyplot` (prevents UI-thread freezes).
8. **Layout `MapFrame` deadlock:** NEVER delete/recreate `MapFrame` or call `listStyleItems` while a Layout tab is actively open (`REBUILD_MAP_FRAME = False` by default).

## 4. Locked Cartographic Palette & Naming (Single Source of Truth)
- **Tier Names:** `Priority 1 · Corridor Coverage`, `Priority 2 · Congestion Relief`, `Priority 3 · Multifamily L2 Access` (left stack: `CORRIDOR COVERAGE`, `CONGESTION RELIEF`, `MULTIFAMILY L2 ACCESS`).
- **Priority 1 Gap Lines:** Option B Crimson-Berry / Rose-Red with `#FFFFFF@88%` casing — IS/US `#A61C58` (`2.6 / 4.2 pt`), SR `#CC3370` (`1.8 / 3.2 pt`); Maplex obstacle weight `700`.
- **Priority 1 V2 New Station Markers:** Two-Tone Moss/Teal with `#0F2F2B` (`0.85 pt`) outline — 4-port Diamond (IS/US) `#38C9B5` (`8.6 pt`), 2-port Cross (SR) `#00897B` (`9.0 pt`).
- **Priority 2 Congestion Relief:** CIELAB Vermilion → Gold ramp + pure shapes with `#3B2200` (`0.70 pt`) outline; Maplex weight `1000` — `+4` Square `#D95F02` (`6.3 pt`), `+5` Pentagon `#E27E02` (`7.9 pt`), `+6` Hexagon `#EB9B03` (`7.7 pt`), `+7` 7-Point Star `#F2B705` (`9.9 pt`).
- **Priority 3 Counties:** Row 2 Option C 5-class ramp (`<=65`, `65–75`, `75–85`, `85–95`, `>95`: `#F3F7FB`, `#DCE7F2`, `#BACFE3`, `#8FAFD0`, `#6489B0`; `#FFFFFF` `0.50 pt` seams). Option 2B Arcade labels (`Segoe UI 7.5 pt Semibold #1E293B`, `#FFFFFF@92%` `1.4 pt` halo, `neverRemoveLabel=True`, `outside_ok`, callout).
- **Secondary Context:** `WSDOT_SR_Active` (`IS #4A5568/1.9pt`, `US #5E6A78/1.4pt`, `SR #6D7987/1.0pt`, `35%` transparency, weight `200`); `WA_State_Shadow` (3-pass feathered shadow); `World Light Gray Canvas Base` (`45%` trans.); `World Hillshade` OFF; **no inset map**.
- **Typography Floor:** `Segoe UI` everywhere; legend strictly `10 pt Bold` title, `9 pt Regular` subtitle, `9 pt Bold` headers, `8 pt` minimum body/axis/reference; layout text boxes `>= 8 pt` with zero `[OVERFLOW!]`.
