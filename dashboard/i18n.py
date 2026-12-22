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
    "ENOXAPARINE": "ENOXAPARIN",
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


# ================================================================ dashboard display values
# Everything below is used ONLY by the display modules (app.py, zones.py, hospital.py). The values
# computed by data.py, actions.py and the agents stay French and keep their meaning: they are
# looked up here by their internal KEY (status, kind, scenario id...) whenever one exists, so a
# translated label is never passed back to the business code.

SCENARIOS = {"low": "Quiet", "expected": "Normal", "high": "Busy"}
_SCENARIOS_FR = {"Calme": "low", "Normal": "expected", "Chargé": "high"}

MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")

# Alert kinds (data.ALERT_LEVELS keys) and stock states of one location.
ALERT_KINDS = {"EXPIRED": "Expired lot", "CRITICAL": "Critical", "SHORTAGE": "Shortage",
               "NEAR_EXPIRY": "Expires in {days} d", "EARLY": "Early alert"}
STOCK_STATUS = {"EXPIRED": "Expired lot", "CRITICAL": "Critical", "SHORTAGE": "Shortage",
                "NEAR_EXPIRY": "Near expiry", "EARLY": "Early alert"}

# Request statuses (request.status) and urgencies (request.urgency).
REQUEST_STATUS_LABELS = {"pending": "Pending", "partially_fulfilled": "Partially fulfilled",
                         "fulfilled": "Fulfilled", "rejected": "Rejected at entry"}
URGENCY_LABELS = {"critical": "CRITICAL", "high": "HIGH", "normal": "NORMAL", "low": "LOW"}

# Stock ledger (stock_movement.movement_type).
MOVEMENT_LABELS = {"EXIT": "ISSUE", "DELIVERY": "DELIVERY", "DISPOSAL": "DISPOSAL",
                   "TRANSFER_OUT": "TRANSFER", "TRANSFER_IN": "TRANSFER"}
SUPPLIER = "Supplier"

# Agent messages: the sender and the tag written by data.HISTORY_MESSAGES (French display words).
SENDERS = {"Fournisseur": "Supplier", "Système": "System", "Pharmacien": "Pharmacist"}
MESSAGE_TAGS = {"DEMANDE": "REQUEST", "REFUS": "REFUSED", "SORTIE": "ISSUE", "LIVRAISON": "DELIVERY",
                "DESTRUCTION": "DISPOSAL", "BESOIN": "NEED", "NOUVEAU": "NEW", "JOUR": "DAY",
                "PRÉVISION": "FORECAST", "PROPOSITION": "PROPOSAL", "EXPLICATION": "EXPLANATION",
                "ÉCARTÉES": "EXCLUDED", "BLOQUÉE": "BLOCKED", "ESCALADE": "ESCALATION",
                "APPROUVÉE": "APPROVED", "REJETÉE": "REJECTED", "INFO": "INFO"}

# 'Nouveau médicament' choices (actions.STORAGE_CHOICES keys; actions.UNITS values stay French).
STORAGE_CHOICES = {"ambiante": "Room temperature", "froid": "Cold chain 2–8 °C",
                   "stup": "Narcotic (double validation)"}
TRANSFER_RULES = {"chaine_du_froid_obligatoire": "cold chain", "double_validation_pharmacien": "double validation",
                  "autorise": "allowed"}

