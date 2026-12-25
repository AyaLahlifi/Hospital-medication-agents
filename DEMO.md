# MediLink: jury demo (about 10 minutes)

## Before the jury (5 minutes, in the project folder)

```powershell
.\.venv\Scripts\Activate.ps1
python db\demo_today.py          # fresh data, Day 1 = today (old database backed up in db\backups)
streamlit run app.py
```

- Sign in (first time: create the `admin` account). Browser zoom 90 % if the screen is small.
- Do not click anything else before the jury arrives.

## Scenario and speech

| # | Do on screen | Say |
|---|---|---|
| 1 | Show the **Overview**: menu `DAY 1 · <today>`, the 4 key figures and the hospital on the right. | "MediLink helps a hospital pharmacist share medicines between five departments. Today is Day 1. We already see 21 shortages and 9 lots to watch. Seven agents analyse this stock, but **the pharmacist always decides**." |
| 2 | Show **Needs your attention**: "The agents have not run yet". Click **Run agents**. A green pop-up appears: *17 proposals, 2 escalations*. | "One click runs one cycle of the seven agents. Stock, Forecast, Priority, Planning, Redistribution, Expiry and Coordinator. They proposed 17 transfers. No stock moved: they only propose." |
| 3 | Scroll to the first card, **CRITICAL R001: 15 × Paracetamol → Emergency Department**. Open *Agent record*. Point to the *If approved* line. | "Requests are sorted by urgency. Each card explains why: the batch is not expired, the sender keeps its safety stock, and the cheapest plan was chosen. It also shows the stock before and after." |
| 4 | Click **Approve** on R001. A pop-up says *REC001 approved: stock transferred*. On the hospital: *1 approved transfer to watch: Expand*. | "When I approve, the Stock Agent checks every rule again, then moves the stock in one transaction." |
| 5 | Click **Expand**. The robot walks from **Surgery** to **Emergency Department** with *15 × Paracetamol*. | "The robot shows the real recorded transfer. It plays once and never repeats the transfer." Close the window. |
| 6 | Card **R012 insulin (cold chain)**: show that Approve is grey. Tick *I confirm the cold chain*, then **Approve**. | "Sensitive medicines need an extra confirmation: cold chain, or double validation for narcotics." |
| 7 | On another card click **Reject**. Pop-up: *stock unchanged, request stays open*. | "The pharmacist can refuse. Nothing moves and the request stays open." |
| 8 | Agents panel on the right: click **Co** (Coordinator) and show *R007 · Escalation: not covered inside the hospital*. | "When no department can give safely, the Coordinator escalates. A restock from the supplier is needed." |
| 9 | Menu **Requests** → **Restock** → choose Paracetamol, General Medicine, 5, critical → **Submit**. | "The pharmacist creates a restock request. The agents handle it at the next cycle." |
| 10 | Menu **Movements**: *Supplier delivery*, Paracetamol, Central Pharmacy, 50 → **Save**. Show the movement ledger. | "Deliveries, consumption and disposal of expired lots are recorded here. Every line is traced." |
| 11 | Menu **Stock**: click Paracetamol. Show the 5 locations, safety, minimum, 7-day need and the FEFO lots. | "Usable stock never counts expired lots. The lot closest to expiry goes out first." |
| 12 | Menu **New medicine**: fill a name, the 5 thresholds and an optional first delivery → **Add to stock**. | "A new medicine gets its thresholds and its forecast right away." |
| 13 | Menu sidebar **Next day** → **Confirm**. The menu shows `DAY 2`. Then **Run agents**. | "Time moves on. Lots expire by themselves and the agents recalculate." |
| 14 | **Reset view**. | "Reset view only clears filters and selections. The data is never erased." |

**Closing:** "MediLink is decision support. The agents analyse, explain and propose. The pharmacist decides, and every decision is checked and traced."

## If something goes wrong

- A message at the top stays red: read it aloud. It always says what happened and that nothing was changed.
- "The page changed since it was displayed": click again. It is the double-click protection.
- To restart the demo from scratch: stop Streamlit, run `python db\demo_today.py` again, then `streamlit run app.py`.
