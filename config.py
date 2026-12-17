# -*- coding: utf-8 -*-
"""
config.py — Single Source of Truth for WA EV Charging Expansion 2030 (V2).

Defines global defaults (DATA_YEAR=2026, WKID=2927), keyless data endpoints,
versioned local fallback paths under data/<SOURCE>/<YEAR>/, analytical model
parameters, canonical GDB layer names, locked cartographic palette, and
11" x 17" layout geometry.
"""

from pathlib import Path

# =============================================================================
# Core Project & Global Year Defaults
# =============================================================================
PROJECT_NAME = "WA-EV-Charging-Expansion-2030"
DEFAULT_DATA_YEAR = 2026
DEFAULT_USE_CACHED_DATA = True  # Default: load bundled data/<SOURCE>/<YEAR>/ archives (no live API pulls)
OUT_WKID = 2927  # NAD_1983_HARN_StatePlane_Washington_South_FIPS_4602_Feet
WGS84_WKID = 4326
CIM_VERSION = "V3"

REPO_ROOT = Path(__file__).resolve().parent
TEMPLATE_APRX_PATH = REPO_ROOT / "template" / "blank.aprx"
DEFAULT_APRX_PATH = REPO_ROOT / f"{PROJECT_NAME}.aprx"
DEFAULT_GDB_PATH = REPO_ROOT / f"{PROJECT_NAME}.gdb"
DATA_DIR = REPO_ROOT / "data"
RAW_CACHE_DIR = REPO_ROOT / "raw_data"
EXPORTS_DIR = REPO_ROOT / "exports"
FRAMES_EXPORT_DIR = EXPORTS_DIR / "methodology_frames"

# =============================================================================
# Keyless Public Endpoints & Versioned Local Fallback Folders (data/<SRC>/<YR>)
# =============================================================================
SOURCE_KEYS = {
    "afdc": "AFDC",
    "supercharge": "supercharge",
    "wsdot_sr": "WSDOT_SR",
    "wsdot_aadt": "WSDOT_AADT",
    "wa_counties": "WA_Counties",
    "watech_parcels": "WaTech_Parcels",
    "acs_b25032": "ACS_B25032",
    "pnw_roads": "PNW_Roads",
}

# Public keyless API endpoints
SUPERCHARGE_ALL_URL = "https://supercharge.info/service/supercharge/allSites"

# WSDOT GeoData / ArcGIS REST services (public keyless, verified live)
WSDOT_SR_500K_URL = (
    "https://data.wsdot.wa.gov/arcgis/rest/services/"
    "Shared/LRSData/MapServer/7"
)
WSDOT_SR_500K_FALLBACK_URLS = [
    "https://data.wsdot.wa.gov/arcgis/rest/services/Shared/LRSData/FeatureServer/7",
    "https://data.wsdot.wa.gov/arcgis/rest/services/Shared/StateRoutes/MapServer/0",
]

WSDOT_AADT_URL = (
    "https://data.wsdot.wa.gov/arcgis/rest/services/"
    "Shared/TrafficData/MapServer/0"
)
WSDOT_AADT_FALLBACK_URLS = [
    "https://data.wsdot.wa.gov/arcgis/rest/services/Shared/TrafficData/FeatureServer/0",
]

# WA DNR County Boundaries (public keyless)
WA_COUNTIES_URL = (
    "https://gis.dnr.wa.gov/site3/rest/services/"
    "Public_Boundaries/WADNR_PUBLIC_Cadastre_OpenData/MapServer/11"
)
WA_COUNTIES_FALLBACK_URLS = [
    "https://services.arcgis.com/jsIt88o09Q0r1j8h/arcgis/rest/services/WA_County_Boundaries/FeatureServer/0",
]

# WaTech Statewide Current Parcels (verified in V1)
WATECH_PARCELS_URL = (
    "https://services.arcgis.com/jsIt88o09Q0r1j8h/arcgis/rest/services/"
    "Current_Parcels/FeatureServer/0"
)
WATECH_PARCELS_WHERE = "LANDUSE_CD IN (13, 16)"

# Esri Living Atlas ACS 5-Year Housing Units in Structure Boundaries (verified in V1)
ACS_TRACTS_URL = (
    "https://services.arcgis.com/P3ePLMYs2RVChkJx/arcgis/rest/services/"
    "ACS_Housing_Units_in_Structure_Boundaries/FeatureServer/2"
)

