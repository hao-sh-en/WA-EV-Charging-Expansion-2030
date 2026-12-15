# WA EV Charging Expansion 2030 (V2)

Reproducible, zero-API-key ArcGIS Pro 3.7.3 Python pipeline that pulls live public datasets (with automatic prior-year fallback and bundled `data/<SOURCE>/2025/` offline archives), runs all three EV charging allocation priority tiers in **WKID 2927**, generates **process-oriented intermediate methodology map plates**, and exports the final **11" × 17" (300 DPI)** executive briefing PDF for the Washington State Governor.

## Quickstart

**Requirements:** Windows + ArcGIS Pro **3.7.3** (`Advanced` license with **Network Analyst** extension) and its stock `arcgispro-py3` Python 3.13 environment. **No API keys are required.**

```powershell
# 1. Clone the repository
git clone https://github.com/hao-sh-en/WA-EV-Charging-Expansion-2030.git
cd WA-EV-Charging-Expansion-2030

# 2. Run the full end-to-end pipeline (default DATA_YEAR = 2025)
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py
```

On first run, `run_pipeline.py` automatically copies `template/blank.aprx` to `WA-EV-Charging-Expansion-2030.aprx`, creates `WA-EV-Charging-Expansion-2030.gdb`, downloads live keyless data (falling back cleanly to prior years or `data/<SOURCE>/2025/`), builds the local Network Analyst dataset, executes Priorities 1–3, applies locked CIM V3 symbology, renders the 300 DPI legend, exports the final 11" × 17" PDF (`exports/WA_EV_Expansion_2030_11x17.pdf`), and exports the three intermediate methodology plates (`exports/methodology_frames/`).

### Useful CLI Options

```powershell
# Target a different baseline year (falls back automatically if unavailable and notes it on the layout)
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --year 2026

# Run completely offline using the bundled data/<SOURCE>/2025/ archives
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --offline

# Run specific phases only
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --phase p1 p2 p3 symbology layout frames

# Refresh the bundled 2025 fallback archives from live sources
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" run_pipeline.py --phase ingest --save-fallback-year 2025
```

## Three-Tier Methodology & Dynamic Budget Cascade

1. **Priority 1 · Corridor Coverage (`src/analysis/p1_network_coverage.py`):** Builds a local File Geodatabase Network Dataset (`P1_Network_FD\PNW_Highway_ND`) in WKID 2927 via `arcpy.na`, solves dual-cutoff **30-mi (primary)** and **15-mi (comparison)** driving Service Areas from open-to-all PNW DCFC (`DCFC_OpenAll_PNW`, incl. OR/ID/BC & open-to-all Tesla), subtracts 30-mi polygons from active WSDOT State Routes (`P1_Gaps_30mi_Net`), and solves `LocationAllocation` (`MinimizeFacilities`) to site minimal 4-port (`IS`/`US`) and 2-port (`SR`) stations (`P1_New_Stations_V2`).
2. **Priority 2 · Congestion Relief (`src/analysis/p2_congestion_relief.py`):** Clusters WA highway non-Tesla DCFC sites (`0.5 mi` buffer / `1-mi` dissolve), merges open-to-all Tesla stalls within `1 mi`, matches `WSDOT_AADT_Mainline` sensors within `1.5 mi` with closest-sensor fallback (saving spider links `P2_AADT_Sensor_Links`), and upgrades small (`<=4` ports) high-traffic (`>= Statewide Q3 AADT`) clusters to 8-port hubs (`P2_Upgrades_Q3`).
3. **Priority 3 · Multifamily L2 Access (`src/analysis/p3_multifamily_l2.py`):** Dynamically cascades the remaining 10% expansion budget (`Target - P1 - P2`) into a `400 m` public L2 walkshed and binary dasymetric ACS `B25032` 5+ unit renter model anchored to WaTech DOR Code `13` apartment footprints (excluding condos per RCW 64.90.513 and hotels), allocated across 39 counties via the Hamilton (Largest Remainder) method (`P3_Counties_L2`).

## Bundled 2025 Fallback Archive (`data/<SOURCE>/2025/`)

Every dataset follows a 3-tier resolution order (`live target year` → `live latest prior year` → `data/<SOURCE>/<YEAR>/`):
- `data/AFDC/2025/` — Bundled 2025 PNW DOE AFDC CSV snapshot (primary AFDC source; zero API key required)
- `data/supercharge/2025/` — Bundled `supercharge.info` PNW fallback
- `data/WSDOT_SR/2025/` — Bundled WSDOT State Routes 1:500K fallback
- `data/WSDOT_AADT/2025/` — Bundled WSDOT AADT Traffic Counts fallback
- `data/WA_Counties/2025/` — Bundled WA DNR 39-county boundaries fallback
- `data/WaTech_Parcels/2025/` — Bundled WaTech DOR Code 13/16 parcel footprints fallback
- `data/ACS_B25032/2025/` — Bundled ACS 5-Year `B25032` WA tracts fallback
- `data/PNW_Roads/2025/` — Bundled PNW drivable highway network fallback for Network Analyst

## Running Tests

```powershell
& "C:\Program Files\ArcGIS\Pro\bin\Python\envs\arcgispro-py3\python.exe" -m pytest tests/ -v
```
