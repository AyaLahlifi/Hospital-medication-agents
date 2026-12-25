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
The dashboard never does this: it has no reset button (see "Reset view" below).

### Windows (PowerShell)

```powershell
cd C:\path\to\Hospital-medication-agents-main
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1          # if blocked: Set-ExecutionPolicy -Scope Process Bypass
python -m pip install -r requirements.txt
if (-not (Test-Path db\hospital.db)) { python db\seed.py }   # only the first time
streamlit run app.py
```

## Dashboard

- **Sign-in.** On the first start the dashboard asks for an administrator account (user name and a
  password of at least 8 characters, typed twice). The administrator adds pharmacist and read-only
  accounts in the menu, *Tools*. Accounts are stored as salted PBKDF2 hashes in `db/security.db`
  (never in `hospital.db`); five wrong passwords lock an account for five minutes. This is a local
  prototype sign-in, **not** hospital-grade authentication (no HTTPS by itself, no single sign-on,
  no two-factor authentication; anyone with access to the computer can read the database files).
- **Run agents** runs one agent cycle; **Next day** moves the simulated date forward by one day after a
  confirmation (it can run the agents right after if the box is ticked); **Reset view** only clears
  filters, selections and open panels — it never touches the database.
- **Overview**: key figures, *Needs your attention* (pending decisions, proposals out of date,
  uncovered requests), decision cards with organised explanations (checks, risks, plan, the agent's
  record in a fold, and why a department was not used as a sender) and an *if approved* estimate,
  and alerts with one action each.
- **Agent messages** (right column): one button per agent (St, Fc, Pr, Pl, Rd, Ex, Co) and *All*,
  messages grouped by simulated day, short summary first and *Why · details* for the checks, risks,
  plan and the agent's original record.
- **Live hospital**: real transfers only (awaiting approval / approved today) and their route for the
  selected medicine; *Expand* opens a large view.
- **Requests → Restock**: shortages and uncovered quantities, then a request that the agents handle at
  their next run (stock only increases when a supplier delivery is recorded in Movements).
- **Stock**: list, detail with FEFO lots and an expiry line (expired lots → disposal form), Quiet / Normal / Busy comparison.
- **Movements**: events and the movement ledger.
- **Roles**: admin (everything + accounts), pharmacist (all pharmacy actions), viewer (read only: every write
  button is disabled and refused again on the server side).
- **Search** (menu): medicines, request ids and batch numbers (a GS1 barcode scanner works too).

Every write goes through `dashboard/actions.py` (page-version check, database check, one write at a
time) and the existing agent functions. Details of the 24/12 changes: `CHANGES.md`.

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
