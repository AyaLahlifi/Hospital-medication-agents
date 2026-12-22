"""Tests for the phase 4.4 action controls of dashboard/zones.py.

Safety of these tests:
- Streamlit is replaced by a small recording stand-in (FakeStreamlit): no app is run;
- dashboard.actions is replaced by fakes, except in the integration test, which uses the
  real actions on a TEMPORARY database (db_path bound to tmp_path);
- an autouse guard refuses and records any sqlite3.connect() / data.database_status() on
  the real db/hospital.db and any real coordinator.run_cycle(); the record must stay empty.
"""
import ast
import functools
import os
import re
import sqlite3
import sys
import types
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

try:                                   # real Streamlit is installed on the project PC; this
    import streamlit  # noqa: F401     # fallback only lets the tests import zones without it
except ImportError:                    # (every test replaces zones.st by FakeStreamlit anyway)
    sys.modules["streamlit"] = types.ModuleType("streamlit")

from agents import coordinator
from agents.stock_agent import seed_database
from config import DB_PATH, ROOT
from dashboard import actions, data, zones

WRITES = ("run_day", "approve_proposal", "reject_proposal")
EVIL = '<img src=x onerror=alert(1)>"&'


# ---------------------------------------------------------------- Streamlit stand-in
class ButtonKeySetThroughSessionState(Exception):
    """Same rule as Streamlit (StreamlitValueAssignmentNotAllowedError): the key of a button
    must never be given a value through st.session_state by the code."""


class _Ctx:
    def __init__(self, fake, key=None):
        self.fake, self.key = fake, key

    def __enter__(self):
        self.fake.calls.append(("container", self.key))
        return self

    def __exit__(self, *exc):
        return False

    def __getattr__(self, name):                   # col.button(...) -> fake.button(...)
        return getattr(self.fake, name)


class FakeStreamlit:
    """Records what zones.py draws; a click calls the button's on_click like Streamlit does."""
    def __init__(self):
        self.session_state, self.calls = {}, []
        self.sidebar = _Ctx(self, "sidebar")

    def markdown(self, body, **kwargs):
        self.calls.append(("markdown", body))

    def error(self, body, **kwargs):
        self.calls.append(("error", body))

    def info(self, body, **kwargs):
        self.calls.append(("info", body))

    def container(self, key=None, **kwargs):
        return _Ctx(self, key)

    def columns(self, spec, **kwargs):
        return [_Ctx(self) for _ in range(spec if isinstance(spec, int) else len(spec))]

    def button(self, label, key=None, **kwargs):
        if key is not None and key in self.session_state:          # real Streamlit raises here
            raise ButtonKeySetThroughSessionState(key)
        self.calls.append(("button", key, kwargs))
        return False

    def checkbox(self, label, key=None, **kwargs):
        self.calls.append(("checkbox", key, label))
        return self.session_state.get(key, False)

    def segmented_control(self, *args, **kwargs):
        self.calls.append(("segmented_control", kwargs.get("key")))

    # helpers for the tests
    def buttons(self):
        return {c[1]: c[2] for c in self.calls if c[0] == "button"}

    def html(self):
        return " ".join(c[1] for c in self.calls if c[0] == "markdown")

    def click(self, key):
        button = self.buttons()[key]
        button["on_click"](*button.get("args", ()))

    def clear(self):
        self.calls.clear()


# ---------------------------------------------------------------- fixtures
def _same_file(a, b):
    return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(Path(b).resolve()))


def _target_path(database, uri=False):
    """File a sqlite3.connect() call would open (str, bytes, Path or 'file:' URI), None for memory."""
    if isinstance(database, bytes):
        database = os.fsdecode(database)
    text = os.fspath(database) if isinstance(database, os.PathLike) else str(database)
    if text in ("", ":memory:"):
        return None
    if uri or text.startswith("file:"):
        parsed = urlparse(text)
        path = unquote(parsed.path)
        if re.match(r"^/[A-Za-z]:[/\\]", path):          # file:///C:/... -> C:/...
            path = path[1:]
        if not path or path == ":memory:" or "mode=memory" in parsed.query:
            return None
        return Path(path)
    return Path(text)


