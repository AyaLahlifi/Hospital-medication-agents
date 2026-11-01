import sqlite3
from contextlib import closing

import pandas as pd

from agents.stock_agent import (DEFAULT_SAFETY_SCENARIO, KEY, load_state, make_message,
                                potential_surplus, select_needs, source_surplus, stock_summary)
from config import DB_PATH, RESULTS_DIR, SCENARIOS

VALID_LEVELS = ("min_stock", "safety_stock")
VALID_POLICIES = ("flag", "reject")
RESIDUAL_COLUMNS = ["id_med", "id_department", "unit", "scenario", "non_expired_stock", "reserved_need",
                    "residual_stock", "min_stock", "safety_stock", "required_level", "residual_need",
                    "potential_surplus", "already_short", "early_shortage",
                    "simulation_date", "planning_end_date"]


# ---------------------------------------------------------------- paramètres
def planning_settings(db_path=DB_PATH):
    """Lit les paramètres de planification dans la table config (valeurs par défaut si absents)."""
    with closing(sqlite3.connect(db_path)) as conn:
        cfg = dict(conn.execute("SELECT parameter, value FROM config").fetchall())
    settings = {
        "required_level": cfg.get("EARLY_SHORTAGE_LEVEL", "min_stock"),
        "high_demand_policy": cfg.get("HIGH_DEMAND_POLICY", "flag"),
        "safety_scenario": cfg.get("SAFETY_CHECK_SCENARIO", DEFAULT_SAFETY_SCENARIO),
    }
    if settings["required_level"] not in VALID_LEVELS:
        raise ValueError(f"EARLY_SHORTAGE_LEVEL invalide : {settings['required_level']}")
    if settings["high_demand_policy"] not in VALID_POLICIES:
        raise ValueError(f"HIGH_DEMAND_POLICY invalide : {settings['high_demand_policy']}")
    if settings["safety_scenario"] not in SCENARIOS:
        raise ValueError(f"SAFETY_CHECK_SCENARIO invalide : {settings['safety_scenario']}")
    return settings


# ---------------------------------------------------------------- 1. besoin résiduel
def residual_estimates(state, scenario, required_level="min_stock"):
    """Une ligne par (médicament, emplacement) pour un scénario de demande."""
    sim, horizon = state["sim_date"], state["horizon_days"]
    end_text = str((sim + pd.Timedelta(days=horizon)).date())
    summary = stock_summary(state["lots"], state["thresholds"], sim)
    needs = select_needs(state["needs"], scenario, sim, horizon)
    out = potential_surplus(summary, needs, state["medications"], scenario, state["sim_date_text"], end_text)
    if out["reserved_need"].isna().any():                      # même règle que check_before_export
        raise ValueError(f"Prévisions manquantes pour le scénario {scenario}")

    out = out.merge(summary[KEY + ["min_stock"]], on=KEY)
    out["reserved_need"] = out["reserved_need"].astype(int)
    out["potential_surplus"] = out["potential_surplus"].astype(int)
    out["residual_stock"] = out["non_expired_stock"] - out["reserved_need"]         # peut être négatif
    out["required_level"] = out[required_level]
    out["residual_need"] = (out["required_level"] - out["residual_stock"]).clip(lower=0)
    out["already_short"] = out["non_expired_stock"] < out["min_stock"]              # alerte SHORTAGE existante
    out["early_shortage"] = (out["residual_stock"] < out["required_level"]) & ~out["already_short"]
    return out[RESIDUAL_COLUMNS]


# ---------------------------------------------------------------- 2. pénurie anticipée
def early_shortage_warnings(residual):
    """Lignes en pénurie anticipée, de la plus grave (plus gros besoin résiduel) à la moins grave."""
    return (residual[residual["early_shortage"]]
            .sort_values(["residual_need", "id_med", "id_department"], ascending=[False, True, True])
            .reset_index(drop=True))


def early_shortage_messages(warnings, catalogue, required_level="min_stock", timestamp=None):
    """Une alerte -> un message ALERT (§5.1) avec le code R_EARLY_SHORTAGE."""
    cat = catalogue.set_index("id_med")
    return [make_message(
        msg_type="ALERT", sender="PlanningAgent", receiver="ALL", timestamp=timestamp,
        id_med=w["id_med"], forme=cat.at[w["id_med"], "forme"], dosage=cat.at[w["id_med"], "dosage"],
        source=w["id_department"], quantity=int(w["residual_stock"]), status="open",
        rules_applied=["R_EARLY_SHORTAGE"], reason="EARLY_SHORTAGE",
        details={"scenario": w["scenario"], "non_expired_stock": int(w["non_expired_stock"]),
                 "reserved_need": int(w["reserved_need"]), "residual_stock": int(w["residual_stock"]),
                 "required_level_type": required_level, "threshold": int(w["required_level"]),
                 "gap": int(w["residual_need"]), "planning_end_date": w["planning_end_date"],
                 "text": (f"Stock {int(w['non_expired_stock'])} - besoins {int(w['reserved_need'])} "
                          f"= {int(w['residual_stock'])} < {required_level} {int(w['required_level'])}")})
        for w in warnings.to_dict("records")]


