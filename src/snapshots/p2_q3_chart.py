# -*- coding: utf-8 -*-
"""
p2_q3_chart.py — WSDOT AADT rainbow ramp partition & Q3 cutoff bar graph.

Pure-Python + headless Matplotlib (`matplotlib.figure.Figure` + `FigureCanvasAgg`;
NEVER imports `matplotlib.pyplot`, per ArcGIS Pro 3.7 UI-thread safety rules).

Single source of truth shared between:
  1. ArcGIS Pro `GraduatedColorsRenderer` on `AADT_Mainline_BelowQ3` and
     `AADT_Mainline_Q3Plus` inside `Map_Method_P2_CongestionAADT`
  2. Standalone 300 DPI bar graph (`Chart_P2_AADT_Q3_Cutoff.png` / `.pdf`)
  3. Embedded wide chart panel on `Plate_Method_P2_CongestionAADT`
"""

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Patch

import config

# Canonical 8-class WSDOT Traffic GeoPortal geometric-doubling AADT rainbow ramp
# (matches V1 WSDOT_AADT_2025_Mainline: 2.5k, 5k, 10k, 20k, 40k, 80k, 160k, 999,999; #0000FF -> #FF0000)
WSDOT_AADT_BASE_BINS: List[Tuple[int, int, str, float]] = [
    (0,       2500,   "#0000FF", 2.4),  # Deep Blue
    (2500,    5000,   "#007FFF", 2.6),  # Azure
    (5000,    10000,  "#00C8FF", 2.8),  # Cyan
    (10000,   20000,  "#00CC55", 3.1),  # Green
    (20000,   40000,  "#9BE000", 3.4),  # Yellow-Green (lower split) / Gold-Yellow (upper split)
    (40000,   80000,  "#FFA000", 4.3),  # Amber-Orange
    (80000,   160000, "#FF4D00", 4.9),  # Red-Orange
    (160000,  999999, "#D90000", 5.5),  # Deep Crimson Red
]

# Warm color assigned to the Q3-split upper sub-bin (e.g., Q3..40k) so the cool->warm shift sits cleanly at Q3
Q3_SPLIT_WARM_HEX = "#FFE000"


def _fmt_k(val: int) -> str:
    """Compact human-readable AADT label (e.g., 2500 -> '2.5k', 28000 -> '28k')."""
    if val >= 1000:
        k = val / 1000.0
        if abs(k - round(k)) < 1e-6:
            return f"{int(round(k))}k"
        return f"{k:.1f}k"
    return f"{int(val):,}"


