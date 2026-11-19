# Hospital Medication Agents

Prototype of a **knowledge-based multi-agent system** that manages and redistributes medicines between the departments of a simulated hospital (Morocco).
The system tracks stock continuously, forecasts the needs of the next 7 days, detects shortages and expiries, ranks requests, proposes safe transfers between departments, and always leaves the final decision to the pharmacist.

> No machine-learning model is trained. Decisions rely on facts (the database), explicit rules, hard constraints, simple statistics on history, and search. Every proposal and every rejection comes with its reason.

**Status as of 19/11/2026**

- 6 of 7 agents written: Stock, Priority, Planning, Redistribution, Forecast, Expiry. The Coordinator is still to do.
- The hospital is now **"living"**: stock changes through events entered by the pharmacist, the clock moves forward, and the needs of the next 7 days are recomputed every day.
- Tests: **76 passing** on the main branch, plus 18 for the Expiry agent (being merged), for a total of **94**.
- Still to do: the Coordinator and the Streamlit dashboard.

---

## 1. Team and roles

| Member | Responsibility | Status |
|---|---|---|
| Imane EL ALLAOUI | Data model, synthetic data, **Stock Agent** | ✅ Done (reviewed, strengthened, then extended with events) |
| Aya LAHLIFI | **Priority, Planning and Redistribution Agents**, then the **Forecast Agent** and the living hospital | ✅ Done |
| Aya DAROUICH | **Expiry Optimization**, search, **Coordinator** | ✅ Expiry written and reviewed (being merged) · ⏳ Coordinator to do |
| Fatima Zahra BELHAIBA | **Dashboard** and test harness | ⏳ To do (a visual prototype exists) |

---

## 2. Architecture

The agents run in this order and exchange **messages in a shared format** (§5.1: `ALERT`, `REQUEST`, `CANDIDATE`, `REJECTION`, `RECOMMENDATION`, `ESCALATION`), built by `make_message()`.

```
 Pharmacist: delivery, exit, disposal, planned need, new medicine, next day
        │
        ▼
 Stock Agent ──► checks, then updates the stock + the movements ledger + the history
        │
        ▼
 Forecast Agent ──► needs of the next 7 days (low / expected / high), recomputed every day
        │
        ▼
 Stock Agent ──► alerts (shortage, overstock, expired, near expiry) + transferable surplus
        │
        ▼
 Priority Agent ──► order in which requests are handled
        │
        ▼
 Planning Agent ──► early-shortage alerts + high-demand risk
        │
        ▼
 Redistribution Agent ──► safe candidates + explained rejections + coverage / escalation
        │
        ▼
 Expiry Optimization Agent ──► best plan (greedy / exhaustive search)
        │
        ▼
 Coordinator (to do) ──► re-checks, records, escalates, asks for approval
        │
        ▼
 Pharmacist ──► approves / rejects ──► Stock Agent updates the stock + history
```

**Safety rules:**

- Only the **Stock Agent** writes to the database. All other agents read and propose.
- Every event is checked before it is recorded, and every write happens in **a single transaction** (all or nothing).
- Hard constraints are checked **twice**: when candidates are generated (Redistribution), and again at approval (Stock Agent).
- A **critical** request never overrides a hard constraint: it is escalated instead.

**Definition shared by every agent (§6.2):**

```
transferable surplus = max(0, non-expired stock − safety stock − needs of the next 7 days)
```

---

## 3. Setup and commands

Run every command from the folder that contains `pytest.ini`.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt

