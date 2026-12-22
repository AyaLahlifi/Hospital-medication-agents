"""Cache of the three expensive READS of the dashboard (Streamlit st.cache_data). Read only.

Why: data.overview_data(), data.stock_page_data() and data.medication_stock_details() run the
Stock and Planning agents (run_scenario + run_planning, 0.2 to 0.8 s). Before this module the
same calculation was done up to 3 times in ONE rerun (right column + Stock list + Stock detail)
and again at every page change, although the database had not changed.

How it stays exact (never an out-of-date figure):
- every cached call is keyed by db_version(): absolute path of the database, size and
  modification time (in nanoseconds) of the .db file AND of its -wal / -journal files when they
  hold data (WAL mode and classic rollback journal), plus MAX(rowid) / COUNT(*) of the history
  table read on a read-only connection. Any write (from the dashboard, the terminal or another browser tab)
  changes this version, so the next call computes again from the database;
- dashboard.zones._dispatch() also calls clear_all() after EVERY action attempt (success,
  refusal, partial write, interrupted cycle, unexpected error): second, explicit safety;
- an error result ({"ok": False, ...}) or an exception is NEVER kept: the next call tries again;
- st.cache_data returns a COPY at every call: a page cannot change what is kept here.

Safety: this module only calls the read functions of dashboard.data (unchanged, still without
Streamlit and still read-only) and opens the database only through data.read_only_connection()
(SQLite mode=ro). It never calls dashboard.actions, never writes, never creates a database file.
"""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import streamlit as st

from dashboard import data

MAX_ENTRIES = 64          # several medicines, searches and scenarios; old versions are dropped first


class _NotCached(Exception):
    """Raised inside a cached function so that Streamlit does not keep an error result."""
    def __init__(self, result):
        super().__init__("result not cached")
        self.result = result


# ---------------------------------------------------------------- database version
def resolve_db_path(db_path=None):
    """Absolute path of the database used by the call: the one given (temporary database of the
    tests, for example), else data.DB_PATH read AT CALL TIME. Two paths never share a cache entry."""
    return str(Path(data.DB_PATH if db_path is None else db_path).resolve())


def _file_state(path, empty_is_absent=False):
    """(size, modification time in ns) of a file, None when it does not exist.
    empty_is_absent: an EMPTY -wal / -journal file holds no data. In WAL mode the agents' own
    connections recreate or touch an empty -wal at every READ (its date changes, its size stays 0):
    counting it would make every read look like a write. A real write always makes the -wal grow
    or changes the .db file itself (checkpoint), so nothing is missed."""
    try:
        info = os.stat(path)
    except OSError:                      # file absent (normal for -wal / -journal most of the time)
        return None
    if empty_is_absent and info.st_size == 0:
        return None
    return info.st_size, info.st_mtime_ns


def _history_state(path):
    """(MAX(rowid), COUNT(*)) of history, read on a read-only connection; None when the database
    is missing, empty or unreadable (nothing is created: os.path.isfile is checked first).
    rowid, not id_event: id_event is a text ('IMPORT_REJECT_R006'), its MAX is not the last event."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return None
    try:
        with closing(data.read_only_connection(path)) as conn:
            return tuple(conn.execute("SELECT MAX(rowid), COUNT(*) FROM history").fetchone())
    except (OSError, sqlite3.Error):
        return None


def db_version(db_path=None):
    """Version of the database: changes as soon as anything is written in it."""
    path = resolve_db_path(db_path)
    return (path, _file_state(path), _file_state(path + "-wal", empty_is_absent=True),
            _file_state(path + "-journal", empty_is_absent=True), _history_state(path))


# ---------------------------------------------------------------- cached reads (internal)
# The "version" argument is not used in the body: it is part of the cache key (Streamlit hashes
# every argument whose name does not start with "_").
@st.cache_data(max_entries=MAX_ENTRIES, show_spinner=False)
def _overview(scenario, db_path, version):
    result = data.overview_data(scenario, db_path=db_path)
    if not result.get("ok"):
        raise _NotCached(result)
    return result


@st.cache_data(max_entries=MAX_ENTRIES, show_spinner=False)
def _stock_page(search, alerts_only, scenario, db_path, version):
    result = data.stock_page_data(search=search, alerts_only=alerts_only, scenario=scenario, db_path=db_path)
    if not result.get("ok"):
        raise _NotCached(result)
    return result


@st.cache_data(max_entries=MAX_ENTRIES, show_spinner=False)
def _details(id_med, scenario, db_path, version):
    result = data.medication_stock_details(id_med, db_path=db_path, scenario=scenario)
    if not result.get("ok"):
        raise _NotCached(result)
    return result


def _call(cached, *args, db_path=None):
    path = resolve_db_path(db_path)
    try:
        return cached(*args, path, db_version(path))
    except _NotCached as refused:
        return refused.result


# ---------------------------------------------------------------- public functions
# Same arguments and same results as the functions of dashboard.data they replace.
def overview_data(scenario="expected", db_path=None):
    return _call(_overview, scenario, db_path=db_path)


def stock_page_data(search="", alerts_only=False, scenario="expected", db_path=None):
    return _call(_stock_page, search or "", bool(alerts_only), scenario, db_path=db_path)


def medication_stock_details(id_med, db_path=None, scenario="expected"):
    return _call(_details, id_med, scenario, db_path=db_path)


def clear_all():
    """Forget every cached read (called after each pharmacist action). Never raises."""
    for cached in (_overview, _stock_page, _details):
        try:
            cached.clear()
        except Exception:                # a cache that cannot be cleared must not break an action
            pass