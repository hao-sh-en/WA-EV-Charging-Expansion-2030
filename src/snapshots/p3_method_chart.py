# -*- coding: utf-8 -*-
"""
p3_method_chart.py — Priority 3 Binary Dasymetric Walkshed & Hamilton L2 Allocation chart.

Pure-Python + headless Matplotlib (`matplotlib.figure.Figure` + `FigureCanvasAgg`;
NEVER imports `matplotlib.pyplot`, per ArcGIS Pro 3.7 UI-thread safety rules).

Matches exact Map_Method_P3_DasymetricWalkshed palette:
  - Cool Blue (#3B82F6) = Existing public L2 400 m walkshed coverage (served renters)
  - Rose-Red (#E11D48)  = Unserved Code 13 apartment renter households (>400 m from L2)
"""

from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Patch

import config


def _draw_p3_figure(
    county_rows: List[Dict],
    fallback_pct: float,
    data_year: int,
    figsize: Tuple[float, float],
    compact: bool = False,
) -> Figure:
    """
    county_rows: list of dicts with keys:
      County, MF5_Renter_Tot, MF5_Renter_Srv, MF5_Renter_Uns, Pct_Uns_MF5R, P3_New_L2_Ports
    """
    fig = Figure(figsize=figsize, dpi=300, facecolor="#FFFFFF")
    FigureCanvasAgg(fig)

    tot_renters = sum(int(r.get("MF5_Renter_Tot", 0)) for r in county_rows)
    srv_renters = sum(int(r.get("MF5_Renter_Srv", 0)) for r in county_rows)
    uns_renters = sum(int(r.get("MF5_Renter_Uns", 0)) for r in county_rows)
    tot_ports = sum(int(r.get("P3_New_L2_Ports", 0)) for r in county_rows)
    funded_cnt = sum(1 for r in county_rows if int(r.get("P3_New_L2_Ports", 0)) > 0)
    zero_cnt = len(county_rows) - funded_cnt

    pct_srv = (srv_renters / float(max(1, tot_renters))) * 100.0
    pct_uns = (uns_renters / float(max(1, tot_renters))) * 100.0
    direct_pct = max(0.0, 100.0 - float(fallback_pct))

    # Top counties sorted by unserved 5+ unit renter households
    n_top = 6 if compact else 8
    top_rows = sorted(county_rows, key=lambda r: -int(r.get("MF5_Renter_Uns", 0)))[:n_top]
    top_rows = list(reversed(top_rows))  # bottom-to-top for barh

    if compact:
        ax1 = fig.add_axes([0.115, 0.20, 0.305, 0.47])
        ax2 = fig.add_axes([0.525, 0.20, 0.365, 0.48])
    else:
        ax1 = fig.add_axes([0.125, 0.20, 0.310, 0.60])
        ax2 = fig.add_axes([0.545, 0.16, 0.330, 0.65])

    # -------------------------------------------------------------------------
    # Left Panel: Statewide Binary Dasymetric Walkshed & Anchoring Split (%)
    # -------------------------------------------------------------------------
    ax1.set_facecolor("#FAFBFD")
    bar_h = 0.48

    # Bar 1 (top): 400 m Walkshed split (Served blue vs Unserved rose-red)
    ax1.barh(1, pct_srv, height=bar_h, color="#3B82F6", alpha=0.84, edgecolor="#1D4ED8", linewidth=0.8, zorder=3)
    ax1.barh(1, pct_uns, left=pct_srv, height=bar_h, color="#E11D48", alpha=0.86, edgecolor="#9F1239", linewidth=0.8, zorder=3)

    # Bar 0 (bottom): WaTech DOR Code 13 Anchoring Precision
    ax1.barh(0, direct_pct, height=bar_h, color="#475569", alpha=0.88, edgecolor="#1E293B", linewidth=0.8, zorder=3)
    ax1.barh(0, max(0.5, float(fallback_pct)), left=direct_pct, height=bar_h, color="#CBD5E1", edgecolor="#64748B", linewidth=0.7, zorder=3)

    ax1.set_xlim(0, 100)
    ax1.set_ylim(-0.55, 1.58)
    ax1.set_yticks([1, 0])
    ax1.set_yticklabels(
        ["400 m L2\nWalkshed", "Code 13\nAnchoring"],
        fontsize=8.0 if compact else 8.8,
        fontweight="semibold",
        fontname=config.FONT_FAMILY,
        color="#1E293B",
    )
    ax1.set_xticks([0, 25, 50, 75, 100])
    ax1.set_xticklabels(["0%", "25%", "50%", "75%", "100%"], fontsize=8.0 if compact else 8.4, fontname=config.FONT_FAMILY, color="#334155")
    ax1.xaxis.grid(True, linestyle="-", linewidth=0.5, color="#E2E8F0", zorder=1)
    ax1.set_axisbelow(True)
    ax1.set_title(
        f"Statewide Split ({tot_renters:,} Renters)",
        fontsize=8.3 if compact else 9.6,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#0F172A",
        pad=5 if compact else 8,
        loc="left",
    )

    fs_in = 7.6 if compact else 8.5
    ax1.text(pct_srv * 0.5, 1, f"Served\n{pct_srv:.1f}%", ha="center", va="center",
             fontsize=fs_in, fontweight="bold", fontname=config.FONT_FAMILY, color="#FFFFFF", zorder=5)
    ax1.text(pct_srv + pct_uns * 0.5, 1, f"Unserved (>400 m)\n{pct_uns:.1f}% ({uns_renters/1000:.0f}k)", ha="center", va="center",
             fontsize=fs_in, fontweight="bold", fontname=config.FONT_FAMILY, color="#FFFFFF", zorder=5)
    ax1.text(direct_pct * 0.48, 0, f"Direct Code 13 Apt Match: {direct_pct:.1f}% (Fallback {fallback_pct:.1f}%)",
             ha="center", va="center", fontsize=7.2 if compact else 8.0, fontweight="bold", fontname=config.FONT_FAMILY, color="#FFFFFF", zorder=5)

    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax1.spines[sp].set_color("#94A3B8")
        ax1.spines[sp].set_linewidth(0.7)

    # -------------------------------------------------------------------------
    # Right Panel: Top Counties — Served vs Unserved Renters & Hamilton +L2 Ports
    # -------------------------------------------------------------------------
    ax2.set_facecolor("#FAFBFD")
    ys2 = np.arange(len(top_rows))
    srv_k = [int(r.get("MF5_Renter_Srv", 0)) / 1000.0 for r in top_rows]
    uns_k = [int(r.get("MF5_Renter_Uns", 0)) / 1000.0 for r in top_rows]
    tot_k = [s + u for s, u in zip(srv_k, uns_k)]
    max_k = max(tot_k) if tot_k else 1.0

    ax2.barh(ys2, srv_k, height=0.64, color="#3B82F6", alpha=0.84, edgecolor="#1D4ED8", linewidth=0.65, label="Served ≤400 m", zorder=3)
    ax2.barh(ys2, uns_k, left=srv_k, height=0.64, color="#E11D48", alpha=0.86, edgecolor="#9F1239", linewidth=0.65, label="Unserved >400 m", zorder=3)

    ax2.xaxis.grid(True, linestyle="-", linewidth=0.5, color="#E2E8F0", zorder=1)
    ax2.set_axisbelow(True)
    ax2.set_xlim(0, max_k * 1.06)
    ax2.set_yticks(ys2)
    ax2.set_yticklabels(
        [str(r.get("County", "")) for r in top_rows],
        fontsize=8.0 if compact else 8.8,
        fontweight="semibold",
        fontname=config.FONT_FAMILY,
        color="#1E293B",
    )
    ax2.tick_params(axis="x", labelsize=8.0 if compact else 8.4, colors="#334155")
    ax2.set_xlabel("5+ Unit Renter Households (Thousands)", fontsize=8.0 if compact else 8.8, fontweight="bold", fontname=config.FONT_FAMILY, color="#1E293B")
    ax2.set_title(
        f"Top {n_top} Counties: Renters & Hamilton L2 Awards (+{tot_ports:,} Total)",
        fontsize=8.3 if compact else 9.6,
        fontweight="bold",
        fontname=config.FONT_FAMILY,
        color="#0F172A",
        pad=5 if compact else 8,
        loc="left",
    )

    # Right-side port + unserved % badge outside bar end
    for i, r in enumerate(top_rows):
        tk = tot_k[i]
        p_award = int(r.get("P3_New_L2_Ports", 0))
        u_pct = float(r.get("Pct_Uns_MF5R", 0.0))
        ax2.text(
            tk + max_k * 0.025,
            i,
            f"+{p_award} L2 ({u_pct:.0f}% uns.)",
            ha="left",
            va="center",
            fontsize=7.6 if compact else 8.3,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
            clip_on=False,
            zorder=5,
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
            f"Priority 3 Binary Dasymetric Anchoring & Hamilton Allocation ({data_year})  ·  "
            f"{uns_renters:,} Unserved Renters ({pct_uns:.1f}%) → +{tot_ports:,} New L2 Ports ({funded_cnt} Funded, {zero_cnt} Rural 0-Port Counties)",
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
            "Blue = served ≤400 m (~5-min walk) of existing public L2 | Rose-red = unserved Code 13 apartments (>400 m) | "
            "Excludes Code 14 condos (RCW 64.90.513) & Code 16 hotels",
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
            f"Priority 3 Multifamily L2 Access: Binary Dasymetric Walkshed & Hamilton Allocation ({data_year})",
            ha="left",
            va="top",
            fontsize=11.8,
            fontweight="bold",
            fontname=config.FONT_FAMILY,
            color="#0F172A",
        )
        fig.text(
            0.055,
            0.900,
            f"ACS B25032 renters anchored to WaTech Code 13 apartments ({direct_pct:.1f}% match) vs. 400 m L2 walksheds · "
            f"+{tot_ports:,} ports ({funded_cnt} funded, {zero_cnt} rural 0-port)",
            ha="left",
            va="top",
            fontsize=8.5,
            fontname=config.FONT_FAMILY,
            color="#475569",
        )
        handles = [
            Patch(facecolor="#3B82F6", alpha=0.84, edgecolor="#1D4ED8", label="Served ≤400 m of Existing Public L2 (Blue)"),
            Patch(facecolor="#E11D48", alpha=0.86, edgecolor="#9F1239", label="Unserved >400 m Code 13 Apartment Renters (Rose-Red)"),
        ]
        fig.legend(
            handles=handles,
            loc="lower center",
            bbox_to_anchor=(0.50, 0.018),
            ncol=2,
            frameon=False,
            prop={"family": config.FONT_FAMILY, "size": 8.3},
        )

    return fig