@pytest.fixture(autouse=True)
def real_db_guard(monkeypatch):
    """Refuse and record any use of the real database or a real cycle (same guard as in
    test_dashboard_actions.py); the record must be empty at the end of every test."""
    real_status, real_connect = data.database_status, sqlite3.connect
    forbidden = []

    def guarded_status(db_path=DB_PATH):
        if _same_file(db_path, DB_PATH):
            forbidden.append(f"database_status({db_path})")
            raise AssertionError("real database used in a test")
        return real_status(db_path)

    def guarded_connect(database, *args, **kwargs):
        target = _target_path(database, kwargs.get("uri", False))
        if target is not None and _same_file(target, DB_PATH):
            forbidden.append(f"sqlite3.connect({database!s})")
            raise sqlite3.OperationalError("real database used in a test (refused by the guard)")
        return real_connect(database, *args, **kwargs)

    def forbidden_cycle(*args, **kwargs):
        forbidden.append("run_cycle()")
        raise AssertionError("a real run_cycle() was called in a test")

    monkeypatch.setattr(data, "database_status", guarded_status)
    monkeypatch.setattr(sqlite3, "connect", guarded_connect)
    monkeypatch.setattr(coordinator, "run_cycle", forbidden_cycle)
    yield forbidden
    assert forbidden == [], f"forbidden call(s) in this test: {forbidden}"


@pytest.fixture()
def st(monkeypatch):
    fake = FakeStreamlit()
    monkeypatch.setattr(zones, "st", fake)
    monkeypatch.setattr(zones, "kpi_settings",                 # no config read on the real database
                        lambda: {"horizon_days": 7, "near_expiry_days": 30, "required_level": "min_stock"})
    return fake


@pytest.fixture()
def spy(monkeypatch):
    """Replace the three write functions of dashboard.actions by recording fakes."""
    calls = []

    def install(name, result=None, raises=None):
        def fake(*args, **kwargs):
            calls.append((name, args, kwargs))
            if raises is not None:
                raise raises
            return dict(result or {"ok": True, "message": f"{name} ok"})
        monkeypatch.setattr(actions, name, fake)

    for name in WRITES:
        install(name)
    install.calls = calls
    return install


def _line(source, name, id_recos, batches):
    return {"source": source, "name": name, "quantity": 5, "cost": 5, "risky": False,
            "fallback": source == "PH01", "batches": batches, "id_recos": id_recos}


def _card(id_request, lines, **extra):
    card = {"id_request": id_request, "urgency": "normal", "time": "09:30", "id_med": "M001",
            "med": "Paracétamol", "unit": "boîte", "destination": "D04",
            "destination_name": "Médecine générale", "quantity": 25, "lines": lines,
            "total_cost": 11, "needs_confirmation": False, "transfer_rule": "autorise",
            "explanations": [], "rejected": [], "escalation": None}
    card.update(extra)
    return card


def _detail(id_reco, batch, quantity, special=False):
    return {"id_reco": id_reco, "source": "PH01", "id_batch": batch, "quantity": quantity,
            "expiry_date": "2027-06-30",
            "transfer_rule": "chaine_du_froid_obligatoire" if special else "autorise",
            "needs_confirmation": special}


@pytest.fixture()
def page():
    """overview + details as data.overview_data() / actions.pending_details() return them."""
    normal = _card("R007", [_line("D02", "Chirurgie", ["REC001"], ["B0002"]),
                            _line("PH01", "Pharmacie centrale", ["REC002"], ["B0005"])])
    cold = _card("R012", [_line("PH01", "Pharmacie centrale", ["REC003", "REC004"], ["B0062", "B0063"])],
                 needs_confirmation=True, transfer_rule="chaine_du_froid_obligatoire")
    escalation_only = _card("R009", [], escalation={"unmet": 6, "need": 6, "code": "ESCALATE_REPLENISHMENT"})
    overview = {"ok": True, "kpis": {"shortages": 21, "early": 18, "lots": 9, "open_requests": 16,
                                     "transferred_units": 0},
                "alerts": [], "alerts_top": [], "cards": [escalation_only, cold, normal], "badges": {}}
    details = {"R007": [_detail("REC001", "B0002", 5), _detail("REC002", "B0005", 10)],
               "R012": [_detail("REC003", "B0062", 4, True), _detail("REC004", "B0063", 4, True)]}
    info = {"last_cycle": None, "day_number": 1, "date_label": "11 OCT. 2026", "scenario": "expected"}
    return overview, details, info


def _render_home(st, page, details=None):
    overview, default_details, info = page
    st.clear()
    zones.render_page_body("home", overview, info, default_details if details is None else details)
    return st.buttons()


def _render_sidebar(st, page, enabled=True):
    st.clear()
    zones.render_sidebar("home", page[2], None, actions_enabled=enabled)
    return st.buttons()


# ---------------------------------------------------------------- 1, 2, 9: static checks of the code
def _action_calls(path):
    """(top-level function name or '<module>', called attribute, keyword names) of every
    actions.<x>(...) call in the file, each call counted once."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    out = []
    for top in tree.body:
        owner = top.name if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)) else "<module>"
        for call in ast.walk(top):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "actions"):
                out.append((owner, call.func.attr, {k.arg for k in call.keywords}))
    return out


def _bare_calls(path, names):
    """Calls written as run_day(...) etc. (a direct import would bypass _dispatch)."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    return [n.func.id for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in names]


