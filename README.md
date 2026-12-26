<div align="center">

# 💊 MediLink
### Seven AI agents that help a hospital pharmacy share medicines safely

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.66-FF4B4B?logo=streamlit&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-database-003B57?logo=sqlite&logoColor=white)
![Tests](https://img.shields.io/badge/tests-363%20passed-2EA44F)
![Status](https://img.shields.io/badge/status-academic%20prototype-orange)

*One department runs out of a medicine while another has too much, and some of it expires on the shelf.*
**MediLink finds the right donor, the right lot and the right moment, and then asks the pharmacist.**

</div>

---

## 📌 Table of contents
- [The problem](#-the-problem)
- [How it works](#-how-it-works)
- [Meet the agents](#-meet-the-agents)
- [The maths behind it](#-the-maths-behind-it)
- [A real example: request R001](#-a-real-example-request-r001)
- [The dataset](#-the-dataset)
- [Quick start](#-quick-start)
- [The dashboard](#-the-dashboard)
- [Command line](#-command-line)
- [Tests](#-tests)
- [Project structure](#-project-structure)
- [Team](#-team)
- [Limitations](#%EF%B8%8F-limitations)

---

## 🩺 The problem

In a hospital, each department keeps its own stock. On any given day:

| 😟 Emergency | 🙂 Surgery | 😬 Pharmacy shelf |
|---|---|---|
| **12** units of paracetamol, needs **30** | **80** units, needs only **30** | 160 units already **expired** |

Moving medicines by hand is slow and risky. You must not empty the donor, use an expired lot, or promise the same box to two departments. **MediLink does these checks automatically.**

> 🧑‍⚕️ **The pharmacist always decides.** The agents only *propose*. No transfer happens without approval.

---

## ⚙️ How it works

```mermaid
flowchart LR
    PH([🧑‍⚕️ Pharmacist]) -->|requests & events| ST[📦 Stock]
    ST --> FC[📈 Forecast]
    FC --> PR[🚨 Priority]
    PR --> PL[🗓️ Planning]
    PL --> RD[🔄 Redistribution]
    RD --> EX[⏳ Expiry Optimization]
    EX --> CO[🧭 Coordinator]
    CO -->|proposals + explanations| PH
    PH -->|approve / reject| ST
```

Each run is one **decision cycle**: read the stock → predict the needs → sort the requests → spot the risks → find donors → choose the best lots → check everything again → show the proposals.

---

## 🤖 Meet the agents

| | Agent | In one sentence |
|---|---|---|
| 📦 | **Stock** | Keeps the lots, movements and alerts (shortage, near expiry, expired, overstock). It is the only agent that writes stock. |
| 📈 | **Forecast** | Looks at the last 8 weeks of consumption and predicts a *calm*, *normal* and *busy* week. |
| 🚨 | **Priority** | Puts the requests in order: urgency first, then who asked first. |
| 🗓️ | **Planning** | Warns early when a department *will* run short, even if it is not short yet. |
| 🔄 | **Redistribution** | Finds departments with a real surplus and explains why others were not used. |
| ⏳ | **Expiry Optimization** | Picks the plan that covers the most, uses lots that expire soon first, and costs the least. |
| 🧭 | **Coordinator** | Checks every rule again, records the proposals and escalates what cannot be covered. |

---

## 🧮 The maths behind it

**Forecast** (rolling window of 8 full weeks, horizon *H* = 7 days)

```
expected = ⌈ mean(weekly exits) · H/7 ⌉
low      = min(expected, ⌈ P25 · H/7 ⌉)
high     = max(expected, ⌈ P90 · H/7 ⌉)      + planned needs (e.g. surgeries)
```
With fewer than 4 weeks of history, it uses the needs declared in the dataset.

**Surplus a department can safely give**

```
surplus = max(0, stock − safety_stock − needs_next_7_days)
```

**Early shortage** (Planning): the stock after needs falls under the required level, although the department is not short yet.

**Is a transfer safe?**

```mermaid
flowchart TD
    A{Donor has its own open<br/>request for this medicine?} -->|yes| X[❌ Excluded]
    A -->|no| B{Quantity ≤ surplus<br/>with expected demand?}
    B -->|no| R[❌ Rejected]
    B -->|yes| C{Quantity ≤ surplus<br/>with high demand?}
    C -->|yes| S[✅ Safe]
    C -->|no| F[⚠️ Flagged: risky if demand is high]
```

**Choosing between plans** (Expiry Optimization), compared in this order:
1. fewer units left **uncovered**
2. more **near-expiry** units used (less waste)
3. fewer **trips**
4. lower **cost**

Lots always leave in **FEFO** order (*First Expired, First Out*), and expired lots are never moved.

---

## 🔍 A real example: request R001

> Emergency (D01) needs **15** units of paracetamol. It has **12**; its minimum is **30**.

| Possible donor | Surplus | Decision |
|---|---|---|
| Surgery (D02) | 80 − 30 − 30 = **20** | ✅ chosen |
| ICU (D03) | 40 − 15 − 20 = **5** | too small alone |
| General Medicine (D04) | 20 | ⛔ skipped: it has its own request R007 |
| Central pharmacy (PH01) | 10 | only used if departments are not enough |

**Proposal:** 15 units from Surgery, lot **B0002** (expires 2027-06-30), cost **4 MAD**, **8 minutes**, marked ⚠️ *flagged* because Surgery could get tight in a busy week. The pharmacist reads the explanation and decides.

---

## 🗂️ The dataset

The medicines come from the official Moroccan register of the **AMMPS** (*Agence Marocaine du Médicament et des Produits de Santé*): [ammps.gov.ma/recherche-medicaments](https://ammps.gov.ma/recherche-medicaments). Stock levels, lots and requests are **synthetic** and built for testing.

| 💊 30 medicines | 🏥 5 locations | 📦 182 lots | 🔢 13,412 units |
|:---:|:---:|:---:|:---:|
| **📏 150 thresholds** | **📋 450 needs** | **📨 16 requests** | **🚚 20 transfer costs** |

Locations: Emergency, Surgery, ICU, General Medicine and the central pharmacy. The medicines cover 19 categories and include one narcotic, one psychotropic and one cold-chain (2–8 °C) medicine.

**One cycle on day 1:** 17 proposals · 2 escalations · 0 blocked · **93.9 %** of requested units covered (168/179) · 17 trips · 70 MAD.

---

## 🚀 Quick start

Requires **Python 3.12**.

```bash
git clone https://github.com/AyaLahlifi/Hospital-medication-agents.git
cd Hospital-medication-agents
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python db/seed.py                  # create the database (first time only)
streamlit run app.py               # open the dashboard
```

🎬 **Demo mode** (fresh data where day 1 = today; the old database is backed up in `db/backups`):

```bash
python db/demo_today.py
streamlit run app.py
```

> ⚠️ `python db/seed.py --reset` erases all recorded events and decisions. The dashboard never does this.

---

## 🖥️ The dashboard

| Page | What you see |
|---|---|
| 🏠 **Overview** | Key figures, *Needs your attention*, decision cards with explanations, alerts |
| 💬 **Agent messages** | What each agent said, grouped by day, with *Why · details* |
| 🗺️ **Live hospital** | Real transfers (waiting or approved) and their routes on the hospital map |
| 📨 **Requests** | Open requests and *Restock* for shortages |
| 📦 **Stock** | Each medicine with its FEFO lots, expiry line and calm / normal / busy comparison |
| 📜 **Movements** | Every event and stock movement |

**Buttons:** ▶️ *Run agents* runs one cycle · 📅 *Next day* moves the simulated date forward (after a confirmation) · 🧹 *Reset view* only clears filters; it **never** touches the database.

**Sign-in:** on first start you create an admin account. Roles are *admin*, *pharmacist* and *viewer* (read only). Passwords are stored as salted PBKDF2-SHA256 hashes in `db/security.db`; 5 wrong attempts lock the account for 5 minutes. *This is a local prototype sign-in, not hospital-grade security.*

<!-- 📸 Add your screenshots here, for example:
![Overview](docs/screenshots/overview.png)
![Live hospital](docs/screenshots/live-hospital.png)
-->

---

## ⌨️ Command line

```bash
python -m agents.coordinator run              # run a full decision cycle
python -m agents.coordinator pending          # list pending proposals
python -m agents.coordinator approve REC001   # add --confirm if required
python -m agents.coordinator reject REC001
python db/pharmacy.py status                  # date, alerts, forecast status
```

Use another database with the `MEDILINK_DB_PATH` environment variable.

---

## ✅ Tests

```bash
pytest
```

**363 tests pass** (about 100 s). They run on temporary databases, so your real data is never touched.

| Area | Tests |
|---|---:|
| Stock agent | 21 |
| Planning agent | 13 |
| Priority agent | 7 |
| Redistribution agent | 17 |
| Expiry agent | 28 |
| Events & forecast | 18 |
| Coordinator | 15 |
| Dashboard (8 files) | 244 |

The 15 scenarios in `data/test_scenarios.csv` (S1 to S15) and the integrity check also pass.

---

## 📁 Project structure

```text
Hospital-medication-agents/
├── agents/          🤖 the seven agents (stock, forecast, priority, planning,
│                       redistribution, expiry, coordinator)
├── dashboard/       🖥️ Streamlit interface (pages, actions, translations, security)
├── data/            🗂️ initial CSV data and configuration
├── db/              🗄️ SQLite database, seed, demo and simulation scripts
├── tests/           ✅ automated tests
├── app.py           ▶️ dashboard entry point
├── config.py        ⚙️ paths and settings
└── DEMO.md          🎬 step-by-step demo scenario
```

---

## 👩‍💻 Team

Digital Health Engineering students, **UM6SS**.

| Member | Contribution |
|---|---|
| **Imane EL ALLAOUI** | Data model and Stock agent |
| **Aya LAHLIFI** | Forecast, Priority, Planning and Redistribution agents |
| **Aya DAROUICH** | Expiry Optimization agent and Coordinator |
| **Fatima Zahra BELHAIBA** | Dashboard and test harness |

---

## ⚠️ Limitations

MediLink is an **academic prototype** built on synthetic stock and demand data. It is not validated for clinical or production use and does not replace hospital pharmacy procedures or professional judgment.

<div align="center">

*Made with 💊 and 🐍 at UM6SS*

</div>