# ---------------------------------------------------------------- 3. risque forte demande (S15)
def demand_risk_table(residual_by_scenario, safety_scenario):
    """Surplus de chaque emplacement selon les 3 scénarios. high_demand_risk = une partie du surplus
    transférable dans le scénario de sécurité disparaît en demande forte."""
    table = None
    for sc, df in residual_by_scenario.items():
        part = df[KEY + ["potential_surplus"]].rename(columns={"potential_surplus": f"surplus_{sc}"})
        table = part if table is None else table.merge(part, on=KEY)
    table["high_demand_risk"] = table[f"surplus_{safety_scenario}"] > table["surplus_high"]
    table["safe_under_all_scenarios"] = table[[f"surplus_{sc}" for sc in SCENARIOS]].min(axis=1)
    return table


def assess_transfer(id_med, source, quantity, db_path=DB_PATH):
    """Évalue un transfert candidat dans les 3 scénarios (lit le surplus actuel dans la base).
    decision : 'safe' | 'flagged' (risque S15, politique flag) | 'rejected'."""
    settings = planning_settings(db_path)
    surplus = {sc: source_surplus(id_med, source, sc, db_path=db_path) for sc in SCENARIOS}
    result = classify_transfer(quantity, surplus, settings, source)
    return {"id_med": id_med, "source": source, **result}


def classify_transfer(quantity, surplus, settings, source=""):
    """Règle de décision pure (sans base) : `surplus` = {scénario: surplus disponible}.
    Utilisée par assess_transfer et par l'agent de redistribution (qui déduit d'abord les
    quantités déjà engagées pour des demandes plus prioritaires)."""
    configured = settings["safety_scenario"]
    safe = {sc: quantity <= s for sc, s in surplus.items()}

    if not safe[configured]:                                   # contrainte dure : jamais contournée
        decision = "rejected"
        rules = ["HC_NO_SURPLUS"] if surplus[configured] == 0 else ["HC_SOURCE_SAFETY_STOCK",
                                                                   "HC_SOURCE_RESERVED_NEED"]
        reason = (f"Quantité {quantity} > surplus {surplus[configured]} de {source} "
                  f"(scénario {configured})")
    elif not safe["high"]:                                     # S15 : sûr maintenant, risqué en forte demande
        decision = "flagged" if settings["high_demand_policy"] == "flag" else "rejected"
        rules = ["HC_RISKY_UNDER_HIGH_DEMAND"]
        reason = (f"Sûr en scénario {configured} (surplus {surplus[configured]}) mais pas en demande "
                  f"forte (surplus {surplus['high']}) ; politique : {settings['high_demand_policy']}")
    else:
        decision, rules, reason = "safe", [], "Sûr dans tous les scénarios de demande"

    return {"quantity": quantity, "decision": decision,
            "rules_applied": rules, "reason": reason, "surplus": surplus, "safe": safe,
            "safety_scenario": configured, "policy": settings["high_demand_policy"]}


# ---------------------------------------------------------------- orchestration
def run_planning(export=True, db_path=DB_PATH):
    settings = planning_settings(db_path)
    state = load_state(db_path)
    residual = {sc: residual_estimates(state, sc, settings["required_level"]) for sc in SCENARIOS}
    warnings = {sc: early_shortage_warnings(df) for sc, df in residual.items()}
    risk = demand_risk_table(residual, settings["safety_scenario"])
    messages = {sc: early_shortage_messages(w, state["catalogue"], settings["required_level"])
                for sc, w in warnings.items()}

    if export:
        folder = RESULTS_DIR / f"{state['sim_date_text']}_planning"
        folder.mkdir(parents=True, exist_ok=True)
        for sc in SCENARIOS:
            residual[sc].to_csv(folder / f"residual_{sc}.csv", index=False, encoding="utf-8-sig")
            warnings[sc].to_csv(folder / f"early_shortage_{sc}.csv", index=False, encoding="utf-8-sig")
        risk.to_csv(folder / "demand_risk.csv", index=False, encoding="utf-8-sig")
        print("Résultats exportés dans :", folder)
    return {"settings": settings, "residual": residual, "warnings": warnings,
            "risk": risk, "messages": messages}


if __name__ == "__main__":
    res = run_planning()
    print("Paramètres :", res["settings"])
    for sc in SCENARIOS:
        print(f"{sc:>8} -> {len(res['warnings'][sc])} alertes de pénurie anticipée")
    cols = ["id_med", "id_department", "non_expired_stock", "reserved_need", "residual_stock",
            "required_level", "residual_need"]
    print("\nPénuries anticipées (scénario expected) :")
    print(res["warnings"]["expected"][cols].to_string(index=False))
    risky = res["risk"][res["risk"]["high_demand_risk"]]
    print(f"\nEmplacements à risque en forte demande : {len(risky)}")
    print("\nExemple S15 :", assess_transfer("M017", "D03", 10))