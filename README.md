# Hospital Medication Agents

A **multi-agent system** that helps a hospital pharmacy move medicines between departments **safely**.
It tracks stock, forecasts the next 7 days, ranks requests, proposes safe transfers, and the **pharmacist always decides**.

---

## How it works

```mermaid
flowchart TD
    PH(["Pharmacist"])
    ST["<b>Stock Agent</b> · Imane<br/>only agent that changes stock<br/>alerts · surplus"]
    FC["<b>Forecast Agent</b> · Aya L.<br/>needs of the next 7 days"]
    PR["<b>Priority Agent</b> · Aya L.<br/>who goes first"]
    PL["<b>Planning Agent</b> · Aya L.<br/>early shortages · busy-week risk"]
    RD["<b>Redistribution Agent</b> · Aya L.<br/>who can safely give what"]
    EX["<b>Expiry Optimization</b> · Aya D.<br/>greedy search · best plan"]
    CO["<b>Coordinator</b> · Aya D.<br/>final check · proposals · escalations"]

    PH -- "delivery · exit · disposal<br/>planned need · next day" --> ST
    ST --> FC --> PR --> PL --> RD --> EX --> CO
    CO -- "proposals" --> PH
    PH -- "approve / reject" --> ST

    classDef done fill:#d8f0e3,stroke:#16a673,color:#14262e
    classDef todo fill:#f1f1f1,stroke:#999,stroke-dasharray:5 4,color:#14262e
    class ST,FC,PR,PL,RD,EX,CO done
```

**Safety:** only the Stock Agent writes to the database · hard constraints are checked twice (when candidates are made, and again at approval) · a critical request is escalated, never forced.

---

## The agents

| Agent                   | Question it answers                               | Example from our data                                                |
| ----------------------- | ------------------------------------------------- | -------------------------------------------------------------------- |
| **Stock**               | What do we have? What's wrong?                    | 21 shortages, 4 expired batches                                      |
| **Forecast** _(added)_  | What will each department use in the next 7 days? | Paracétamol in Surgery: 29 / 32 / 38 per week (calm / normal / busy) |
| **Priority**            | Which request first?                              | critical → high → normal → low, then first come first served         |
| **Planning**            | Who will run short soon?                          | Médecine générale: 20 in stock, needs 25 → alert now                 |
| **Redistribution**      | Who can safely give what?                         | Urgences gets 15 from Chirurgie; 14 rejections, each explained       |
| **Expiry Optimization** | Which plan is best? (greedy search, §5.2 order: coverage → expiry → transfers → cost) | one transfer (cost 5) beats two (cost 8)                             |
| **Coordinator**         | Runs everything, re-checks all hard constraints, asks the pharmacist | 17 proposals, R009 and R007 escalated                                |

**Shared rule:** `surplus = max(0, stock − safety stock − needs of the next 7 days)`

---

## How a source is checked

For each request, the Redistribution Agent tests every other location:

```mermaid
flowchart LR
    Q["Request<br/>e.g. 15 × Paracétamol<br/>for Urgences"] --> A{"Batch<br/>expired?"}
    A -- yes --> R1["Rejected"]
    A -- no --> B{"Location needs<br/>this medicine itself?"}
    B -- yes --> R2["Not used"]
    B -- no --> C{"Spare stock<br/>left?"}
    C -- no --> R3["Rejected"]
    C -- yes --> D{"Still safe in<br/>a busy week?"}
    D -- no --> F["Candidate, flagged"]
    D -- yes --> OK["Candidate"]

    classDef bad fill:#fbe3e4,stroke:#e5484d,color:#14262e
    classDef warn fill:#fdf3d9,stroke:#e0a10a,color:#14262e
    classDef good fill:#d8f0e3,stroke:#16a673,color:#14262e
    class R1,R2,R3 bad
    class F warn
    class OK good
```

Batches are used oldest-first (FEFO). If departments can't cover the request, the central pharmacy is checked, then the rest is escalated to the supplier.

---

## A living hospital

Stock changes through **events**, and the needs are **recomputed every day**:

```mermaid
flowchart LR
    E["Pharmacist event<br/>delivery · exit · disposal<br/>planned need · next day"] --> S["Stock Agent<br/>checks, then updates<br/>stock + ledger + history"]
    S --> F["Forecast Agent<br/>last 8 weeks of exits<br/>+ known planned needs"]
    F --> N["Needs of the next 7 days<br/>low · expected · high"]
    N --> A["Other agents<br/>use the new needs"]
```

- **expected** = average week · **low** = calm week (25th percentile) · **high** = busy week (90th percentile)
- With less than 4 weeks of history, the declared needs from the CSV are used, so day-1 results are unchanged.
- When the clock moves forward, batches expire on their own and the 7-day window slides.

---

## Run it

```bash
python -m venv .venv && .venv\Scripts\activate   # Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python db/seed.py --reset        # starting database
pytest                           # 119 tests
```

| Command                                  | What it does                                                                          |
| ---------------------------------------- | ------------------------------------------------------------------------------------- |
| `python -m agents.forecast_agent`        | needs of the next 7 days                                                              |
| `python -m agents.redistribution_agent`  | candidates, rejections, coverage                                                      |
| `python -m agents.expiry_agent`          | best plan per request + greedy vs reference comparison                                |
| `python -m agents.coordinator`           | full cycle: proposals and escalations (also: `pending`, `approve REC001 [--confirm]`, `reject REC001`) |
| `python db/pharmacy.py exit M001 D01 12` | record an exit (also: `delivery`, `discard`, `plan`, `add-med`, `next-day`, `status`) |
| `python db/simulate_history.py`          | 8 weeks of **synthetic** history, for the demo only                                   |

---

## Project files

```
agents/   stock · forecast · priority · planning · redistribution · expiry · coordinator
db/       seed.py · pharmacy.py (pharmacist commands) · simulate_history.py (demo) · examples/
data/     starting CSV files (frozen, used by the tests)
tests/    one test file per agent + test_events_forecast.py
docs/     PROGRESS_REPORT.md (detailed progress, decisions, scenarios)
```

---

## Team

| Member                | Part                                         | Status                                    |
| --------------------- | -------------------------------------------- | ----------------------------------------- |
| Imane EL ALLAOUI      | Data model, Stock Agent                      | ✅                                        |
| Aya LAHLIFI           | Priority, Planning, Redistribution, Forecast | ✅                                        |
| Aya DAROUICH          | Expiry Optimization, Coordinator             | ✅                                        |
| Fatima Zahra BELHAIBA | Dashboard, test harness                      | ⏳                                        |

**Next:** Streamlit dashboard with event forms and a "Next day" button, calling `coordinator.run_cycle()`, `pending_proposals()`, `approve()` and `reject()`.