# Overpass API mirrors for PNW drivable highway network
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

# PNW bounding box (WA + ~45 mi buffer into OR, ID, BC) in WGS84 (south, west, north, east)
PNW_BBOX_WGS84 = (44.80, -125.00, 49.65, -116.00)
WA_BBOX_WGS84 = (45.45, -124.90, 49.10, -116.85)
PNW_STATES = ("WA", "OR", "ID", "BC")

# HTTP defaults
HTTP_TIMEOUT_SEC = 90
HTTP_MAX_RETRIES = 4
HTTP_MAX_WORKERS = 6
HTTP_USER_AGENT = "WA-EV-Expansion-2030-V2/1.0 (ArcGISPro-Python/3.13)"

# =============================================================================
# Analytical Model Parameters (V2 Locked Specifications)
# =============================================================================
EXPANSION_RATE = 0.10  # +10% public port expansion by 2030

# Priority 1 — Corridor Coverage (Local ArcGIS Network Analyst)
P1_PRIMARY_DRIVE_MI = 30.0       # Primary V2 rule: every highway point <=30 driving mi from DCFC
P1_COMPARISON_DRIVE_MI = 15.0    # Comparison ring: <=30 driving mi between adjacent stations (V1 analog)
P1_SA_TRIM_MI = 2.0              # Trim Service Area polygons closely to road corridors
P1_MIN_GAP_MILES = 0.50          # Filter sub-0.5 mi sliver artifacts at interchange boundaries
P1_DEMAND_STEP_MI = 1.0          # Demand & candidate site sampling interval along uncovered gaps
P1_IS_US_PORTS_PER_SITE = 4      # 4 ports/site on Interstate & U.S. Highway
P1_SR_PORTS_PER_SITE = 2         # 2 ports/site on State Route

# Priority 2 — Congestion Relief
P2_HIGHWAY_SEARCH_MI = 1.0       # Highway proximity filter for WA non-Tesla DCFC sites
P2_CLUSTER_RADIUS_MI = 0.5       # 0.5-mi buffer dissolved into 1-mi diameter clusters
P2_TESLA_MERGE_MI = 1.0          # Merge open-to-all Tesla Superchargers within 1 mi
P2_AADT_JOIN_MI = 1.5            # Primary mainline AADT spatial join radius
P2_AADT_QUANTILE = 0.75          # Statewide Q3 AADT threshold (computed live from mainline AADT)
P2_ELIGIBLE_MAX_PORTS = 4        # Small clusters (<=4 existing open-to-all DCFC ports)
P2_TARGET_UPGRADE_PORTS = 8      # Upgrade eligible clusters to 8-port hubs (+4..+7)

# Priority 3 — Multifamily L2 Access
P3_WALKSHED_METERS = 400         # ~5-minute walk radius around unrestricted public L2
P3_APT_LANDUSE_CODE = 13         # WaTech DOR Code 13: 5+ unit apartments (excludes 14 condos, 16 hotels)
P3_HOTEL_LANDUSE_CODE = 16       # Retained in raw pull for comparison audit only; excluded from allocation

# =============================================================================
# Canonical GDB Feature Class, Feature Dataset & Table Names
# =============================================================================
# Ingestion outputs
FC_AFDC_PNW = "AFDC_PNW_Proj"
FC_DCFC_NONTESLA_PNW = "DCFC_NonTesla_PNW"
FC_DCFC_NONTESLA_HWY_WA = "DCFC_NonTesla_Highway_Sites_WA"
FC_TESLA_OPEN_PNW = "Tesla_SC_Open_to_ALL_Project"
FC_DCFC_OPENALL_PNW = "DCFC_OpenAll_PNW"
FC_L2_PUBLIC_WA = "L2_Public_WA"
FC_WSDOT_SR_ALL = "WSDOT_SR_500K_All"
FC_WSDOT_SR_ACTIVE = "WSDOT_SR_Active"
FC_WSDOT_AADT_ALL = "WSDOT_AADT_All"
FC_WSDOT_AADT_MAINLINE = "WSDOT_AADT_Mainline"
FC_WA_COUNTIES = "WA_Counties"
FC_WA_STATE_SHADOW = "WA_State_Shadow"
FC_P3_PARCELS = "P3_Parcels_13_16_Poly"
FC_P3_ACS_TRACTS = "P3_ACS_Tracts_WA"

