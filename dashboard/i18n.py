"""English display layer of the dashboard (no Streamlit import, no database access).

The agents, the database and the dataset stay exactly as they are (French). What the agents
write (history details, explanations, refusal messages) and the French values of the catalogue
(medicine names, forms, categories, units, locations) are translated HERE, only for display.
A text that matches no known pattern is shown unchanged: nothing is invented or hidden.
"""
import re

# ---------------------------------------------------------------- locations (department.id_department)
LOCATIONS = {"D01": "Emergency Department", "D02": "Surgery", "D03": "Intensive Care Unit",
             "D04": "General Medicine", "PH01": "Central Pharmacy"}
_LOCATION_NAMES_FR = {"Urgences": "Emergency Department", "Chirurgie": "Surgery",
                      "Réanimation": "Intensive Care Unit", "Médecine générale": "General Medicine",
                      "Pharmacie centrale": "Central Pharmacy"}

# ---------------------------------------------------------------- catalogue values (medication.*)
MEDICATIONS = {
    "Adrénaline": "Epinephrine (adrenaline)", "Amiodarone": "Amiodarone", "Amoxicilline": "Amoxicillin",
    "Atropine": "Atropine", "Ceftriaxone": "Ceftriaxone", "Chlorure de sodium": "Sodium chloride",
    "Ciprofloxacine": "Ciprofloxacin", "Céfotaxime": "Cefotaxime", "Dexaméthasone": "Dexamethasone",
    "Furosémide": "Furosemide", "Gentamicine": "Gentamicin", "Glucose": "Glucose",
    "Hydrocortisone": "Hydrocortisone", "Héparine sodique": "Heparin sodium", "Ibuprofène": "Ibuprofen",
    "Insuline humaine rapide": "Rapid-acting human insulin", "Lidocaïne": "Lidocaine",
    "Midazolam": "Midazolam", "Morphine chlorhydrate": "Morphine hydrochloride",
    "Métoclopramide": "Metoclopramide", "Métronidazole": "Metronidazole",
    "Noradrénaline": "Norepinephrine (noradrenaline)", "Oméprazole": "Omeprazole",
    "Ondansétron": "Ondansetron", "Paracétamol": "Paracetamol",
    "Phytoménadione (Vitamine K1)": "Phytomenadione (vitamin K1)", "Salbutamol": "Salbutamol",
    "Sulfate de magnésium": "Magnesium sulfate", "Tramadol": "Tramadol", "Énoxaparine": "Enoxaparin",
}
SUBSTANCES = {
    "AMOXICILLINE": "AMOXICILLIN", "CHLORURE DE SODIUM": "SODIUM CHLORIDE", "CIPROFLOXACINE": "CIPROFLOXACIN",
    "EPINEPHRINE (ADRENALINE)": "EPINEPHRINE (ADRENALINE)", "GENTAMICINE": "GENTAMICIN",
    "HEPARINE SODIQUE": "HEPARIN SODIUM", "IBUPROFENE": "IBUPROFEN", "INSULINE HUMAINE": "HUMAN INSULIN",
    "MORPHINE (CHLORHYDRATE)": "MORPHINE (HYDROCHLORIDE)", "NORADRENALINE": "NOREPINEPHRINE",
    "SULFATE DE MAGNESIUM": "MAGNESIUM SULFATE",
}
FORMS = {
    "Comprimé": "Tablet", "Comprimé pelliculé": "Film-coated tablet", "Gélule": "Capsule",
    "Gélule gastro-résistante": "Gastro-resistant capsule",
    "Poudre pour solution injectable": "Powder for solution for injection",
    "Solution injectable": "Solution for injection",
    "Solution injectable (seringue préremplie)": "Solution for injection (pre-filled syringe)",
    "Solution pour inhalation par nébuliseur": "Nebuliser solution",
    "Solution pour perfusion": "Solution for infusion",
}
CATEGORIES = {
    "Anesthésique local": "Local anesthetic", "Antalgique": "Analgesic",
    "Antalgique (opioïde fort)": "Analgesic (strong opioid)", "Anti-infectieux": "Anti-infective",
    "Anti-inflammatoire": "Anti-inflammatory", "Antibiotique": "Antibiotic", "Anticoagulant": "Anticoagulant",
    "Antiémétique": "Antiemetic", "Cardiologie": "Cardiology", "Corticostéroïde": "Corticosteroid",
    "Diabétologie": "Diabetes care", "Gastro-entérologie": "Gastroenterology", "Hémostase": "Hemostasis",
    "Pneumologie": "Pulmonology", "Soluté": "IV fluid", "Sédatif / anesthésique": "Sedative / anesthetic",
    "Urgence": "Emergency", "Urgence / réanimation": "Emergency / critical care", "Électrolyte": "Electrolyte",
}
UNITS = {"ampoule": "ampoule", "boîte": "box", "flacon": "vial", "poche": "bag", "seringue": "syringe",
         "unidose": "single-dose unit"}
