"""Everything copied from the MedFlow design reference (Main.dc.html), no Streamlit import:
colours, fonts, page titles, agent labels and the CSS injected once by app.py."""

from numbers import Integral

# ---------------------------------------------------------------- colours (exact values of the reference)
COLORS = {
    "accent": "#0d8a7c",        # teal: main buttons, selected items, links
    "accent_dark": "#0a6b60",   # teal text on light teal
    "accent_soft": "#d6efeb",   # selected menu item / chip background
    "page": "#e6ecee",          # page background
    "panel": "#ffffff",         # cards and panels
    "soft": "#f4f7f8",          # inner cards, inputs
    "hospital": "#eef3f4",      # isometric hospital panel
    "border": "#d3dde1",
    "border_soft": "#e3eaed",
    "line": "#eef2f4",          # table row separators
    "row_selected": "#eaf6f3",  # selected medicine row (Stock list)
    "text": "#14262e",
    "muted": "#5f7179",
    "faint": "#8a9ba3",
    # status colours: used only for states (OK / warning / shortage)
    "ok": "#16a673", "ok_text": "#11845b",
    "warn": "#e0a10a", "warn_text": "#a87700",
    "bad": "#e5484d", "bad_text": "#c4373c",
    # soft backgrounds and borders of the same states (reference: KIND, URG and the menu badges)
    "ok_soft": "#ecf8f3", "ok_border": "#cdeedf",
    "warn_soft": "#fdf6e3", "warn_border": "#f4e2ad",
    "bad_soft": "#fdf0f0", "bad_border": "#f6d2d3",
    "bad_line": "#f0b8ba",      # reject button border (reference)
}

# ---------------------------------------------------------------- typography
FONTS = {
    "title": "'Bricolage Grotesque', sans-serif",
    "body": "Figtree, 'Segoe UI', system-ui, sans-serif",
    "mono": "'JetBrains Mono', ui-monospace, monospace",
}
FONTS_URL = ("https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,600;12..96,800"
             "&family=Figtree:wght@400;500;600;700&family=JetBrains+Mono:wght@500;600&display=swap")

# ---------------------------------------------------------------- the five pages (menu, titles, subtitles)
PAGES = [
    {"id": "home", "label": "Overview", "icon": ":material/grid_view:",
     "title": "Overview", "sub": "What needs a decision, and the current alerts."},
    {"id": "stock", "label": "Stock", "icon": ":material/inventory_2:",
     "title": "Stock dashboard",
     "sub": "Usable stock by medicine and location, thresholds, 7-day needs and lots."},
    {"id": "new", "label": "New medicine", "icon": ":material/add:",
     "title": "Add a medicine to the stock",
     "sub": "Medicine record, thresholds for the 5 locations, then first delivery from the supplier."},
    {"id": "moves", "label": "Movements", "icon": ":material/swap_horiz:",
     "title": "Stock movements",
     "sub": "Issues, deliveries, disposals and planned needs."},
    {"id": "req", "label": "Requests", "icon": ":material/format_list_bulleted:",
     "title": "All requests",
     "sub": "History of department requests and what became of them."},
]
PAGE_IDS = tuple(p["id"] for p in PAGES)

# ---------------------------------------------------------------- the seven agents (control room, zone D)
AGENTS = [
    {"ini": "St", "name": "Stock",
     "does": "Stock Agent: validates the event, updates the lots, recalculates alerts and surplus."},
    {"ini": "Fc", "name": "Forecast", "does": "Forecast Agent: recalculates the needs for the next 7 days."},
    {"ini": "Pr", "name": "Priority", "does": "Priority Agent: sorts requests by urgency, then by time."},
    {"ini": "Pl", "name": "Planning", "does": "Planning Agent: detects upcoming shortages."},
    {"ini": "Rd", "name": "Redistrib.",
     "does": "Redistribution Agent: tests every source against the hard constraints."},
    {"ini": "Ex", "name": "Expiry",
     "does": "Expiry Agent: builds the plan by greedy search "
             "(need covered first, then expiry, number of transfers, cost)."},
    {"ini": "Co", "name": "Coord.",
     "does": "Coordinator: re-checks everything and sends the proposals. The pharmacist decides."},
]