python db/seed.py --reset         # builds db/hospital.db from data/*.csv (starting state)
pytest -v                         # 76 tests expected (94 with the Expiry agent)
```

**The agents:**

```bash
python -m agents.forecast_agent            # needs of the next 7 days
python -m agents.stock_agent --reset       # alerts + surplus (3 scenarios)
python -m agents.priority_agent            # order of the requests
python -m agents.planning_agent            # early shortages + risk
python -m agents.redistribution_agent      # candidates, rejections, coverage
python -m agents.expiry_agent              # optimized plan
```

**Events entered by the pharmacist** (until the dashboard forms exist):

```bash
python db/pharmacy.py delivery M008 PH01 LOT-2207 200 2027-12-31   # delivery received
python db/pharmacy.py exit M001 D01 12                              # exit / consumption
python db/pharmacy.py discard B0037                                 # batch destroyed
python db/pharmacy.py plan M003 D02 30 2026-10-14 "12 operations"   # need known in advance
python db/pharmacy.py add-med db/examples/new_medication.json       # new medicine + thresholds
python db/pharmacy.py next-day --days 1                             # move the clock forward
python db/pharmacy.py status                                        # today's state
```

**For the demo:** `python db/simulate_history.py` creates 8 weeks of **synthetic** consumption history (see § 5, step 8).

Results are exported as CSV files in `results/<date>_<agent>/`.
**Not versioned** (`.gitignore`): `db/hospital.db`, `results/`, `.venv/`, `__pycache__/`.
**Don't open the CSV files in `data/` with Excel**: it can change the encoding and the date format.

---

## 4. Project structure

```
agents/
  stock_agent.py           Imane    database, alerts, surplus, messages, approval / rejection,
                                    pharmacist events, movements ledger
  priority_agent.py        Aya L.   request ranking (FR-05)
  planning_agent.py        Aya L.   residual need, early shortage (FR-06), S15 risk
  redistribution_agent.py  Aya L.   candidates, explained rejections, pharmacy fallback, escalation (FR-07)
  forecast_agent.py        Aya L.   needs of the next 7 days, sliding window
  expiry_agent.py          Aya D.   cost function, greedy / exhaustive search (FR-08), being merged
  coordinator.py           Aya D.   to do
db/
  seed.py                  builds / rebuilds the database from the CSV files
  pharmacy.py              events entered by the pharmacist
  simulate_history.py      synthetic consumption history (demo)
  examples/new_medication.json   example of adding a medicine