def test_write_functions_are_called_only_in_dispatch():
    for path in (ROOT / "dashboard" / "zones.py", ROOT / "app.py"):
        writes = [c for c in _action_calls(path) if c[1] in WRITES]
        assert all(owner == "_dispatch" for owner, _, _ in writes), (path.name, writes)
        assert _bare_calls(path, WRITES) == [], path.name
        assert "from dashboard.actions import" not in path.read_text(encoding="utf-8")
    zone_writes = [c for c in _action_calls(ROOT / "dashboard" / "zones.py") if c[1] in WRITES]
    assert sorted(c[1] for c in zone_writes) == sorted(WRITES)       # each write called exactly once


def test_every_write_call_passes_both_versions():
    writes = [c for c in _action_calls(ROOT / "dashboard" / "zones.py") if c[1] in WRITES]
    assert writes and all({"rendered_version", "current_version"} <= kw for _, _, kw in writes)


def test_zones_never_uses_st_info(st):
    tree = ast.parse((ROOT / "dashboard" / "zones.py").read_text(encoding="utf-8"))
    infos = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "info" and isinstance(n.func.value, ast.Name) and n.func.value.id == "st"]
    assert infos == []
    zones.render_database_error({"ok": False, "path": "C:/x/hospital.db", "message": "absente",
                                 "missing_tables": []})
    assert not any(c[0] == "info" for c in st.calls) and st.calls[0][0] == "error"


# ---------------------------------------------------------------- display: compatibility and buttons
def test_without_details_or_actions_enabled_nothing_can_write(st, page):
    assert _render_home(st, page) != {}                              # details given -> buttons
    st.clear()
    zones.render_page_body("home", page[0], page[2])                 # phase 3 call: no details
    assert st.buttons() == {} and len([c for c in st.calls if c[0] == "markdown"]) == 1
    assert _render_sidebar(st, page, enabled=False)["btn_cycle"]["disabled"] is True
    assert _render_sidebar(st, page, enabled=True)["btn_cycle"]["disabled"] is False


def test_one_approve_and_one_reject_per_proposal(st, page):
    buttons = _render_home(st, page)
    assert sorted(buttons) == sorted(f"{a}_REC00{i}" for a in ("approve", "reject") for i in range(1, 5))
    assert not any("R009" in key for key in buttons)                # escalation-only card: no button
    shown = [c for c in st.calls if c[0] == "container" and c[1] and c[1].startswith("card_")]
    assert [c[1] for c in shown] == ["card_R012", "card_R007"]
    for key, button in buttons.items():                              # version captured at render
        assert button["args"][1] == 0 and button["args"][2] == key.split("_", 1)[1]


# ---------------------------------------------------------------- 3: stale or missing proposals
@pytest.mark.parametrize("r007", [[_detail("REC001", "B0002", 5)],                          # one missing
                                  [_detail("REC001", "B0002", 5), _detail("REC002", "B0005", 10),
                                   _detail("REC099", "B0001", 1)],                          # one extra
                                  []],                                                      # all missing
                         ids=["missing_in_details", "extra_in_details", "card_absent_from_details"])
def test_no_button_when_the_two_reads_disagree(st, page, r007):
    details = {"R007": r007, "R012": page[1]["R012"]}
    buttons = _render_home(st, page, details)
    assert not any(key.endswith(("REC001", "REC002", "REC099")) for key in buttons)
    assert "ml-stale" in st.html()
    assert "approve_REC003" in buttons                               # the other card is unaffected


def test_card_proposals_matches_both_reads(page):
    cold = page[0]["cards"][1]
    assert [d["id_reco"] for _, d in zones.card_proposals(cold, page[1])] == ["REC003", "REC004"]
    assert zones.card_proposals(cold, {"R012": page[1]["R012"][:1]}) is None
    assert zones.card_proposals(cold, None) is None


def _dup_in_one_line(overview, details):
    overview["cards"][2]["lines"][0]["id_recos"] = ["REC001", "REC001"]


def _dup_across_lines(overview, details):
    overview["cards"][2]["lines"][1]["id_recos"] = ["REC002", "REC001"]


def _dup_in_details(overview, details):
    details["R007"].append(dict(details["R007"][0]))


@pytest.mark.parametrize("make_duplicate", [_dup_in_one_line, _dup_across_lines, _dup_in_details],
                         ids=["card_same_line", "card_two_lines", "pending_details"])
