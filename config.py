from pathlib import Path

ROOT = Path(__file__).resolve().parent      # dossier contenant ce fichier
DATA_DIR = ROOT / "data"                     # CSV source (versionnés dans Git)
DB_PATH = ROOT / "db" / "hospital.db"        # généré par db/seed.py (ignoré par Git)
RESULTS_DIR = ROOT / "results"               # sorties générées (ignorées par Git)

SCENARIOS = ("low", "expected", "high")