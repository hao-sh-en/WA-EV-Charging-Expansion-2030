# -*- coding: utf-8 -*-
"""
run_pipeline.py — Interactive ArcGIS Pro Bootstrap Orchestrator for
WA EV Charging Expansion 2030 (V2).

Designed to run in tandem with ArcGIS Pro via the Python Window
(Analysis -> Python -> Python Window) so you watch every intermediate
methodology map, the combined executive map, and the final 11" x 17" layout
appear live in the ArcGIS Pro UI as each stage completes.

Usage inside ArcGIS Pro Python Window (Recommended):
    # Option A (one-liner exec — edit DATA_YEAR below if needed):
    exec(open(r"C:\\path\\to\\WA-EV-Charging-Expansion-2030\\run_pipeline.py", encoding="utf-8").read())

    # Option B (import & call with custom options):
    import sys
    sys.path.insert(0, r"C:\\path\\to\\WA-EV-Charging-Expansion-2030")
    import run_pipeline
    run_pipeline.run()                           # default: DATA_YEAR=2026, offline=True (bundled archives)
    run_pipeline.run(year=2025, offline=True)    # reproduce 2025 baseline using preserved data/*/2025/ archives
    run_pipeline.run(year=2026, offline=False)   # live keyless public APIs + real-time Pro UI

Optional Headless CLI Usage:
    python run_pipeline.py --year 2026 --phase all
    python run_pipeline.py --year 2025 --phase all
    python run_pipeline.py --live --phase all
"""

import argparse
import json
import os
from pathlib import Path
import sys
import time

# =============================================================================
# Global User-Adjustable Settings (also overridable via run(...) / CLI flags)
# =============================================================================
DATA_YEAR = 2026
USE_CACHED_DATA = True  # True = use bundled data/<SOURCE>/<YEAR>/ archives (fast, no live pulls); False = pull live APIs


def _resolve_repo_root() -> Path:
    """Resolve repo root safely even when executed via exec(open(...).read()) in ArcGIS Pro."""
    if "__file__" in globals() and globals()["__file__"]:
        return Path(globals()["__file__"]).resolve().parent

    # Search sys.path and cwd for config.py + src/
    candidates = [Path.cwd()] + [Path(p) for p in sys.path if p]
    try:
        import arcpy
        aprx = arcpy.mp.ArcGISProject("CURRENT")
        if aprx.filePath:
            ap = Path(aprx.filePath).resolve()
            candidates.extend([ap.parent, ap.parent.parent])
    except Exception:
        pass

    for c in candidates:
        try:
            if (c / "config.py").is_file() and (c / "src").is_dir():
                return c.resolve()
        except Exception:
            pass

    raise RuntimeError(
        "Could not locate repo root containing config.py and src/. "
        "Add the cloned repo path to sys.path before calling exec(), or use:\n"
        "  import sys; sys.path.insert(0, r'C:\\path\\to\\WA-EV-Charging-Expansion-2030')\n"
        "  import run_pipeline; run_pipeline.run()"
    )


def _is_inside_arcgis_pro_gui() -> bool:
    """Detect whether we are executing inside ArcGIS Pro's embedded Python Window."""
    exe_name = os.path.basename(sys.executable or "").lower()
    return "arcgispro" in exe_name


REPO_ROOT = _resolve_repo_root()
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
from src.snapshots.intermediate_frames import (
    build_all_intermediate_frames,
    build_p1_methodology_map,
    build_p2_methodology_map,
    build_p3_methodology_map,
)
from src.utils.project_bootstrap import close_layout_views, open_layout_view, open_or_bootstrap_project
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


def _fmt_size(n_bytes: int) -> str:
    if n_bytes >= 1024 * 1024:
        return f"{n_bytes / (1024.0 * 1024.0):.2f} MB"
    return f"{n_bytes / 1024.0:.1f} KB"


def _print_export_manifest(export_root: Path = None):
    """Print a concise, grouped manifest of deliverables generated under exports/."""
    root = Path(export_root or config.EXPORTS_DIR)
    if not root.exists():
        return
    files = sorted(
        (p for p in root.rglob("*") if p.is_file() and not p.name.endswith("_panel.png")),
        key=lambda p: p.relative_to(root).as_posix().lower(),
    )
    if not files:
        return

    groups = [
        ("Executive Briefing & Legend", []),
        ("Methodology Plates (300 DPI)", []),
        ("Standalone Methodology Charts", []),
        ("Data Tables & Provenance", []),
        ("Other Exports", []),
    ]
    for p in files:
        rel = p.relative_to(root).as_posix()
        nm = p.name
        if nm.startswith("WA_EV_Expansion_") or nm.startswith("legend_"):
            groups[0][1].append((rel, p.stat().st_size))
        elif nm.startswith("Method_Plate_"):
            groups[1][1].append((rel, p.stat().st_size))
        elif nm.startswith("Chart_"):
            groups[2][1].append((rel, p.stat().st_size))
        elif p.suffix.lower() in (".csv", ".json", ".txt"):
            groups[3][1].append((rel, p.stat().st_size))
        else:
            groups[4][1].append((rel, p.stat().st_size))

    print(f"\n  Exported Assets ({root}):")
    total_files = 0
    for heading, items in groups:
        if not items:
            continue
        print(f"    [{heading}]")
        for rel, sz in items:
            print(f"      - {rel:<56s} ({_fmt_size(sz)})")
            total_files += 1
    print(f"    Total: {total_files} files")


