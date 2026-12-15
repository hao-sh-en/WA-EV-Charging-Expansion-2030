# -*- coding: utf-8 -*-
"""
run_pipeline.py — End-to-End Bootstrap Orchestrator for WA EV Charging Expansion 2030 (V2).

Edit DATA_YEAR below (or pass --year on the command line) to target a different
baseline year. Whenever a live keyless public dataset lacks DATA_YEAR, the
pipeline automatically falls back to the latest available prior year (and
finally to the bundled data/<SOURCE>/<YEAR>/ archive) and notes it on the final
11" x 17" layout.

Usage (ArcGIS Pro Python 3.13):
    python run_pipeline.py
    python run_pipeline.py --year 2025 --phase all
    python run_pipeline.py --year 2025 --save-fallback-2025
    python run_pipeline.py --offline --phase all
"""

import argparse
import json
from pathlib import Path
import sys
import time

# =============================================================================
# Global User-Adjustable Target Data Year (overridable via --year CLI flag)
# =============================================================================
DATA_YEAR = 2025

# Ensure repo root is importable when invoked via exec() inside ArcGIS Pro Python Window
REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import config
from src.analysis.p1_network_coverage import run_p1_network_coverage
from src.analysis.p2_congestion_relief import run_p2_congestion_relief
from src.analysis.p3_multifamily_l2 import run_p3_multifamily_l2
from src.cartography.layout_11x17 import build_executive_layout_11x17
from src.cartography.symbology_and_legend import apply_executive_symbology_and_legend
from src.ingest.afdc_and_tesla import ingest_afdc_and_tesla
from src.ingest.osm_pnw_roads import ingest_pnw_roads
from src.ingest.parcels_and_census import ingest_acs_tracts, ingest_watech_parcels
from src.ingest.wsdot_routes_aadt import (
    ingest_wa_counties,
    ingest_wsdot_aadt,
    ingest_wsdot_state_routes,
)
from src.snapshots.intermediate_frames import build_all_intermediate_frames
from src.utils.project_bootstrap import open_or_bootstrap_project
from src.utils.provenance import ProvenanceManifest
from src.utils.state_check import run_state_report


ALL_PHASES = ("ingest", "p1", "p2", "p3", "symbology", "layout", "frames")