# Network Analyst feature dataset & Priority 1 outputs
FD_P1_NETWORK = "P1_Network_FD"
FC_PNW_ROADS = "PNW_Roads"
ND_PNW_HIGHWAY = "PNW_Highway_ND"
FC_P1_SA_30MI_POLY = "P1_SA_30mi_Poly"
FC_P1_SA_30MI_LINES = "P1_SA_30mi_Lines"
FC_P1_SA_15MI_POLY = "P1_SA_15mi_Poly"
FC_P1_SA_15MI_LINES = "P1_SA_15mi_Lines"
FC_P1_NEW_SA_30MI_POLY = "P1_New_SA_30mi_Poly"
FC_P1_GAPS_30MI = "P1_Gaps_30mi_Net"
FC_P1_GAPS_15MI = "P1_Gaps_15mi_Net"
FC_P1_NEW_STATIONS = "P1_New_Stations_V2"
TBL_P1_COMPARISON = "V2_P1_Comparison"

# Priority 2 outputs
FC_P2_CLUSTERS_POLY = "DCFC_NonTesla_WA_Clusters"
FC_P2_CLUSTERS_PTS = "P2_NonTesla_Clusters_Pts"
FC_P2_CLUSTERS_TESLA = "P2_Clusters_WithTesla"
FC_P2_CLUSTERS_AADT = "P2_DCFC_Clusters_BestEstimatedAADT"
FC_P2_SENSOR_LINKS = "P2_AADT_Sensor_Links"
FC_P2_UPGRADES_Q3 = "P2_Upgrades_Q3"

# Priority 3 outputs
FC_P3_L2_BUF400M = "P3_L2_Buf400m"
FC_P3_COUNTIES_L2 = "P3_Counties_L2"

# Provenance & run metadata
TBL_PROVENANCE = "V2_Data_Provenance"
TBL_RUN_SUMMARY = "V2_Run_Summary"
PROVENANCE_JSON_PATH = EXPORTS_DIR / "data_provenance.json"
RUN_SUMMARY_JSON_PATH = EXPORTS_DIR / "run_summary.json"

# =============================================================================
# ArcGIS Pro Maps, Layouts & Export Paths
# =============================================================================
MAP_EXECUTIVE = "Map_Executive_2030"
MAP_METHOD_P1 = "Map_Method_P1_NetworkRange"
MAP_METHOD_P2 = "Map_Method_P2_CongestionAADT"
MAP_METHOD_P3 = "Map_Method_P3_DasymetricWalkshed"

LAYOUT_EXECUTIVE = "WA_EV_Expansion_2030_11x17"
LEGEND_PNG_NAME = "legend_executive_2030.png"
LEGEND_PNG_PATH = EXPORTS_DIR / LEGEND_PNG_NAME
EXECUTIVE_PDF_PATH = EXPORTS_DIR / "WA_EV_Expansion_2030_11x17.pdf"

BASEMAP_LIGHT_GRAY_URL = (
    "https://services.arcgisonline.com/ArcGIS/rest/services/"
    "Canvas/World_Light_Gray_Base/MapServer"
)
BASEMAP_LIGHT_GRAY_NAME = "World Light Gray Canvas Base"

# =============================================================================
# Locked Cartographic Palette & Typography (GEMINI.md Section 4)
# =============================================================================
FONT_FAMILY = "Segoe UI"
LEGEND_FONT_STACK = ["Segoe UI", "DejaVu Sans", "Arial"]

# Strict typography floor
FS_TITLE = 10.0       # Bold
FS_SUBTITLE = 9.0     # Regular
FS_SECTION = 9.0      # Bold
FS_BODY = 8.0         # Strict minimum across legend & layout
FS_KPI_BIG = 13.5

# Priority 1 — Option B Crimson-Berry / Rose-Red Corridors + White Casing
P1_IS_US_HEX = "#A61C58"
P1_IS_US_WIDTH = 2.6
P1_IS_US_CASING_WIDTH = 4.2
P1_SR_HEX = "#CC3370"
P1_SR_WIDTH = 1.8
P1_SR_CASING_WIDTH = 3.2
P1_CASING_HEX = "#FFFFFF"
P1_CASING_ALPHA = 88
P1_LINE_OBS_WEIGHT = 700

