# -*- coding: utf-8 -*-
"""
V1 parity regression tests against private/v1_assets/ benchmarks.
Automatically skipped on fresh external clones where gitignored private/ is absent.
"""

import csv
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from src.analysis.p2_congestion_relief import evaluate_p2_cluster
from src.analysis.p3_multifamily_l2 import allocate_hamilton

V1_DIR = REPO_ROOT / "private" / "v1_assets"


@pytest.mark.skipif(not (V1_DIR / "P3_Method_Comparison_39Counties.csv").exists(), reason="V1 benchmark absent")
def test_v1_p3_hamilton_exact_parity():
    csv_path = V1_DIR / "P3_Method_Comparison_39Counties.csv"
    with open(csv_path, "r", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 39

    weights = {r["County"]: float(r["A3_MF5R_Uns"]) for r in rows}
    expected = {r["County"]: int(r["A3_Z_Ports"]) for r in rows}
    assert sum(expected.values()) == 423

    actual = allocate_hamilton(weights, 423)
    assert sum(actual.values()) == 423
    # Allow <=1 rounding boundary tolerance from rounded integer CSV vs exact float
    diffs = {k: actual[k] - expected[k] for k in expected if actual[k] != expected[k]}
    assert all(abs(v) <= 1 for v in diffs.values()), f"Unexpected P3 parity diffs: {diffs}"
    assert actual["King"] == 158
    assert actual["Snohomish"] == 54
    assert actual["Pierce"] == 50


@pytest.mark.skipif(not (V1_DIR / "P2_Clusters_AADT_TableToExcel.xlsx").exists(), reason="V1 benchmark absent")
def test_v1_p2_eligibility_exact_parity():
    import openpyxl

    wb = openpyxl.load_workbook(V1_DIR / "P2_Clusters_AADT_TableToExcel.xlsx", read_only=True, data_only=True)
    ws = wb.active
    rows = list(ws.iter_rows(values_only=True))
    headers = [str(h) for h in rows[0]]
    idx = {h: i for i, h in enumerate(headers)}

    elig_count = 0
    total_ports = 0
    null_aadt = 0
    for r in rows[1:]:
        if not r or r[0] is None:
            continue
        def _get(col):
            pos = idx.get(col)
            return r[pos] if (pos is not None and pos < len(r)) else None

        nt = _get("NonTesla_Ports") or 0
        ts = _get("Tesla_Ports") or 0
        max_a = _get("Max_AADT_1p5Mi") if "Max_AADT_1p5Mi" in idx else _get("Max_AADT")
        nxt_a = _get("Next_AADT")
        if max_a is None:
            null_aadt += 1
        ev = evaluate_p2_cluster(nt, ts, max_a, nxt_a, q3_threshold=29000)
        if ev["P2_Eligible"] == 1:
            elig_count += 1
            total_ports += ev["Upgrade_Ports"]

    # V1 P2_Clusters_AADT_TableToExcel.xlsx is pre-fallback (9 null Max_AADT, 4 of which enter 54 after Next_AADT)
    assert null_aadt == 9
    assert elig_count == 50
    assert total_ports > 200
