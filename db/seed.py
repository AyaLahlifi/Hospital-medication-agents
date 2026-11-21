import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # racine du projet

from agents.stock_agent import seed_database  # noqa: E402

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="reconstruit la base depuis les CSV")
    seed_database(reset=parser.parse_args().reset)