def run_pipeline(
    data_year: int = DATA_YEAR,
    phases=None,
    aprx_path: str = None,
    offline: bool = USE_CACHED_DATA,
    save_fallback_year: int = None,
    rebuild_map_frame: bool = False,
    export_pdf: bool = True,
    state_report: bool = False,
    live_ui: bool = True,
    refresh_roads: bool = False,
) -> dict:
    """
    Execute the V2 pipeline.

    When running inside ArcGIS Pro's Python Window with `live_ui=True` (default),
    each intermediate methodology map (P1 Network Range, P2 Congestion AADT,
    P3 Dasymetric Walkshed), the combined executive map (Map_Executive_2030),
    and the final 11" x 17" layout open live in the ArcGIS Pro UI as soon as
    each stage finishes.
    """
    t0 = time.perf_counter()
    active_phases = list(ALL_PHASES) if (not phases or "all" in phases) else list(phases)
    aprx, gdb_path, is_current = open_or_bootstrap_project(aprx_path)
    show_live_ui = bool(is_current and live_ui)
    if show_live_ui:
        # Close leftover open Layout tabs up front so MapFrame/Picture updates never deadlock Pro's UI thread
        close_layout_views(aprx, is_current_pro=True)

    print("======================================================================")
    print(
        f" WA EV Charging Expansion 2030 (V2) | DATA_YEAR={data_year} | "
        f"offline={offline} | live_ui={show_live_ui}"
    )
    print(f" Phases: {', '.join(active_phases)}")
    print(f" APRX:   {aprx.filePath}")
    print(f" GDB:    {gdb_path}")
    print("======================================================================")

    manifest = ProvenanceManifest.load_json()
    if manifest is None or "ingest" in active_phases or manifest.requested_data_year != data_year:
        manifest = ProvenanceManifest(requested_data_year=data_year)

    summary = _load_summary()
    summary["data_year"] = data_year
    summary["offline"] = offline

    # Interleave intermediate methodology maps right after each tier completes
    # so the user watches P1 -> P2 -> P3 -> Executive -> Layout build live in ArcGIS Pro!
    want_frames = "frames" in active_phases
    built_frames = {}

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
            gdb_path,
            data_year,
            manifest,
            offline=offline,
            save_fallback_year=save_fallback_year,
            refresh_roads=refresh_roads,
        )
        manifest.save_json()
        manifest.write_to_gdb(gdb_path)
        _save_summary(summary)

    if "p1" in active_phases:
        summary["p1"] = run_p1_network_coverage(gdb_path)
        _save_summary(summary)
        if want_frames:
            print("\n[frames] Building & opening intermediate P1 map in real time...")
            built_frames["p1_plate"] = build_p1_methodology_map(
                aprx, gdb_path, manifest, is_current_pro=show_live_ui
            )

    if "p2" in active_phases:
        summary["p2"] = run_p2_congestion_relief(gdb_path)
        _save_summary(summary)
        if want_frames:
            print("\n[frames] Building & opening intermediate P2 map in real time...")
            q3_live = summary.get("p2", {}).get("q3_aadt_threshold", 29000)
            built_frames["p2_plate"] = build_p2_methodology_map(
                aprx, gdb_path, manifest, q3_aadt=q3_live, is_current_pro=show_live_ui
            )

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
        if want_frames:
            print("\n[frames] Building & opening intermediate P3 map in real time...")
            built_frames["p3_plate"] = build_p3_methodology_map(
                aprx, gdb_path, manifest, is_current_pro=show_live_ui
            )

    q3_aadt = summary.get("p2", {}).get("q3_aadt_threshold")

    # If user ran --phase frames standalone (without p1/p2/p3), build any remaining methodology frames now
    if want_frames and len(built_frames) < 3:
        if "p1_plate" not in built_frames:
            built_frames["p1_plate"] = build_p1_methodology_map(
                aprx, gdb_path, manifest, is_current_pro=show_live_ui
            )
        if "p2_plate" not in built_frames:
            built_frames["p2_plate"] = build_p2_methodology_map(
                aprx, gdb_path, manifest, q3_aadt=q3_aadt or 29000, is_current_pro=show_live_ui
            )
        if "p3_plate" not in built_frames:
            built_frames["p3_plate"] = build_p3_methodology_map(
                aprx, gdb_path, manifest, is_current_pro=show_live_ui
            )
    if built_frames:
        summary["frames"] = built_frames
        _save_summary(summary)

    if "symbology" in active_phases:
        summary["symbology"] = apply_executive_symbology_and_legend(
            aprx, gdb_path, manifest=manifest, q3_aadt=q3_aadt, is_current_pro=show_live_ui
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
            is_current_pro=show_live_ui,
        )
        _save_summary(summary)

    if show_live_ui:
        # Open all finished intermediate methodology plate layouts + executive layout (last = front tab)
        # AFTER all exports finish so ArcGIS Pro never hits cross-view UI-thread deadlocks.
        lyt_by_name = {l.name: l for l in aprx.listLayouts()}
        for pname in (
            "Plate_Method_P1_NetworkRange",
            "Plate_Method_P2_CongestionAADT",
            "Plate_Method_P3_DasymetricWalkshed",
            config.LAYOUT_EXECUTIVE,
        ):
            if pname in lyt_by_name:
                open_layout_view(lyt_by_name[pname], is_current_pro=True)

    if state_report:
        rep_out = config.EXPORTS_DIR / f"arcgis_pro_state_report_v2_{data_year}.txt"
        run_state_report(str(rep_out))

    elapsed = time.perf_counter() - t0
    print(f"\n=== PIPELINE COMPLETE in {elapsed:.1f}s ===")
    p1_s = summary.get("p1", {})
    p2_s = summary.get("p2", {})
    p3_s = summary.get("p3", {})
    afdc_s = summary.get("afdc_tesla", {})
    if p1_s or p2_s or p3_s:
        print(
            f"  Summary ({data_year}): Baseline={afdc_s.get('baseline_wa_public_ports', 0):,} -> "
            f"+{afdc_s.get('expansion_target_ports', 0):,} ports | "
            f"P1={p1_s.get('p1_new_ports', 0)} ({p1_s.get('new_sites_total', 0)} sites) | "
            f"P2={p2_s.get('p2_upgrade_ports', 0)} ({p2_s.get('eligible_clusters', 0)} clusters, Q3={p2_s.get('q3_aadt_threshold', 0):,}) | "
            f"P3={p3_s.get('p3_allocated_ports', 0)} ({p3_s.get('funded_counties', 0)} counties)"
        )
    if summary.get("layout", {}).get("pdf_path"):
        print(f"  Executive PDF: {summary['layout']['pdf_path']}")
    _print_export_manifest(config.EXPORTS_DIR)
    if is_current:
        print("  Tip: Inspect the open Map & Layout tabs in ArcGIS Pro, then press Ctrl+S to save your project.")
    return summary