def test_duplicated_ids_block_every_action_of_the_card(st, page, spy, make_duplicate):
    overview, details, info = page
    make_duplicate(overview, details)                 # the SET of ids still matches on both sides
    assert zones.card_proposals(overview["cards"][2], details) is None
    buttons = _render_home(st, page, details)
    assert not any(key.endswith(("REC001", "REC002")) for key in buttons)          # whole card blocked
    assert not any(c[1] in ("confirm_REC001", "confirm_REC002") for c in st.calls if c[0] == "checkbox")
    assert "ml-stale" in st.html()
    assert {"approve_REC003", "reject_REC003", "approve_REC004", "reject_REC004"} <= set(buttons)
    assert spy.calls == []


def test_click_from_an_older_page_is_refused_without_database(st, page, real_db_guard):
    buttons = _render_home(st, page)
    st.session_state["view_version"] = 1                            # another action happened since
    st.click("reject_REC001")                                        # real actions.reject_proposal
    assert st.session_state["flash"]["ok"] is False
    assert "la page a changé" in st.session_state["flash"]["message"]
    assert real_db_guard == []                                       # refused before any database access
    assert buttons["reject_REC001"]["args"][1] == 0


# ---------------------------------------------------------------- 4: confirmation per id_reco
def test_special_confirmation_is_strictly_per_proposal(st, page, spy):
    buttons = _render_home(st, page)
    assert [c[1] for c in st.calls if c[0] == "checkbox"] == ["confirm_REC003", "confirm_REC004"]
    assert buttons["approve_REC001"]["disabled"] is False            # no special handling
    assert buttons["approve_REC003"]["disabled"] and buttons["approve_REC004"]["disabled"]

    st.session_state["confirm_REC003"] = True
    buttons = _render_home(st, page)
    assert buttons["approve_REC003"]["disabled"] is False and buttons["approve_REC004"]["disabled"] is True

    st.click("approve_REC004")                                       # REC003 ticked, REC004 not
    assert spy.calls[-1][2]["handling_confirmed"] is False
    st.session_state["view_version"] = 0
    st.click("approve_REC003")
    assert spy.calls[-1][1] == ("REC003",) and spy.calls[-1][2]["handling_confirmed"] is True
    assert st.session_state["confirm_REC003"] is False                # used once, then cleared


# ---------------------------------------------------------------- 5: interrupted cycle
def test_interrupted_cycle_blocks_approvals_but_not_rejections(st, page, spy):
    st.session_state["cycle_incomplete"] = {"message": "Le cycle s’est interrompu",
                                            "diagnostic": {"started_at": "2026-12-13T10:00:00", "withdrawn": 1}}
    st.session_state["confirm_REC003"] = True
    buttons = _render_home(st, page)
    assert "ml-cycle-alert" in st.html()
    assert all(b["disabled"] for k, b in buttons.items() if k.startswith("approve_"))
    assert not any(b.get("disabled") for k, b in buttons.items() if k.startswith("reject_"))

    st.click("approve_REC001")                                       # forced click: refused in _dispatch
    assert spy.calls == [] and st.session_state["flash"]["ok"] is False
    st.session_state["view_version"] = 0
    st.click("reject_REC002")
    assert spy.calls[-1][0] == "reject_proposal" and st.session_state["cycle_incomplete"]


def test_alert_is_cleared_only_by_a_really_completed_cycle(st, page, spy):
    st.session_state["cycle_incomplete"] = {"message": "m", "diagnostic": None}
    spy("run_day", {"ok": False, "error": "busy", "message": "occupé"})
    _render_sidebar(st, page)
    st.click("btn_cycle")
    assert st.session_state["cycle_incomplete"]                       # a failure keeps it
    spy("run_day", {"ok": False, "interrupted": True, "message": "encore", "diagnostic": {"withdrawn": 0}})
    _render_sidebar(st, page)
    st.click("btn_cycle")
    assert st.session_state["cycle_incomplete"]["message"] == "encore"
    spy("run_day", {"ok": True, "message": "ok", "finished_at": "2026-12-13T10:05:00"})
    _render_sidebar(st, page)
    st.click("btn_cycle")
    assert "cycle_incomplete" not in st.session_state
    assert st.session_state["last_cycle_session"] == "2026-12-13T10:05:00"


def _sidebar_cycle_time(st):
    cycle = [c[1] for c in st.calls if c[0] == "markdown" and "ml-cycle-time" in c[1]][0]
    return cycle.split('ml-cycle-time">')[1].split("<")[0], cycle.split('ml-cycle-label">')[1].split("<")[0]


