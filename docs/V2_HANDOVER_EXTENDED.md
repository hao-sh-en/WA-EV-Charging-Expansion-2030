# Extended Handover Note — WA EV Charging Network Expansion 2030 (V1 → V2)

> **Purpose:** Complete engineering, methodological, cartographic, and data-schema handover for starting **V2** in **VS Code + Google Antigravity** (where the agent does not have access to the Gemini Web Notebook).
> **Companion files:** Place `GEMINI.md` at repo root (always-on rules) and archive exported V1 chat transcripts (`WA_EV_Map_Project_1.md` – `3.md`) in a gitignored `.local_context/chats/` folder for on-demand `@` lookups.

---

## 1. Executive Framing, Audience & Non-Negotiable Requirements
- **Deliverable:** Static **11" × 17" (Tabloid Landscape)** executive PDF briefing (`300 DPI`, sub-minute read) for the **Washington State Governor**, framed from a **WSDOT GIS Analyst** perspective, **plus V2 intermediate methodology map frames** documenting key analytical steps.
- **Core Questions Answered:**
  1. Which parts of Washington's public EV charging network are currently **underserved**?
  2. Where should the state deploy a **+10% public port expansion by 2030** (V1 Dec 2026 baseline: `9,266` WA public ports → **`+927` new ports**; V2 will pull live **year 2025** baseline data programmatically)?
- **Instructor & Executive Feedback That MUST Remain on the Final Map:**
  1. **Explicit operational definition of "underserved"** directly on the map across all three priority tiers (`Priority 1 · Corridor Coverage`, `Priority 2 · Congestion Relief`, `Priority 3 · Multifamily L2 Access`).
  2. **Clear visual hierarchy ("secondary data" vs. analytical inputs):** Highways, county outlines, water, and OR/ID/BC are muted secondary reference context; **Priority 1 & Priority 2 DCFC** are the primary figure; **Priority 3 L2 choropleth** is a subordinate thematic layer; ACS, AADT, and WaTech parcels are behind-the-scenes ancillary inputs.
  3. **Executive caveats:**
     - **V1 → V2 transition:** V1 used linear 30-mi corridor spacing (upper bound); **V2** uses road-network driving range and network siting (while noting exact interchange buildout still requires utility-grid/power capacity screening).
     - **Ports ≠ Dollars:** DC Fast stalls carry substantially higher capital, civil, and transformer costs per port than Level 2 grants.
     - **Statutory & public-access scope:** Excludes private, dealership-restricted, and non-open Tesla sites; excludes condominiums (WaTech DOR Code `14`) under WA Right-to-Charge (**RCW 64.90.513**); excludes hotels (Code `16`) due to rural resort parcel-area bias.
     - **Active funding pipelines:** Coordinate awards with ongoing **WSDOT NEVI** and **WA Dept. of Commerce WAEVCP** pipelines.
     - **Rural small-denominator note:** Low-renter rural counties receiving `0` Priority 3 L2 ports are served via Priority 1 corridor grants.
  4. **Attribution:** Include `AI Assistance: Google Gemini 4 Neon` in the bottom-left credits strip.

---

