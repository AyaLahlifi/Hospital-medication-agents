# MediLink — Hospital Medication Agents

A multi-agent decision-support prototype that helps a hospital pharmacy monitor stock and plan safe medication transfers between departments. It forecasts seven-day needs, ranks requests, finds possible donors and explains each proposal in a Streamlit dashboard.

> **The pharmacist remains the decision-maker.** No transfer happens without their approval.

## Architecture

```mermaid
flowchart TD
    PH([Pharmacist]) -->|Events and requests| ST[Stock]
    ST --> FC[Forecast] --> PR[Priority] --> PL[Planning] --> RD[Redistribution] --> EX[Expiry Optimization] --> CO[Coordinator]
    CO -->|Proposals and explanations| PH
    PH -->|Approve or reject| ST
```

| Agent | Role |
|---|---|
| **Stock** | Manages batches, movements and alerts; performs all stock updates |
| **Forecast** | Estimates low, expected and high demand for the next seven days |
| **Priority** | Ranks requests by urgency, then submission time |
| **Planning** | Detects early shortages and high-demand risks |
| **Redistribution** | Finds valid donors and explains rejections |
| **Expiry Optimization** | Selects the transfer plan, considering coverage, expiry and cost |
| **Coordinator** | Rechecks constraints, records proposals and escalates uncovered needs |

## Safety rules

- Transferable surplus: `max(0, stock - safety_stock - next_7_days_needs)`
- Expired batches are never used; eligible batches follow FEFO (First Expired, First Out).
- The same units cannot be promised to two requests.
- Constraints are checked again at approval; some medications need an extra confirmation.
- Needs that cannot be safely covered are escalated.

## Quick start

Requires Python 3.12 (recommended).

```bash
git clone <https://github.com/AyaLahlifi/Hospital-medication-agents.git>
cd Hospital-medication-agents
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python db/seed.py                # initialize the database
streamlit run app.py             # open the dashboard
```

`python db/seed.py --reset` restores the initial data and **erases all recorded events and decisions**.

## Command line

```bash
python -m agents.coordinator run              # run a full decision cycle
python -m agents.coordinator pending          # list pending proposals
python -m agents.coordinator approve REC001   # add --confirm if required
python -m agents.coordinator reject REC001
python db/pharmacy.py status                  # date, alerts and forecast status
python db/simulate_history.py                 # synthetic consumption history
pytest                                        # run the tests
```

To use another database, set the `MEDILINK_DB_PATH` environment variable.

## Project structure

```text
agents/      the seven agents
dashboard/   Streamlit interface
data/        initial CSV data and configuration
db/          SQLite database and scripts
tests/       automated tests
app.py       dashboard entry point
```

## Team

| Member | Contribution |
|---|---|
| Imane EL ALLAOUI | Data model and Stock Agent |
| Aya LAHLIFI | Forecast, Priority, Planning and Redistribution Agents |
| Aya DAROUICH | Expiry Optimization Agent and Coordinator |
| Fatima Zahra BELHAIBA | Dashboard and test harness |

## Limitations

This is an academic prototype using synthetic stock and demand data. It is not validated for clinical or production use and does not replace hospital pharmacy procedures or professional judgment.
