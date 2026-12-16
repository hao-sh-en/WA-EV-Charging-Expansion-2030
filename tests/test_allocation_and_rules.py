# -*- coding: utf-8 -*-
"""Pure-Python unit tests for allocation, P1/P2 rules, and DATA_YEAR fallback provenance."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.analysis.p1_network_coverage import ports_for_route_type
from src.analysis.p2_congestion_relief import compute_q3_aadt, evaluate_p2_cluster
from src.analysis.p3_multifamily_l2 import allocate_hamilton
from src.ingest.wsdot_routes_aadt import select_best_available_year
from src.utils.project_bootstrap import norm_county_name
from src.utils.provenance import ProvenanceManifest, SourceRecord, find_local_archive_dir


def test_hamilton_exact_sum_and_tiebreak():
    weights = {"King": 138794, "Snohomish": 47000, "Pierce": 44000, "Rural": 100}
    alloc = allocate_hamilton(weights, 200)
    assert sum(alloc.values()) == 200
    assert alloc["King"] > alloc["Snohomish"] > alloc["Pierce"] >= alloc["Rural"]


def test_hamilton_zero_budget():
    assert allocate_hamilton({"King": 100, "Pierce": 50}, 0) == {"King": 0, "Pierce": 0}


def test_p1_route_type_ports():
    assert ports_for_route_type("IS") == 4
    assert ports_for_route_type("US") == 4
    assert ports_for_route_type("SR") == 2


def test_p2_q3_and_eligibility():
    q3 = compute_q3_aadt([10000, 20000, 30000, 40000])
    assert q3 == 32500

    ev_yes = evaluate_p2_cluster(2, 0, 35000, None, q3_threshold=29000)
    assert ev_yes["P2_Eligible"] == 1
    assert ev_yes["Upgrade_Ports"] == 6

    # Fallback AADT used when 1.5-mi join is null
    ev_fb = evaluate_p2_cluster(4, 0, None, 31000, q3_threshold=29000)
    assert ev_fb["P2_Eligible"] == 1
    assert ev_fb["Best_Est_AADT"] == 31000
    assert ev_fb["Upgrade_Ports"] == 4

    # Ineligible when merged Tesla pushes total open-all ports > 4
    ev_no = evaluate_p2_cluster(2, 8, 55000, None, q3_threshold=29000)
    assert ev_no["P2_Eligible"] == 0
    assert ev_no["Upgrade_Ports"] == 0


def test_year_fallback_selection():
    assert select_best_available_year([2022, 2023, 2024, 2025], 2025) == (2025, False)
    assert select_best_available_year([2022, 2023, 2024, 2025], 2026) == (2025, True)
    assert select_best_available_year([2023, 2024, 2025], 2021) == (2023, True)


def test_provenance_fallback_formatting():
    m = ProvenanceManifest(requested_data_year=2026, baseline_wa_public_ports=7264, expansion_target_ports=726)
    m.record(SourceRecord(
        source_key="wsdot_aadt", display_name="WSDOT AADT",
        requested_year=2026, actual_year=2025, mode="live_prior_year",
        fell_back=True, record_count=3784, vintage_label="2025",
    ))
    strip = m.format_sources_strip()
    caveat = m.format_fallback_caveat()
    assert "WSDOT AADT (2025*)" in strip
    assert "Google Gemini 4 Neon" in strip
    assert "prior-year fallback from 2026" in caveat


def test_provenance_cached_mode_formatting():
    m = ProvenanceManifest(requested_data_year=2025, baseline_wa_public_ports=7148, expansion_target_ports=715)
    m.record(SourceRecord("afdc", "DOE AFDC", 2025, 2025, "live", False, 6379, "2025"))
    m.record(SourceRecord("wsdot_aadt", "WSDOT AADT", 2025, 2025, "local_archive", True, 3886, "2025"))
    m.record(SourceRecord("acs_b25032", "ACS 5-Yr B25032", 2025, 2022, "local_archive", True, 1772, "2018–2022"))
    assert m.is_cached_mode() is True
    strip = m.format_sources_strip()
    caveat = m.format_fallback_caveat()
    assert "WSDOT AADT (2025)" in strip
    assert "Census ACS 5-Yr B25032 (2018–2022*)" in strip
    assert "(cached; *yr fallback)" in strip
    assert "Cached Data Snapshot" in caveat
    assert "WSDOT AADT" not in caveat


def test_county_normalization():
    assert norm_county_name("Grays Harbor County") == "Grays Harbor"
    assert norm_county_name(None, "53033") == "King"
    assert norm_county_name("PendOreille") == "Pend Oreille"


def test_find_local_archive_dir(tmp_path):
    (tmp_path / "AFDC" / "2024").mkdir(parents=True)
    (tmp_path / "AFDC" / "2024" / "a.csv").write_text("x\n1\n")
    (tmp_path / "AFDC" / "2025").mkdir(parents=True)
    (tmp_path / "AFDC" / "2025" / "b.csv").write_text("x\n1\n")
    d, yr = find_local_archive_dir("AFDC", 2026, data_root=tmp_path)
    assert yr == 2025 and d.name == "2025"
    d2, yr2 = find_local_archive_dir("AFDC", 2024, data_root=tmp_path)
    assert yr2 == 2024 and d2.name == "2024"


def test_run_pipeline_syntax_and_exec_repo_resolution(monkeypatch):
    """Ensure run_pipeline.py parses cleanly and resolves REPO_ROOT without __file__."""
    rp = REPO_ROOT / "run_pipeline.py"
    src = rp.read_text(encoding="utf-8")
    compile(src, str(rp), "exec")
    monkeypatch.chdir(REPO_ROOT)
    # Extract and test _resolve_repo_root logic with __file__ absent
    ns = {"Path": Path, "sys": sys}
    start = src.index("def _resolve_repo_root")
    end = src.index("def _is_inside_arcgis_pro_gui")
    exec(src[start:end], ns)
    assert ns["_resolve_repo_root"]() == REPO_ROOT.resolve()


def test_wsdot_aadt_rainbow_partition_and_q3_chart(tmp_path):
    from src.snapshots.p2_q3_chart import (
        partition_wsdot_aadt_rainbow,
        render_p2_q3_cutoff_chart,
    )

    # Confirm headless Matplotlib only (never matplotlib.pyplot per ArcGIS Pro Pitfall #7)
    assert "matplotlib.pyplot" not in sys.modules

    below, q3plus = partition_wsdot_aadt_rainbow(28000)
    assert len(below) == 5 and len(q3plus) == 4
    assert below[-1]["upper_incl"] == 27999
    assert q3plus[0]["lower_incl"] == 28000
    assert below[0]["hex"] == "#0000FF" and q3plus[-1]["hex"] == "#D90000"
    assert all(not b["is_q3_plus"] for b in below)
    assert all(q["is_q3_plus"] for q in q3plus)

    # Verify rendering on a realistic skewed AADT sample produces valid PNGs
    sample = [1200] * 30 + [4000] * 20 + [8000] * 25 + [15000] * 25 + [24000] * 15 + [35000] * 15 + [60000] * 12 + [110000] * 8 + [190000] * 5
    out = render_p2_q3_cutoff_chart(
        sample,
        q3_aadt=28000,
        data_year=2025,
        standalone_png=str(tmp_path / "q3_full.png"),
        standalone_pdf=str(tmp_path / "q3_full.pdf"),
        panel_png=str(tmp_path / "q3_panel.png"),
        eligible_clusters=61,
        total_clusters=186,
    )
    assert Path(out["chart_png"]).stat().st_size > 10_000
    assert Path(out["chart_pdf"]).stat().st_size > 5_000
    assert Path(out["panel_png"]).stat().st_size > 10_000
    assert "matplotlib.pyplot" not in sys.modules


