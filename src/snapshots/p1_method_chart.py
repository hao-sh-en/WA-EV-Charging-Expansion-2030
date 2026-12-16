# -*- coding: utf-8 -*-
"""
p1_method_chart.py — Priority 1 Corridor Coverage & Minimize-Facilities Siting chart.

Pure-Python + headless Matplotlib (`matplotlib.figure.Figure` + `FigureCanvasAgg`;
NEVER imports `matplotlib.pyplot`, per ArcGIS Pro 3.7 UI-thread safety rules).

Matches exact Map_Method_P1_NetworkRange palette:
  - Cool Blue (#3B82F6)     = Existing open-to-all DCFC driving coverage
  - Crimson-Berry (#A61C58) = Uncovered WSDOT highway gaps (>30 driving mi)
  - Teal-Green (#0D9488)    = Newly closed corridor coverage from V2 stations
  - Two-Tone Moss/Teal (#38C9B5 IS/US 4-port · #00897B SR 2-port)
"""

from pathlib import Path
from typing import Dict, Optional, Tuple

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Patch

import config


def _draw_p1_figure(
    stats: Dict,
    data_year: int,
    figsize: Tuple[float, float],
    compact: bool = False,
) -> Figure:
    fig = Figure(figsize=figsize, dpi=300, facecolor="#FFFFFF")
    FigureCanvasAgg(fig)

    total_sr_mi = max(1.0, float(stats.get("total_sr_miles", 7050.0)))
    gap15_mi = float(stats.get("gaps_15mi_miles", 0.0))
    gap15_cnt = int(stats.get("gaps_15mi_count", 0))
    gap30_mi = float(stats.get("gaps_30mi_miles", 0.0))
    gap30_cnt = int(stats.get("gaps_30mi_count", 0))
    cov15_mi = max(0.0, total_sr_mi - gap15_mi)
    cov30_mi = max(0.0, total_sr_mi - gap30_mi)

    isus_gap_mi = float(stats.get("isus_gap_miles", 0.0))
    sr_gap_mi = float(stats.get("sr_gap_miles", 0.0))
    isus_sites = int(stats.get("isus_sites", 0))
    sr_sites = int(stats.get("sr_sites", 0))
    isus_ports = int(stats.get("isus_ports", 0))
    sr_ports = int(stats.get("sr_ports", 0))
    tot_sites = isus_sites + sr_sites
    tot_ports = isus_ports + sr_ports

    pct_cov15 = cov15_mi / total_sr_mi * 100.0
    pct_cov30 = cov30_mi / total_sr_mi * 100.0
    pct_gap30 = gap30_mi / total_sr_mi * 100.0

    if compact:
        ax1 = fig.add_axes([0.135, 0.20, 0.435, 0.48])
        ax2 = fig.add_axes([0.665, 0.20, 0.315, 0.48])
    else:
        ax1 = fig.add_axes([0.155, 0.16, 0.430, 0.65])
        ax2 = fig.add_axes([0.675, 0.16, 0.295, 0.65])

    # -------------------------------------------------------------------------
    # Left Panel: WSDOT Active Highway Coverage Waterfall (15-mi vs 30-mi vs +V2)
    # -------------------------------------------------------------------------
    ax1.set_facecolor("#FAFBFD")
    y_pos = np.array([2, 1, 0])
    bar_h = 0.56

    # Row 2 (top): 15-mi comparison ring
    ax1.barh(2, cov15_mi, height=bar_h, color="#93C5FD", edgecolor="#1E40AF", linewidth=0.85, linestyle="--", zorder=3)
    ax1.barh(2, gap15_mi, left=cov15_mi, height=bar_h, color="#F472B6", alpha=0.55, edgecolor="#9D174D", linewidth=0.65, zorder=3)

    # Row 1 (mid): 30-mi primary existing SA
    ax1.barh(1, cov30_mi, height=bar_h, color="#3B82F6", alpha=0.78, edgecolor="#1D4ED8", linewidth=0.85, zorder=3)
    ax1.barh(1, gap30_mi, left=cov30_mi, height=bar_h, color="#A61C58", alpha=0.92, edgecolor="#70113A", linewidth=0.80, zorder=3)

    # Row 0 (bot): After 30 new V2 stations (100% closure of 30-mi gaps)
    ax1.barh(0, cov30_mi, height=bar_h, color="#3B82F6", alpha=0.78, edgecolor="#1D4ED8", linewidth=0.85, zorder=3)
    ax1.barh(0, gap30_mi, left=cov30_mi, height=bar_h, color="#0D9488", alpha=0.90, edgecolor="#0F766E", linewidth=0.90, zorder=3)

    ax1.xaxis.grid(True, linestyle="-", linewidth=0.5, color="#E2E8F0", zorder=1)
    ax1.set_axisbelow(True)
    ax1.set_xlim(0, total_sr_mi * 1.18)
    ax1.set_ylim(-0.55, 2.58)
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(
        [
            f"15-mi Ring\n(Compare)",
            f"30-mi Existing\n(Primary)",
            f"+{tot_sites} V2 Sites\n(30-mi Closed)",
        ],
        fontsize=8.0 if compact else 8.8,
        fontname=config.FONT_FAMILY,
        fontweight="semibold",
        color="#1E293B",
    )
    ax1.tick_params(axis="x", labelsize=8.0 if compact else 8.5, colors="#334155")
    ax1.set_xlabel("Active WSDOT Highway Miles", fontsize=8.0 if compact else 8.8, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E293B")
    ax1.set_title(
        "Highway Coverage: 15-mi vs. 30-mi & V2 Closure",
        fontsize=8.3 if compact else 9.8,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#0F172A",
        pad=5 if compact else 8,
        loc="left",
    )

    fs_in = 7.6 if compact else 8.5
    # Inside blue bar labels
    ax1.text(cov15_mi * 0.5, 2, f"{cov15_mi:,.0f} mi ({pct_cov15:.0f}%)", ha="center", va="center",
             fontsize=fs_in, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E3A8A", zorder=5)
    ax1.text(cov30_mi * 0.5, 1, f"{cov30_mi:,.0f} mi ({pct_cov30:.1f}%)", ha="center", va="center",
             fontsize=fs_in, fontweight="bold", fontname=config.FONT_FAMILY, color="#FFFFFF", zorder=5)
    ax1.text(cov30_mi * 0.5, 0, f"{cov30_mi:,.0f} mi existing", ha="center", va="center",
             fontsize=fs_in, fontweight="bold", fontname=config.FONT_FAMILY, color="#FFFFFF", zorder=5)

    # Right-end callouts for gaps / closed miles
    ax1.text(total_sr_mi + total_sr_mi * 0.015, 2, f"{gap15_mi:,.0f} mi\n({gap15_cnt} gaps)", ha="left", va="center",
             fontsize=7.4 if compact else 8.2, fontname=config.FONT_FAMILY, color="#9D174D", fontweight="semibold", zorder=5)
    ax1.text(total_sr_mi + total_sr_mi * 0.015, 1, f"{gap30_mi:,.0f} mi\n({gap30_cnt} gaps)", ha="left", va="center",
             fontsize=7.4 if compact else 8.2, fontname=config.FONT_FAMILY, color="#A61C58", fontweight="bold", zorder=5)
    ax1.text(total_sr_mi + total_sr_mi * 0.015, 0, f"+{gap30_mi:,.0f} mi\n(100% closed)", ha="left", va="center",
             fontsize=7.4 if compact else 8.2, fontname=config.FONT_FAMILY, color="#0F766E", fontweight="bold", zorder=5)

    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax1.spines[sp].set_color("#94A3B8")
        ax1.spines[sp].set_linewidth(0.7)

    # -------------------------------------------------------------------------
    # Right Panel: Minimize-Facilities V2 Siting Breakdown (IS/US 4p vs SR 2p)
    # -------------------------------------------------------------------------
    ax2.set_facecolor("#FAFBFD")
    cats = ["New Sites", "New Ports"]
    x2 = np.arange(len(cats))
    w2 = 0.34

    isus_vals = [isus_sites, isus_ports]
    sr_vals = [sr_sites, sr_ports]

    b1 = ax2.bar(x2 - w2 / 2, isus_vals, width=w2, color=config.P1_SITE_4P_HEX, edgecolor=config.P1_SITE_OUTLINE_HEX, linewidth=0.85, label="IS/US (4-port Diamond)", zorder=3)
    b2 = ax2.bar(x2 + w2 / 2, sr_vals, width=w2, color=config.P1_SITE_2P_HEX, edgecolor=config.P1_SITE_OUTLINE_HEX, linewidth=0.85, label="SR (2-port Cross)", zorder=3)

    ymax2 = max(isus_vals + sr_vals + [10]) * (1.36 if compact else 1.32)
    ax2.set_ylim(0, ymax2)
    ax2.yaxis.grid(True, linestyle="-", linewidth=0.5, color="#E2E8F0", zorder=1)
    ax2.set_axisbelow(True)
    ax2.set_xticks(x2)
    ax2.set_xticklabels(cats, fontsize=8.0 if compact else 8.8, fontweight="semibold", fontname=config.FONT_FAMILY, color="#1E293B")
    ax2.tick_params(axis="y", labelsize=8.0 if compact else 8.5, colors="#334155")
    ax2.set_ylabel("Count", fontsize=8.0 if compact else 8.8, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E293B")
    ax2.set_title(
        f"V2 Siting: {tot_sites} Sites = {tot_ports} Ports",
        fontsize=8.3 if compact else 9.8,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#0F172A",
        pad=5 if compact else 8,
        loc="left",
    )

    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax2.text(
                bar.get_x() + bar.get_width() / 2.0,
                h + ymax2 * 0.025,
                f"{int(h):,}",
                ha="center",
                va="bottom",
                fontsize=8.0 if compact else 8.8,
                fontweight="bold",
                fontname=config.FONT_FAMILY,
                color="#0F172A",
                zorder=5,
            )

    ax2.legend(
        loc="upper left",
        frameon=True,
        facecolor="#FFFFFF",
        edgecolor="#CBD5E1",
        framealpha=0.94,
        fontsize=7.4 if compact else 8.2,
        prop={"family": config.FONT_FAMILY, "size": 7.4 if compact else 8.2},
    )

    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax2.spines[sp].set_color("#94A3B8")
        ax2.spines[sp].set_linewidth(0.7)

    # -------------------------------------------------------------------------
    # Header Titles & Subtitles
    # -------------------------------------------------------------------------
    if compact:
        fig.text(
            0.014,
            0.960,
            f"Priority 1 Network Analyst Derivation ({data_year})  ·  "
            f"30-mi Driving SA Leaves {gap30_mi:,.1f} mi Uncovered ({pct_gap30:.1f}% of WA Highways) → Closed 100% by {tot_sites} Minimize-Facilities Sites",
            ha="left",
            va="top",
            fontsize=8.6,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
        )
        fig.text(
            0.014,
            0.875,
            f"Hybrid OSM+WSDOT NO_ELEVATION road graph | IS/US gaps: {isus_gap_mi:,.1f} mi ({isus_sites} sites · {isus_ports} ports, incl. ≤0.5-mi junction promotion) | "
            f"SR gaps: {sr_gap_mi:,.1f} mi ({sr_sites} sites · {sr_ports} ports)",
            ha="left",
            va="top",
            fontsize=8.0,
            fontname=config.FONT_FAMILY,
            color="#475569",
        )
    else:
        fig.text(
            0.055,
            0.955,
            f"Priority 1 Corridor Coverage: Network Analyst Driving Range & Minimize-Facilities Siting ({data_year})",
            ha="left",
            va="top",
            fontsize=12.0,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
        )
        fig.text(
            0.055,
            0.900,
            f"30-mi driving SA subtraction on hybrid OSM+WSDOT roads (15-mi sensitivity ring) · "
            f"{tot_sites} new sites ({tot_ports} ports) close 100% of {gap30_cnt} gaps",
            ha="left",
            va="top",
            fontsize=8.6,
            fontname=config.FONT_FAMILY,
            color="#475569",
        )
        handles = [
            Patch(facecolor="#3B82F6", alpha=0.78, edgecolor="#1D4ED8", label="Existing 30-mi DCFC Coverage (Blue)"),
            Patch(facecolor="#A61C58", alpha=0.92, edgecolor="#70113A", label="Uncovered >30-mi Highway Gaps (Crimson-Berry)"),
            Patch(facecolor="#0D9488", alpha=0.90, edgecolor="#0F766E", label="Added 30-mi Coverage from New V2 Stations (Teal-Green)"),
        ]
        fig.legend(
            handles=handles,
            loc="lower center",
            bbox_to_anchor=(0.50, 0.015),
            ncol=3,
            frameon=False,
            prop={"family": config.FONT_FAMILY, "size": 8.2},
        )

    return fig


def render_p1_methodology_chart(
    stats: Dict,
    data_year: int,
    standalone_png: str,
    standalone_pdf: Optional[str] = None,
    panel_png: Optional[str] = None,
) -> Dict[str, str]:
    """Export standalone 300 DPI PNG/PDF + compact embedded Plate 1 methodology chart."""
    out: Dict[str, str] = {}
    Path(standalone_png).parent.mkdir(parents=True, exist_ok=True)

    fig_full = _draw_p1_figure(stats, data_year, figsize=(9.6, 5.2), compact=False)
    fig_full.savefig(standalone_png, dpi=300, facecolor="#FFFFFF")
    out["chart_png"] = str(standalone_png)

    if standalone_pdf:
        Path(standalone_pdf).parent.mkdir(parents=True, exist_ok=True)
        fig_full.savefig(standalone_pdf, facecolor="#FFFFFF")
        out["chart_pdf"] = str(standalone_pdf)

    if panel_png:
        Path(panel_png).parent.mkdir(parents=True, exist_ok=True)
        fig_panel = _draw_p1_figure(stats, data_year, figsize=(10.40, 2.08), compact=True)
        fig_panel.savefig(panel_png, dpi=300, facecolor="#FFFFFF")
        out["panel_png"] = str(panel_png)

    return out
