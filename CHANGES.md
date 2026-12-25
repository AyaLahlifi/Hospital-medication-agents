# MediLink — changes of 24/12/2026

Continued from `MediLink_v3.zip`. Nothing was rebuilt. **Unchanged:** `agents/` and `dashboard/data.py`
(byte for byte), the database schema, the agents' rules and algorithms.

## Feature audit (what the v3 code already did, and what was done)

| Requested feature | Found in v3 | Action |
|---|---|---|
| Agent messages | Every message shown in one list; plain-English headline + technical fold (`plain.py`), French names left in some sentences; no filter, no date | **Improved / extended**: 7 agent buttons + All, messages by simulated day with ‹ › / Today, short summary + key facts + *Why · details* (checks, risks, plan, original record), routine records hidden by default, "Show more" |
| Restock | Missing (no request form in the dashboard) | **Created** on the Requests page, reusing the Stock Agent's `register_request` (no second request system) |
| Login | Plain title + 2 fields; no confirmation, no lock message | **Improved**: login card, confirm password on first start, field checks, lock message, sign-out strip, limits stated |
| Live hospital expansion | CSS overlay (cut off by the page layout) | **Fixed**: *Expand* opens a large dialog with chips and the full transfer list |
| Real transfer information | Courier animation after approval; pill said "transfer in progress" while it walked (a transfer is instantaneous) | **Fixed**: status from real data (awaiting approval / approved today), transfer list under the hospital |
| Transfer routes | Only the one-off courier | **Extended**: amber dashed = awaiting approval, green = approved today, for the selected medicine |
| Next day | Worked, but called `advance_day` directly (bypassing the safe action layer) and ran the agents automatically | **Fixed**: `actions.next_day()` through `_dispatch`, confirmation box, agents only if the box is ticked |
| Restart | **Erased the database** (`seed_database(reset=True)` + date shift) | **Replaced** by *Reset view* (interface state only). `live.restart()` removed |
| Notifications | KPIs, alerts list, menu badges | **Improved** (same Alerts system): *Needs your attention* + one action per alert (View / Dispose) |
| Impact preview | Missing | **Created** under each decision card (estimate, labelled as such) |
| Medication quick view | Detail card only on the Stock page | **Improved**: same card in a dialog from alerts, cards and search |
| Activity timeline | = agent messages | **Merged** into the agent messages (no second feed) |
| Expiry information | FEFO lots in the Stock detail | **Improved in place**: one expiry line in the detail (expired lots to dispose of, lots expiring soon) + shortcut to the disposal form |
| CSV import / export | Stock CSV, audit CSV and delivery CSV import in Tools (v3) | **Removed** (final scope): no CSV import or export anywhere in the interface |
| Scenario comparison | Quiet / Normal / Busy switch | **Improved**: side-by-side table for the selected medicine (same cache) |
| Quick search | Stock list filter + barcode box in Tools | **Merged**: one menu search (medicines, requests, batches, GS1 barcodes); barcode box removed from Tools |
| How agents decide | Long raw sentence in decision cards | **Integrated**: decision cards and agent messages use one formatter (`timeline.py`); `plain.py` now delegates to it |
| UI polish | Dev labels "phase 10", "decision D8" | Removed; consistent cards, buttons, empty states |

Other fixes found during the inspection:
- The Tools menu read the database with a normal connection **before** the database check (a missing
  `hospital.db` could have been created). Reads are now read-only and only on a valid database.
- Messages: proposals withdrawn by the Coordinator were shown as "rejected by the pharmacist"; they are now
  attributed to the Coordinator.

## Files

New: `dashboard/timeline.py`, `dashboard/insights.py`, `tests/test_dashboard_features.py`, `CHANGES.md`.
Changed: `app.py`, `dashboard/zones.py`, `dashboard/actions.py` (3 new safe actions), `dashboard/portal.py`,
`dashboard/security.py` (lock time, docstring), `dashboard/live.py` (restart removed, read-only),
`dashboard/style.py` (`extra_css()`), `README.md`. `dashboard/plain.py` is unchanged and still used by `data.py`.

## Tests

- Before: 320 passed. After the correction pass: 358 passed (320 existing, unchanged + 38 new), temporary databases only.
- Browser walk-through on a fresh temporary database (Streamlit 1.66, Chromium): first login, every page, Run agents,
  each agent filter, cold-chain approval, rejection, Next day with agents, day navigation, Expand, search,
  quick view, restock request, Reset view, scenario comparison, disposal from an alert,
  viewer account (all writes disabled), wrong password, sign out. No exception.