def css():
    """CSS injected once by app.py. Only visual rules: nothing here touches data."""
    c, f = COLORS, FONTS
    return f"""
<style>
@import url('{FONTS_URL}');

/* ---------- Stock cards: design reference ---------- */
.st-key-stock-list-card,
.st-key-stock-detail-card {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 16px;
    padding: 14px 16px;
}}

.st-key-stock-list-card [data-testid="stVerticalBlockBorderWrapper"],
.st-key-stock-detail-card [data-testid="stVerticalBlockBorderWrapper"] {{
    background: {c['panel']};
    border: none;
    border-radius: 16px;
}}

/* ---------- Stock list scrollbar ---------- */
.st-key-stock-list-card [data-testid="stVerticalBlock"] {{
    scrollbar-width: thin;
    scrollbar-color: {c['faint']} {c['line']};
}}

.st-key-stock-list-card ::-webkit-scrollbar {{
    width: 7px;
    height: 7px;
}}

.st-key-stock-list-card ::-webkit-scrollbar-track {{
    background: {c['line']};
    border-radius: 10px;
}}

.st-key-stock-list-card ::-webkit-scrollbar-thumb {{
    background: {c['faint']};
    border-radius: 10px;
}}

.st-key-stock-list-card ::-webkit-scrollbar-thumb:hover {{
    background: {c['muted']};
}}


/* Stock page inputs */
.stApp [data-testid="stTextInput"] input {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 10px;
    min-height: 40px;
}}

/* Stock page buttons */
.stApp [data-testid="stButton"] button {{
    border-radius: 10px;
    font-weight: 600;
}}

/* ---------- base: page, text, fonts ---------- */
.stApp {{
    background: {c['page']};
    color: {c['text']};
    font-family: {f['body']};
}}

.stApp p,
.stApp li,
.stApp label,
.stApp input,
.stApp textarea,
.stApp button {{
    font-family: {f['body']};
}}

.stApp [data-testid="stMarkdownContainer"] p {{
    font-size: 14px;
    line-height: 1.45;
}}

header[data-testid="stHeader"] {{
    background: {c['page']};     /* opaque band: scrolled content no longer shows behind the sidebar arrow */
}}

.block-container {{
    padding: 3.2rem 18px 28px !important;
    max-width: none !important;
}}

a {{
    color: {c['accent']};
}}

a:hover {{
    color: {c['accent_dark']};
}}

/* ---------- sidebar = menu column ---------- */
section[data-testid="stSidebar"] {{
    background: {c['panel']};
    border-right: 1px solid {c['border']};
    width: 250px !important;
    min-width: 250px !important;
}}

section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {{
    padding: 18px 14px;
}}

section[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] > div:first-child {{
    min-height: calc(100vh - 120px);
    display: flex;
    flex-direction: column;
}}

.st-key-side_controls {{
    margin-top: auto;
    border-top: 1px solid {c['border_soft']};
    padding-top: 14px;
}}

.ml-brand {{
    display: flex;
    align-items: center;
    gap: 10px;
    margin-bottom: 4px;
}}

.ml-logo-img {{
    width: 48px;
    height: 48px;
    flex: none;
    display: block;
    object-fit: contain;
}}

.ml-brand-name {{
    font-family: {f['title']};
    font-weight: 800;
    font-size: 19px;
    line-height: 1.1;
    color: {c['text']};
}}

.ml-brand-sub {{
    font-size: 11.5px;
    color: {c['muted']};
}}

/* menu items */
.st-key-nav button {{
    justify-content: flex-start;
    min-height: 42px;
    border-radius: 10px;
    border: 0;
    background: transparent;
    color: {c['text']};
    font-weight: 600;
    padding: 0 12px;
}}

.st-key-nav button:hover {{
    background: {c['soft']};
    color: {c['text']};
    border: 0;
}}

.st-key-nav button[kind="primary"],
.st-key-nav button[data-testid="stBaseButton-primary"] {{
    background: {c['accent_soft']};
    color: {c['accent_dark']};
    border: 0;
}}

.st-key-nav button > div {{
    justify-content: flex-start;
    gap: 10px;
}}

.st-key-nav [data-testid="stVerticalBlock"] {{
    gap: 4px;
}}

/* simulation controls */
.ml-day {{
    font-family: {f['mono']};
    font-size: 10.5px;
    font-weight: 600;
    letter-spacing: .1em;
    color: {c['muted']};
}}

.ml-cycle {{
    display: flex;
    align-items: baseline;
    gap: 8px;
    margin: 2px 0 6px;
}}

.ml-cycle-time {{
    font-family: {f['mono']};
    font-size: 24px;
    font-weight: 600;
    color: {c['text']};
}}

.ml-cycle-label {{
    font-size: 12px;
    font-weight: 700;
    color: {c['muted']};
}}

.st-key-side_controls button {{
    border-radius: 10px;
    font-weight: 600;
    font-size: 12.5px;
    min-height: 38px;
}}

.st-key-btn_cycle button {{
    min-height: 40px;
    font-size: 13px;
}}

/* ---------- page header ---------- */
.stApp h1.ml-title {{
    padding: 0;
    margin: 0;
    font-family: {f['title']};
    font-weight: 800;
    font-size: 26px;
    letter-spacing: -0.02em;
    line-height: 1.1;
    color: {c['text']};
}}

.stApp p.ml-sub {{
    margin: 4px 0 10px;
    color: {c['muted']};
    font-size: 13px;
}}

/* ---------- panels and cards ---------- */
.ml-panel {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 16px;
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    margin-bottom: 14px;
}}

.ml-panel-head {{
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    gap: 8px;
    flex-wrap: wrap;
}}

.ml-h2 {{
    margin: 0;
    font-family: {f['title']};
    font-weight: 800;
    font-size: 17px;
    color: {c['text']};
}}

.ml-note {{
    font-size: 12px;
    color: {c['muted']};
}}

.ml-empty {{
    border: 1px dashed {c['border']};
    border-radius: 12px;
    padding: 16px;
    text-align: center;
    color: {c['muted']};
    font-size: 13px;
}}

.ml-mono {{
    font-family: {f['mono']};
}}

/* ---------- Vue d'ensemble: key figures ---------- */
.ml-kpis {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 10px;
    margin-bottom: 14px;
}}

.ml-kpi {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 14px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 2px;
    color: {c['text']};
}}

.ml-kpi-value {{
    font-family: {f['title']};
    font-weight: 800;
    font-size: 30px;
    line-height: 1.05;
    color: {c['text']};
}}

.ml-kpi.bad .ml-kpi-value {{ color: {c['bad']}; }}
.ml-kpi.warn .ml-kpi-value {{ color: {c['warn_text']}; }}
.ml-kpi.accent .ml-kpi-value {{ color: {c['accent']}; }}

.ml-kpi-label {{
    font-weight: 700;
    font-size: 13px;
}}

.ml-kpi-sub {{
    font-size: 11.5px;
    color: {c['muted']};
}}

/* ---------- Vue d'ensemble: alerts ---------- */
.ml-alerts {{
    display: flex;
    flex-direction: column;
    gap: 8px;
}}

.ml-alert {{
    display: flex;
    align-items: center;
    gap: 10px;
    border-radius: 10px;
    padding: 8px 10px;
    background: {c['soft']};
    border: 1px solid {c['border_soft']};
    color: {c['text']};
}}

.ml-alert-dot {{
    flex: none;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: {c['faint']};
}}

.ml-alert-dot.bad {{ background: {c['bad']}; }}
.ml-alert-dot.warn {{ background: {c['warn']}; }}

.ml-alert-what {{
    flex: 1;
    min-width: 0;
    font-size: 13px;
}}

.ml-alert-tag {{
    font-size: 11px;
    font-weight: 700;
    color: {c['muted']};
    white-space: nowrap;
}}

.ml-alert-tag.bad {{ color: {c['bad_text']}; }}
.ml-alert-tag.warn {{ color: {c['warn_text']}; }}

.ml-alert-value {{
    font-family: {f['mono']};
    font-size: 11.5px;
    color: {c['muted']};
    white-space: nowrap;
}}

/* ---------- Vue d'ensemble: decision cards ---------- */
.ml-cards {{
    display: flex;
    flex-direction: column;
    gap: 10px;
}}

.ml-card {{
    border-radius: 12px;
    background: {c['soft']};
    border: 1px solid {c['border_soft']};
    padding: 10px 12px;
    display: flex;
    flex-direction: column;
    gap: 7px;
}}

.ml-card-top {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px;
}}

.ml-card-id {{
    font-family: {f['mono']};
    font-size: 11px;
    color: {c['muted']};
}}

.ml-card-tags {{
    font-size: 11px;
    font-weight: 600;
    color: {c['muted']};
}}

.ml-card-title {{
    font-family: {f['title']};
    font-weight: 800;
    font-size: 15px;
    color: {c['text']};
}}

.ml-card-line {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 12.5px;
    background: {c['panel']};
    border: 1px solid {c['border_soft']};
    border-radius: 8px;
    padding: 5px 9px;
}}

.ml-card-arrow {{
    flex: none;
    color: {c['accent']};
}}

.ml-card-qty {{
    font-family: {f['mono']};
    font-weight: 600;
}}

.ml-card-cost {{ color: {c['muted']}; }}

.ml-card-note {{
    font-size: 11px;
    font-weight: 700;
    color: {c['warn_text']};
}}

.ml-card-escalation {{
    font-size: 12.5px;
    font-weight: 700;
    color: {c['bad_text']};
}}

.ml-card-why {{
    font-size: 11.5px;
    color: {c['muted']};
}}

/* urgency labels */
.ml-urg {{
    border-radius: 5px;
    padding: 2px 7px;
    font-family: {f['mono']};
    font-size: 9.5px;
    font-weight: 600;
    letter-spacing: .08em;
    background: {c['panel']};
    color: {c['muted']};
    border: 1px solid {c['border']};
}}

.ml-urg.critical {{
    background: {c['bad']};
    color: #ffffff;
    border-color: {c['bad']};
}}

.ml-urg.high {{
    background: {c['warn_soft']};
    color: {c['warn_text']};
    border-color: {c['warn_border']};
}}

/* menu badges */
.st-key-nav button::after {{
    margin-left: auto;
    flex: none;
    font-family: {f['mono']};
    font-size: 11px;
    font-weight: 600;
    line-height: 1.5;
    border-radius: 99px;
    padding: 1px 7px;
    background: {c['soft']};
    color: {c['muted']};
}}

.st-key-nav .st-key-nav_stock button::after {{
    background: {c['bad_soft']};
    color: {c['bad_text']};
}}

/* ---------- Phase 4: pharmacist actions ---------- */
.ml-props {{
    display: flex;
    flex-direction: column;
    gap: 6px;
}}

.ml-prop {{
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    font-size: 12.5px;
    color: {c['text']};
    background: {c['panel']};
    border: 1px solid {c['border_soft']};
    border-radius: 8px;
    padding: 6px 10px;
}}

.ml-prop-id {{
    font-family: {f['mono']};
    font-size: 11px;
    color: {c['muted']};
}}

.ml-prop-what {{
    flex: 1;
    min-width: 0;
}}

.ml-tag-special {{
    font-size: 11px;
    font-weight: 700;
    color: {c['text']};
    background: {c['warn_soft']};
    border: 1px solid {c['warn_border']};
    border-radius: 5px;
    padding: 1px 6px;
}}

[class*="st-key-approve_"] button {{
    background: {c['ok_text']};
    border: 1px solid {c['ok_text']};
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    min-height: 36px;
}}

[class*="st-key-approve_"] button:hover {{
    background: {c['ok_text']};
    color: #ffffff;
    box-shadow: 0 0 0 3px {c['ok_border']};
    border-color: {c['ok_text']};
}}

[class*="st-key-reject_"] button {{
    background: {c['panel']};
    border: 1px solid {c['bad_line']};
    color: {c['bad_text']};
    font-weight: 700;
    font-size: 13px;
    min-height: 36px;
}}

[class*="st-key-reject_"] button:hover {{
    background: {c['bad_soft']};
    color: {c['bad_text']};
    border-color: {c['bad_text']};
}}

[class*="st-key-approve_"] button:focus-visible,
[class*="st-key-reject_"] button:focus-visible {{
    outline: 2px solid {c['accent']};
    outline-offset: 2px;
}}

[class*="st-key-approve_"] button:disabled,
[class*="st-key-reject_"] button:disabled {{
    background: {c['line']};
    border: 1px dashed {c['border']};
    color: {c['muted']};
    box-shadow: none;
    cursor: not-allowed;
    opacity: 1;
}}

[class*="st-key-confirm_"] {{
    background: {c['warn_soft']};
    border: 1px solid {c['warn_border']};
    border-left: 4px solid {c['warn']};
    border-radius: 8px;
    padding: 4px 10px;
}}

[class*="st-key-confirm_"] label,
[class*="st-key-confirm_"] p {{
    color: {c['text']};
    font-size: 12.5px;
    font-weight: 600;
}}

.ml-confirm {{
    background: {c['warn_soft']};
    border: 1px solid {c['warn_border']};
    border-left: 4px solid {c['warn']};
    border-radius: 10px;
    padding: 8px 10px;
    font-size: 12.5px;
    color: {c['text']};
}}

.st-key-cycle_confirm button,
.st-key-cycle_cancel button {{
    min-height: 34px;
    font-size: 12.5px;
    font-weight: 700;
}}

.ml-flash {{
    border-radius: 10px;
    padding: 9px 12px;
    font-size: 13px;
    color: {c['text']};
    border: 1px solid {c['border']};
    border-left: 4px solid {c['border']};
    margin-bottom: 10px;
}}

.ml-flash.ok {{
    background: {c['ok_soft']};
    border-color: {c['ok_border']};
    border-left-color: {c['ok']};
}}

.ml-flash.warn {{
    background: {c['warn_soft']};
    border-color: {c['warn_border']};
    border-left-color: {c['warn']};
}}

.ml-flash.bad {{
    background: {c['bad_soft']};
    border-color: {c['bad_border']};
    border-left-color: {c['bad']};
}}

.ml-flash-title {{
    font-weight: 800;
    margin-right: 6px;
}}

.ml-cycle-alert {{
    background: {c['bad_soft']};
    border: 1px solid {c['bad_border']};
    border-left: 4px solid {c['bad']};
    border-radius: 12px;
    padding: 10px 12px;
    margin-bottom: 12px;
    font-size: 13px;
    color: {c['text']};
    display: flex;
    flex-direction: column;
    gap: 4px;
}}

.ml-cycle-alert-title {{
    color: {c['bad_text']};
    font-weight: 800;
}}

.ml-cycle-alert-facts {{
    font-family: {f['mono']};
    font-size: 11.5px;
    color: {c['muted']};
}}

.ml-state {{
    font-family: {f['mono']};
    font-size: 10.5px;
    font-weight: 600;
    border-radius: 99px;
    padding: 1px 8px;
    border: 1px solid {c['border']};
    background: {c['soft']};
    color: {c['muted']};
    white-space: nowrap;
}}

.ml-state.pending {{
    background: {c['warn_soft']};
    border-color: {c['warn_border']};
    color: {c['text']};
}}

.ml-state.approved {{
    background: {c['ok_soft']};
    border-color: {c['ok_border']};
    color: {c['text']};
}}

.ml-state.rejected {{
    background: {c['bad_soft']};
    border-color: {c['bad_border']};
    color: {c['bad_text']};
}}

.ml-stale {{
    border: 1px dashed {c['warn_border']};
    background: {c['warn_soft']};
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 12px;
    color: {c['text']};
}}

[class*="st-key-card_"] {{
    background: {c['soft']};
    border: 1px solid {c['border_soft']};
    border-top: 0;
    border-radius: 0 0 12px 12px;
    margin-top: -14px;
    padding: 8px 12px 10px;
}}

/* ---------- right column: hospital ---------- */
.ml-hospital {{
    position: relative;
    border-radius: 18px;
    overflow: hidden;
    background: {c['hospital']};
    border: 1px solid {c['border']};
    margin-bottom: 12px;
}}

.ml-hospital-hud {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 6px;
    padding: 10px 12px 0;
}}

.ml-pill {{
    background: rgba(255,255,255,.92);
    border: 1px solid {c['border']};
    border-radius: 99px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 700;
    color: {c['text']};
}}

.ml-pill.muted {{
    font-weight: 600;
    color: {c['muted']};
}}

.ml-hospital-body {{
    min-height: 300px;
    display: grid;
    place-items: center;
    padding: 16px;
    text-align: center;
    background: #eef3f4;
}}

.ml-hospital-art {{
    width: 100%;
    max-width: 680px;
}}

.ml-hospital-art svg,
.ml-hospital-art img {{
    width: 100%;
    height: auto;
    display: block;
}}

.ml-hospital-footer {{
    background: #ffffff;
    border-top: 1px solid #d3dde1;
    padding: 12px 14px;
    display: flex;
    justify-content: space-between;
    gap: 8px;
    font-size: 12px;
}}

.ml-hospital-status {{
    color: #198754;
    font-weight: 700;
}}

/* ---------- medication chips (reference: strip of pills under the hospital) ---------- */
.st-key-aside-med-chips {{
    flex-direction: row !important; flex-wrap: wrap; gap: 6px !important;
    background: {c['panel']}; border-top: 1px solid {c['border']}; padding: 10px 12px;
}}
.st-key-aside-med-chips [data-testid="stElementContainer"] {{ width: auto !important; flex: 0 0 auto; }}
.stApp .st-key-aside-med-chips button {{
    width: auto !important; min-height: 30px !important; height: auto; padding: 4px 11px !important;
    border-radius: 99px !important; box-shadow: none !important; white-space: nowrap;
    font-family: {f['body']}; font-size: 12px !important; font-weight: 600 !important;
    border: 1px solid {c['border']} !important; background: {c['panel']} !important; color: {c['text']} !important;
}}
.stApp .st-key-aside-med-chips button p,
.stApp .st-key-aside-med-chips button div {{ font-size: 12px !important; font-weight: 600 !important;
    color: inherit !important; line-height: 1.2 !important; }}
.stApp .st-key-aside-med-chips button[kind="primary"],
.stApp .st-key-aside-med-chips button[data-testid="stBaseButton-primary"] {{
    border-color: {c['accent']} !important; background: {c['accent_soft']} !important; color: {c['accent_dark']} !important;
}}
.stApp .st-key-aside-med-chips button:hover {{ border-color: {c['accent']} !important; }}
.stApp .st-key-aside-med-chips button:focus-visible {{ outline: 2px solid {c['accent']}; outline-offset: 2px; }}

/* ---------- agents and messages ---------- */
.ml-agents-panel {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 16px;
    padding: 12px 12px 10px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    margin-bottom: 12px;
}}

.ml-agents {{
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    gap: 4px;
}}

.ml-agent {{
    display: grid;
    justify-items: center;
    gap: 3px;
    text-align: center;
}}

.ml-agent-badge {{
    position: relative;
    width: 34px;
    height: 34px;
    border-radius: 50%;
    display: grid;
    place-items: center;
    font-family: {f['title']};
    font-weight: 800;
    font-size: 11.5px;
    background: {c['border']};
    color: {c['muted']};
}}

.ml-agent-badge.on {{
    background: {c['accent']};
    color: #fff;
}}

.ml-agent-badge.done {{
    background: #9cc9c1;
    color: #fff;
}}

.ml-agent-name {{
    font-size: 10px;
    font-weight: 600;
    line-height: 1.15;
    color: {c['muted']};
}}

.ml-caption {{
    border-radius: 10px;
    background: {c['soft']};
    padding: 7px 10px;
    font-size: 12.5px;
    min-height: 20px;
}}

.ml-messages {{
    background: {c['panel']};
    border: 1px solid {c['border']};
    border-radius: 16px;
    padding: 12px;
    display: flex;
    flex-direction: column;
    gap: 8px;
}}

.ml-h2.small {{
    font-size: 15px;
}}

/* ---------- widgets ---------- */
.stApp button {{
    border-radius: 10px;
}}

.stApp input,
.stApp textarea {{
    border-radius: 10px;
}}

@media (prefers-reduced-motion: reduce) {{
    * {{
        animation: none !important;
        transition: none !important;
    }}
}}


/* ---------- Stock page (reference Main.dc.html, section 'stock') ----------
   Values copied from the reference. Streamlit restyles markdown headings, tables and widgets,
   so the rules below are scoped to the Stock cards and win over Streamlit's own styles. */
.st-key-stock-list-card,
.st-key-stock-detail-card {{ gap: 12px !important; }}
/* Streamlit pulls every markdown block up by 1rem (to cancel a <p> margin): the Stock blocks are
   <div>s without that margin, so the pull would make the rows overlap. */
.st-key-stock-list-card [data-testid="stMarkdownContainer"],
.st-key-stock-detail-card [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}

/* toolbar: search (flex 1 1 220px) + two buttons of natural width, wrapping like the reference */
.st-key-stock-toolbar {{
    flex-direction: row !important; flex-wrap: wrap; align-items: center; gap: 10px !important;
}}
.st-key-stock-toolbar [data-testid="stElementContainer"] {{ width: auto !important; flex: 0 0 auto; }}
.st-key-stock-toolbar .st-key-stock_search {{ flex: 1 1 220px !important; min-width: 0; }}
.st-key-stock-toolbar [data-testid="stTextInput"] > div,
.st-key-stock-toolbar [data-testid="stTextInput"] [data-baseweb="input"],
.st-key-stock-toolbar [data-testid="stTextInput"] [data-baseweb="base-input"] {{
    border: 0 !important; background: transparent !important; border-radius: 10px !important;
}}
.stApp .st-key-stock-toolbar [data-testid="stTextInput"] input {{
    height: 40px !important; min-height: 40px; box-sizing: border-box; padding: 0 12px !important;
    border: 1px solid {c['border']} !important; border-radius: 10px !important;
    background: {c['soft']} !important; color: {c['text']} !important; font-size: 13.5px !important;
}}
.stApp .st-key-stock-toolbar [data-testid="stTextInput"] input:focus {{
    border-color: {c['accent']} !important; outline: none;
}}
.stApp .st-key-stock-toolbar button {{
    height: 40px; min-height: 40px !important; border-radius: 10px !important; white-space: nowrap;
    box-shadow: none !important;
}}
.stApp .st-key-stock-toolbar button p,
.stApp .st-key-stock-toolbar button div {{ font-size: inherit !important; font-weight: inherit !important;
    color: inherit !important; line-height: 1.2 !important; }}
.stApp .st-key-stock_alerts_btn button p {{ font-size: 12.5px !important; font-weight: 600 !important; }}
.stApp .st-key-stock_new_btn button p {{ font-size: 13px !important; font-weight: 700 !important; }}
.stApp .st-key-stock_alerts_btn button {{
    padding: 0 12px !important; font-size: 12.5px !important; font-weight: 600 !important;
    border: 1px solid {c['border']} !important; background: {c['panel']} !important; color: {c['text']} !important;
}}
.stApp .st-key-stock_alerts_btn button[kind="primary"],
.stApp .st-key-stock_alerts_btn button[data-testid="stBaseButton-primary"] {{
    border-color: {c['accent']} !important; background: {c['accent_soft']} !important; color: {c['accent_dark']} !important;
}}
.stApp .st-key-stock_new_btn button {{
    padding: 0 14px !important; font-size: 13px !important; font-weight: 700 !important;
    border: 1px solid {c['accent']} !important; background: {c['accent']} !important; color: {c['panel']} !important;
}}
.stApp .st-key-stock-toolbar button:focus-visible {{ outline: 2px solid {c['accent']}; outline-offset: 2px; }}

/* list: one grid row per medicine, the same columns in every row (reference: table, min-width 620px) */
.st-key-stock-list-rows {{ gap: 0 !important; overflow-x: auto; }}
.st-key-stock-list-rows [data-testid="stElementContainer"] {{ margin: 0 !important; }}
.ml-srow {{
    display: grid; grid-template-columns: minmax(150px, 1.7fr) repeat(5, minmax(70px, 1fr)) minmax(64px, 0.9fr);
    min-width: 620px; font-size: 13px; color: {c['text']}; line-height: 1.35;
}}
.ml-srow.sel {{ background: {c['row_selected']}; }}
.ml-sth {{
    padding: 8px; text-align: right; font-family: {f['mono']}; font-size: 10.5px; font-weight: 600;
    letter-spacing: 0.08em; color: {c['muted']}; border-bottom: 1px solid {c['border']};
}}
.ml-sth.left {{ text-align: left; }}
.ml-stc {{ padding: 8px; border-bottom: 1px solid {c['line']}; }}
.ml-stc.name {{ display: flex; flex-direction: column; text-align: left; }}
.ml-stc.num {{ text-align: right; white-space: nowrap; }}
.ml-stc.total {{ font-family: {f['mono']}; font-weight: 600; }}
.ml-sname {{ font-weight: 700; }}
.ml-ssub {{ font-size: 11px; color: {c['muted']}; }}
.ml-sqty {{ display: inline-flex; align-items: center; gap: 6px; font-family: {f['mono']}; font-weight: 600; }}
.ml-smin {{ display: block; font-size: 10.5px; color: {c['faint']}; }}
.ml-dot {{ width: 8px; height: 8px; border-radius: 50%; display: inline-block; flex: none; background: {c['ok']}; }}
.ml-dot.warn {{ background: {c['warn']}; }}
.ml-dot.bad {{ background: {c['bad']}; }}

/* the invisible button that makes the whole row clickable (keyboard focus stays visible) */
.st-key-stock-list-rows [class*="st-key-stock_row"] {{ position: relative; gap: 0 !important; min-width: 620px; }}
.st-key-stock-list-rows [class*="st-key-stock_row_"]:hover .ml-srow {{ background: {c['soft']}; }}
.st-key-stock-list-rows [class*="st-key-stock_pick_"] {{
    position: absolute !important; inset: 0; width: auto !important; height: auto !important; z-index: 2;
}}
.st-key-stock-list-rows [class*="st-key-stock_pick_"] > div,
.st-key-stock-list-rows [class*="st-key-stock_pick_"] [data-testid="stButton"],
.st-key-stock-list-rows [class*="st-key-stock_pick_"] button {{ width: 100% !important; height: 100% !important; }}
.stApp .st-key-stock-list-rows [class*="st-key-stock_pick_"] button {{
    min-height: 0 !important; padding: 0 !important; margin: 0 !important; border: 0 !important;
    border-radius: 0 !important; background: transparent !important; box-shadow: none !important;
    color: transparent !important; cursor: pointer;
}}
.stApp .st-key-stock-list-rows [class*="st-key-stock_pick_"] button:focus-visible {{
    outline: 2px solid {c['accent']}; outline-offset: -2px;
}}
.ml-stock-note {{ font-size: 11.5px; color: {c['muted']}; line-height: 1.45; }}

/* detail card */
.ml-stock-detail {{ display: flex; flex-direction: column; gap: 12px; color: {c['text']}; }}
.ml-stock-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: baseline; gap: 8px; }}
.stApp .ml-stock-name {{
    margin: 0; padding: 0; font-family: {f['title']}; font-weight: 800; font-size: 18px; line-height: 1.25;
    color: {c['text']};
}}
.ml-stock-desc {{ font-size: 12.5px; color: {c['muted']}; }}
.ml-stock-head .ml-note {{ font-size: 12px; color: {c['muted']}; }}
.ml-stock-detail .ml-table-wrap {{ overflow-x: auto; }}
.stApp table.ml-stock-table {{
    width: 100% !important; min-width: 560px; border-collapse: collapse !important; border: 0 !important;
    margin: 0 !important; font-size: 13px !important; color: {c['text']}; background: transparent !important;
}}
.stApp table.ml-stock-table tr {{ border: 0 !important; background: transparent !important; }}
.stApp table.ml-stock-table th,
.stApp table.ml-stock-table td {{
    border: 0 !important; background: transparent !important; vertical-align: middle;
}}
.stApp table.ml-stock-table th {{
    padding: 7px 8px !important; text-align: right; font-size: 11.5px !important; font-weight: 600 !important;
    color: {c['muted']} !important; border-bottom: 1px solid {c['border']} !important;
}}
.stApp table.ml-stock-table td {{
    padding: 7px 8px !important; text-align: right; font-family: {f['mono']}; font-size: 13px !important;
    color: {c['muted']}; border-bottom: 1px solid {c['line']} !important;
}}
.stApp table.ml-stock-table th.left,
.stApp table.ml-stock-table td.loc,
.stApp table.ml-stock-table td.state {{ text-align: left; }}
.stApp table.ml-stock-table td.loc {{ font-family: {f['body']}; font-weight: 600; color: {c['text']}; }}
.stApp table.ml-stock-table td.state {{ font-family: {f['body']}; }}
.stApp table.ml-stock-table td.strong {{ font-weight: 600; color: {c['text']}; }}
.stApp table.ml-stock-table td.surplus {{ font-weight: 600; color: {c['accent_dark']}; }}
.ml-state-tag {{ display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700; color: {c['ok_text']}; }}
.ml-state-tag.warn {{ color: {c['warn_text']}; }}
.ml-state-tag.bad {{ color: {c['bad_text']}; }}
.stApp .ml-stock-h3 {{ margin: 4px 0 0; padding: 0; font-family: {f['body']}; font-size: 14px; font-weight: 700; color: {c['text']}; }}
.ml-lots {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 8px; }}
.ml-lot {{
    display: flex; flex-direction: column; gap: 2px; border-radius: 10px; padding: 8px 10px;
    background: {c['soft']}; border: 1px solid {c['border_soft']};
}}
.ml-lot.warn {{ background: {c['warn_soft']}; border-color: {c['warn_border']}; }}
.ml-lot.bad {{ background: {c['bad_soft']}; border-color: {c['bad_border']}; }}
.ml-lot-top {{ display: flex; justify-content: space-between; gap: 6px; }}
.ml-lot-top b {{ font-size: 12.5px; font-weight: 700; }}
.ml-lot-qty {{ font-family: {f['mono']}; font-weight: 600; font-size: 13px; }}
.ml-lot-batch {{ font-family: {f['mono']}; font-size: 10.5px; color: {c['muted']}; }}
.ml-lot-exp {{ font-size: 11.5px; font-weight: 700; color: {c['muted']}; }}
.ml-lot.warn .ml-lot-exp {{ color: {c['warn_text']}; }}
.ml-lot.bad .ml-lot-exp {{ color: {c['bad_text']}; }}

/* ---------- all pages: Streamlit restyles markdown headings; the reference sizes win ---------- */
.stApp h2.ml-h2 {{ font-family: {f['title']}; font-weight: 800; font-size: 17px; line-height: 1.25;
    margin: 0; padding: 0; color: {c['text']}; letter-spacing: 0; }}
.stApp h2.ml-h2.small {{ font-size: 15px; }}
.stApp [data-testid="stMarkdownContainer"] h1 a, .stApp [data-testid="stMarkdownContainer"] h2 a,
.stApp [data-testid="stHeadingWithActionElements"] a {{ display: none !important; }}
.stApp [data-testid="stMarkdownContainer"]:has(> .ml-panel),
.stApp [data-testid="stMarkdownContainer"]:has(> .ml-kpis),
.stApp [data-testid="stMarkdownContainer"]:has(> section) {{ margin-bottom: 0 !important; }}
.block-container {{ padding-top: 2.2rem !important; }}

/* ---------- menu column (reference: 278 px, labels on one line, scenario as one segmented pill) ---------- */
section[data-testid="stSidebar"] {{ width: 278px !important; min-width: 278px !important; }}
section[data-testid="stSidebar"] [data-testid="stSidebarContent"] {{ padding-left: 0 !important; padding-right: 0 !important; }}
.st-key-nav button p {{ white-space: nowrap !important; font-size: 14px; }}
.st-key-nav button > div {{ width: 100%; }}
.st-key-side_controls [data-testid="stHorizontalBlock"] button p {{ white-space: nowrap !important; overflow: visible !important;
    text-overflow: clip !important; font-size: 12.5px !important; }}
.st-key-side_controls [data-testid="stHorizontalBlock"] button {{ padding: 0 6px !important; }}
.st-key-side_controls [data-testid="stButtonGroup"] > div {{ display: flex; flex-wrap: nowrap; gap: 2px;
    background: {c['soft']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 3px; width: 100%; }}
.st-key-side_controls [data-testid="stButtonGroup"] button {{ flex: 1 1 0; border: 0 !important; background: transparent !important;
    min-height: 32px !important; border-radius: 7px !important; color: {c['muted']} !important; box-shadow: none !important; }}
.st-key-side_controls [data-testid="stButtonGroup"] button[aria-checked="true"],
.st-key-side_controls [data-testid="stButtonGroup"] button[data-selected="true"] {{
    background: {c['panel']} !important; color: {c['accent_dark']} !important; font-weight: 700 !important;
    box-shadow: 0 1px 2px rgba(20,38,46,.08) !important; }}

.st-key-nav {{ gap: 4px !important; }}
section[data-testid="stSidebar"] *:has(> .st-key-side_controls) {{ margin-top: auto; }}
.st-key-side_controls {{ gap: 8px !important; }}
.st-key-btn_next *, .st-key-btn_reset * {{ overflow: visible !important; text-overflow: clip !important;
    white-space: nowrap !important; }}
.st-key-btn_next button p, .st-key-btn_reset button p {{ font-size: 12px !important; }}
.st-key-btn_next button, .st-key-btn_reset button {{ padding: 0 4px !important; }}
.st-key-side_controls .st-key-scenario_view,
.st-key-side_controls [data-testid="stElementContainer"]:has([data-testid="stButtonGroup"]) {{ width: 100% !important; }}
.st-key-side_controls [data-testid="stButtonGroup"] button p {{ font-size: 12px !important; }}
.st-key-side_controls [role="radiogroup"] {{ display: flex !important; width: 100% !important; max-width: none !important; }}
.st-key-side_controls .st-key-scenario_view button {{ flex: 1 1 0 !important; }}
.st-key-decide-card {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 16px;
    padding: 14px 16px; gap: 10px !important; }}
.st-key-decide-card [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-decide-card [class*="st-key-card_"] {{ margin-top: -10px; }}
.st-key-side_controls [data-testid="stButtonGroup"] button p {{ white-space: nowrap !important; overflow: visible !important;
    text-overflow: clip !important; font-size: 12.5px !important; }}
.st-key-side_controls [data-testid="stButtonGroup"] button {{ padding: 0 4px !important; min-width: 0 !important; }}
.st-key-side_controls [data-testid="stButtonGroup"] {{ width: 100%; }}

/* ---------- right column: isometric hospital card with its medicine pills ---------- */
.st-key-hosp-card {{ background: {c['hospital']}; border: 1px solid {c['border']}; border-radius: 18px;
    overflow: hidden; gap: 0 !important; }}
.st-key-hosp-card [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.ml-hosp {{ position: relative; }}
.ml-hosp-hud {{ position: absolute; left: 12px; top: 10px; right: 12px; display: flex; flex-wrap: wrap;
    justify-content: space-between; gap: 6px; z-index: 2; pointer-events: none; }}
.ml-hosp-scroll {{ overflow-x: auto; }}
.ml-hosp-svg {{ display: block; width: 100%; min-width: 520px; height: auto; }}
.ml-halo {{ animation: mlHalo 1.6s ease-out infinite; }}
@keyframes mlHalo {{ 0% {{ opacity: .55; }} 100% {{ opacity: 0; }} }}
/* people walking in the main corridor (reference: mfWalkA / mfWalkB, same paths and durations) */
@keyframes mlWalkA {{ 0% {{ transform: translate(0px, 0px); }} 100% {{ transform: translate(433px, 250px); }} }}
@keyframes mlWalkB {{ 0% {{ transform: translate(390px, 225px); }} 100% {{ transform: translate(0px, 0px); }} }}
@keyframes mlStep {{ 0%, 100% {{ transform: translateY(0); }} 50% {{ transform: translateY(-1.5px); }} }}
.ml-walk-a {{ animation: mlWalkA 19s ease-in-out infinite alternate; }}
.ml-walk-b {{ animation: mlWalkB 24s ease-in-out infinite alternate; }}
.ml-walk-c {{ animation: mlWalkA 31s linear infinite alternate-reverse; }}
.ml-step {{ animation: mlStep .5s ease-in-out infinite; }}
.ml-people {{ pointer-events: none; }}
@media (prefers-reduced-motion: reduce) {{
    .ml-walk-a, .ml-walk-b, .ml-walk-c, .ml-step, .ml-halo {{ animation: none !important; }}
}}
.ml-agent-badge.done {{ background: #9cc9c1; color: #ffffff; }}

/* agent messages (reference: avatar + bubble, newest first) */
.ml-messages .ml-section-title.small {{ margin-bottom: 2px; }}
.ml-msgs {{ list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 7px;
    max-height: 330px; overflow-y: auto; }}
.ml-msg {{ display: grid; grid-template-columns: 26px minmax(0, 1fr); gap: 8px; align-items: start; }}
.ml-msg-av {{ width: 26px; height: 26px; border-radius: 50%; display: grid; place-items: center; color: #ffffff;
    font-family: {f['title']}; font-weight: 800; font-size: 9.5px; }}
.ml-msg-body {{ background: {c['soft']}; border: 1px solid {c['soft']}; border-radius: 4px 12px 12px 12px;
    padding: 6px 9px; min-width: 0; }}
.ml-msg-body.ok {{ background: {c['ok_soft']}; border-color: {c['ok_border']}; }}
.ml-msg-body.warn {{ background: {c['warn_soft']}; border-color: {c['warn_border']}; }}
.ml-msg-body.bad {{ background: {c['bad_soft']}; border-color: {c['bad_border']}; }}
.ml-msg-head {{ display: flex; gap: 6px; align-items: center; flex-wrap: wrap; font-size: 11.5px; }}
.ml-msg-tag {{ font-family: {f['mono']}; font-size: 9px; font-weight: 600; letter-spacing: .08em; padding: 1px 5px;
    border-radius: 5px; background: {c['panel']}; border: 1px solid {c['border']}; color: {c['text']}; }}
.ml-msg-tag.ok {{ color: {c['ok_text']}; }} .ml-msg-tag.warn {{ color: {c['warn_text']}; }} .ml-msg-tag.bad {{ color: {c['bad_text']}; }}
.ml-msg-time {{ font-family: {f['mono']}; font-size: 10px; color: {c['muted']}; margin-left: auto; }}
.ml-msg-text {{ font-size: 12.5px; overflow-wrap: anywhere; color: {c['text']}; }}

/* ---------- shared: page cards, section titles, plain tables ---------- */
.st-key-req-card, .st-key-mv-card, .st-key-ledger-card, .st-key-nm-card, .st-key-nm-added {{
    background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 16px; padding: 14px 16px; gap: 12px !important; }}
.st-key-mv-card, .st-key-nm-card {{ padding: 16px 18px; }}
.st-key-req-card [data-testid="stMarkdownContainer"], .st-key-mv-card [data-testid="stMarkdownContainer"],
.st-key-ledger-card [data-testid="stMarkdownContainer"], .st-key-nm-card [data-testid="stMarkdownContainer"],
.st-key-nm-added [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.ml-section-title {{ font-family: {f['title']}; font-weight: 800; font-size: 17px; color: {c['text']}; }}
.ml-section-title.small {{ font-size: 15px; }}
.ml-section-head {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }}
.ml-section-sub {{ font-size: 12.5px; color: {c['muted']}; margin-top: 2px; }}
.ml-mono-note {{ font-family: {f['mono']}; font-size: 12px; color: {c['muted']}; }}
.ml-faint {{ color: {c['faint']}; }}
.ml-form-label {{ font-family: {f['mono']}; font-size: 10.5px; font-weight: 600; letter-spacing: .1em; color: {c['muted']}; }}
.ml-form-sentence {{ font-size: 13px; color: {c['muted']}; }}
.stApp table.ml-table {{ width: 100% !important; border-collapse: collapse !important; border: 0 !important; margin: 0 !important;
    font-size: 13px !important; color: {c['text']}; }}
.stApp table.ml-table tr, .stApp table.ml-table th, .stApp table.ml-table td {{ border: 0 !important; background: transparent !important; }}
.stApp table.ml-table th {{ text-align: left; padding: 7px 8px !important; color: {c['muted']} !important; font-weight: 600 !important;
    font-size: 13px !important; border-bottom: 1px solid {c['border']} !important; }}
.stApp table.ml-table td {{ padding: 7px 8px !important; border-bottom: 1px solid {c['line']} !important; vertical-align: middle; }}
.stApp table.ml-table .num {{ text-align: right; }}
.stApp table.ml-table .mono {{ font-family: {f['mono']}; }}
.stApp table.ml-table .strong {{ font-weight: 600; }}
.stApp table.ml-table .muted {{ color: {c['muted']}; }}
.ml-req-table {{ min-width: 560px; }}
.ml-req-status {{ font-size: 12px; font-weight: 700; color: {c['muted']}; }}
.ml-req-status.warn {{ color: {c['warn_text']}; }} .ml-req-status.ok {{ color: {c['ok_text']}; }} .ml-req-status.bad {{ color: {c['bad_text']}; }}
.ml-ledger {{ max-height: 420px; overflow-y: auto; }}
.stApp table.ml-ledger-table {{ min-width: 520px; font-size: 12.5px !important; }}
.ml-move-tag {{ font-family: {f['mono']}; font-size: 10px; font-weight: 600; letter-spacing: .06em; padding: 2px 6px;
    border-radius: 5px; border: 1px solid {c['border']}; color: {c['text']}; }}
.ml-move-tag.accent {{ color: {c['accent_dark']}; }} .ml-move-tag.muted {{ color: {c['muted']}; }} .ml-move-tag.bad {{ color: {c['bad_text']}; }}
.ml-ledger-empty {{ padding: 14px; text-align: center; color: {c['muted']}; font-size: 13px; }}

/* pills (st.pills) = the chips of the reference */
.st-key-mv-card [data-testid="stButtonGroup"] > div, .st-key-nm-card [data-testid="stButtonGroup"] > div {{
    display: flex; flex-wrap: wrap; gap: 6px; }}
.st-key-mv-card [data-testid="stButtonGroup"] button, .st-key-nm-card [data-testid="stButtonGroup"] button {{
    border-radius: 10px !important; padding: 6px 11px !important; min-height: 36px !important;
    border: 1px solid {c['border']} !important; background: {c['panel']} !important; color: {c['text']} !important; }}
.st-key-mv-card [data-testid="stButtonGroup"] button p, .st-key-nm-card [data-testid="stButtonGroup"] button p {{
    font-size: 12.5px !important; font-weight: 600 !important; }}
.st-key-mv-card [data-testid="stButtonGroup"] button[aria-checked="true"], .st-key-mv-card [data-testid="stButtonGroup"] button[data-selected="true"],
.st-key-nm-card [data-testid="stButtonGroup"] button[aria-checked="true"], .st-key-nm-card [data-testid="stButtonGroup"] button[data-selected="true"] {{
    border-color: {c['accent']} !important; background: {c['accent_soft']} !important; color: {c['accent_dark']} !important; }}
.st-key-mv_type button p {{ font-size: 13px !important; }}

/* inputs of the two forms (reference: height 40, radius 10, soft background) */
.st-key-mv-card [data-testid="stTextInput"] input, .st-key-nm-card [data-testid="stTextInput"] input,
.st-key-mv-card [data-testid="stNumberInput"] input, .st-key-nm-card [data-testid="stNumberInput"] input,
.st-key-mv-card [data-testid="stDateInput"] input, .st-key-nm-card [data-testid="stDateInput"] input {{
    background: {c['soft']} !important; font-size: 13.5px !important; }}
.st-key-mv-card [data-baseweb="input"], .st-key-nm-card [data-baseweb="input"] {{ border-radius: 10px !important;
    border-color: {c['border']} !important; background: {c['soft']} !important; min-height: 40px; }}
.st-key-nm-card label p, .st-key-nm-card [data-testid="stWidgetLabel"] p {{ font-size: 12px !important; font-weight: 700 !important;
    color: {c['text']} !important; }}
.st-key-mv-row {{ flex-direction: row !important; flex-wrap: wrap; align-items: flex-end; gap: 12px !important; }}
.st-key-mv-row > div {{ width: auto !important; }}
.st-key-mv-row .st-key-mv-qty-box {{ width: 170px !important; gap: 6px !important; }}
.st-key-mv-row .st-key-mv-lot-box, .st-key-mv-row .st-key-mv-exp-box, .st-key-mv-row .st-key-mv-date-box {{ width: 170px !important; gap: 6px !important; }}
.st-key-mv-row .st-key-mv-reason-box {{ width: 240px !important; gap: 6px !important; }}
.st-key-mv-row [data-testid="stElementContainer"]:has(.ml-form-sentence) {{ flex: 1 1 220px; padding-bottom: 10px; }}
.st-key-mv_submit button, .st-key-nm_submit button {{ height: 44px; padding: 0 18px !important; border-radius: 10px !important;
    border: 1px solid {c['accent']} !important; background: {c['accent']} !important; color: #ffffff !important;
    box-shadow: 0 6px 14px -8px rgba(13,138,124,.8) !important; }}
.st-key-mv_submit button p, .st-key-nm_submit button p {{ font-weight: 700 !important; }}
.st-key-nm_reset button {{ height: 44px; padding: 0 16px !important; border-radius: 10px !important; border: 1px solid {c['border']} !important;
    background: {c['panel']} !important; color: {c['text']} !important; }}
.st-key-nm-fields {{ display: grid !important; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px !important; }}
.st-key-nm-fields > div {{ width: auto !important; }}
.st-key-nm-choices {{ display: grid !important; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 12px !important; }}
.st-key-nm-choices > div {{ width: auto !important; }}
.st-key-nm-delivery {{ display: grid !important; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px !important; }}
.st-key-nm-delivery > div {{ width: auto !important; }}
.st-key-nm-actions {{ flex-direction: row !important; justify-content: flex-end; gap: 8px !important; }}
.st-key-nm-actions > div {{ width: auto !important; }}
.st-key-nm-th {{ gap: 0 !important; }}
.st-key-nm-th [class*="st-key-nm-th-row-"] {{ border-bottom: 1px solid {c['line']}; padding: 4px 0; }}
.ml-th {{ font-size: 11.5px; font-weight: 600; color: {c['muted']}; padding: 6px 8px; border-bottom: 1px solid {c['border']}; }}
.ml-th-loc {{ font-weight: 600; font-size: 13px; padding: 0 8px; }}
.st-key-nm-th [data-testid="stNumberInput"] {{ max-width: 120px; }}
.ml-errors {{ margin: 0; padding: 10px 14px 10px 30px; border-radius: 10px; background: {c['bad_soft']};
    border: 1px solid {c['bad_border']}; color: {c['bad_text']}; font-size: 13px; font-weight: 600; }}
.ml-added {{ display: flex; justify-content: space-between; gap: 8px; border-radius: 10px; padding: 8px 10px;
    background: {c['soft']}; border: 1px solid {c['border_soft']}; font-size: 13px; margin-top: 6px; }}
.ml-added span {{ font-size: 12px; color: {c['muted']}; }}

/* ---------- sidebar toggle (Streamlit 1.66 DOM, checked in the browser) ----------
   OPEN: the collapse arrow is [data-testid="stSidebarCollapseButton"], inside the sidebar header,
   on the right of the menu. Streamlit hides it until the pointer is over the sidebar: keep it visible.
   COLLAPSED: Streamlit moves the sidebar off screen with a transform and shows the expand arrow
   [data-testid="stExpandSidebarButton"] at the left of the page header. The fixed menu width above
   (width / min-width 278px !important) kept the hidden sidebar's 278px in the layout, so the page and
   its header (with the arrow) stayed 278px to the right: release that width when collapsed.
   The page scrolls under the header; a transparent header let headings and cards show through behind
   the arrow, so the header band has the page colour (see 'header[data-testid="stHeader"]' above). */
section[data-testid="stSidebar"] [data-testid="stSidebarCollapseButton"] {{ visibility: visible !important; }}
.stApp:has([data-testid="stExpandSidebarButton"]) section[data-testid="stSidebar"] {{
    width: 0 !important; min-width: 0 !important; }}

/* Hide the Enter-to-submit helper text */
.st-key-login-card [data-testid="InputInstructions"] {{
    display: none !important;
}}

/* Hide duplicate native password reveal controls */
.st-key-login-card input[type="password"]::-ms-reveal,
.st-key-login-card input[type="password"]::-ms-clear {{
    display: none !important;
}}

.st-key-login-card input[type="password"]::-webkit-credentials-auto-fill-button {{
    visibility: hidden !important;
    display: none !important;
    pointer-events: none !important;
}}

</style>
"""