def partition_wsdot_aadt_rainbow(q3_aadt: int) -> Tuple[List[Dict], List[Dict]]:
    """
    Partition WSDOT's canonical 8-class rainbow AADT ramp dynamically at `q3_aadt`.

    Returns:
        (below_specs, q3plus_specs) where each item is a dict:
          - lower_incl: inclusive lower bound for counting/labeling
          - upper_incl: inclusive upper bound (also CIM classBreak upperBound)
          - hex:        hex fill color on the WSDOT rainbow spectrum
          - size_pt:    graduated circle marker size in points
          - label:      full ArcGIS Pro TOC legend label (e.g., '20,001 – 27,999')
          - short_label:compact bar-chart x-axis label (e.g., '20k–<28k')
          - outline_hex:outline hex for map marker
          - outline_w:  outline width in points
          - fill_alpha: fill alpha (0-100) for map marker
          - is_q3_plus: bool
    """
    q3 = int(q3_aadt)
    below: List[Dict] = []
    q3plus: List[Dict] = []

    for lo, hi, hx, sz in WSDOT_AADT_BASE_BINS:
        if hi < q3:
            # Fully below Q3
            lbl = f"≤ {hi:,}" if lo == 0 else f"{lo + 1:,} – {hi:,}"
            slbl = f"≤{_fmt_k(hi)}" if lo == 0 else f"{_fmt_k(lo)}–{_fmt_k(hi)}"
            below.append({
                "lower_incl": 1 if lo == 0 else lo + 1,
                "upper_incl": hi,
                "hex": hx,
                "size_pt": sz,
                "label": lbl,
                "short_label": slbl,
                "outline_hex": "#1E293B",
                "outline_w": 0.25,
                "fill_alpha": 68,
                "is_q3_plus": False,
            })
        elif lo >= q3:
            # Fully at or above Q3
            is_top = hi >= 999999
            lbl = f"> {lo:,}" if is_top else f"{lo + 1:,} – {hi:,}"
            slbl = f">{_fmt_k(lo)}" if is_top else f"{_fmt_k(lo)}–{_fmt_k(hi)}"
            q3plus.append({
                "lower_incl": lo + 1,
                "upper_incl": hi,
                "hex": hx,
                "size_pt": max(sz, 4.0),
                "label": lbl,
                "short_label": slbl,
                "outline_hex": "#1E293B",
                "outline_w": 0.42,
                "fill_alpha": 88,
                "is_q3_plus": True,
            })
        else:
            # Q3 falls inside (lo, hi]: split cleanly into [< Q3] and [>= Q3]
            if q3 - 1 >= (1 if lo == 0 else lo + 1):
                lo_start = 1 if lo == 0 else lo + 1
                below.append({
                    "lower_incl": lo_start,
                    "upper_incl": q3 - 1,
                    "hex": hx,
                    "size_pt": sz,
                    "label": f"{lo_start:,} – {q3 - 1:,} (< Q3)",
                    "short_label": f"{_fmt_k(lo)}–<{_fmt_k(q3)}",
                    "outline_hex": "#1E293B",
                    "outline_w": 0.25,
                    "fill_alpha": 70,
                    "is_q3_plus": False,
                })
            is_top = hi >= 999999
            lbl = f"≥ {q3:,} (Q3+)" if is_top else f"{q3:,} – {hi:,} (Q3+)"
            slbl = f"≥{_fmt_k(q3)}" if is_top else f"{_fmt_k(q3)}–{_fmt_k(hi)}"
            q3plus.append({
                "lower_incl": q3,
                "upper_incl": hi,
                "hex": Q3_SPLIT_WARM_HEX if not is_top else hx,
                "size_pt": 3.8,
                "label": lbl,
                "short_label": slbl,
                "outline_hex": "#1E293B",
                "outline_w": 0.42,
                "fill_alpha": 90,
                "is_q3_plus": True,
            })

    return below, q3plus


