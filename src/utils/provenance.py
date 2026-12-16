# -*- coding: utf-8 -*-
"""
provenance.py — Tracks per-dataset DATA_YEAR resolution, automatic prior-year
and bundled data/<SOURCE>/<YEAR>/ fallbacks, and formats dynamic layout notes.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import config


@dataclass
class SourceRecord:
    source_key: str
    display_name: str
    requested_year: int
    actual_year: int
    mode: str                 # "live" | "live_prior_year" | "local_archive"
    fell_back: bool
    record_count: int = 0
    vintage_label: str = ""   # e.g. "2025", "2020–2024", "2024 (prior-year fallback)"
    location: str = ""        # URL or repo-relative data/ path
    note: str = ""


@dataclass
class ProvenanceManifest:
    requested_data_year: int
    generated_utc: str = field(
        default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    baseline_wa_public_ports: int = 0
    expansion_target_ports: int = 0
    sources: Dict[str, SourceRecord] = field(default_factory=dict)

    def record(self, rec: SourceRecord):
        self.sources[rec.source_key] = rec

    def any_year_fallback(self) -> bool:
        return any(s.actual_year != s.requested_year for s in self.sources.values())

    def any_fallback(self) -> bool:
        return any(s.fell_back for s in self.sources.values())

    def is_cached_mode(self) -> bool:
        if not self.sources:
            return False
        non_afdc = [s for k, s in self.sources.items() if k != "afdc"]
        return bool(non_afdc) and all(s.mode == "local_archive" for s in non_afdc)

    def fallback_notes(self) -> List[str]:
        cached_all = self.is_cached_mode()
        notes = []
        for s in self.sources.values():
            if not s.fell_back:
                continue
            if cached_all:
                # In intentional cached-data mode, only list sources whose vintage differs from target year
                if s.actual_year != s.requested_year:
                    notes.append(f"{s.display_name}: {s.vintage_label or s.actual_year}")
                continue
            if s.mode == "local_archive":
                notes.append(f"{s.display_name}: bundled {s.vintage_label or s.actual_year} archive")
            elif s.actual_year > s.requested_year:
                notes.append(
                    f"{s.display_name}: current {s.vintage_label or s.actual_year} live layer"
                )
            else:
                notes.append(
                    f"{s.display_name}: {s.vintage_label or s.actual_year} "
                    f"(prior-year fallback from {s.requested_year})"
                )
        return notes

    def format_sources_strip(self) -> str:
        """Build the dynamic bottom-left Z3_Sources_Credits citation line."""
        cached_all = self.is_cached_mode()

        def _lbl(key, default_name):
            rec = self.sources.get(key)
            if not rec:
                return f"{default_name} ({self.requested_data_year})"
            v = rec.vintage_label or str(rec.actual_year)
            if rec.actual_year != rec.requested_year:
                return f"{default_name} ({v}*)"
            if (not cached_all) and rec.fell_back and rec.mode == "local_archive":
                return f"{default_name} ({v} archive)"
            return f"{default_name} ({v})"

        parts = [
            _lbl("afdc", "DOE AFDC"),
            _lbl("supercharge", "supercharge.info"),
            _lbl("wsdot_sr", "WSDOT SR 1:500K"),
            _lbl("wsdot_aadt", "WSDOT AADT"),
            _lbl("watech_parcels", "WaTech Parcels"),
            _lbl("acs_b25032", "Census ACS 5-Yr B25032"),
            _lbl("wa_counties", "WA DNR"),
            _lbl("pnw_roads", "OSM Roads"),
        ]
        line = (
            "Sources: " + " · ".join(parts)
            + " | WKID 2927"
            + f" | Target: {self.requested_data_year}"
        )
        if cached_all:
            line += " (cached; *yr fallback)" if self.any_year_fallback() else " (cached)"
        elif self.any_fallback():
            line += " (*fallback)"
        line += (
            " | Prepared for WA Governor / WSDOT"
            " | Author: UW GIS · Hao Shen · Dec 2026"
            " | Assisted by Gemini 4 Neon"
        )
        return line

    def format_plate_credits_line(self) -> str:
        """Build a concise single-line credit footer for intermediate methodology plates."""
        cached_all = self.is_cached_mode()
        mode_tag = (
            " (cached; *prior-yr fallback)" if (cached_all and self.any_year_fallback())
            else (" (cached)" if cached_all else (" (*fallback)" if self.any_fallback() else ""))
        )
        return (
            f"Projection: NAD 1983 HARN WA StatePlane S. (WKID 2927) · Target: {self.requested_data_year}{mode_tag}"
            " | Prepared for WA Governor / WSDOT | Author: UW GIS · Hao Shen · Dec 2026 | Assisted by Gemini 4 Neon"
        )

    def format_fallback_caveat(self) -> str:
        """Return a concise caveat bullet summarizing any year/offline fallbacks."""
        notes = self.fallback_notes()
        if self.is_cached_mode():
            if not notes:
                return (
                    f"• Cached Data Snapshot ({self.requested_data_year}): Built from bundled repo "
                    f"data/{self.requested_data_year}/ archives (reproducible offline mode)."
                )
            return (
                f"• Cached Data Snapshot (Target {self.requested_data_year}): Built from bundled repo archives; "
                f"prior vintages used where {self.requested_data_year} is unpublished ({'; '.join(notes)})."
            )
        if not notes:
            return (
                f"• Data Vintage ({self.requested_data_year}): All live sources resolved to "
                f"target year {self.requested_data_year} (AFDC sourced from repo {self.requested_data_year} snapshot)."
            )
        joined = "; ".join(notes)
        return (
            f"• Data Year Fallback (Target {self.requested_data_year}): "
            f"Where {self.requested_data_year} live releases were unavailable, the pipeline "
            f"automatically used the latest prior year or repo archive — {joined}."
        )

    def to_dict(self) -> dict:
        return {
            "requested_data_year": self.requested_data_year,
            "generated_utc": self.generated_utc,
            "baseline_wa_public_ports": self.baseline_wa_public_ports,
            "expansion_target_ports": self.expansion_target_ports,
            "sources": {k: asdict(v) for k, v in self.sources.items()},
        }

    def save_json(self, path: Optional[Path] = None) -> Path:
        out = Path(path or config.PROVENANCE_JSON_PATH)
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
        return out

    @classmethod
    def load_json(cls, path: Optional[Path] = None) -> Optional["ProvenanceManifest"]:
        src = Path(path or config.PROVENANCE_JSON_PATH)
        if not src.exists():
            return None
        with open(src, "r", encoding="utf-8") as f:
            raw = json.load(f)
        m = cls(
            requested_data_year=int(raw.get("requested_data_year", config.DEFAULT_DATA_YEAR)),
            generated_utc=raw.get("generated_utc", ""),
            baseline_wa_public_ports=int(raw.get("baseline_wa_public_ports", 0)),
            expansion_target_ports=int(raw.get("expansion_target_ports", 0)),
        )
        for k, v in raw.get("sources", {}).items():
            m.sources[k] = SourceRecord(**v)
        return m

    def write_to_gdb(self, gdb_path: str):
        """Persist provenance records into V2_Data_Provenance GDB table (memory-staged, addOutputsToMap=False)."""
        import arcpy
        from src.utils.project_bootstrap import cleanup_memory, headless_gp_env, save_memory_to_gdb

        with headless_gp_env(gdb_path):
            mem_tbl = r"memory\V2_Data_Provenance_tmp"
            cleanup_memory([mem_tbl])
            arcpy.management.CreateTable("memory", "V2_Data_Provenance_tmp")
            fields = [
                ("Source_Key", "TEXT", 40),
                ("Display_Name", "TEXT", 80),
                ("Requested_Year", "LONG", None),
                ("Actual_Year", "LONG", None),
                ("Mode", "TEXT", 30),
                ("Fell_Back", "SHORT", None),
                ("Record_Count", "LONG", None),
                ("Vintage_Label", "TEXT", 80),
                ("Location", "TEXT", 255),
                ("Note", "TEXT", 255),
            ]
            for fname, ftype, flen in fields:
                if flen:
                    arcpy.management.AddField(mem_tbl, fname, ftype, field_length=flen)
                else:
                    arcpy.management.AddField(mem_tbl, fname, ftype)

            with arcpy.da.InsertCursor(mem_tbl, [f[0] for f in fields]) as cur:
                for rec in self.sources.values():
                    cur.insertRow([
                        rec.source_key[:40],
                        rec.display_name[:80],
                        int(rec.requested_year),
                        int(rec.actual_year),
                        rec.mode[:30],
                        1 if rec.fell_back else 0,
                        int(rec.record_count),
                        (rec.vintage_label or str(rec.actual_year))[:80],
                        rec.location[:255],
                        rec.note[:255],
                    ])
            save_memory_to_gdb(mem_tbl, gdb_path, config.TBL_PROVENANCE, is_table=True)
            cleanup_memory([mem_tbl])


def find_local_archive_dir(
    source_folder: str,
    target_year: int,
    data_root: Optional[Path] = None,
) -> Tuple[Optional[Path], Optional[int]]:
    """
    Locate the best matching year directory under data/<source_folder>/<YEAR>/
    with YEAR <= target_year (falling back to the earliest available year only
    if every archived year is > target_year).
    """
    base = Path(data_root or config.DATA_DIR) / source_folder
    if not base.exists() or not base.is_dir():
        return None, None

    year_dirs = []
    for child in base.iterdir():
        if child.is_dir() and child.name.isdigit():
            # Require at least one non-hidden file inside
            has_files = any(p.is_file() and not p.name.startswith(".") for p in child.iterdir())
            if has_files:
                year_dirs.append((int(child.name), child))

    if not year_dirs:
        return None, None

    prior_or_eq = [pair for pair in year_dirs if pair[0] <= int(target_year)]
    if prior_or_eq:
        best_year, best_dir = max(prior_or_eq, key=lambda x: x[0])
        return best_dir, best_year

    best_year, best_dir = min(year_dirs, key=lambda x: x[0])
    return best_dir, best_year