def render_p3_methodology_chart(
    county_rows: List[Dict],
    fallback_pct: float,
    data_year: int,
    standalone_png: str,
    standalone_pdf: Optional[str] = None,
    panel_png: Optional[str] = None,
) -> Dict[str, str]:
    """Export standalone 300 DPI PNG/PDF + compact embedded Plate 3 methodology chart."""
    if not county_rows:
        raise ValueError("Cannot render P3 methodology chart: county_rows is empty.")
    out: Dict[str, str] = {}
    Path(standalone_png).parent.mkdir(parents=True, exist_ok=True)

    fig_full = _draw_p3_figure(county_rows, fallback_pct, data_year, figsize=(9.6, 5.2), compact=False)
    fig_full.savefig(standalone_png, dpi=300, facecolor="#FFFFFF")
    out["chart_png"] = str(standalone_png)

    if standalone_pdf:
        Path(standalone_pdf).parent.mkdir(parents=True, exist_ok=True)
        fig_full.savefig(standalone_pdf, facecolor="#FFFFFF")
        out["chart_pdf"] = str(standalone_pdf)

    if panel_png:
        Path(panel_png).parent.mkdir(parents=True, exist_ok=True)
        fig_panel = _draw_p3_figure(county_rows, fallback_pct, data_year, figsize=(10.40, 2.08), compact=True)
        fig_panel.savefig(panel_png, dpi=300, facecolor="#FFFFFF")
        out["panel_png"] = str(panel_png)

    return out
