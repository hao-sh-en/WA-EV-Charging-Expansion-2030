# -*- coding: utf-8 -*-
"""
state_check.py — Optional wrapper around local arcgis_pro_state_reporter
for validating WKID 2927, layer renderers, and zero [OVERFLOW!] on layouts.
"""

from pathlib import Path
import sys

LOCAL_REPORTER_PATH = Path(r"C:\Users\blueh\Local_Documents\ArcGIS\Packages\arcgis-pro-state-reporter")


def run_state_report(out_path=None):
    """Run arcgis_pro_state_reporter if installed locally; return report path or None."""
    if LOCAL_REPORTER_PATH.exists() and str(LOCAL_REPORTER_PATH) not in sys.path:
        sys.path.insert(0, str(LOCAL_REPORTER_PATH))
    try:
        import arcgis_pro_state_reporter as reporter
    except ImportError:
        print("[state_check] arcgis_pro_state_reporter not installed in this Python env; skipping.")
        return None

    for fn_name in ("generate_report", "write_report", "main"):
        fn = getattr(reporter, fn_name, None)
        if callable(fn):
            try:
                res = fn(out_path) if out_path else fn()
                return res
            except TypeError:
                return fn()
    return None