## Limits (honest)

- Sign-in is a **local prototype** (see `dashboard/security.py`): not hospital-grade authentication.
- A transfer has no "in transit" state in this project (it is written in one step at approval), so the hospital
  shows *awaiting approval* and *approved today*, never a progress percentage.
- Simulated days of messages are rebuilt from the `CLOCK_ADVANCED` records; a database whose clock was moved
  outside the dashboard without that record would show those messages on the previous day.
- The *if approved* figures are a subtraction on the displayed usable stock; the Stock Agent re-checks
  surplus, reserved needs and expiry at approval.
- Priority, Planning and Expiry agents write no messages of their own; their filter shows the Coordinator
  messages that contain their result.
- Tests and timings were run on a cloud machine, not on your Windows PC.

## Correction pass (24/12, second delivery)

Removed (decided not to add): the daily report, the stock chart and the separate expiry calendar
(code, CSS and tests). The expiry information stays inside the Stock detail card.

Fixed / completed:
- Decision cards: the explanation is organised (checks, risks, plan) with the agent record in a fold,
  using the same formatter as the agent messages.
- "Has its own request": now one clear sentence everywhere — e.g. *General Medicine is not used as a sender:
  it has its own open request (R007) for Paracetamol, so its stock of this medicine stays reserved for that
  request* (rule SOURCE_HAS_OPEN_REQUEST of the Redistribution Agent).
- Roles: write buttons are disabled for read-only accounts (Save, Add to stock, Restock, disposal shortcut,
  Run agents, Next day, approvals) with a notice; every write is also refused on the server side
  (`security.audited`), now covered by a test.
- Specification codes (§5.2, S15, "phase N") removed from user-facing labels and tooltips (they remain only
  inside the agents' original records).
- Tests: 358 passed (320 original + 38 new).
- Final scope change: no CSV functionality in this version. Removed: the ledger CSV export of the Movements
  page, and in Tools the stock CSV export, the audit log CSV export and the supplier delivery CSV import
  (with `actions.import_deliveries`, `portal.import_rows` / `file_fingerprint` and their tests). Stock,
  audit log and supplier deliveries stay in the application (Stock page, audit check in Tools for admins,
  deliveries recorded in Movements). No report, CSV, chart or analytics feature in this version.

## UI fixes (24/12, third delivery): live hospital routes, sidebar arrow

Live hospital (`dashboard/zones.py`, `dashboard/live.py`, `dashboard/style.py`):
- Cause: `routes_svg` drew a large amber label ("15 u · awaiting approval") on every route, shifted labels
  upward over the rooms, and every route used the same corridor line and door segments, so dashed lines
  lay on top of each other and over the department cards. The routes were all of the selected medicine
  (Paracetamol has 4 pending transfers after one agent run); the pill "17 transfers awaiting approval"
  counts every medicine.
- Now: no text on the map (quantities and statuses stay in the Transfers list; a hover title names each
  route); one line per path (`route_plan`), each keeping its own transfers; at most 3 routes, by request
  urgency, with one place kept for a transfer approved today; side-by-side lanes (`live.route(..., lane)`,
  default unchanged for the courier); routes drawn under the department cards; amber dashed = pending
  with one travelling dot, green solid = approved today with one fixed dot. A key under the map says what
  is drawn ("3 of 4 routes drawn (all listed in Expand)"); the dialog says "All medicines: …" on the
  global pill and lists every transfer in its table. The selected medicine's transfers come first in the
  short list under the map.

Sidebar arrow (`dashboard/style.py`):
- Cause: the rule on `stSidebarCollapsedControl` matches nothing in Streamlit 1.66. The real controls are
  `stSidebarCollapseButton` (in the sidebar, open state) and `stExpandSidebarButton` (page header, collapsed
  state). The fixed menu width (`width/min-width: 278px !important`) kept the collapsed sidebar's space, so
  the page and the expand arrow stayed 278 px to the right; the transparent header let scrolled text show
  behind the arrow.
- Now: the width is released only when collapsed; the collapse arrow stays visible when open; the header
  band has the page colour (same look when not scrolled).

Tests: 364 passed (one test updated for the removed labels, 6 focused tests added).