STORAGE = {"2-8 °C": "2–8 °C (cold chain)", "Température ambiante (15-25 °C)": "Room temperature (15–25 °C)",
           "Température ambiante": "Room temperature"}
REGIMES = {"Standard": "Standard", "Psychotrope": "Psychotropic", "Stupéfiant": "Narcotic (controlled)"}
URGENCIES = {"critical": "critical", "high": "high", "normal": "normal", "low": "low"}
REQUEST_STATUSES = {"pending": "pending", "partially_fulfilled": "partially fulfilled", "fulfilled": "fulfilled",
                    "rejected": "rejected", "proposed": "proposed", "approved": "approved"}


def _lookup(table, value):
    if value is None:
        return value
    text = str(value)
    return table.get(text, table.get(text.strip(), text))


def location(value):
    """'D01' or 'Urgences' -> 'Emergency Department'; anything else unchanged."""
    if value is None:
        return value
    text = str(value)
    return LOCATIONS.get(text) or _LOCATION_NAMES_FR.get(text, text)


def medication(value):
    return _lookup(MEDICATIONS, value)


def substance(value):
    return _lookup(SUBSTANCES, value)


def form(value):
    return _lookup(FORMS, value)


def category(value):
    return _lookup(CATEGORIES, value)


def unit(value):
    return _lookup(UNITS, value)


def storage(value):
    return _lookup(STORAGE, value)


def regime(value):
    return _lookup(REGIMES, value)


def dosage(value):
    """'0,9 % - 500 ml' -> '0.9 % - 500 ml'; 'UI' (unités internationales) -> 'IU'."""
    if value is None:
        return value
    return re.sub(r"\bUI\b", "IU", re.sub(r"(\d),(\d)", r"\1.\2", str(value)))