data/                      starting CSV files (frozen dataset, used by the tests)
tests/                     pytest tests
config.py                  paths (DATA_DIR, DB_PATH, RESULTS_DIR)
pytest.ini                 lets you run `pytest` directly
app.py                     Streamlit dashboard (to do)
```

### Database tables

| Table | Content | Filled by |
|---|---|---|
| `medication`, `department`, `transfer_cost` | catalogue, locations, cost of each route | starting CSV, `add_medication()` |
| `stock_batch` | **current** stock, batch by batch | starting CSV, then events and approved transfers |
| `stock_movement` *(new)* | **ledger** of every dated movement: delivery, exit, disposal, transfer | events and approved transfers |
| `threshold` | min / max / safety stock per medicine and location | starting CSV, `add_medication()` |
| `expected_need` | needs of the next 7 days; the `source` column says whether they are **declared** (CSV) or **forecast** (Forecast Agent) | starting CSV, Forecast Agent |
| `planned_need` *(new)* | needs **known in advance**: scheduled operations, treatments | `add_planned_need()` |
| `request`, `recommendation` | department requests, transfer proposals | starting CSV, agents, pharmacist |
| `history` | timestamped log of every event (FR-13) | every write by the Stock Agent |
| `config`, `priority_rules` | settings, priority table | starting CSV |

---

## 5. Progress, step by step

### Step 1: data model and Stock Agent (Imane)

- SQLite schema with integrity constraints (quantity ≥ 0, safety ≤ min ≤ max, valid urgency, source ≠ destination).
- CSV import in a single transaction. Invalid requests (R005: quantity 0, R006: quantity −2) are rejected and logged in the history (S10).
- Alerts: **21 shortages, 2 overstocks, 4 expired batches, 5 near expiry**. Transferable surplus in all 3 scenarios.
- Shared message format and shared rule codes (`HC_*`, `R_*`, `EXPIRY_FEFO`…).

### Step 2: review of member 1's code and fixes (31/10)

The review checked the results against `controle_coherence.csv` (everything matched) and found a safety problem:

| Problem found | Fix |
|---|---|
| Approval didn't check the source's surplus (a department could be emptied) | Surplus re-checked at proposal **and** at approval (FR-09) |
| A proposal could differ from its request | Medicine, destination and remaining quantity are checked |
| Cold-chain medicines and controlled drugs could be approved without any check | Explicit pharmacist confirmation (`handling_confirmed=True`) |
| A request's status never changed | `partially_fulfilled` / `fulfilled` after approval |
| `True` accepted as a quantity; urgencies hard-coded | Fixed; urgencies read from `priority_rules` |
| Plain `pytest` didn't work; `db/seed.py` was empty | Added `pytest.ini` and the seed script |

### Step 3: Priority Agent (Aya L., 01/11)

- Ranking: urgency rank (critical 1 → low 4), then arrival time, then `id_request`, so the result is always the same.
- Includes partly served requests, with their **remaining quantity**. An unknown urgency is refused.
- 16 requests ranked, the 5 critical ones first; R001 comes before R007 (S4).

### Step 4: Planning Agent (Aya L., 01/11)

- Residual stock = stock − needs of the week; residual need = max(0, min − residual).
- **Early-shortage alert** when residual < min while today's stock is still ≥ min (FR-06). Example S8: M010 in D04, 20 − 25 = −5, so 20 units are missing.
- **5 / 18 / 53 alerts** under low / expected / high demand.
- High-demand risk (S15): each transfer is classified `safe`, `flagged` or `rejected`.

### Step 5: Redistribution Agent (Aya L., 01/11)

- For each request, in Priority order, every other location is tested: expired batch → rejected; source that needs the same medicine itself → not used; no surplus → rejected with the numbers; risky under high demand → flagged.
- Batches split in **FEFO** order; central pharmacy only when departments can't cover the request; any missing quantity is escalated.
- Units are reserved between requests, so two requests never count the same stock (S4).
- Result: 16 requests → 13 served by departments, 1 by the pharmacy (R010), 1 partly served (R007, 5 escalated), 1 with no safe source (R009, 6 escalated). **14 rejections**, each with its reason.
- Key test: all 17 proposed transfers are saved **and approved** by the Stock Agent without a single error.

### Step 6: documentation and visual prototype (01/11 – 07/11)

- Handoff document for the team, with a diagram of the agent flow and a detailed diagram of each agent.
- **Animated hospital simulator** (isometric view, prototype outside Streamlit): departments flash by urgency, rejections are shown, delivery robots move the medicine, a live agent message feed, and an "I approve as pharmacist" mode. It replays the real results; Expiry and the Coordinator are still simulated in it.

### Step 7: Expiry Optimization Agent (Aya D., reviewed and fixed on 12/11)

- Alternative plans for each request (combinations of sources, FEFO within each source), then the best plan is chosen.
- **Lexicographic** cost function, in the order of §5.2:
  1. unmet units;
  2. **high-demand shortfall** (units that would cut into a source's reserves if the week is busy);
  3. near-expiry units used;
  4. number of transfers (per source);
  5. total cost;
  6. earliest expiry, to break a tie.
- Two strategies (§6.4): **greedy** (baseline) and **exhaustive** (reference). On the data, greedy = exhaustive on 16/16 requests; one test shows a case where greedy is worse (cost 5 vs 2).
- 18 tests. Being merged into the main branch.

### Step 8: a "living" hospital (Aya L., 19/11)

**The problem.** Until now, the system was a snapshot of **one frozen week**:
- stock only changed through approved transfers: no deliveries, no consumption, no disposals;
- the needs of the next 7 days came from a **fixed file** (`expected_need.csv`), as if the hospital announced them once and for all;
- the date never moved, so nothing could expire over time.

That isn't how a real hospital works.

**The solution, in three parts.**

**1. Stock changes through events entered by the pharmacist** (new functions in the Stock Agent):

| Function | Real-life event | Checks |
|---|---|---|
| `receive_delivery()` | delivery received | known medicine, thresholds defined, batch not expired |
| `record_exit()` | consumption by patients (oldest batch first, FEFO) | no more than the non-expired stock |
| `discard_batch()` | expired or damaged batch destroyed | batch exists and isn't empty |
| `add_planned_need()` | need known in advance (operations, treatments) | future date, reason required |
| `add_medication()` | new medicine | thresholds required for all 5 locations |
| `advance_day()` | the clock moves forward | — |

Each event is written, **in a single transaction**, to the current stock (`stock_batch`), to the **movements ledger** (`stock_movement`, new) and to the history. Approved transfers are written to the ledger too.

**2. Needs are forecast every day by the new Forecast Agent**, for every medicine and location, over a **sliding 7-day window**:
- **usual consumption**, computed from the exits of the last 8 weeks:
  - `expected` = average week;
  - `low` = 25th percentile (calm week);
  - `high` = 90th percentile (busy week);
  - rounded up, to reserve too much rather than too little;
- **plus known needs** in the window, added to all three scenarios because they are certain. Example: 12 operations = 30 × M003 in Surgery → 41 / 43 / 45;
- **start-up**: with less than 4 weeks of history, the declared needs from the CSV are used (the last declared week if the window has passed, never 0). On day 1 the results are therefore **identical** to before (S2: Surgery's surplus = 20).

This is descriptive statistics on the history, not a trained model.

**3. Time passes.** When the clock moves forward, batches expire on their own and the 7-day window slides. In the demo, after 18 days: 8 expired batches instead of 4, a new window from 29/10 to 05/11, and R009 (critical, with no source before) becomes served thanks to a delivery of 200 units to the pharmacy.

**What didn't change.** The forecast is written into the same table (`expected_need`), with a `source` column. A single rule, in `select_needs()` and in the approval check: **a forecast replaces the declared needs of the same medicine and location**, with no double counting. Priority, Planning, Redistribution and Expiry were therefore not modified.

**For the demo.** The dataset has no past consumption. `db/simulate_history.py` creates 8 weeks of **synthetic** exits around the declared needs, labelled `SYNTHETIC_HISTORY`, without changing today's stock. In a real hospital, this history builds up by itself from the exits recorded every day.

**18 tests added**: invalid events refused, FEFO for exits, thresholds required for a new medicine, expiry over time, forecast calculations, start-up identical to before, planned needs added to all 3 scenarios, no double counting, sliding window.

---

## 6. Scenarios from the specification

| Scenario | Expected behaviour | Covered by | Status |
|---|---|---|---|
| S1 | Shortage alert | Stock | ✅ |
| S2 | 15 units from Surgery to Emergency; Emergency stays below its minimum | Redistribution, Expiry | ✅ |
| S3 | Candidate above the surplus is rejected | Stock, Planning, Redistribution | ✅ |
| S4 | Competing requests: priority first, the rest escalated | Priority, Redistribution, Expiry | ✅ |
| S5 | Near-expiry alert | Stock | ✅ |
| S6 | An expired batch is never proposed | Stock, Redistribution | ✅ |
| S7 | Fallback to the central pharmacy | Redistribution, Expiry | ✅ |
| S8 | Early shortage | Planning (+ Forecast) | ✅ |
| S9 | Expired batch detected (including as time passes) | Stock | ✅ |
| S10 | Invalid request rejected at entry | Stock | ✅ |
| S11 | Critical with no safe source → escalation | Redistribution, Expiry | ✅ (escalation recorded by the Coordinator: to do) |
| S12 | Approval: source and destination updated | Stock | ✅ |
| S13 | Rejection: stock unchanged, rejection recorded | Stock | ✅ |
| S14 | Lowest-cost plan | Expiry | ✅ |
| S15 | High-demand risk flagged or rejected | Planning, Redistribution, Expiry | ✅ |
| S16 | Earliest-expiring batch first | Redistribution, Expiry | ✅ |
| S17 | Plans compared + check before approval | Expiry ✅ · Coordinator | ⏳ partial |

### Tests

| File | Tests | What is tested |
|---|---|---|
| `test_stock_agent.py` | 21 | alerts, surplus, FEFO, approval / rejection, hard constraints |
| `test_priority_agent.py` | 7 | request order |
| `test_planning_agent.py` | 13 | early shortage, S15 risk |
| `test_redistribution_agent.py` | 17 | candidates, rejections, fallback, escalation |
| `test_events_forecast.py` | 18 | pharmacist events, forecast, sliding window |
| **Main branch** | **76** | |
| `test_expiry_agent.py` (being merged) | 18 | cost function, greedy vs exhaustive |
| **Total after merge** | **94** | **0 invalid transfers accepted (FR-09)** |

Each test builds its own temporary database: the real `db/hospital.db` is never touched.

---

## 7. Decisions taken (settings in `config.csv`)

| Setting | Value | Reason |
|---|---|---|
| `SAFETY_CHECK_SCENARIO` | `expected` | Scenario used for the hard surplus constraint; `high` would block the specification's S2 example |
| `EARLY_SHORTAGE_LEVEL` | `min_stock` | Required level of FR-06 |
| `HIGH_DEMAND_POLICY` | `flag` | S15: the pharmacist sees the risk without losing the option |
| `SEARCH_STRATEGY` | `exhaustive` | At most 4 sources per request, so the full search stays fast; greedy remains available (arrives with the Expiry agent) |
| `FORECAST_HISTORY_WEEKS` | 8 | Weeks of exits used for the forecast |
| `FORECAST_MIN_WEEKS` | 4 | Below this, the declared needs are used (start-up) |
| `FORECAST_LOW_PERCENTILE` | 25 | What a "calm" week is |
| `FORECAST_HIGH_PERCENTILE` | 90 | What a "busy" week is; 95 would make the system more cautious |

Other interpretation choices, to be confirmed by the team:

- a location with its own open request for a medicine is not used as a source for it;
- the central pharmacy is used as soon as departments can't cover the **whole** request;
- the "expiry" preference counts batches expiring within 30 days, then breaks ties;
- cold-chain medicines and controlled drugs are confirmed at approval;
- request statuses are `fulfilled` and `partially_fulfilled`.

---

## 8. Current limitations

- **Agents run by hand.** After an event, `db/pharmacy.py` recomputes the forecast, but the other agents are still launched manually. The Coordinator will rerun everything automatically.
- **Command-line input.** The Streamlit dashboard forms don't exist yet.
- **New medicine with no history.** Its needs start at 0; the pharmacist should enter its known needs (`plan`) until exits build up.
- **Synthetic demo history.** It only serves to demonstrate the forecast; in a real hospital it would come from real exits.
- **`python db/seed.py --reset` restores the starting state** and erases recorded events. It is only for tests and demos.

---

## 9. Next steps

1. **Merge the Expiry agent** into the main branch (94 tests expected).
2. **Coordinator** (Aya D.): every day and after each event, run the Forecast Agent and then the other agents; re-check the hard constraints; record proposals, rejections and escalations in `history`; handle approval (S11, S12, S13, S17, FR-10, FR-12, FR-13).
3. **Streamlit dashboard** (Fatima Zahra):
   - stock, alerts, requests, proposals, history, approval buttons;
   - **event forms** (the same functions as `db/pharmacy.py`), a "Next day" button and a timeline of events;
   - the animated simulator can be embedded with `st.components.v1.html`.
4. Optional (§6.4): uniform-cost search, compared with greedy.
5. Final report: architecture, rules, forecast, tests, limitations, and the interpretation choices above.