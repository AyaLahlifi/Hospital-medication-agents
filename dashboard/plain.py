"""Agent messages in everyday English: (headline, sentence) for data.agent_messages().

Since 24/12 this module has no rules of its own: it asks dashboard.timeline, the single message
formatter of the dashboard (agent messages, decision cards), so the same record always reads the
same way. Only restates what the agent recorded; unknown formats fall back to a neutral headline."""


def explain(kind, details, meds, places):
    """(headline, sentence). meds: {id_med: (name, unit)}; places: {id_department: name}."""
    from dashboard import i18n, timeline        # here: timeline imports data, which imports this module
    names = {k: i18n.medication(v[0] if isinstance(v, (tuple, list)) else v) for k, v in (meds or {}).items()}
    locs = {k: i18n.location(k) or v for k, v in (places or {}).items()}
    card = timeline.card({"event_type": kind, "details": details or ""}, names, locs)
    if card.get("summary") == card.get("original"):
        return (kind or "Event").replace("_", " ").capitalize(), "Open the details to read this message."
    return card["title"], card["summary"]