# Messages written by dashboard.actions, dashboard.data and the dashboard itself, in French.
# Ordered: long, specific phrases first. Ids, numbers, dates, lot numbers and codes are kept.
_UI_PATTERNS = [(re.compile(p), r) for p, r in [
    # actions: version, lock, database, unexpected errors
    (r"Action refusée : version de la page absente\. Actualisez la page puis recommencez\.",
     "Action refused: the page version is missing. Refresh the page and try again."),
    (r"Action ignorée : la page a changé depuis l’affichage\. (?:Aucune modification n’a été faite\. )?"
     r"Vérifiez la vue actualisée puis recommencez\.",
     "Action ignored: the page changed since it was displayed. Nothing was changed. "
     "Check the refreshed view and try again."),
    (r"Une autre action du tableau de bord est en cours\. Attendez qu’elle se termine puis recommencez\.",
     "Another dashboard action is in progress. Wait until it finishes, then try again."),
    (r"Base de données occupée ou indisponible : rien n’a été enregistré par cette action\. "
     r"Réessayez dans un instant\.",
     "Database busy or unavailable: nothing was recorded by this action. Try again in a moment."),
    (r"Erreur inattendue \((\w+)\) : l’action n’a pas abouti\.", r"Unexpected error (\1): the action did not complete."),
    (r"erreur inattendue pendant la lecture des données \((\w+)\)\.", r"unexpected error while reading the data (\1)."),
    (r"Action inconnue\.", "Unknown action."),
    # actions: day cycle
    (r"(\d+) proposition\(s\) en attente seront retirées puis recalculées\. Confirmez pour lancer la journée\.",
     r"\1 pending proposal(s) will be withdrawn and recalculated. Confirm to start the day."),
    (r"Le bilan n’a pas pu être lu dans l’historique\.", "The summary could not be read from the history."),
    (r"Le cycle lancé à (\S+) s’est interrompu \((\w+)\)\. Les propositions, explications et escalades peuvent "
     r"être incomplètes ou issues de l’ancien calcul\. Aucun stock n’a été modifié par le cycle\. ",
     r"The cycle started at \1 was interrupted (\2). Proposals, explanations and escalations may be incomplete "
     r"or come from the previous calculation. No stock was changed by the cycle. "),
    (r" Relancer « Lancer la journée » est une décision du pharmacien\.",
     " Starting the day again is the pharmacist's decision."),
    (r"Depuis (\S+) : prévision mise à jour (\d+) fois, (\d+) proposition\(s\) retirée\(s\), (\d+) créée\(s\), "
     r"(\d+) expliquée\(s\), (\d+) escalade\(s\) ; (\d+) proposition\(s\) en attente maintenant\.",
     r"Since \1: forecast updated \2 time(s), \3 proposal(s) withdrawn, \4 created, \5 explained, "
     r"\6 escalation(s); \7 proposal(s) pending now."),
    (r"Journée lancée \(détail indisponible\)\.", "Day started (details unavailable)."),
    (r"Journée lancée : (\d+) proposition\(s\), (\d+) escalade\(s\)", r"Day started: \1 proposal(s), \2 escalation(s)"),
    (r", (\d+) ancienne\(s\) proposition\(s\) retirée\(s\)", r", \1 old proposal(s) withdrawn"),
    (r" Aucun stock n’a été modifié : le pharmacien décide\.", " No stock was changed: the pharmacist decides."),
    (r"Le cycle s’est interrompu", "The cycle was interrupted"),
    # actions: approve / reject
    (r"^(\S+) approuvée : stock transféré\.", r"\1 approved: stock transferred."),
    (r" Demande (\S+) : en attente\.", r" Request \1: pending."),
    (r" Demande (\S+) : partiellement servie\.", r" Request \1: partially fulfilled."),
    (r" Demande (\S+) : servie\.", r" Request \1: fulfilled."),
    (r" \(statut de la demande non lu\)", " (request status not read)"),
    (r"^(\S+) non approuvée : ", r"\1 not approved: "),
    (r"^(\S+) rejetée : stock inchangé, la demande reste ouverte\.",
     r"\1 rejected: stock unchanged, the request stays open."),
    (r"^(\S+) non rejetée : ", r"\1 not rejected: "),
    (r"^Proposition inconnue\.$", "Unknown proposal."),
    (r"Approbation refusée : le dernier cycle s’est interrompu\. Rejeter reste possible ; relancer la journée "
     r"est votre décision\.",
     "Approval refused: the last cycle was interrupted. Rejecting is still possible; starting the day again "
     "is your decision."),
    # actions: movements
    (r"^Refusé : ", "Refused: "),
    (r"type d’événement inconnu", "unknown event type"),
    (r"aucun lot périmé de (.+?) en (.+?)\.$", r"no expired lot of \1 at \2."),
    (r"Destruction partielle : (\d+) × (.+?) détruits \((.*)\), puis arrêt : ",
     r"Partial disposal: \1 × \2 destroyed (\3), then stopped: "),
    (r"^Destruction de (\d+) × (.+?) périmés · (.+?) \((.*)\)\.$", r"Disposal of \1 expired × \2 · \3 (\4)."),
    (r"la quantité doit être un entier supérieur à 0\.", "the quantity must be an integer greater than 0."),
    (r"indiquez le numéro de lot\.", "enter the lot number."),
    (r"indiquez la date de péremption\.", "enter the expiry date."),
    (r"^Sortie de (\d+) × (.+?) · (.+?)\.$", r"Issue of \1 × \2 · \3."),
    (r"^Livraison de (\d+) × (.+?) \(lot (.+?)\) reçue en (.+?)\.$", r"Delivery of \1 × \2 (lot \3) received at \4."),
    (r"^Besoin planifié \+(\d+) × (.+?) · (.+?) le (\S+)\.$", r"Planned need +\1 × \2 · \3 on \4."),
    # actions: new medicine
    (r"Le médicament n’a pas été ajouté : ", "The medicine was not added: "),
    (r"Nom de référence : obligatoire\.", "Reference name: required."),
    (r"Substance active \(DCI\) : obligatoire\.", "Active substance (INN): required."),
    (r"Forme : obligatoire\.", "Form: required."),
    (r"Dosage : obligatoire\.", "Dosage: required."),
    (r"Ce médicament existe déjà dans le catalogue\.", "This medicine already exists in the catalogue."),
    (r"Unité de stock : choisissez une unité\.", "Stock unit: choose a unit."),
    (r"Conservation et transfert : choisissez une option\.", "Storage and transfer: choose an option."),
    (r"Seuils manquants pour (.+?) : trois entiers ≥ 0\.", r"Missing thresholds for \1: three integers ≥ 0."),
    (r"Seuils invalides pour (.+?) : il faut sécurité ≤ minimum ≤ maximum\.",
     r"Invalid thresholds for \1: safety ≤ minimum ≤ maximum is required."),
    (r"Les seuils des 5 lieux sont obligatoires\.", "Thresholds are required for the 5 locations."),
    (r"Quantité livrée : entier ≥ 0 \(0 = pas de livraison\)\.", "Delivered quantity: integer ≥ 0 (0 = no delivery)."),
    (r"Lieu de livraison : choisissez un des 5 lieux\.", "Delivery location: choose one of the 5 locations."),
    (r"Numéro de lot : obligatoire pour une livraison\.", "Lot number: required for a delivery."),
    (r"Date de péremption : obligatoire pour une livraison\.", "Expiry date: required for a delivery."),
    (r"^(.+?) \((\S+)\) est ajouté, mais la prévision n’a pas pu être recalculée \((.*)\) : lancez la journée "
     r"avant de consulter le stock\.$",
     r"\1 (\2) is added, but the forecast could not be recalculated (\3): start the day before viewing the stock."),
    (r"^(.+?) \((\S+)\) ajouté avec ses seuils\. Aucune livraison\.$", r"\1 (\2) added with its thresholds. No delivery."),
    (r"^Ajout PARTIEL : (.+?) \((\S+)\) est ajouté avec ses seuils, mais la livraison a été refusée \((.*)\)\. "
     r"Enregistrez-la dans « Mouvements »\.$",
     r"PARTIAL addition: \1 (\2) is added with its thresholds, but the delivery was refused (\3). "
     r"Record it in “Movements”."),
    (r"^(.+?) \((\S+)\) ajouté, (\d+) (\S+) livrés en (.+?)\.$",
     lambda m: f"{m[1]} ({m[2]}) added, {m[3]} {unit(m[4])} delivered to {m[5]}."),
    # data: database status, read errors, requests refused at entry, excluded sources
    (r"La base de données n'existe pas encore\. Créez-la une fois depuis le terminal avec : ",
     "The database does not exist yet. Create it once from the terminal with: "),
    (r"Le fichier de base de données est vide\. Recréez-le avec : ", "The database file is empty. Recreate it with: "),
    (r"Le fichier n'est pas une base SQLite lisible : ", "The file is not a readable SQLite database: "),
    (r"Tables manquantes : (.+?)\. Recréez la base avec : ", r"Missing tables: \1. Recreate the database with: "),
    (r"^Base de données disponible\.$", "Database available."),
    (r"Base de données introuvable : ", "Database not found: "),
    (r"Aucun médicament sélectionné\.", "No medicine selected."),
    (r"^(\S+) refusée à l’entrée : (.*) \((.+?), (.+?), quantité (\S+)\)\.$",
     r"\1 refused at entry: \2 (\3, \4, quantity \5)."),
    (r"^Demande refusée à l’entrée : ", "Request refused at entry: "),
    (r"médicament \?", "medicine ?"),
    (r"lieu \?", "location ?"),
    (r"\(a sa propre demande\)", "(has its own request)"),
    (r"\(pas de surplus\)", "(no surplus)"),
    (r"\(lot périmé\)", "(expired lot)"),
    (r"\(risqué si semaine chargée\)", "(risky in a busy week)"),
    # agents: messages not covered by agent_text
    (r"Codes de règle inconnus : ", "Unknown rule codes: "),
    (r"config\.csv : valeur invalide pour (\S+)", r"config.csv: invalid value for \1"),
    (r"COST_PER_TRIP et MIN_USABLE_DAYS doivent être >= 0\.", "COST_PER_TRIP and MIN_USABLE_DAYS must be >= 0."),
]]