def _load_summary():
    if config.RUN_SUMMARY_JSON_PATH.exists():
        with open(config.RUN_SUMMARY_JSON_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_summary(summary: dict):
    config.EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    with open(config.RUN_SUMMARY_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)


def run_pipeline(
    data_year: int = DATA_YEAR,
    phases=None,
    aprx_path: str = None,
    offline: bool = False,
    save_fallback_year: int = None,
    rebuild_map_frame: bool = False,
    export_pdf: bool = True,
    state_report: bool = False,
) -> dict:
    t0 = time.perf_counter()
    active_phases = list(ALL_PHASES) if (not phases or "all" in phases) else list(phases)
    print(f"======================================================================")
    print(f" WA EV Charging Expansion 2030 (V2) | DATA_YEAR={data_year} | offline={offline}")
    print(f" Phases: {', '.join(active_phases)}")
    print(f"======================================================================")

    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    print(f"[project] APRX={aprx.filePath} | GDB={gdb_path} | inside_pro={is_current}")

    manifest = ProvenanceManifest.load_json()
    if manifest is None or "ingest" in active_phases or manifest.requested_data_year != data_year:
        manifest = ProvenanceManifest(requested_data_year=data_year)

    summary = _load_summary()
    summary["data_year"] = data_year
    summary["offline"] = offline

    if "ingest" in active_phases:
        summary["afdc_tesla"] = ingest_afdc_and_tesla(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        summary["wsdot_sr"] = ingest_wsdot_state_routes(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        summary["wsdot_aadt"] = ingest_wsdot_aadt(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        summary["wa_counties"] = ingest_wa_counties(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        ingest_watech_parcels(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        ingest_acs_tracts(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        ingest_pnw_roads(
            gdb_path, data_year, manifest, offline=offline, save_fallback_year=save_fallback_year
        )
        manifest.save_json()
        manifest.write_to_gdb(gdb_path)
        _save_summary(summary)

    if "p1" in active_phases:
        summary["p1"] = run_p1_network_coverage(gdb_path)
        _save_summary(summary)

    if "p2" in active_phases:
        summary["p2"] = run_p2_congestion_relief(gdb_path)
        _save_summary(summary)

    if "p3" in active_phases:
        tot_target = int(
            manifest.expansion_target_ports
            or summary.get("afdc_tesla", {}).get("expansion_target_ports", 0)
        )
        p1_ports = int(summary.get("p1", {}).get("p1_new_ports", 0))
        p2_ports = int(summary.get("p2", {}).get("p2_upgrade_ports", 0))
        p3_budget = tot_target - p1_ports - p2_ports
        print(
            f"[budget] Dynamic P3 cascade: Target({tot_target:,}) - P1({p1_ports:,}) "
            f"- P2({p2_ports:,}) = P3({p3_budget:,})"
        )
        summary["p3"] = run_p3_multifamily_l2(gdb_path, p3_port_budget=p3_budget)
        _save_summary(summary)

    q3_aadt = summary.get("p2", {}).get("q3_aadt_threshold")

    if "symbology" in active_phases:
        summary["symbology"] = apply_executive_symbology_and_legend(
            aprx, gdb_path, manifest=manifest, q3_aadt=q3_aadt
        )
        _save_summary(summary)

    if "layout" in active_phases:
        summary["layout"] = build_executive_layout_11x17(
            aprx,
            gdb_path,
            manifest=manifest,
            q3_aadt=q3_aadt,
            rebuild_map_frame=rebuild_map_frame,
            export_pdf=export_pdf,
        )
        _save_summary(summary)

    if "frames" in active_phases:
        summary["frames"] = build_all_intermediate_frames(
            aprx, gdb_path, manifest=manifest, q3_aadt=q3_aadt or 29000
        )
        _save_summary(summary)

    if state_report:
        rep_out = config.EXPORTS_DIR / f"arcgis_pro_state_report_v2_{data_year}.txt"
        run_state_report(str(rep_out))

    elapsed = time.perf_counter() - t0
    print(f"\n=== PIPELINE COMPLETE in {elapsed:.1f}s ===")
    return summary


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="WA EV Charging Expansion 2030 (V2) — End-to-end ArcGIS Pro pipeline"
    )
    parser.add_argument(
        "--year", type=int, default=DATA_YEAR,
        help=f"Target baseline data year (default: {DATA_YEAR}). Falls back to latest prior year / data/ archive if unavailable.",
    )
    parser.add_argument(
        "--phase", nargs="+", default=["all"],
        choices=["all", *ALL_PHASES],
        help="Pipeline phase(s) to run (default: all).",
    )
    parser.add_argument(
        "--aprx", type=str, default=None,
        help="Path to target .aprx (bootstrapped from template/blank.aprx if missing). Omit inside ArcGIS Pro Python Window.",
    )
    parser.add_argument(
        "--offline", action="store_true",
        help="Force loading from bundled data/<SOURCE>/<YEAR>/ archives without live network requests.",
    )
    parser.add_argument(
        "--save-fallback-year", type=int, default=None,
        help="Save compact fallback snapshots of live pulls under data/<SOURCE>/<YEAR>/ (e.g., --save-fallback-year 2025).",
    )
    parser.add_argument(
        "--rebuild-map-frame", action="store_true",
        help="Rebuild Z2_Main_Map_Frame from scratch (use standalone only; never while layout tab is open in Pro).",
    )
    parser.add_argument(
        "--no-pdf", action="store_true",
        help="Skip exporting the 300 DPI executive PDF.",
    )
    parser.add_argument(
        "--state-report", action="store_true",
        help="Run arcgis_pro_state_reporter snapshot after completion.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args()
    run_pipeline(
        data_year=args.year,
        phases=args.phase,
        aprx_path=args.aprx,
        offline=args.offline,
        save_fallback_year=args.save_fallback_year,
        rebuild_map_frame=args.rebuild_map_frame,
        export_pdf=not args.no_pdf,
        state_report=args.state_report,
    )
