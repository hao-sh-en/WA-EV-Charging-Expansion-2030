# WA EV Charging Expansion 2030 (V2)

Interactive, zero-API-key **ArcGIS Pro 3.7.3** Python pipeline designed to run directly inside **ArcGIS Pro's Python Window** so you can watch live public datasets ingest into your File Geodatabase and see each **intermediate methodology map**, the **combined statewide executive map**, and the **final 11" × 17" briefing layout** appear in the ArcGIS Pro UI in real time.

## Quickstart (Interactive in ArcGIS Pro — Recommended)

**Requirements:** Windows + **ArcGIS Pro 3.7.3** (`Advanced` license with **Network Analyst** extension). **No API keys are required.**

### Step 1 — Clone the Repository
```powershell
git clone https://github.com/hao-sh-en/WA-EV-Charging-Expansion-2030.git
cd WA-EV-Charging-Expansion-2030
```

### Step 2 — Open a Project in ArcGIS Pro
Choose either option:
- **Option A (Starter Template):** Open `template\blank.aprx` in ArcGIS Pro (the script automatically creates/connects a working `WA-EV-Charging-Expansion-2030.gdb` at the repo root and saves your working project copy to `WA-EV-Charging-Expansion-2030.aprx` so `template\blank.aprx` stays clean in Git).
- **Option B (New Project from Scratch):** In ArcGIS Pro, click **New → Map** to create a fresh project anywhere (ArcGIS Pro automatically creates its empty default `.gdb`).

### Step 3 — Run `run_pipeline.py` in the ArcGIS Pro Python Window
In ArcGIS Pro, open **Analysis → Python → Python Window** and run:

```python
import sys
sys.path.insert(0, r"C:\path\to\WA-EV-Charging-Expansion-2030")
import run_pipeline

# Run the full pipeline (default DATA_YEAR = 2026, offline cached archives) and watch maps appear live in Pro:
run_pipeline.run()
```

Or run directly as a one-liner (uses the `DATA_YEAR = 2026` global at the top of `run_pipeline.py`):
```python
exec(open(r"C:\path\to\WA-EV-Charging-Expansion-2030\run_pipeline.py", encoding="utf-8").read())
```

### What Appears Live in the ArcGIS Pro UI
As `run_pipeline.py` progresses, it builds and opens each map tab automatically (framed to Washington State in **WKID 2927**):
1. **Live Data Ingestion (`ingest`):** Populates your default `.gdb` with AFDC (from bundled `data/AFDC/2025/`), `supercharge.info`, WSDOT State Routes 1:500K, WSDOT Mainline AADT, WA DNR Counties, WaTech DOR Code 13/16 Parcels, ACS 5-Year `B25032` Tracts, and a routable PNW highway network (`P1_Network_FD\PNW_Roads`).
2. **Priority 1 → `Map_Method_P1_NetworkRange` opens live:** Builds local Network Dataset `PNW_Highway_ND`, solves 30-mi (primary) & 15-mi (comparison) driving Service Areas, subtracts 30-mi polygons from WSDOT highways to expose gaps, and sites optimal 4-port/2-port stations via `LocationAllocation` (`MinimizeFacilities`).
3. **Priority 2 → `Map_Method_P2_CongestionAADT` opens live:** Clusters WA highway non-Tesla DCFC sites (`1-mi` clusters), merges open-to-all Tesla stalls, matches WSDOT mainline AADT sensors (`1.5-mi` max + closest-sensor fallback with spider links), and isolates `<=4`-port bottlenecks on `>=Q3 AADT` corridors.
4. **Priority 3 → `Map_Method_P3_DasymetricWalkshed` opens live:** Cascades the remaining 10% port budget (`Target - P1 - P2`) into a `400 m` public L2 walkshed and binary dasymetric ACS `B25032` model anchored to WaTech DOR Code 13 apartment footprints (excluding condos per RCW 64.90.513 and hotels), allocated across 39 counties via the Hamilton method.
5. **Executive Map → `Map_Executive_2030` opens live:** Layers all three tiers together using the locked V2 cartographic palette (Crimson-Berry P1 corridors, Two-Tone Moss V2 stations, Vermilion→Gold P2 hubs, Option C P3 choropleth + Maplex Arcade county labels) and renders the 300 DPI integrated legend (`exports/legend_executive_2030.png`).
6. **Final Layout → `WA_EV_Expansion_2030_11x17` opens live:** Builds the 11" × 17" executive briefing sheet (no inset map, dynamic `DATA_YEAR` + fallback notes) and exports `exports/WA_EV_Expansion_2030_11x17.pdf` plus all three 300 DPI methodology plates in `exports/methodology_frames/`.

### Useful Python Window Options
```python
# Default (DATA_YEAR = 2026, USE_CACHED_DATA = True): fast local run using bundled 2026 archives (with 2025 fallback where 2026 is not yet published):
run_pipeline.run()

# Reproduce the preserved 2025 baseline from bundled data/*/2025/ archives:
run_pipeline.run(year=2025, offline=True)

# Pull fresh live keyless public APIs (automatically falls back to prior year / archive if unavailable):
run_pipeline.run(year=2026, offline=False)

# Re-run specific phases only (safe to re-run while Map/Layout tabs are open in Pro):
run_pipeline.run(phases=["p1", "p2", "p3", "symbology", "layout", "frames"])

# Refresh the bundled fallback archive snapshots from live keyless sources:
run_pipeline.run(phases=["ingest"], offline=False, save_fallback_year=2026)
```

### Optional Headless CLI Mode
You can also run the pipeline outside ArcGIS Pro's GUI (make sure the target `.aprx` is closed in ArcGIS Pro so it can save in-place):
```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --year 2026         # cached archives (default)
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --year 2025         # 2025 archived baseline
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --year 2026 --live  # live API pulls
```

## Bundled Offline Archives (`data/<SOURCE>/<YEAR>/`)

Every dataset follows a 3-tier resolution order (`target year` → `latest prior year` → `data/<SOURCE>/<YEAR>/`), and any prior-year vintage adjustment is automatically recorded in `V2_Data_Provenance` and cited on the final layout:
- `data/AFDC/2026/` & `data/AFDC/2025/` — Bundled PNW DOE AFDC CSV snapshots (2026 default; 2025 preserved; zero API key required)
- `data/supercharge/2026/` & `data/supercharge/2025/` — Bundled `supercharge.info` PNW snapshots
- `data/WSDOT_SR/2025/` — Bundled WSDOT State Routes 1:500K (latest official `20251231`)
- `data/WSDOT_AADT/2025/` — Bundled WSDOT AADT Traffic Counts (latest official `ReportingYear = 2025`)
- `data/WA_Counties/2025/` — Bundled WA DNR 39-county boundaries
- `data/WaTech_Parcels/2025/` — Bundled WaTech Current_Parcels DOR Code 13/16 footprints (2026 snapshot)
- `data/ACS_B25032/2025/` — Bundled ACS 5-Year `B25032` WA tracts (`2018–2022`)
- `data/PNW_Roads/2025/` — Bundled hybrid OSM + WSDOT PNW drivable highway network for Network Analyst

## Running Tests

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m pytest tests/ -v
```