def _draw_q3_bar_figure(
    arr: np.ndarray,
    all_specs: List[Dict],
    n_below_bins: int,
    q3_aadt: int,
    data_year: int,
    figsize: Tuple[float, float],
    compact: bool = False,
    eligible_clusters: Optional[int] = None,
    total_clusters: Optional[int] = None,
) -> Figure:
    """Build headless Matplotlib Figure showing WSDOT mainline AADT rainbow bins & Q3 cutoff."""
    fig = Figure(figsize=figsize, dpi=300, facecolor="#FFFFFF")
    FigureCanvasAgg(fig)

    if compact:
        ax = fig.add_axes([0.072, 0.255, 0.855, 0.560])
    else:
        ax = fig.add_axes([0.085, 0.165, 0.825, 0.670])

    ax.set_facecolor("#FAFBFD")

    # Compute exact counts per rainbow bin (mutually exclusive & collectively exhaustive for positive AADT)
    counts = []
    for sp in all_specs:
        lo_i, hi_i = sp["lower_incl"], sp["upper_incl"]
        if hi_i >= 999999:
            cnt = int(np.sum(arr >= lo_i))
        else:
            cnt = int(np.sum((arr >= lo_i) & (arr <= hi_i)))
        counts.append(cnt)

    n_total = len(arr)
    cum_pct = np.cumsum(counts) / float(n_total) * 100.0
    n_below = int(np.sum(arr < q3_aadt))
    n_q3plus = int(np.sum(arr >= q3_aadt))
    pct_below = n_below / float(n_total) * 100.0
    pct_q3plus = n_q3plus / float(n_total) * 100.0

    q1_val = int(round(float(np.percentile(arr, 25))))
    med_val = int(round(float(np.percentile(arr, 50))))
    p90_val = int(round(float(np.percentile(arr, 90))))

    xs = np.arange(len(all_specs))
    bar_w = 0.72
    split_x = n_below_bins - 0.5  # exact boundary between Below-Q3 and Q3+ bars

    # Subtle shaded region highlighting Top 25% (>= Q3) high-traffic pool
    ax.axvspan(split_x, len(all_specs) - 0.45, color="#FEF3C7", alpha=0.45, zorder=0)

    # Horizontal gridlines
    ax.yaxis.grid(True, linestyle="-", linewidth=0.5, color="#E2E8F0", zorder=1)
    ax.set_axisbelow(True)

    # Bars colored in the exact WSDOT rainbow colors used on Map_Method_P2_CongestionAADT
    for i, (sp, cnt) in enumerate(zip(all_specs, counts)):
        is_hi = sp["is_q3_plus"]
        ax.bar(
            xs[i],
            cnt,
            width=bar_w,
            color=sp["hex"],
            alpha=0.90 if is_hi else 0.72,
            edgecolor="#1E293B" if is_hi else "#475569",
            linewidth=0.85 if is_hi else 0.50,
            zorder=3,
        )

    max_cnt = max(counts) if counts else 1
    # Generous headroom so top Q3 badges sit cleanly above both bar count labels AND the 100% CDF line
    y_top = max_cnt * (1.46 if compact else 1.40)
    ax.set_ylim(0, y_top)
    ax.set_xlim(-0.55, len(all_specs) - 0.45)

    # Value labels above each bar
    lbl_fs = 7.5 if compact else 8.5
    for i, cnt in enumerate(counts):
        ax.text(
            xs[i],
            cnt + max_cnt * 0.028,
            f"{cnt:,}",
            ha="center",
            va="bottom",
            fontsize=lbl_fs,
            fontweight="bold" if all_specs[i]["is_q3_plus"] else "normal",
            fontname=config.FONT_FAMILY,
            color="#0F172A" if all_specs[i]["is_q3_plus"] else "#475569",
            zorder=5,
        )

    # Secondary right axis: Exact empirical CDF plotted at bin upper-bound edges (-0.5, 0.5, ..., n-0.5)
    # so the curve crosses ~75% dead-center on the vertical Q3 cutoff boundary (split_x)!
    cdf_x = np.concatenate(([-0.5], xs + 0.5))
    cdf_y = np.concatenate(([0.0], cum_pct))

    ax2 = ax.twinx()
    ax2.set_ylim(0, 128 if compact else 124)
    ax2.plot(
        cdf_x,
        cdf_y,
        color="#1E293B",
        linewidth=1.35 if compact else 1.75,
        marker="o",
        markersize=3.2 if compact else 4.4,
        markerfacecolor="#FFFFFF",
        markeredgecolor="#1E293B",
        markeredgewidth=1.0,
        zorder=6,
    )
    ax2.axhline(75.0, color="#B91C1C", linestyle=":", linewidth=0.9, alpha=0.65, zorder=2)
    ax2.set_yticks([0, 25, 50, 75, 100])
    ax2.set_yticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=8.0 if compact else 8.5, fontname=config.FONT_FAMILY, color="#334155")
    ax2.set_ylabel("Cumulative %", fontsize=8.0 if compact else 9.0, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E293B", labelpad=4)
    ax2.spines["top"].set_visible(False)
    ax2.spines["left"].set_visible(False)
    ax2.spines["right"].set_color("#94A3B8")
    ax2.spines["right"].set_linewidth(0.7)

    # Bold vertical Q3 cutoff line right between Below-Q3 and Q3+ bins
    ax.axvline(split_x, color="#B91C1C", linestyle="--", linewidth=1.6 if compact else 2.0, zorder=7)

    # Mark exact CDF crossing point right on the Q3 cutoff line
    q3_cdf_val = float(cum_pct[n_below_bins - 1]) if n_below_bins > 0 else 75.0
    ax2.plot(
        [split_x],
        [q3_cdf_val],
        marker="D",
        markersize=5.4 if compact else 7.0,
        color="#B91C1C",
        markeredgecolor="#FFFFFF",
        markeredgewidth=0.9,
        zorder=8,
    )

    # Top header badges placed cleanly in the open band above bar labels & 100% CDF line
    q3_badge = f"Q3 Cutoff (75th pct) = {q3_aadt:,} AADT"
    ax.text(
        split_x + 0.12,
        y_top * 0.965,
        q3_badge,
        ha="left",
        va="top",
        fontsize=8.0 if compact else 9.2,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#991B1B",
        bbox=dict(boxstyle="round,pad=0.25", facecolor="#FEF2F2", edgecolor="#DC2626", linewidth=0.85),
        zorder=9,
    )

    ax.text(
        split_x - 0.14,
        y_top * 0.965,
        f"Below Q3: {n_below:,} sensors ({pct_below:.1f}%)",
        ha="right",
        va="top",
        fontsize=8.0 if compact else 8.6,
        fontweight="semibold",
        fontname=config.FONT_FAMILY,
        color="#334155",
        bbox=dict(boxstyle="round,pad=0.22", facecolor="#F8FAFC", edgecolor="#CBD5E1", linewidth=0.7),
        zorder=9,
    )

    # Right-side stats summary tucked cleanly in the open zone below the 90–100% CDF curve and above the Q3+ bars
    pool_line = f"≥ Q3 Pool: {n_q3plus:,} sensors ({pct_q3plus:.1f}%)"
    cluster_line = (
        f"Eligible DCFC clusters: {eligible_clusters} / {total_clusters}"
        if (eligible_clusters is not None and total_clusters is not None)
        else ""
    )
    if not compact:
        box_lines = [
            f"Mainline Distribution (N = {n_total:,})",
            f"Q1 = {q1_val:,}  |  Median = {med_val:,}",
            f"Q3 = {q3_aadt:,}  |  P90 = {p90_val:,}",
            pool_line,
        ]
        if cluster_line:
            box_lines.append(cluster_line)
        ax2.text(
            len(all_specs) - 0.55,
            71.0,
            "\n".join(box_lines),
            ha="right",
            va="top",
            fontsize=8.3,
            fontname=config.FONT_FAMILY,
            color="#1E293B",
            bbox=dict(boxstyle="round,pad=0.38", facecolor="#FFFFFF", edgecolor="#CBD5E1", linewidth=0.85, alpha=0.97),
            zorder=10,
        )

    # X-axis & Y-axis styling
    ax.set_xticks(xs)
    ax.set_xticklabels(
        [sp["short_label"] for sp in all_specs],
        fontsize=8.0 if compact else 8.8,
        fontname=config.FONT_FAMILY,
        color="#1E293B",
    )
    ax.tick_params(axis="y", labelsize=8.0 if compact else 8.5, colors="#334155")
    ax.set_ylabel("Mainline Sensors", fontsize=8.0 if compact else 9.0, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E293B")
    ax.set_xlabel(
        "WSDOT Mainline AADT Bin (Vehicles / Day · Matches Map Rainbow Symbology)",
        fontsize=8.0 if compact else 9.0,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#1E293B",
        labelpad=4 if compact else 7,
    )
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#94A3B8")
    ax.spines["bottom"].set_color("#94A3B8")
    ax.spines["left"].set_linewidth(0.7)
    ax.spines["bottom"].set_linewidth(0.7)

    # Title & subtitle
    if compact:
        title_txt = (
            f"How the Statewide Q3 AADT Cutoff ({q3_aadt:,} veh/day) Was Selected  ·  "
            f"N = {n_total:,} Mainline Sensors (Q1={q1_val:,}, Median={med_val:,}, Q3={q3_aadt:,}, P90={p90_val:,})"
        )
        fig.text(
            0.015,
            0.945,
            title_txt,
            ha="left",
            va="top",
            fontsize=8.8,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
        )
        sub_parts = [f"Top 25% High-Traffic Pool ({pool_line})"]
        if cluster_line:
            sub_parts.append(cluster_line)
        sub_parts.append("Black curve = cumulative % crossing 75% at Q3")
        sub_txt = "  |  ".join(sub_parts)
        fig.text(
            0.015,
            0.855,
            sub_txt,
            ha="left",
            va="top",
            fontsize=8.0,
            fontname=config.FONT_FAMILY,
            color="#475569",
        )
    else:
        fig.text(
            0.085,
            0.955,
            f"Priority 2 Congestion Threshold: WSDOT {data_year} Mainline AADT Distribution & Q3 Cutoff",
            ha="left",
            va="top",
            fontsize=12.5,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
        )
        fig.text(
            0.085,
            0.900,
            f"Bar colors match WSDOT rainbow graduated symbols on Map_Method_P2_CongestionAADT · "
            f"Cumulative curve crosses 75th percentile at Q3 = {q3_aadt:,} AADT",
            ha="left",
            va="top",
            fontsize=9.0,
            fontname=config.FONT_FAMILY,
            color="#475569",
        )
        # Compact bottom legend for standalone chart
        handles = [
            Patch(facecolor="#00C8FF", edgecolor="#475569", alpha=0.72, label="Below Q3 (Cool rainbow: blue → yellow-green · Bottom 75%)"),
            Patch(facecolor="#FFA000", edgecolor="#1E293B", alpha=0.90, label="≥ Q3 Eligible Traffic Pool (Warm rainbow: yellow → red · Top 25%)"),
        ]
        ax.legend(
            handles=handles,
            loc="lower center",
            bbox_to_anchor=(0.5, -0.245),
            ncol=2,
            frameon=False,
            fontsize=8.3,
            prop={"family": config.FONT_FAMILY, "size": 8.3},
        )

    return fig


def render_p2_q3_cutoff_chart(
    aadt_values: Sequence[float],
    q3_aadt: int,
    data_year: int,
    standalone_png: str,
    standalone_pdf: Optional[str] = None,
    panel_png: Optional[str] = None,
    eligible_clusters: Optional[int] = None,
    total_clusters: Optional[int] = None,
) -> Dict[str, str]:
    """
    Generate the Priority 2 AADT Q3 cutoff bar graph (standalone PNG/PDF + optional compact plate panel).
    """
    clean = [float(v) for v in aadt_values if v is not None and float(v) > 0]
    if not clean:
        raise ValueError("Cannot render P2 Q3 bar chart: no positive AADT values provided.")
    arr = np.asarray(clean, dtype=float)

    below_specs, q3plus_specs = partition_wsdot_aadt_rainbow(q3_aadt)
    all_specs = below_specs + q3plus_specs

    out: Dict[str, str] = {}
    Path(standalone_png).parent.mkdir(parents=True, exist_ok=True)

    fig_full = _draw_q3_bar_figure(
        arr, all_specs, len(below_specs), q3_aadt, data_year,
        figsize=(9.6, 5.4), compact=False,
        eligible_clusters=eligible_clusters, total_clusters=total_clusters,
    )
    fig_full.savefig(standalone_png, dpi=300, facecolor="#FFFFFF")
    out["chart_png"] = str(standalone_png)

    if standalone_pdf:
        Path(standalone_pdf).parent.mkdir(parents=True, exist_ok=True)
        fig_full.savefig(standalone_pdf, facecolor="#FFFFFF")
        out["chart_pdf"] = str(standalone_pdf)

    if panel_png:
        Path(panel_png).parent.mkdir(parents=True, exist_ok=True)
        fig_panel = _draw_q3_bar_figure(
            arr, all_specs, len(below_specs), q3_aadt, data_year,
            figsize=(10.40, 2.08), compact=True,
            eligible_clusters=eligible_clusters, total_clusters=total_clusters,
        )
        fig_panel.savefig(panel_png, dpi=300, facecolor="#FFFFFF")
        out["panel_png"] = str(panel_png)

    return out