def run(
    year: int = DATA_YEAR,
    phases=None,
    offline: bool = USE_CACHED_DATA,
    return_summary: bool = False,
    **kwargs,
):
    """
    Ergonomic ArcGIS Pro Python Window entry point:
        run_pipeline.run(year=2025)              # uses cached data/2025/ archives by default
        run_pipeline.run(year=2025, offline=False)  # pull fresh live APIs

    Returns None by default so ArcGIS Pro's interactive Python Window does not
    dump the full nested summary dict to the console (pass return_summary=True
    if you want the dict returned).
    """
    res = run_pipeline(data_year=year, phases=phases, offline=offline, **kwargs)
    return res if return_summary else None


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="WA EV Charging Expansion 2030 (V2) — Interactive ArcGIS Pro & CLI pipeline"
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
        help="Path to target .aprx for standalone CLI mode. Omit inside ArcGIS Pro Python Window.",
    )
    mode_grp = parser.add_mutually_exclusive_group()
    mode_grp.add_argument(
        "--offline", dest="offline", action="store_true", default=USE_CACHED_DATA,
        help="Use bundled data/<SOURCE>/<YEAR>/ cached archives without live network requests (default).",
    )
    mode_grp.add_argument(
        "--live", dest="offline", action="store_false",
        help="Enable live keyless public API pulls instead of cached repo archives.",
    )
    parser.add_argument(
        "--save-fallback-year", type=int, default=None,
        help="Save compact fallback snapshots of live pulls under data/<SOURCE>/<YEAR>/ (e.g., --save-fallback-year 2025).",
    )
    parser.add_argument(
        "--rebuild-map-frame", action="store_true",
        help="Rebuild Z2_Main_Map_Frame from scratch (standalone CLI only; automatically ignored inside live Pro UI).",
    )
    parser.add_argument(
        "--no-pdf", action="store_true",
        help="Skip exporting the 300 DPI executive PDF.",
    )
    parser.add_argument(
        "--state-report", action="store_true",
        help="Run arcgis_pro_state_reporter snapshot after completion.",
    )
    parser.add_argument(
        "--refresh-roads", action="store_true",
        help="Force live Overpass API query for PNW roads instead of fast-loading matching data/PNW_Roads/<YEAR>/ archive.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    if _is_inside_arcgis_pro_gui():
        # Executed directly via exec(open("run_pipeline.py").read()) inside ArcGIS Pro Python Window
        run_pipeline(data_year=DATA_YEAR)
    else:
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
            refresh_roads=args.refresh_roads,
        )