## 2. Environment, Local Paths & Tooling
- **Software:** ArcGIS Pro **3.7.3** (`Advanced` license), Python **3.13.13** on Windows.
- **Projection:** **WKID 2927** (`NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet`) across all working layers.
- **V1 ArcGIS Project:** `C:\Users\blueh\Local_Documents\ArcGIS\Projects\WA_EV_Project\WA_EV_Charging_Expansion_2030\WA_EV_Charging_Expansion_2030.aprx`
- **V1 Default GDB:** `<project>\WA_EV_Charging_Expansion_2030.gdb` (**35** feature classes/tables; verified in `arcgis_pro_state_report_v0.6.1.txt`).
- **State Inspection Companion Repo:** `https://github.com/hao-sh-en/arcgis-pro-state-reporter` (local editable install at `C:\Users\blueh\Local_Documents\ArcGIS\Packages\arcgis-pro-state-reporter\`, `v0.6.1`, patch `v0.6.2` pending for universal numeric/text suffix filtering).
- **ArcGIS Pro UI Preferences:** Concise steps with default hotkeys (`Ctrl+S`, `F5`, `Q`, `Hold 1`, `Spacebar`, `Enter`, `Alt+Q`, `Ctrl+T`, `Ctrl+Shift+A`); prefer **Field Properties** dialog over sidebar field mapping; verify state with `arcgis_pro_state_reporter` snapshots.

---

## 3. V1 Locked Methodology & Exact Regression Benchmarks
In V1, **Priority 1** and **Priority 2** were built partly via ArcGIS Pro UI geoprocessing + Excel checks, while **Priority 3**, **symbology + legend**, and **layout** are already scripted. Use the exact V1 numbers below to regression-test your refactored Python code before switching inputs to live 2025 data and V2 road-network routing.

### 3.1 Three-Tier Allocation Summary (V1 Baseline: `9,266` WA Public Ports → `+927`)
| Tier | V1 GDB Output Layer | Rows | V1 Locked Rule | V1 Ports | Share |
| --- | --- | ---: | --- | ---: | ---: |
| **Priority 1: Corridor Coverage** | `P1_Gaps_30mi_hand_picked` *(Polyline+M)* | 80 gaps | Active WSDOT routes (`WSDOT_SR_Active`) outside 15-mi Euclidean buffer (`DCFC_OpenAll_Buffer_15mi`) around open-to-all PNW DCFC (`DCFC_OpenAll_PNW`: non-Tesla CCS + open-to-all Tesla incl. OR/ID/BC). Hand-picked 80 valid gaps (`1,479.6 mi`); linear upper-bound siting: **4 ports/site** on `IS`/`US`, **2 ports/site** on `SR` (**97** indicative sites). | **238** | **25.7%** |
| **Priority 2: Congestion Relief** | `P2_Upgrades_Q3` *(Point; master: `P2_DCFC_Clusters_BestEstimatedAADT`, 201 rows)* | 54 clusters | Non-Tesla highway DCFC (`DCFC_NonTesla_Highway_Sites_WA`, 380 pts) buffered `0.5 mi` & dissolved into 1-mi clusters (`201` polygons → points), merged with open-to-all Tesla stalls within `1 mi`, joined to 2025 mainline AADT (`WSDOT_AADT_2025_Mainline`, 1.5-mi search + closest-AADT fallback for 9 nulls). Small (`<=4` open-all ports) & `Best_Est_AADT >= 29,000` (Statewide Q3) upgraded to **8 ports**. | **266** | **28.7%** |
| **Priority 3: Multifamily L2 Access** | `P3_Counties_L2` *(Polygon; walkshed: `P3_L2_Buf400m`)* | 39 counties | Binary dasymetric ACS `B25032` 5+ unit renter households (`574,871` WA total) anchored to dissolved WaTech DOR Code `13` apartment footprints (`99.23%` direct match; `0.77%` tract-area fallback) vs. `400 m` (~5-min walk) dissolved buffer around `L2_Public_WA` (`2,736` sites). Condos (Code `14`) excluded via RCW 64.90.513; hotels (Code `16`) dropped due to rural resort area bias. Remaining port budget allocated proportionally to unserved renters (`372,675` = `64.83%`; `202,196` = `35.17%` served) via **Hamilton (Largest Remainder)** method. | **423** | **45.6%** |
| **Total** | | | **DCFC Subtotal: 504 (54.4%) · L2 Subtotal: 423 (45.6%)** | **927** | **100.0%** |

### 3.2 Granular V1 Verification Numbers
- **Priority 1 (`238` ports / `97` sites / `80` gaps):**
  - `IS`: `2` gaps, `2` sites, `8` ports (`4.0`/site)
  - `US`: `17` gaps, `20` sites, `80` ports (`4.0`/site) → **IS + US = `19` gaps / `22` sites / `88` ports**
  - `SR`: `61` gaps, `75` sites, `150` ports (`2.0`/site)
- **Priority 2 (`266` ports / `54` clusters, field `Upgrade_Ports = 8 - Total_OpenAll_Ports`):**
  - `+4` (`4→8`): `28` clusters = `112` ports
  - `+5` (`3→8`): `6` clusters = `30` ports
  - `+6` (`2→8`): `16` clusters = `96` ports
  - `+7` (`1→8`): `4` clusters = `28` ports
  - Note: Across all `54` eligible clusters in V1, `Tesla_Sites = 0` and `Total_OpenAll_Ports = 166` (`1..4`); `Best_Est_AADT` spans `29,000..252,000` (`4` of the `54` used the closest-AADT fallback `Next_AADT` from `P2_Null9_ClosestAADT`).
- **Priority 3 (`423` ports across `27` funded counties; `12` rural zero-port counties = `2,199` unserved renters = `0.59%`):**
  - **Top 6 (`338` ports / `79.9%`):** King `158` (`49.02%` uns.), Snohomish `54` (`90.61%`), Pierce `50` (`78.75%`), Spokane `36` (`76.61%`), Clark `27` (`76.99%`), Thurston `13` (`71.26%`).
  - **Next 4:** Benton `12` (`91.1%`), Kitsap `11` (`84.2%`), Whatcom `11` (`57.8%`), Yakima `8` (`85.8%`).
  - **Remaining 21 funded counties outside Top 6:** `85` ports (`20.1%`).
  - **Choropleth class counts (`Pct_Uns_MF5R`):** `<=65%`: `4`, `65–75%`: `8`, `75–85%`: `10`, `85–95%`: `9`, `>95%`: `8`.

---

## 4. Data Sources & Live 2025 Ingestion Blueprint (Goal 1)
All V1 manual downloads must be replaced by reproducible Python ingestion modules targeting **year 2025** live public sources (with API keys loaded from `.env` / environment variables, never committed):

| Domain | Authoritative Source | V1 Dataset / Row Count | Key Filtering & Cleaning Rules to Preserve |
| --- | --- | --- | --- |
| **Public EV Stations (CCS & L2)** | **DOE AFDC API** (`/api/alt-fuel-stations/v1.json`) — PNW bounding states (`WA, OR, ID` + `BC` border) | `AFDC_PNW_Proj` (`7,597`), `DCFC_NonTesla_PNW` (`1,273`), `L2_Public_WA` (`2,736`) | Filter `access_code == "public"`, exclude restricted/private/dealership-only (`Restricted_Access == 0`), separate non-Tesla DCFC (`Has_CCS == 1` or open NACS) and unrestricted public L2 (`P3_L2_Eligible == 1`). For V2 **year 2025** snapshot: filter `Open_Date <= 2025-12-31` (or archive 2025 snapshot date explicitly in `config.py`). |
| **Open-to-All Tesla Superchargers** | **supercharge.info API** (`allSites.json`) | `Supercharge_PNW_WGS84` (`364`), `Tesla_SC_Open_to_ALL_Project` (`204`), merged into `DCFC_OpenAll_PNW` (`1,477`) | Filter `status == "OPEN"` and open to non-Tesla EVs (`otherEVs` / NACS-open / Magic Dock, V3/V4), clip to PNW (`WA/OR/ID/BC`), project to WKID `2927`, and deduplicate against AFDC Magic Dock records before merging. |
| **WA Highway Network** | **WSDOT State Routes 1:500K** (WSDOT GeoData / ArcGIS REST) | `WSDOT_SR_500K_All` (`1,042`) → `WSDOT_SR_Clean` (`990`) → `WSDOT_SR_Active` (`981`) | Exclude `Proposed Route` and inactive/non-mainline spurs (`RelRouteType` cleanup); keep `RT_TYPEA` in (`IS`, `US`, `SR`). |
| **2025 Traffic Volumes (AADT)** | **WSDOT Annual Traffic Report / 2025 AADT** (WSDOT ArcGIS REST) | `WSDOT_AADT_2025_All` (`6,615`) → `WSDOT_AADT_2025_Mainline` (`3,784`) | Filter to mainline highway stations (exclude ramps/couplers via `RelatedRouteType` audit), verify `ReportingYear == 2025`. |
| **Apartment Footprints** | **WaTech Statewide Parcel Database** (ArcGIS REST FeatureServer — see `P3_pull_parcels_and_census.py`) | `P3_Parcels_13_16_Poly` (`24,311`) | Paginated REST pull of DOR Land Use Code `13` (5+ unit apartments); exclude Code `14` (condos, RCW 64.90.513) and drop Code `16` (hotels) in P3 dasymetric mask. |
| **Multifamily Renter Households** | **U.S. Census ACS 5-Year (`B25032`)** + TIGER/Line WA Tracts (see `P3_pull_parcels_and_census.py`) | `P3_ACS_Tracts_WA` (`1,772`) | Sum renter-occupied 5+ unit bins (`5-9`, `10-19`, `20-49`, `50+` → `MF5_Renter`); project to WKID `2927`. |
| **County Boundaries** | **WA DNR County Boundaries** (ArcGIS REST) | `WA_Counties` (`39`), dissolved → `WA_State_Shadow` (`1`) | Project to WKID `2927`; normalize county names (`norm_county_name`). |

---

## 5. V2 Architecture & Objectives (Goals 1–3)

### Goal 1 — GitHub Repository & End-to-End Python Pipeline
Create a clean, modular Python repository (e.g., `wa-ev-charging-expansion-2030`) so a user can `git clone`, configure API keys in `.env`, and run `python run_pipeline.py` inside ArcGIS Pro's Python 3.13 environment to generate the `.gdb`, maps, intermediate frames, 300 DPI legend, and 11" × 17" executive PDF from live 2025 sources:

```text
wa-ev-charging-expansion-2030/
├── GEMINI.md                         # Always-on Antigravity rules
├── README.md                         # Quickstart, data sources, reproduction guide
├── .gitignore                        # Excludes *.gdb/, *.aprx, *.pdf, .env, *state_report*.txt
├── .env.example                      # AFDC_API_KEY=, CENSUS_API_KEY=
├── config.py                         # Year=2025, WKID=2927, thresholds, locked palette, layout grid
├── run_pipeline.py                   # Idempotent end-to-end orchestrator (with --phase flags)
├── docs/
│   └── V2_HANDOVER_EXTENDED.md       # This document
├── src/
│   ├── ingest/
│   │   ├── afdc_and_tesla.py         # Live AFDC + supercharge.info 2025 pull & dedup
│   │   ├── wsdot_routes_aadt.py      # Live WSDOT SR 1:500K + 2025 mainline AADT
│   │   └── parcels_and_census.py     # Refactored from P3_pull_parcels_and_census.py
│   ├── analysis/
│   │   ├── p1_network_coverage.py    # V2 road-network range polygons + optimal 2/4-port siting
│   │   ├── p2_congestion_relief.py   # Refactored 1-mi clustering + AADT Q3 eligibility
│   │   └── p3_multifamily_l2.py      # Refactored P3_run_walkshed_and_allocate.py (dynamic budget)
│   ├── cartography/
│   │   ├── symbology_and_legend.py   # Refactored from Phase3_Apply_Symbology_v10.py (+ V2 P1 sites)
│   │   └── layout_11x17.py           # Refactored from Phase4_Build_Layout_11x17_v4.py (fixes overflow)
│   └── snapshots/
│       └── intermediate_frames.py    # Goal 3: styled intermediate methodology maps & exports
├── tests/                            # Unit & V1 parity regression tests (mock arcpy + CSV checks)
└── .local_context/                   # Gitignored: exported V1 chats, state reports, V1 Excel audits
```

### Goal 2 — Priority 1 Road-Network Range Polygons, Network Siting & P3 Recalculation
- **Day-1 Modeling Decisions to Confirm With User Before Implementing:**
  1. **Service-Area Driving Distance Definition (Critical Distinction):**
     - **Option 2A — `15-mile` road driving Service Area** from existing open-to-all DCFC: Guarantees **≤30 driving miles between adjacent stations** (the true network-distance equivalent of V1's 15-mi Euclidean buffer / `≤30 mi` gap spacing).
     - **Option 2B — `30-mile` road driving Service Area** from existing open-to-all DCFC: Guarantees every highway point is within **30 driving miles of a charger** (up to **60 driving miles between stations**).
     - *Recommendation:* Confirm explicitly which metric the user wants (or compute both 15-mi and 30-mi cutoffs in a single Service Area solve for transparency!).
  2. **Routing Engine / Package Choice:**
     - **Option R1 — Open-Source Python Graph (`osmnx` / `networkx` / `scipy` or `igraph`):** Builds a WA + border-buffer drivable highway graph directly from OpenStreetMap or WSDOT road edges; **zero ArcGIS Online credits**, 100% reproducible from GitHub, easy to solve exact shortest-path road distances and greedy/MILP set-cover (Minimize Facilities) for 2-port/4-port placement along uncovered highway segments, then writes resulting polygons/lines/points straight into `WA_EV_Charging_Expansion_2030.gdb` in WKID 2927. *(Verify which packages are installed in ArcGIS Pro's cloned conda env vs. pure-Python `networkx`.)*
     - **Option R2 — Local ArcGIS Pro Network Analyst (`arcpy.na`):** Programmatically build a local Network Dataset in a Feature Dataset from WSDOT/OSM road centerlines (`MakeServiceAreaAnalysisLayer` + `MakeLocationAllocationAnalysisLayer` with `MINIMIZE_FACILITIES`). Zero credits, native `.gdb` integration, requires checking `arcpy.CheckExtension("Network") == "Available"`.
     - **Option R3 — ArcGIS Online Routing Services (`arcpy.na` with AGOL portal):** Highest road fidelity out of the box, but consumes AGOL service credits and requires signed-in portal auth (less turnkey for external GitHub users).
- **Dynamic Budget Cascade Into Priority 3:**
  - Once V2 network analysis determines the exact count of new 4-port (`IS`/`US`) and 2-port (`SR`) DCFC sites (`P1_v2_ports`), compute `P3_v2_budget = Total_Expansion_Ports - P1_v2_ports - P2_v2_ports`.
  - Pass `P3_v2_budget` dynamically into `p3_multifamily_l2.py` (Hamilton allocation) — replacing V1's hardcoded `P3_PORT_BUDGET = 423`.
  - `symbology_and_legend.py` (`Phase3_Apply_Symbology_v10.py`) already reads live `.gdb` totals and auto-scales the shared bar-chart axis, and `apply_v2_p1_station_marker_in_place()` is already coded for the Two-Tone Moss V2 station markers!

### Goal 3 — Automated Intermediate Methodology Map Frames
Create dedicated secondary maps in the `.aprx` (and export clean 300 DPI PNG/PDF plates) showing how the model works step-by-step:
1. **`Map_Process_P1_NetworkRange` (Priority 1 — Corridor Coverage):**
   - Existing open-to-all PNW DCFC stations + actual **on-road driving-range Service Area polygons** (semi-transparent cool tint) over `WSDOT_SR_Active` + uncovered highway gap lines (Option B Crimson-Berry `#A61C58`/`#CC3370`) + proposed V2 network-sited 4-port Diamonds (`#38C9B5`) & 2-port Crosses (`#00897B`).
2. **`Map_Process_P2_CongestionRelief` (Priority 2 — Congestion Relief):**
   - Raw `DCFC_NonTesla_Highway_Sites_WA` (`380` pts) + dissolved `0.5-mi` radius (`1-mi` cluster) polygons (`DCFC_NonTesla_WA_Clusters`, `201` clusters) + open-to-all Tesla merges crossed against `WSDOT_AADT_2025_Mainline` graduated traffic corridors, visually distinguishing the `54` eligible high-traffic (`>=29,000` AADT, Q3) small (`1–4` port) clusters (Vermilion→Gold shapes) from ineligible clusters (muted gray).
3. **`Map_Process_P3_DasymetricWalkshed` (Priority 3 — Optional Metro Inset Frame):**
   - Focused zoom (e.g., Seattle / Everett / Tacoma) showing `P3_L2_Buf400m` walksheds intersecting WaTech DOR Code `13` apartment footprints (`P3_Parcels_13_16_Poly`) over ACS tract boundaries (`P3_ACS_Tracts_WA`), illustrating why binary dasymetric anchoring outperforms raw tract-area interpolation.

---

## 6. Locked Cartography, Known V1 Polish Items & 9 Starter Files Map

### 6.1 Known V1 Layout Fixes to Apply First in V2
From `arcgis_pro_state_report_v0.6.1.txt`:
1. **`Z5_Caveats_Body` is `[OVERFLOW!]`** at `Segoe UI 9 pt` inside `4.98" × 2.85"` — tighten copy slightly, reduce to `8.5 pt`, or adjust box height/line spacing until `arcgis_pro_state_reporter` reports zero `[OVERFLOW!]`.
2. **Sync `Phase4_Build_Layout_11x17` with `Phase3_Apply_Symbology_v10.py`:**
   - Change `C_P1` from `#B91C1C` → **`#A61C58`** (Option B Crimson-Berry).
   - Change `Congestion Upgrades` → **`Congestion Relief`** in `Z1_Subtitle_Text` and `Z3_Head_P2`.
   - Update `LEGEND_BUILDER_SCRIPT` reference to the refactored V2 symbology module.
   - Add V2 P1 station marker swatches (Two-Tone Moss 4-port Diamond `#38C9B5` + 2-port Cross `#00897B`) to Panel 1 of `legend_auto_symbology.png` once V2 point siting is active.

### 6.2 Inventory of the 9 Starter Files Included With This Handover
| # | File | Role in V2 Workspace |
| ---: | --- | --- |
| 1 | `arcgis_pro_state_report_v0.6.1.txt` *(or `v0.6.2`)* | Complete ground-truth inventory of all 35 V1 `.gdb` layers, field schemas, projections, symbology, and layout element bounds. |
| 2 | `Phase3_Apply_Symbology_v10.py` | Reference single-source-of-truth map symbology + headless 300 DPI `legend_auto_symbology.png` generator (`CONGESTION RELIEF`, Option B, Two-Tone Moss V2 helper, Vermilion→Gold P2 ramp). Refactor into `src/cartography/symbology_and_legend.py`. |
| 3 | `Phase4_Build_Layout_11x17_v4.py` | Hang-safe 11" × 17" layout builder with live `.gdb` text sync. Refactor into `src/cartography/layout_11x17.py` and apply the two polish fixes above. |
| 4 | `P3_pull_parcels_and_census.py` | Working live REST ingestion script for WaTech DOR parcels + Census ACS `B25032`. Refactor into `src/ingest/parcels_and_census.py`. |
| 5 | `P3_run_walkshed_and_allocate.py` | Working local WKID 2927 walkshed + binary dasymetric + Hamilton allocation script. Refactor into `src/analysis/p3_multifamily_l2.py` with dynamic budget parameter. |
| 6 | `P3_Method_Comparison_39Counties.csv` | V1 39-county ground-truth benchmark (`574,871` renters, `35.17%` served, `423` ports) for unit/regression tests. |
| 7 | `P2_Clusters_AADT_TableToExcel.xlsx` | V1 201-cluster P2 master audit table for regression-testing refactored `p2_congestion_relief.py` (`54` eligible clusters / `266` ports). |
| 8 | `P2_Null9_ClosestAADT_TableToExcel.xlsx` | V1 9-cluster closest-AADT fallback reference (`4` of which enter the 54 Q3 upgrades). |
| 9 | `WA_EV_Expansion_2030_11x17.pdf` *(or `P3_audit.py` / `P3_Data_Pull_Summary.csv`)* | Visual executive baseline (or parcel audit reference) to ensure V2 final + intermediate maps preserve V1 visual polish. |

---

## 7. Ready-to-Use Antigravity Kickoff Prompt (Start With `/plan`)
Paste this into your first VS Code Antigravity thread after placing `GEMINI.md`, `docs/V2_HANDOVER_EXTENDED.md`, the 9 starter files, and your exported V1 chats in `.local_context/chats/`:

> `/plan` Read `@GEMINI.md` and `@docs/V2_HANDOVER_EXTENDED.md` (reference `.local_context/` only when you need historical details from V1). Before writing code, let's align on: (1) initializing the GitHub repo scaffold, (2) confirming the Priority 1 road-network service-area radius (15-mi vs. 30-mi driving distance) and routing engine (`networkx`/OSM vs. local ArcGIS Network Analyst), and (3) planning the modular 2025 live-data pipeline and Goal 3 intermediate methodology map frames.