def test_session_cycle_time_is_shown_and_not_hidden_by_an_older_database_value(st, page, spy):
    overview, details, info = page
    info["last_cycle"] = "2026-12-13T09:00:00"                      # older value read from the database
    spy("run_day", {"ok": True, "message": "ok", "finished_at": "2026-12-13T10:05:00"})
    _render_sidebar(st, page)
    assert _sidebar_cycle_time(st) == ("09:00", "dernier cycle")
    st.click("btn_cycle")                                             # a cycle succeeds in this session
    assert st.session_state["last_cycle_session"] == "2026-12-13T10:05:00"
    _render_sidebar(st, page)                                         # info still holds 09:00
    assert _sidebar_cycle_time(st) == ("10:05", "dernier cycle")

    overview["cards"] = []                                            # same time in the empty state
    _render_home(st, page)
    assert "Dernier cycle à 10:05" in st.html()

    info["last_cycle"] = "2026-12-13T11:30:00"                      # a later cycle (other tab / CLI)
    _render_sidebar(st, page)
    assert _sidebar_cycle_time(st)[0] == "11:30"


def test_effective_last_cycle_rules(st):
    assert zones.effective_last_cycle(None) is None
    assert zones.effective_last_cycle({"last_cycle": None}) is None
    assert zones.effective_last_cycle({"last_cycle": "2026-12-13T09:00:00"}) == "2026-12-13T09:00:00"
    st.session_state["last_cycle_session"] = "2026-12-13T10:05:00"
    assert zones.effective_last_cycle({"last_cycle": "2026-12-13T09:00:00"}) == "2026-12-13T10:05:00"
    assert zones.effective_last_cycle({"last_cycle": "2026-12-14T08:00:00"}) == "2026-12-14T08:00:00"
    assert zones.effective_last_cycle(None) == "2026-12-13T10:05:00"


# ---------------------------------------------------------------- 6: view_version
@pytest.mark.parametrize("outcome", ["success", "error", "exception"])
def test_view_version_increments_after_every_attempt(st, page, spy, outcome):
    if outcome == "error":
        spy("reject_proposal", {"ok": False, "error": "x", "message": "refusé"})
    elif outcome == "exception":
        spy("reject_proposal", raises=RuntimeError("panne"))
    _render_home(st, page)
    st.click("reject_REC001")
    assert st.session_state["view_version"] == 1
    assert st.session_state["flash"]["ok"] is (outcome == "success")
    name, args, kwargs = spy.calls[-1]
    assert kwargs["rendered_version"] == 0 and kwargs["current_version"] == 0


# ---------------------------------------------------------------- 7: cycle confirmation / cancellation
def test_cycle_confirmation_uses_a_fresh_page_version(st, page, spy):
    spy("run_day", {"ok": False, "needs_confirmation": True, "pending": 4, "message": "4 en attente"})
    _render_sidebar(st, page)
    st.click("btn_cycle")
    assert spy.calls[-1][1] == (False,) and st.session_state["cycle_confirm_pending"] == {"pending": 4}
    assert st.session_state["flash"]["warn"] is True

    buttons = _render_sidebar(st, page)                              # redrawn after the first click
    assert "ml-confirm" in st.html() and buttons["cycle_confirm"]["args"] == ("cycle_confirmed", 1)
    spy("run_day", {"ok": True, "message": "ok", "finished_at": "2026-12-13T10:05:00"})
    st.click("cycle_confirm")
    assert spy.calls[-1][1] == (True,)
    assert spy.calls[-1][2] == {"rendered_version": 1, "current_version": 1}
    assert "cycle_confirm_pending" not in st.session_state


def test_cancel_writes_nothing(st, page, spy):
    st.session_state["cycle_confirm_pending"] = {"pending": 2}
    _render_sidebar(st, page)
    st.click("cycle_cancel")
    assert spy.calls == [] and "cycle_confirm_pending" not in st.session_state
    assert "view_version" not in st.session_state or st.session_state["view_version"] == 0


def test_any_other_action_drops_a_pending_cycle_confirmation(st, page, spy):
    st.session_state["cycle_confirm_pending"] = {"pending": 4}
    _render_home(st, page)
    st.click("reject_REC001")
    assert "cycle_confirm_pending" not in st.session_state


# ---------------------------------------------------------------- 8: HTML escaping
def test_dynamic_texts_and_messages_are_escaped(st, page, spy):
    overview, details, info = page
    overview["cards"][2]["med"] = EVIL
    overview["cards"][2]["lines"][0]["name"] = EVIL
    details["R007"][0]["id_batch"] = EVIL
    _render_home(st, page, details)
    st.session_state["cycle_incomplete"] = {"message": EVIL, "diagnostic": {"started_at": EVIL, "withdrawn": EVIL}}
    _render_home(st, page, details)
    spy("reject_proposal", {"ok": False, "message": EVIL, "hint": EVIL})
    st.click("reject_REC001")
    zones.render_flash()
    zones.render_database_error({"ok": False, "path": EVIL, "message": EVIL, "missing_tables": []})
    produced = st.html() + zones.flash_html({"ok": True, "message": EVIL}) + zones.empty_cards_html(EVIL)
    assert "<img" not in produced and "&lt;img" in produced


