import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"

DB_PATH = Path(os.environ.get("MEDILINK_DB_PATH", ROOT / "db" / "hospital.db"))
RESULTS_DIR = ROOT / "results"

SCENARIOS = ("low", "expected", "high")