def nav_badges_css(badges):
    """Small <style> block that writes each menu badge number after its button (decision Q4).

    badges: {page id: number}, e.g. overview_data()["badges"]. Only known page ids and
    positive integers are used, so nothing else can reach the CSS. A badge of 0 (or a
    missing one) is not shown, as in the reference.
    """
    rules = []
    for page_id in PAGE_IDS:
        value = (badges or {}).get(page_id)
        if isinstance(value, bool) or not isinstance(value, Integral) or value <= 0:
            continue
        rules.append(f'.st-key-nav .st-key-nav_{page_id} button::after {{ content: "{value}"; }}')
    return "<style>\n" + "\n".join(rules) + "\n</style>"

def extra_css():
    """CSS of the 24/12 additions (agent filter, readable messages, transfers, notifications,
    restock, quick view, login, reports). Injected by app.py after css(); visual rules only."""
    c, f = COLORS, FONTS
    agent_names = "".join(
        f'.st-key-agent_{a["ini"]} button::after {{ content: "{a["name"]}"; }}\n' for a in AGENTS)
    avatar = {"St": "#0d8a7c", "Fc": "#5b7fa6", "Pr": "#7a6aa8", "Pl": "#a87700", "Rd": "#3f8f7f",
              "Ex": "#9a6b4f", "Co": "#14262e"}
    selected = "".join(
        f'.st-key-agent_{k} button[kind="primary"], .st-key-agent_{k} button[data-testid="stBaseButton-primary"] '
        f'{{ background: {v} !important; border-color: {v} !important; color: #fff !important; }}\n'
        for k, v in avatar.items())
    return f"""
<style>
/* ---------- agents: filter buttons ---------- */
.st-key-agents-panel, .st-key-messages-panel {{ background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 16px; padding: 12px; gap: 8px !important; }}
.st-key-agents-panel [data-testid="stMarkdownContainer"], .st-key-messages-panel [data-testid="stMarkdownContainer"] {{
    margin-bottom: 0 !important; }}
.ml-agents-title {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; flex-wrap: wrap; }}
.st-key-agent-filter {{ display: grid !important; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 4px !important; }}
.st-key-agent-filter > div {{ width: auto !important; min-width: 0; }}
.st-key-agent-filter button {{ width: 100%; min-height: 54px !important; padding: 6px 2px 18px !important;
    border-radius: 12px !important; border: 1px solid {c['border']} !important; background: {c['soft']} !important;
    color: {c['text']} !important; position: relative; transition: transform .12s ease, box-shadow .12s ease; }}
.st-key-agent-filter button p {{ font-family: {f['title']} !important; font-weight: 800 !important; font-size: 13px !important; }}
.st-key-agent-filter button::after {{ position: absolute; left: 0; right: 0; bottom: 4px; font-size: 9.5px;
    font-weight: 600; color: {c['muted']}; text-align: center; white-space: nowrap; overflow: hidden; }}
.st-key-agent-filter button:hover {{ transform: translateY(-1px); box-shadow: 0 6px 14px -10px rgba(20,38,46,.6); }}
.st-key-agent-filter button[kind="primary"]::after, .st-key-agent-filter button[data-testid="stBaseButton-primary"]::after {{
    color: rgba(255,255,255,.85); }}
.st-key-agent_all button::after {{ content: "agents"; }}
.st-key-agent_all button[kind="primary"], .st-key-agent_all button[data-testid="stBaseButton-primary"] {{
    background: {c['accent']} !important; border-color: {c['accent']} !important; color: #fff !important; }}
{agent_names}{selected}
/* ---------- agent messages ---------- */
.ml-msg-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }}
.ml-msg-who {{ font-size: 12px; font-weight: 700; color: {c['accent_dark']}; background: {c['accent_soft']};
    border-radius: 99px; padding: 2px 10px; }}
.ml-msg-role {{ font-size: 12px; color: {c['muted']}; }}
.st-key-msg-days {{ flex-direction: row !important; align-items: center; gap: 6px !important; background: {c['soft']};
    border-radius: 12px; padding: 4px; }}
.st-key-msg-days > div {{ width: auto !important; }}
.st-key-msg-days [data-testid="stElementContainer"]:has(.ml-msg-day) {{ flex: 1 1 auto; }}
.st-key-msg-days button {{ min-height: 30px !important; padding: 0 12px !important; border-radius: 9px !important; }}
.ml-msg-day {{ text-align: center; font-family: {f['mono']}; font-size: 11.5px; font-weight: 600; letter-spacing: .04em;
    color: {c['text']}; }}
.ml-msg-day span {{ color: {c['accent_dark']}; }}
.ml-msgs {{ max-height: 520px !important; }}
.ml-msg-title {{ font-weight: 700; font-size: 12.5px; margin-top: 2px; color: {c['text']}; }}
.ml-msg-facts {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 2px 10px; margin: 6px 0 0; }}
.ml-msg-facts div {{ min-width: 0; }}
.ml-msg-facts dt {{ font-size: 10px; text-transform: uppercase; letter-spacing: .06em; color: {c['muted']}; font-weight: 600; }}
.ml-msg-facts dd {{ margin: 0; font-size: 12px; font-weight: 600; overflow-wrap: anywhere; }}
details.ml-msg-more {{ margin-top: 6px; font-size: 12px; }}
details.ml-msg-more summary {{ cursor: pointer; font-size: 11.5px !important; font-weight: 700; color: {c['accent_dark']};
    list-style: none; }}
details.ml-msg-more summary::-webkit-details-marker {{ display: none; }}
details.ml-msg-more summary::before {{ content: "▸ "; }}
details.ml-msg-more[open] summary::before {{ content: "▾ "; }}
.ml-msg-sec {{ margin-top: 6px; }}
.ml-msg-sec b {{ font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: {c['muted']}; }}
.ml-msg-sec ul {{ margin: 2px 0 0; padding-left: 16px; }}
.ml-msg-sec li {{ font-size: 12px; margin: 1px 0; }}
.ml-msg-orig {{ margin-top: 6px; padding: 6px 8px; border-radius: 8px; background: {c['panel']};
    border: 1px dashed {c['border']}; font-size: 11.5px; color: {c['muted']}; }}
.ml-msg-orig b {{ display: block; font-size: 10px; text-transform: uppercase; letter-spacing: .06em; }}
.st-key-msg-foot {{ flex-direction: row !important; align-items: center; flex-wrap: wrap; gap: 8px !important; }}
.st-key-msg-foot > div {{ width: auto !important; }}
.st-key-msg-foot button {{ min-height: 30px !important; padding: 0 12px !important; font-size: 12px !important; }}

/* ---------- live hospital: transfers ---------- */
.ml-pill.warn {{ color: {c['warn_text']}; border-color: {c['warn_border']}; background: {c['warn_soft']}; }}
.ml-pill.ok {{ color: {c['ok_text']}; border-color: {c['ok_border']}; background: {c['ok_soft']}; }}
.st-key-hosp_full_btn {{ position: absolute; right: 12px; top: 10px; z-index: 5; width: auto !important; }}
.st-key-hosp-card {{ position: relative; }}
.st-key-hosp-card .ml-hosp-hud {{ justify-content: flex-start; right: 120px; }}
.st-key-hosp_full_btn button {{ min-height: 30px !important; padding: 0 10px !important; font-size: 12px !important;
    background: rgba(255,255,255,.95) !important; border: 1px solid {c['border']} !important; border-radius: 99px !important; }}
.st-key-hosp-xfers {{ padding: 4px 12px 12px; gap: 4px !important; }}
.ml-xfer-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 13px; flex-wrap: wrap; padding-top: 6px; }}
.ml-xfer-head span {{ color: {c['muted']}; font-size: 12px; }}
.st-key-hosp-xfers button {{ width: 100%; justify-content: flex-start !important; min-height: 32px !important;
    border-radius: 10px !important; text-align: left; }}
.st-key-hosp-xfers button p {{ font-size: 12px !important; text-align: left; }}
.st-key-hosp-xfers button[kind="primary"], .st-key-hosp-xfers button[data-testid="stBaseButton-primary"] {{
    background: {c['accent_soft']} !important; color: {c['accent_dark']} !important; border-color: {c['accent']} !important; }}
.ml-xfer-empty, .ml-xfer-more {{ font-size: 12px; color: {c['muted']}; padding: 4px 2px; }}
/* route key (the map itself carries no text: quantities and statuses are in the Transfers list) */
.ml-key {{ display: inline-block; width: 16px; height: 0; margin: 0 5px 0 4px; vertical-align: middle;
    border-top: 2.5px dashed {c['warn']}; }}
.ml-key.done {{ border-top-style: solid; border-top-color: {c['ok']}; }}
.ml-route-legend {{ display: inline-block; font-size: 11.5px; line-height: 1.5; border-radius: 12px; }}
.ml-dlg-legend {{ margin: 4px 0 2px; }}
.ml-route-bar {{ padding: 0 12px 8px; }}
.ml-route-dot {{ pointer-events: none; }}

.ml-hosp-big {{ background: {c['hospital']}; border-radius: 14px; border: 1px solid {c['border']}; margin: 6px 0; }}
.ml-hosp-big svg.ml-hosp-svg {{ width: 100%; height: auto; max-height: 62vh; min-width: 0; }}
.st-key-dlg-med-chips {{ flex-direction: row !important; flex-wrap: wrap; gap: 6px !important; }}
.st-key-dlg-med-chips > div {{ width: auto !important; }}
.st-key-dlg-med-chips button {{ min-height: 32px !important; border-radius: 99px !important; padding: 0 12px !important; }}
.st-key-dlg-med-chips button[kind="primary"], .st-key-dlg-med-chips button[data-testid="stBaseButton-primary"] {{
    background: {c['accent_soft']} !important; color: {c['accent_dark']} !important; border-color: {c['accent']} !important; }}

/* ---------- notifications (Overview) ---------- */
.st-key-notify-alerts, .st-key-notify-card {{ background: {c['panel']}; border: 1px solid {c['border']}; border-radius: 16px; padding: 14px 16px;
    gap: 8px !important; }}
.st-key-notify-card [data-testid="stMarkdownContainer"], .st-key-notify-alerts [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-notify-alerts {{ margin-top: 4px; }}
.ml-req-table tr.ml-row-new td {{ background: {c['accent_soft']}; }}
[class*="st-key-card_view_"] button {{ min-height: 30px !important; padding: 0 10px !important; font-size: 12px !important; }}
[class*="st-key-note_row_"] {{ flex-direction: row !important; align-items: center; gap: 10px !important;
    border-radius: 12px; padding: 8px 10px; background: {c['soft']}; border: 1px solid {c['border_soft']}; }}
[class*="st-key-note_row_"] > div:first-child {{ flex: 1 1 auto; min-width: 0; }}
[class*="st-key-note_row_"] > div {{ width: auto !important; }}
[class*="st-key-note_row_"] button {{ min-height: 32px !important; padding: 0 12px !important; font-size: 12.5px !important;
    white-space: nowrap; }}
.ml-note-item {{ display: flex; gap: 10px; align-items: flex-start; }}
.ml-note-item .ml-dot {{ margin-top: 6px; flex: none; }}
.ml-note-title {{ font-weight: 700; font-size: 13px; }}
.ml-note-text {{ font-size: 12.5px; color: {c['muted']}; }}
.ml-subhead {{ font-size: 11px; text-transform: uppercase; letter-spacing: .07em; font-weight: 700; color: {c['muted']};
    margin-top: 6px; }}
.ml-impact {{ display: flex; flex-wrap: wrap; gap: 6px; margin: 2px 0 6px; }}
.ml-impact span {{ font-size: 11.5px; border-radius: 8px; padding: 3px 8px; background: {c['soft']};
    border: 1px solid {c['border_soft']}; }}
.ml-impact span.bad {{ background: {c['bad_soft']}; border-color: {c['bad_border']}; color: {c['bad_text']}; }}
.ml-impact span.ok {{ background: {c['ok_soft']}; border-color: {c['ok_border']}; color: {c['ok_text']}; }}
.ml-impact em {{ font-style: normal; color: {c['muted']}; }}

/* ---------- decision card explanations ---------- */
.ml-why {{ display: flex; flex-direction: column; gap: 3px; }}
.ml-why-head {{ font-weight: 700; color: {c['text']}; }}
.ml-why-row {{ display: grid; grid-template-columns: 150px minmax(0, 1fr); gap: 8px; }}
.ml-why-row b {{ font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: {c['muted']}; }}
.ml-why-row.warn span {{ color: {c['warn_text']}; font-weight: 600; }}
.ml-card-why.ml-own {{ border-left: 3px solid {c['warn']}; padding-left: 8px; color: {c['text']}; }}

/* ---------- restock, comparison ---------- */
.st-key-restock-card, .st-key-compare-card {{ background: {c['panel']};
    border: 1px solid {c['border']}; border-radius: 16px; padding: 14px 16px; gap: 10px !important; }}
.st-key-restock-card [data-testid="stMarkdownContainer"], .st-key-compare-card [data-testid="stMarkdownContainer"] {{
    margin-bottom: 0 !important; }}
.st-key-rq-form {{ display: grid !important; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px !important; }}
.st-key-rq-form > div {{ width: auto !important; }}
.st-key-rq-actions, .st-key-report-actions, .st-key-req-toolbar {{ flex-direction: row !important; flex-wrap: wrap;
    gap: 8px !important; align-items: center; }}
.st-key-rq-actions > div, .st-key-report-actions > div, .st-key-req-toolbar > div {{ width: auto !important; }}
.ml-mini-table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
.ml-mini-table th {{ text-align: left; font-size: 11px; color: {c['muted']}; font-weight: 600; padding: 5px 6px;
    border-bottom: 1px solid {c['border']}; }}
.ml-mini-table td {{ padding: 6px; border-bottom: 1px solid {c['line']}; }}
.ml-mini-table td.num, .ml-mini-table th.num {{ text-align: right; font-family: {f['mono']}; }}
.ml-mini-table tr.bad td:first-child {{ border-left: 3px solid {c['bad']}; }}
.ml-mini-table tr.warn td:first-child {{ border-left: 3px solid {c['warn']}; }}
.ml-status {{ display: inline-block; font-size: 11px; font-weight: 700; border-radius: 6px; padding: 1px 6px;
    background: {c['soft']}; border: 1px solid {c['border']}; }}
.ml-status.bad {{ color: {c['bad_text']}; background: {c['bad_soft']}; border-color: {c['bad_border']}; }}
.ml-status.warn {{ color: {c['warn_text']}; background: {c['warn_soft']}; border-color: {c['warn_border']}; }}
.ml-status.ok {{ color: {c['ok_text']}; background: {c['ok_soft']}; border-color: {c['ok_border']}; }}

/* ---------- sidebar: search, user ---------- */
.st-key-global-search {{ gap: 4px !important; margin-top: 8px; }}
.st-key-global-search [data-baseweb="input"] {{ border-radius: 10px !important; background: {c['soft']} !important; }}
.st-key-global-search button {{ width: 100%; justify-content: flex-start !important; min-height: 34px !important;
    border-radius: 10px !important; }}
.st-key-global-search button p {{ font-size: 12px !important; text-align: left; }}
.ml-search-empty {{ font-size: 12px; color: {c['muted']}; padding: 2px 4px; }}
.st-key-user-strip {{ flex-direction: row !important; align-items: center; gap: 8px !important; background: {c['soft']};
    border-radius: 12px; padding: 6px 8px; margin-top: 8px; }}
.st-key-user-strip > div {{ width: auto !important; }}
.st-key-user-strip [data-testid="stElementContainer"]:has(.ml-user) {{ flex: 1 1 auto; min-width: 0; }}
.ml-user {{ font-size: 12.5px; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
.ml-user span {{ display: block; font-size: 11px; font-weight: 600; color: {c['muted']}; text-transform: capitalize; }}
.st-key-user-strip button {{ min-height: 30px !important; padding: 0 10px !important; font-size: 12px !important; }}
.st-key-next_day_ok button, .st-key-next_day_cancel button {{ min-height: 34px !important; }}

/* ---------- login ---------- */
.ml-login-brand {{ display: flex; flex-direction: column; align-items: center; gap: 6px; text-align: center; margin-bottom: 6px; }}
.ml-login-brand img {{ width: 64px; height: 64px; }}
.ml-login-title {{ font-family: {f['title']}; font-weight: 800; font-size: 26px; letter-spacing: -.02em; }}
.ml-login-sub {{ font-size: 13.5px; color: {c['muted']}; }}
.st-key-login-card {{ max-width: 430px; margin: 6vh auto 0; background: {c['panel']}; border: 1px solid {c['border']};
    border-radius: 20px; padding: 28px 28px 22px; box-shadow: 0 24px 60px -32px rgba(20,38,46,.45); gap: 12px !important; }}
.st-key-login-card [data-testid="stMarkdownContainer"] {{ margin-bottom: 0 !important; }}
.st-key-login-card [data-testid="stForm"] {{ border: none; padding: 0; }}
.st-key-login-card [data-baseweb="input"] {{ border-radius: 10px !important; background: {c['soft']} !important; min-height: 42px; }}
.st-key-login-card label p {{ font-size: 12.5px !important; font-weight: 700 !important; }}
.st-key-login-card [data-testid="stFormSubmitButton"] button {{ width: 100%; min-height: 44px; border-radius: 10px;
    background: {c['accent']} !important; border-color: {c['accent']} !important; color: #fff !important; font-weight: 700; }}
.ml-login-note {{ font-size: 11.5px; color: {c['muted']}; text-align: center; line-height: 1.45; }}
.ml-login-steps {{ font-size: 12.5px; background: {c['accent_soft']}; color: {c['accent_dark']}; border-radius: 12px;
    padding: 10px 12px; }}
.ml-pw-rules {{ font-size: 12px; color: {c['muted']}; margin-top: -4px; }}
</style>
"""