def test_flash_is_shown_once(st):
    st.session_state["flash"] = {"ok": True, "message": "REC001 approuvée"}
    zones.render_flash()
    zones.render_flash()
    assert [c[0] for c in st.calls] == ["markdown"] and 'class="ml-flash ok"' in st.html()


# ---------------------------------------------------------------- integration on a temporary database
def test_real_actions_through_dispatch_on_a_temporary_database(st, monkeypatch, tmp_path):
    db = tmp_path / "test.db"
    seed_database(reset=True, db_path=db)
    with sqlite3.connect(db) as conn:
        conn.executemany("INSERT INTO recommendation (id_reco, id_request, source, destination, id_med, "
                         "id_batch, quantity, rules_applied, status) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, 'PRIORITY_RANK', 'proposed')",
                         [("REC001", "R007", "D02", "D04", "M001", "B0002", 5),
                          ("REC002", "R007", "PH01", "D04", "M001", "B0005", 10)])
    for name in ("approve_proposal", "reject_proposal"):             # real functions, bound to the temp db
        monkeypatch.setattr(actions, name, functools.partial(getattr(actions, name), db_path=db))
    overview = data.overview_data("expected", db)
    details = actions.pending_details(db)
    info = {"last_cycle": None}

    def stock():
        with sqlite3.connect(db) as conn:
            return conn.execute("SELECT * FROM stock_batch ORDER BY id_batch").fetchall()

    st.clear()
    zones.render_page_body("home", overview, info, details)
    assert {"approve_REC001", "reject_REC002"} <= set(st.buttons())
    before = stock()
    st.click("approve_REC001")
    assert st.session_state["flash"]["ok"] is True and stock() != before

    after_approval = stock()
    st.clear()
    zones.render_page_body("home", data.overview_data("expected", db), info, actions.pending_details(db))
    st.click("reject_REC002")
    assert st.session_state["flash"]["ok"] is True and stock() == after_approval
    assert st.session_state["view_version"] == 2


def test_special_approval_without_its_own_confirmation_changes_no_stock(st, monkeypatch, tmp_path):
    db = tmp_path / "test.db"
    seed_database(reset=True, db_path=db)
    with sqlite3.connect(db) as conn:                                # R012: cold chain (M011) -> D03
        conn.executemany("INSERT INTO recommendation (id_reco, id_request, source, destination, id_med, "
                         "id_batch, quantity, rules_applied, status) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, 'PRIORITY_RANK', 'proposed')",
                         [("REC003", "R012", "PH01", "D03", "M011", "B0062", 4),
                          ("REC004", "R012", "PH01", "D03", "M011", "B0063", 4)])
    monkeypatch.setattr(actions, "approve_proposal",                 # the REAL function, on the temp db
                        functools.partial(actions.approve_proposal, db_path=db))
    info = {"last_cycle": None}

    def snapshot():
        with sqlite3.connect(db) as conn:
            return (conn.execute("SELECT * FROM stock_batch ORDER BY id_batch").fetchall(),
                    conn.execute("SELECT * FROM stock_movement").fetchall(),
                    conn.execute("SELECT id_reco, status FROM recommendation ORDER BY id_reco").fetchall())

    def render():
        st.clear()
        zones.render_page_body("home", data.overview_data("expected", db), info, actions.pending_details(db))
        return st.buttons()

    before = snapshot()
    buttons = render()
    assert buttons["approve_REC003"]["disabled"] and buttons["approve_REC004"]["disabled"]
    st.click("approve_REC004")                                       # forced click, nothing ticked
    assert st.session_state["flash"]["ok"] is False and snapshot() == before

    st.session_state["confirm_REC003"] = True                       # the OTHER proposal is confirmed
    render()
    st.click("approve_REC004")
    assert st.session_state["flash"]["ok"] is False and snapshot() == before
    assert st.session_state["confirm_REC003"] is True                # REC003's confirmation not consumed

    render()
    st.click("approve_REC003")                                       # its own confirmation: approved
    assert st.session_state["flash"]["ok"] is True and snapshot()[0] != before[0]


# ---------------------------------------------------------------- 4.6: double click keeps the first result
REAL_WRITES = {name: getattr(actions, name) for name in WRITES}      # captured before any monkeypatch


def _stale_click(buttons, key):
    """Click a button drawn BEFORE the last action (its args carry the old page version)."""
    buttons[key]["on_click"](*buttons[key]["args"])