# Priority 1 — V2 New Station Markers (Two-Tone Moss/Teal)
P1_SITE_4P_HEX = "#38C9B5"      # 4-port Diamond (IS/US)
P1_SITE_4P_SIZE = 8.6
P1_SITE_2P_HEX = "#00897B"      # 2-port Cross (SR)
P1_SITE_2P_SIZE = 9.0
P1_SITE_OUTLINE_HEX = "#0F2F2B"
P1_SITE_OUTLINE_WIDTH = 0.85
P1_SITE_OBS_WEIGHT = 900

# Priority 2 — CIELAB Vermilion -> Gold Ramp + Pure Shapes
P2_OUTLINE_HEX = "#3B2200"
P2_OUTLINE_WIDTH = 0.70
P2_OBS_WEIGHT = 1000
P2_SPECS = [
    (4, "+4 ports (4→8)", "#D95F02", 6.3, "square"),
    (5, "+5 ports (3→8)", "#E27E02", 7.9, "pentagon"),
    (6, "+6 ports (2→8)", "#EB9B03", 7.7, "hexagon"),
    (7, "+7 ports (1→8)", "#F2B705", 9.9, "star7"),
]

# Priority 3 — Row 2 Option C 5-Class Ramp (Pct_Uns_MF5R)
P3_FIELD = "Pct_Uns_MF5R"
P3_SEAM_HEX = "#FFFFFF"
P3_SEAM_WIDTH = 0.50
P3_CLASSES = [
    (65.0,  "#F3F7FB", "≤ 65%",   "≤65%"),
    (75.0,  "#DCE7F2", "65–75%",  "65–75%"),
    (85.0,  "#BACFE3", "75–85%",  "75–85%"),
    (95.0,  "#8FAFD0", "85–95%",  "85–95%"),
    (100.0, "#6489B0", "> 95%",   ">95%"),
]
P3_LABEL_HEX = "#1E293B"
P3_LABEL_SIZE = 7.5
P3_LABEL_HALO_HEX = "#FFFFFF"
P3_LABEL_HALO_ALPHA = 92
P3_LABEL_HALO_WIDTH = 1.4

# Secondary Reference Context
HWY_STYLES = {
    "IS": ("Interstate",   "#4A5568", 1.9),
    "US": ("U.S. Highway", "#5E6A78", 1.4),
    "SR": ("State Route",  "#6D7987", 1.0),
}
HWY_TRANSPARENCY = 35
HWY_OBS_WEIGHT = 200
BASE_CANVAS_TRANSPARENCY = 45
MAP_BG_HEX = "#FFFFFF"
SHADOW_FEATHER_PASSES = [
    (1.6, -1.6, "#64748B", 24),
    (3.0, -3.0, "#64748B", 14),
    (4.6, -4.6, "#64748B", 7),
]

# 11" x 17" Layout Grid (X, Y, W, H in inches, bottom-left origin)
PAGE_W = 17.0
PAGE_H = 11.0
Z_HDR = (0.35, 9.80, 10.75, 0.85)
Z_MAP = (0.35, 2.30, 10.75, 7.30)
Z_BL  = (0.35, 0.35, 10.75, 1.75)
Z_LEG = (11.35, 3.90, 5.30, 6.75)
Z_BR  = (11.35, 0.35, 5.30, 3.35)
WA_EXTENT_2927 = (576751.63, 81877.32, 2551197.68, 1355594.75)
INITIAL_MAP_SCALE = 2250000.0

# Regional focus cameras for Methodology Plates 2 & 3: (center_x_2927, center_y_2927, scale)
P2_PLATE_CAMERA_2927 = (1186727.0, 737057.0, 500000.0)   # South Puget Sound (Tacoma–Federal Way–Seattle) @ 1:500,000
P3_PLATE_CAMERA_2927 = (1205124.2, 838801.9, 100000.0)   # Seattle / Bellevue (Lake Washington corridor) @ 1:100,000

# Layout Chrome Palette (100% synced to Option B P1 + Vermilion P2 + Option C P3)
C_HDR_ACCENT = "#1E293B"
C_P1 = P1_IS_US_HEX     # #A61C58 (Option B Crimson-Berry)
C_P2 = "#D95F02"        # Vermilion Anchor
C_P3 = "#6489B0"        # Option C Slate Blue
C_INK = "#0F172A"
C_BODY = "#334155"
C_MUTED = "#475569"
C_BORDER = "#CBD5E1"
C_MAP_BORDER = "#94A3B8"
C_CARD_BG = "#F8FAFC"
C_CAVEAT_BG = "#FFFBF5"
