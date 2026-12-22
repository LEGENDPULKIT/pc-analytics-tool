"""Reproducible synthetic and public workload benchmarks."""

from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
WORK = PROJECT / ".local" / "benchmarks"
RESULTS = PROJECT / "docs" / "results"
