#!/usr/bin/env python
"""Batch recompute of the productionized macro-factor tilt (Layer A).

Scheduler is off in prod, so run this from the worker (or wire into a nohup loop):
    PYTHONPATH=. python scripts/run_macro_factor_tilt.py
"""
from __future__ import annotations
import logging
from app.engines.macro_factor_tilt import run_macro_factor_tilt

logging.basicConfig(level=logging.INFO)
if __name__ == "__main__":
    print(run_macro_factor_tilt())