@pytest.mark.parametrize("shown_before_second_click", [False, True])
def test_double_click_never_replaces_the_success_message(st, page, spy, monkeypatch, real_db_guard,
                                                         shown_before_second_click):
    old = _render_home(st, page)                                     # buttons drawn at version 0
    st.click("reject_REC001")                                        # 1st click: success (fake write)
    success = dict(st.session_state["flash"])
    assert success["ok"] is True and st.session_state["view_version"] == 1
    if shown_before_second_click:                                    # the rerun already showed it
        zones.render_flash()
        assert "flash" not in st.session_state
    monkeypatch.setattr(actions, "reject_proposal", REAL_WRITES["reject_proposal"])   # real R2 check
    _stale_click(old, "reject_REC001")                               # 2nd click, same old page
    assert st.session_state["flash"] == success                      # the success stays on screen
    assert len(spy.calls) == 1                                       # one write only (R2 unchanged)
    assert st.session_state["view_version"] == 2                     # still incremented every attempt
    assert real_db_guard == []                                       # refused before any database access


def test_stale_click_leaves_the_screen_state_unchanged(st, page, spy, monkeypatch):
    spy("run_day", {"ok": False, "needs_confirmation": True, "pending": 4, "message": "4 en attente"})
    st.session_state["confirm_REC003"] = True
    old = _render_home(st, page)                                     # approve_REC003 drawn at version 0
    _render_sidebar(st, page)
    st.click("btn_cycle")                                            # asks for the cycle confirmation
    asked = dict(st.session_state["flash"])
    monkeypatch.setattr(actions, "approve_proposal", REAL_WRITES["approve_proposal"])
    _stale_click(old, "approve_REC003")                              # click from the older page
    assert st.session_state["cycle_confirm_pending"] == {"pending": 4}   # confirmation box still there
    assert st.session_state["confirm_REC003"] is True                # unused confirmation kept
    assert asked["warn"] is True and st.session_state["flash_last"] == asked
    assert st.session_state["flash"]["ok"] is False                   # another action: explicit refusal
    assert st.session_state["flash"]["message"] == zones.STALE_MESSAGE
    assert [c[0] for c in spy.calls] == ["run_day"]                  # no approval written


def test_a_fresh_failure_still_replaces_an_earlier_success(st, page, spy):
    _render_home(st, page)
    st.click("reject_REC001")
    assert st.session_state["flash"]["ok"] is True
    spy("reject_proposal", {"ok": False, "error": "busy", "message": "Une autre action est en cours."})
    _render_home(st, page)                                           # redrawn: fresh version 1
    st.click("reject_REC002")
    assert st.session_state["flash"]["ok"] is False
    assert st.session_state["flash"]["message"] == "Une autre action est en cours."


def test_first_stale_click_of_a_session_still_shows_the_refusal(st, page, real_db_guard):
    old = _render_home(st, page)
    st.session_state["view_version"] = 1                             # no earlier result in this session
    _stale_click(old, "reject_REC001")
    assert st.session_state["flash"]["ok"] is False
    assert "la page a changé" in st.session_state["flash"]["message"]
    assert "flash_last" not in st.session_state and real_db_guard == []


# ---------------------------------------------------------------- C1: button key vs session key
def _button_keys(tree):
    """Literal keys of every <x>.button(...) call of zones.py."""
    return {k.value.value for n in ast.walk(tree) if isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute) and n.func.attr == "button"
            for k in n.keywords if k.arg == "key" and isinstance(k.value, ast.Constant)}


def _session_keys_written(tree):
    """Keys stored by zones.py into the session: state[...] = / st.session_state[...] =, with a
    literal key or a module constant (resolved through the zones module)."""
    keys = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Store):
            holder = n.value
            if ((isinstance(holder, ast.Name) and holder.id == "state")
                    or (isinstance(holder, ast.Attribute) and holder.attr == "session_state")):
                key = n.slice
                if isinstance(key, ast.Constant):
                    keys.add(key.value)
                elif isinstance(key, ast.Name):
                    keys.add(getattr(zones, key.id))
    return keys


def test_no_button_key_is_written_into_the_session():
    tree = ast.parse((ROOT / "dashboard" / "zones.py").read_text(encoding="utf-8"))
    buttons, written = _button_keys(tree), _session_keys_written(tree)
    assert "cycle_confirm" in buttons and "cycle_confirm_pending" in written
    assert buttons & written == set(), buttons & written


def test_pending_cycle_confirmation_draws_confirm_and_cancel(st, page, spy):
    spy("run_day", {"ok": False, "needs_confirmation": True, "pending": 3, "message": "3 en attente"})
    _render_sidebar(st, page)
    st.click("btn_cycle")                                            # stores the pending confirmation
    buttons = _render_sidebar(st, page)                              # real Streamlit raised here before C1
    assert {"cycle_confirm", "cycle_cancel"} <= set(buttons) and "ml-confirm" in st.html()
    assert st.session_state["cycle_confirm_pending"] == {"pending": 3}