def text(value):
    """Any French message shown by the dashboard (action results, refusals, history details,
    explanations, database errors) in English. Known patterns only; unknown parts are kept.
    Applying it twice gives the same result (the patterns only match French)."""
    if value is None:
        return value
    out = str(value)
    for pattern, replacement in _UI_PATTERNS:
        out = pattern.sub(replacement, out)
    out = agent_text(out)
    # Transfer-rule codes quoted by the agents ("condition 'chaine_du_froid_obligatoire'"): the
    # code stays in the database, the screen shows its meaning.
    return _QUOTED_RULE.sub(lambda m: f"'{TRANSFER_RULES[m[1]]}'", out)


_QUOTED_RULE = re.compile(r"'(" + "|".join(TRANSFER_RULES) + r")'")


def scenario(scenario_id):
    """'low' / 'expected' / 'high' -> 'Quiet' / 'Normal' / 'Busy'; anything else unchanged."""
    return SCENARIOS.get(scenario_id, scenario_id)


def scenario_id(label):
    """Scenario id from a label of the menu ('Busy') or from an old French label ('Chargé');
    None when unknown. The agents only ever receive the id."""
    for sid, en in SCENARIOS.items():
        if label == en:
            return sid
    return _SCENARIOS_FR.get(label)


def date_label(iso_date):
    """'2026-10-11' -> '11 OCT 2026' (the menu date, English month)."""
    from datetime import date as _date
    if not iso_date:
        return "—"
    try:
        d = _date.fromisoformat(str(iso_date)[:10])
    except ValueError:
        return str(iso_date)
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}"


def alert_label(kind, days=None):
    """Label of an alert row of the Overview, from its kind (data.ALERT_LEVELS key)."""
    label = ALERT_KINDS.get(kind)
    if label is None:
        return kind
    return label.format(days=days if days is not None else "?")


def request_status(status):
    return REQUEST_STATUS_LABELS.get(status, status)


def urgency(value):
    return URGENCY_LABELS.get(value, value)


def movement(kind):
    return MOVEMENT_LABELS.get(kind, kind)


def sender(value):
    return SENDERS.get(value, value)


def message_tag(value):
    return MESSAGE_TAGS.get(value, value)


def route(value):
    """'Fournisseur → Urgences' / 'Pharmacie centrale → Chirurgie' -> English location names."""
    if value is None:
        return value
    parts = [p.strip() for p in str(value).split("→")]
    return " → ".join(SUPPLIER if p == "Fournisseur" else location(p) for p in parts)


def storage_choice(key, french_label=None):
    return STORAGE_CHOICES.get(key, french_label if french_label is not None else key)


def transfer_rule(value):
    return TRANSFER_RULES.get(value, value)