# ---------------------------------------------------------------- texts written by the agents
# Ordered (pattern, replacement) pairs. Long, specific phrases first; ids, numbers, dates and
# codes are kept as they are. Every pattern comes from a message of agents/*.py.
_RULE_TEXTS = [
    ("Lot périmé : exclu de tout transfert", "Expired lot: excluded from any transfer"),
    ("Quantité supérieure à celle du lot", "Quantity greater than the lot quantity"),
    ("Le transfert entamerait le stock de sécurité de la source", "The transfer would cut into the source's safety stock"),
    ("Le transfert entamerait les besoins réservés de la source", "The transfer would cut into the source's reserved needs"),
    ("Aucun surplus transférable à la source", "No transferable surplus at the source"),
    ("Condition de transfert (chaîne du froid / double validation) non satisfaite",
     "Transfer condition (cold chain / double validation) not met"),
    ("Sûr en demande faible mais non sûr en demande forte (S15)", "Safe under low demand but not under high demand (S15)"),
    ("Ordre de traitement selon priority_rules", "Processing order per priority_rules"),
    ("Lot qui expire le plus tôt préféré", "Lot expiring first preferred"),
    ("Plan le moins coûteux / avec le moins de transferts", "Cheapest plan / fewest transfers"),
    ("Aucun service ne peut fournir : pharmacie centrale consultée",
     "No department can supply: central pharmacy consulted"),
    ("Aucun stock éligible : besoin de réapprovisionnement enregistré",
     "No eligible stock: replenishment need recorded"),
    ("Stock non périmé inférieur au minimum", "Usable stock below minimum"),
    ("Stock non périmé supérieur au maximum", "Usable stock above maximum"),
    ("Lot périmé à la date de simulation", "Lot expired at the simulation date"),
    ("Lot proche de la péremption", "Lot close to expiry"),
    ("Stock après besoins réservés inférieur au niveau requis", "Stock after reserved needs below the required level"),
]
_PATTERNS = [(re.compile(re.escape(fr)), en) for fr, en in _RULE_TEXTS] + [(re.compile(p), r) for p, r in [
    # Coordinator: withdrawal, explanations, blocked rows, escalations
    (r"Retirée par le Coordinator : nouveau calcul \(stock ou besoins mis à jour\)\.?",
     "Withdrawn by the Coordinator: new calculation (stock or needs updated)."),
    (r"Rejetée par le pharmacien \(tableau de bord\)\.?", "Rejected by the pharmacist (dashboard)."),
    (r"\(([a-z]+), ordre (\d+)\) : ", r"(\1, order \2): "),
    (r"\(péremption ([^,]+), J-", r"(expiry \1, D-"),
    (r"Contraintes vérifiées : lot non périmé, quantité du lot, surplus de la source \((\d+) u\.\), "
     r"quantité restante de la demande\.",
     r"Checked constraints: lot not expired, lot quantity, source surplus (\1 units), remaining request quantity."),
    (r"ATTENTION : condition '([^']*)', confirmation du pharmacien requise\.",
     r"WARNING: condition '\1', pharmacist confirmation required."),
    (r"RISQUE : ", "RISK: "),
    (r"(\d+)/(\d+) u\. de (\S+) non couvertes pour (\S+)\.", r"\1/\2 units of \3 not covered for \4."),
    (r"(\d+) u\. lot (\S+) (\S+) -> (\S+) bloquées \(", r"\1 units, lot \2, \3 -> \4 blocked ("),
    (r"(\d+) u\. de (\S+), lot ", r"\1 units of \2, lot "),
    # Expiry Agent: plan explanation
    (r"Plan retenu par recherche gloutonne", "Plan chosen by greedy search"),
    (r"Plan retenu par recherche par énumération", "Plan chosen by exhaustive enumeration"),
    (r"Critères \(ordre §5\.2\) : ", "Criteria (order §5.2): "),
    (r"(\d+)/(\d+) u\. fournies, (\d+) non couvertes", r"\1/\2 units supplied, \3 not covered"),
    (r"(\d+) u\. proches de la péremption utilisées", r"\1 near-expiry units used"),
    (r"\(somme (\d+) u\.-jours\)", r"(total \1 unit-days)"),
    (r"(\d+) transfert\(s\)", r"\1 transfer(s)"),
    (r"coût ([\d.]+) MAD", r"cost \1 MAD"),
    (r"Identique à la stratégie de référence\.", "Same as the reference strategy."),
    (r"Référence par énumération : (\d+) non couvertes, (\d+) u\. proches péremption",
     r"Enumeration reference: \1 not covered, \2 near-expiry units"),
    (r"Aucun plan faisable ; besoin non couvert (\d+)/(\d+)\.", r"No feasible plan; need not covered \1/\2."),
    (r"Candidats exclus : ", "Excluded candidates: "),
    (r"Aucun candidat\.", "No candidate."),
    # Planning Agent: risk reasons, errors
    (r"Quantité (\d+) > surplus (\d+) de (\S+) \(scénario (\w+)\)", r"Quantity \1 > surplus \2 of \3 (scenario \4)"),
    (r"Sûr en scénario (\w+) \(surplus (\d+)\) mais pas en demande forte \(surplus (\d+)\) ; politique : ",
     r"Safe in scenario \1 (surplus \2) but not under high demand (surplus \3); policy: "),
    (r"Sûr dans tous les scénarios de demande", "Safe in every demand scenario"),
    (r"Prévisions manquantes pour le scénario ", "Missing forecasts for scenario "),
    (r"Urgence inconnue dans la table priority_rules : ", "Unknown urgency in the priority_rules table: "),
    # Forecast Agent
    (r"Prévision (\S+) -> (\S+) pour (\d+) couples, base : ", r"Forecast \1 -> \2 for \3 medicine/location pairs, based on: "),
    (r"historique de (\d+) semaines", r"\1 weeks of history"),
    (r"besoins déclarés \(historique : (\d+) semaine\(s\), insuffisant\)",
     r"declared needs (history: \1 week(s), not enough)"),
    (r"; (\d+) couples avec besoins planifiés", r"; \1 pairs with planned needs"),
    # Stock Agent: history details
    (r" x (\S+) pour (\S+) \((\w+)\)$", r" x \1 for \2 (\3)"),
    (r"\. Règles : ", ". Rules: "),
    (r"\. Demande (\S+) : partially_fulfilled\.", r". Request \1: partially fulfilled."),
    (r"\. Demande (\S+) : (\w+)\.", r". Request \1: \2."),
    (r"Condition '([^']*)' confirmée par le pharmacien\.", r"Condition '\1' confirmed by the pharmacist."),
    (r"^(\S+) rejetée\.", r"\1 rejected."),
    (r" x (\S+) reçus à (\S+), lot (.+?) \(expire (\S+)\) -> ", r" x \1 received at \2, lot \3 (expires \4) -> "),
    (r" x (\S+) sortis de (\S+) \(", r" x \1 issued from \2 ("),
    (r"\) détruit : ", r") destroyed: "),
    (r" x (\S+) prévus pour (\S+) le (\S+) : ", r" x \1 planned for \2 on \3: "),
    (r" ajouté, seuils pour (\d+) emplacements", r" added, thresholds for \1 locations"),
    (r"Date de simulation (\S+) -> (\S+)", r"Simulation date \1 -> \2"),
    (r"Lot périmé détruit", "Expired lot destroyed"),
    # Stock Agent: refusals (ValueError) and request rejections
    (r"Quantité invalide \(doit être > 0\)", "Invalid quantity (must be > 0)"),
    (r"Quantité non entière", "Non-integer quantity"),
    (r"Quantité invalide", "Invalid quantity"),
    (r"Urgence inconnue : ", "Unknown urgency: "),
    (r"Médicament inconnu : (\S+) \(l'ajouter d'abord avec add_medication\)", r"Unknown medicine: \1 (add it first)"),
    (r"Médicament inconnu : ", "Unknown medicine: "),
    (r"Emplacement inconnu : ", "Unknown location: "),
    (r"Demande inconnue : ", "Unknown request: "),
    (r"La proposition ne correspond pas au médicament / service de la demande",
     "The proposal does not match the request's medicine / department"),
    (r"Demande déjà clôturée \(statut : (\w+)\)", r"Request already closed (status: \1)"),
    (r"Quantité \((\d+)\) > quantité restante de la demande \((\d+)\)", r"Quantity (\1) > remaining request quantity (\2)"),
    (r"Source et destination identiques", "Source and destination are the same"),
    (r"La quantité transférée doit être un entier > 0", "The transferred quantity must be an integer > 0"),
    (r"Lot inconnu : ", "Unknown lot: "),
    (r"Le lot ne correspond pas au médicament / à la source indiqués", "The lot does not match the given medicine / source"),
    (r"Quantité demandée \((\d+)\) > quantité du lot \((\d+)\)", r"Requested quantity (\1) > lot quantity (\2)"),
    (r"Lot périmé \(([^)]*)\) : transfert interdit", r"Expired lot (\1): transfer not allowed"),
    (r"Quantité \((\d+)\) > surplus transférable de (\S+) \((\S+), scénario (\w+)\) : "
     r"stock de sécurité / besoins réservés protégés",
     r"Quantity (\1) > transferable surplus of \2 (\3, scenario \4): safety stock / reserved needs protected"),
    (r"Proposition inconnue : ", "Unknown proposal: "),
    (r"Proposition déjà traitée \(statut : (\w+)\)", r"Proposal already processed (status: \1)"),
    (r"Condition de transfert '([^']*)' : confirmation explicite du pharmacien requise \(handling_confirmed=True\)",
     r"Transfer condition '\1': explicit pharmacist confirmation required"),
    (r"La quantité doit être un entier > 0", "The quantity must be an integer > 0"),
    (r"La (\S+) doit être un entier > 0", r"The \1 must be an integer > 0"),
    (r"Aucun seuil pour (\S+) / (\S+) : définir les seuils d'abord", r"No threshold for \1 / \2: define the thresholds first"),
    (r"Aucun seuil défini pour (\S+) / (\S+)", r"No threshold defined for \1 / \2"),
    (r"Lot refusé : il expire le (\S+), avant ou à la date du jour \((\S+)\)",
     r"Lot refused: it expires on \1, on or before today's date (\2)"),
    (r"Sortie refusée : (\d+) demandés, (\d+) disponibles \(non périmés\)",
     r"Issue rejected: \1 requested, \2 available (not expired)"),
    (r"Le lot (\S+) est déjà vide", r"Lot \1 is already empty"),
    (r"Date passée \((\S+)\) : un besoin planifié doit être aujourd'hui ou plus tard",
     r"Past date (\1): a planned need must be today or later"),
    (r"Indiquer la raison du besoin \(ex\. 12 opérations programmées\)",
     "Give the reason for the need (e.g. 12 scheduled operations)"),
    (r"Champs obligatoires manquants : ", "Missing required fields: "),
    (r"Règle de transfert inconnue : ", "Unknown transfer rule: "),
    (r"Seuils manquants pour : ", "Missing thresholds for: "),
    (r"Seuils invalides pour (\S+) : il faut 0 <= sécurité <= min <= max",
     r"Invalid thresholds for \1: 0 <= safety <= min <= max is required"),
    (r"(\S+) existe déjà", r"\1 already exists"),
    (r"Colonnes manquantes dans (\S+) : ", r"Missing columns in \1: "),
    (r"Export bloqué : ", "Export blocked: "),
    (r"prévisions manquantes", "missing forecasts"),
    (r"nombre de résultats incorrect", "wrong number of results"),
    (r"Données reçues : ", "Data received: "),
    (r"\(J-(-?\d+)\)", r"(D-\1)"),
    (r"Médicament sensible : approuver avec handling_confirmed=True \(CLI : --confirm\)\.",
     "Sensitive medicine: approve with the explicit confirmation."),
    (r"Cette proposition a déjà été approuvée, rejetée ou retirée\.",
     "This proposal has already been approved, rejected or withdrawn."),
    (r"Stock ou besoins modifiés depuis la proposition : relancer run_cycle\(\)\.",
     "Stock or needs changed since the proposal: start the day again."),
]]


def agent_text(text):
    """An agent's French text (history details, explanation, refusal) in English, pattern by
    pattern. French medicine and location names inside it are translated too. Unknown parts are
    kept: the text is never invented."""
    if text is None:
        return text
    out = str(text)
    for pattern, replacement in _PATTERNS:
        out = pattern.sub(replacement, out)
    out = out.replace(" : ", ": ").replace(" ; ", "; ")      # French spacing -> English
    for fr, en in sorted({**MEDICATIONS, **_LOCATION_NAMES_FR}.items(), key=lambda kv: -len(kv[0])):
        if fr != en and fr in out:
            out = re.sub(rf"(?<![\w-]){re.escape(fr)}(?![\w-])", en, out)
    return out