# ---------------------------------------------------------------- C2: only a true double click keeps the message
def test_stale_click_on_another_proposal_is_refused_explicitly(st, page, spy, monkeypatch, real_db_guard):
    old = _render_home(st, page)
    st.click("reject_REC001")                                        # real attempt: success (fake write)
    monkeypatch.setattr(actions, "reject_proposal", REAL_WRITES["reject_proposal"])
    _stale_click(old, "reject_REC002")                               # other proposal, older page
    flash = st.session_state["flash"]
    assert flash["ok"] is False and flash["warn"] is False and flash["message"] == zones.STALE_MESSAGE
    assert "REC001" not in flash["message"] and "Aucune modification" in flash["message"]
    assert flash["id_reco"] == "REC002" and len(spy.calls) == 1 and real_db_guard == []


def test_stale_click_same_id_but_other_action_is_refused_explicitly(st, page, spy, monkeypatch):
    old = _render_home(st, page)
    st.click("approve_REC001")                                       # real attempt: success (fake write)
    monkeypatch.setattr(actions, "reject_proposal", REAL_WRITES["reject_proposal"])
    _stale_click(old, "reject_REC001")                               # same id, different action
    assert st.session_state["flash"]["ok"] is False
    assert st.session_state["flash"]["message"] == zones.STALE_MESSAGE
    assert [c[0] for c in spy.calls] == ["approve_proposal"]


@pytest.mark.parametrize("button, kind", [("btn_cycle", "cycle"), ("cycle_confirm", "cycle_confirmed")])
def test_double_click_on_a_cycle_button_keeps_its_message(st, page, spy, monkeypatch, button, kind):
    if kind == "cycle":
        spy("run_day", {"ok": False, "needs_confirmation": True, "pending": 2, "message": "2 en attente"})
    else:
        st.session_state["cycle_confirm_pending"] = {"pending": 2}
        spy("run_day", {"ok": True, "message": "Journée lancée", "finished_at": "2026-12-13T10:05:00"})
    old = _render_sidebar(st, page)
    st.click(button)                                                 # real attempt (fake run_day)
    first = dict(st.session_state["flash"])
    monkeypatch.setattr(actions, "run_day", REAL_WRITES["run_day"])  # real R2 check, no database
    _stale_click(old, button)                                        # same button, same older page
    assert st.session_state["flash"] == first and first["kind"] == kind
    assert len(spy.calls) == 1


# ---------------------------------------------------------------- C2: same action, but from an older page version
def test_late_click_from_an_earlier_page_version_is_refused_explicitly(st, page, spy, monkeypatch, real_db_guard):
    spy("approve_proposal", {"ok": False, "error": "x", "message": "REC003 non approuvée : confirmation requise"})
    page_1 = _render_home(st, page)                                  # version 0
    st.click("approve_REC003")                                       # real attempt 1: refused
    st.session_state["confirm_REC003"] = True
    spy("approve_proposal", {"ok": True, "message": "REC003 approuvée : stock transféré"})
    page_2 = _render_home(st, page)                                  # version 1, box ticked
    assert page_2["approve_REC003"]["args"][1] == 1
    st.click("approve_REC003")                                       # real attempt 2: success
    success = dict(st.session_state["flash"])
    assert success["ok"] is True
    monkeypatch.setattr(actions, "approve_proposal", REAL_WRITES["approve_proposal"])   # real R2 check
    _stale_click(page_1, "approve_REC003")                           # late repeat of attempt 1 (page 0)
    flash = st.session_state["flash"]
    assert flash["ok"] is False and flash["message"] == zones.STALE_MESSAGE   # not the later success
    assert "approuvée" not in flash["message"]
    assert flash.get("rendered_version") == 0 and success.get("rendered_version") == 1
    assert st.session_state["flash_last"] == success                 # last real attempt unchanged
    assert len(spy.calls) == 2 and st.session_state["view_version"] == 3
    assert real_db_guard == []


def test_true_double_click_after_an_earlier_attempt_on_the_same_proposal_keeps_its_message(
        st, page, spy, monkeypatch):
    spy("reject_proposal", {"ok": False, "error": "busy", "message": "Une autre action est en cours."})
    _render_home(st, page)
    st.click("reject_REC001")                                        # attempt on page 0: refused
    spy("reject_proposal", {"ok": True, "message": "REC001 rejetée"})
    page_2 = _render_home(st, page)                                  # page 1
    st.click("reject_REC001")                                        # attempt on page 1: success
    success = dict(st.session_state["flash"])
    monkeypatch.setattr(actions, "reject_proposal", REAL_WRITES["reject_proposal"])
    _stale_click(page_2, "reject_REC001")                            # second click, SAME page 1
    assert st.session_state["flash"] == success and success["ok"] is True