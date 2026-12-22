"""Isometric hospital of the right column, drawn as ONE inline SVG (no Streamlit import).

Geometry ported from the reference (Main.dc.html, 'maquette isométrique': same rooms, walls,
furniture, cabinets, corridor and supplier dock). Everything that changes comes from REAL data
passed in by zones.py: for the selected medicine, the state of each location (stock rule of the
Stock page), the cabinet fill (usable stock / max_stock), the beacon colour and the label card
(name, id, stock, min, state, open request). Nothing is invented: a location without data is drawn
grey with '—'. Drawn with st.markdown (st.html removes inline SVG).

Language: the fixed words of the drawing are English. The names inside the cards come from
zones.py, which passes them already in English (zones.hospital_view_en); this module never
translates nor reads the database.
"""
import html

S, CS, OX, OY, H, CORR_Y = 25, 0.866, 496, 160, 1.55, 8.5
LOC_IDS = ("D01", "D02", "D03", "D04", "PH01")
ROOMS = {
    "D01": {"x0": 0, "y0": 0, "x1": 10, "y1": 7, "floor": "#f3e9e6", "door": (7.5, 7), "row": "back"},
    "D02": {"x0": 12, "y0": 0, "x1": 22, "y1": 7, "floor": "#e5f1ec", "door": (15, 7), "row": "back"},
    "D03": {"x0": 0, "y0": 10, "x1": 8, "y1": 17, "floor": "#ebe9f4", "door": (6, 10), "row": "front"},
    "PH01": {"x0": 9, "y0": 10, "x1": 13, "y1": 17, "floor": "#f3efe2", "door": (11, 10), "row": "front"},
    "D04": {"x0": 14, "y0": 10, "x1": 22, "y1": 17, "floor": "#e6edf5", "door": (17, 10), "row": "front"},
}
CAB = {"D01": (0.7, 0.15, 3.7, 0.8), "D02": (18.3, 0.15, 21.3, 0.8), "D03": (0.7, 10.15, 3.7, 10.8),
       "D04": (18.5, 10.15, 21.5, 10.8), "PH01": (9.45, 12.9, 12.55, 13.55)}
WALL = ("#ffffff", "#f3f6f7", "#dfe6e9")
METAL = ("#e9eef1", "#c5cfd5", "#b2bec5")
BEDF = ("#ffffff", "#dfe6ea", "#cbd5da")
CABC = ("#ffffff", "#e3e9ec", "#cfd8dc")
DESK = ("#e9dccb", "#d2c1a9", "#c0ad92")
SCREEN = ("#1d3540", "#2b4a57", "#22404c")
BLANKET = "#c9d8e2"
SLOT_COLS, SLOT_ROWS = 7, 3
SLOTS = SLOT_COLS * SLOT_ROWS
# state tone -> (dot / tint colour, text colour), the colours of the reference
TONES = {"ok": ("#16a673", "#11845b"), "warn": ("#e0a10a", "#a87700"), "bad": ("#e5484d", "#c4373c"),
         "none": ("#8a9ba3", "#5f7179")}


def P(x, y, z=0.0):
    return OX + (x - y) * S * CS, OY + (x + y) * S * 0.5 - z * S


def _pts(points):
    return " ".join("{:.1f},{:.1f}".format(*P(*p)) for p in points)


def _shade(hex_colour, f):
    n = int(hex_colour[1:], 16)
    return "rgb({},{},{})".format(round(((n >> 16) & 255) * f), round(((n >> 8) & 255) * f), round((n & 255) * f))


class _Scene:
    """Static polygons in drawing order; dynamic ones carry (kind, location, slot index)."""
    def __init__(self):
        self.items = []

    def poly(self, points, fill, op=1.0, dyn=None, loc=None, k=None):
        self.items.append({"pts": _pts(points), "fill": fill, "op": op, "dyn": dyn, "loc": loc, "k": k})

    def box(self, x0, y0, z0, x1, y1, z1, c):
        self.poly([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], c[1])
        self.poly([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], c[2])
        self.poly([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], c[0])

    def bed(self, x0, y0):
        x1, y1 = x0 + 0.95, y0 + 1.9
        self.box(x0 + 0.05, y0 + 0.05, 0, x1 - 0.05, y1 - 0.05, 0.28, METAL)
        self.box(x0, y0, 0.28, x1, y1, 0.46, BEDF)
        self.box(x0 + 0.03, y0 + 0.7, 0.46, x1 - 0.03, y1 - 0.03, 0.5,
                 (BLANKET, _shade(BLANKET, 0.9), _shade(BLANKET, 0.82)))
        self.box(x0 + 0.15, y0 + 0.12, 0.46, x1 - 0.15, y0 + 0.5, 0.58, BEDF)

    def monitor(self, x, y):
        self.box(x, y, 0, x + 0.12, y + 0.12, 1.0, METAL)
        self.box(x - 0.25, y - 0.05, 1.0, x + 0.37, y + 0.12, 1.42, SCREEN)

    def plant(self, x, y):
        self.box(x, y, 0, x + 0.45, y + 0.45, 0.35, ("#d8cdbd", "#c2b49f", "#b2a38c"))
        self.box(x + 0.02, y + 0.02, 0.35, x + 0.43, y + 0.43, 0.8, ("#8fbf9f", "#79a98a", "#6a987a"))

    def slot(self, c, i, j, cols, rows, fill, **dyn):
        pad = 0.14
        w = (c[2] - c[0] - pad * 2) / cols
        hz = (1.35 - 0.3) / rows
        a = c[0] + pad + i * w + 0.05
        b = a + w - 0.1
        z0 = 0.2 + j * hz + 0.05
        z1 = z0 + hz - 0.12
        self.poly([(a, c[3] + 0.01, z0), (b, c[3] + 0.01, z0), (b, c[3] + 0.01, z1), (a, c[3] + 0.01, z1)], fill, **dyn)

    def furnish(self, rid):
        if rid == "D01":
            for x in (4.4, 6.1, 7.8):
                self.bed(x, 1.2)
            self.box(0.6, 3.4, 0, 3.4, 4.2, 0.62, DESK)
            self.box(1.0, 3.55, 0.62, 1.8, 3.65, 0.95, SCREEN)
            for i in range(3):
                self.box(0.7 + i * 0.85, 5.4, 0, 1.3 + i * 0.85, 5.95, 0.34, ("#dfe6e9", "#c9d2d6", "#b9c3c8"))
            self.plant(9.2, 0.4)
        elif rid == "D02":
            self.box(15.2, 2.2, 0, 15.6, 2.6, 0.45, METAL)
            self.box(14.3, 1.7, 0.45, 16.6, 3.1, 0.62, ("#e6f1f6", "#c6d7df", "#b5c8d1"))
            self.box(14.6, 1.9, 0.62, 16.3, 2.9, 0.66, ("#a9d6c8", "#93c2b4", "#84b1a3"))
            self.box(15.35, 2.35, 0.66, 15.45, 2.45, 2.0, METAL)
            self.box(14.9, 1.9, 2.0, 15.9, 2.9, 2.12, ("#f7f9fa", "#dfe6e9", "#cfd8dc"))
            self.box(17.5, 1.4, 0, 18.4, 1.9, 0.75, METAL)
            self.box(17.5, 1.4, 0.75, 18.4, 1.9, 0.8, CABC)
            self.monitor(13.2, 1.0)
            self.plant(12.5, 5.8)
        elif rid == "D03":
            for x in (0.7, 2.9, 5.1):
                self.bed(x, 13.6)
                self.monitor(x + 0.4, 12.9)
            self.box(6.9, 15.4, 0, 7.6, 16.6, 0.9, CABC)
        elif rid == "D04":
            for x in (14.6, 16.5, 18.4, 20.3):
                self.bed(x, 13.8)
            self.box(14.5, 11.3, 0, 15.6, 11.9, 0.7, DESK)
            self.plant(21.2, 11.5)
        elif rid == "PH01":
            for y in (14.4, 15.9):
                c = (9.45, y, 12.55, y + 0.6)
                self.box(c[0], c[1], 0, c[2], c[3], 1.35, CABC)
                for i in range(6):
                    for j in range(3):
                        self.slot(c, i, j, 6, 3, ("#bfe3dc", "#e3e9ec", "#d0e3df")[(i + j) % 3])
            self.box(12.3, 10.9, 0, 12.85, 12.3, 0.75, DESK)

    def room(self, rid):
        r, t = ROOMS[rid], 0.18
        x0, y0, x1, y1 = r["x0"], r["y0"], r["x1"], r["y1"]
        self.poly([(x0, y0, 0.02), (x1, y0, 0.02), (x1, y1, 0.02), (x0, y1, 0.02)], r["floor"])
        for x in range(x0 + 1, x1):
            self.poly([(x - 0.02, y0, 0.03), (x + 0.02, y0, 0.03), (x + 0.02, y1, 0.03), (x - 0.02, y1, 0.03)],
                      "#14262e", op=0.06)
        for y in range(y0 + 1, y1):
            self.poly([(x0, y - 0.02, 0.03), (x1, y - 0.02, 0.03), (x1, y + 0.02, 0.03), (x0, y + 0.02, 0.03)],
                      "#14262e", op=0.06)
        self.poly([(x0, y0, 0.04), (x1, y0, 0.04), (x1, y1, 0.04), (x0, y1, 0.04)], "#ffffff", op=0, dyn="tint", loc=rid)
        self.box(x0 - t, y0, 0, x0, y1, H, WALL)
        door = r["door"][0]
        if r["row"] == "front":
            self.box(x0, y0 - t, 0, door - 0.75, y0, H, WALL)
            self.box(door + 0.75, y0 - t, 0, x1, y0, H, WALL)
            self.box(door - 0.75, y0 - t, H - 0.25, door + 0.75, y0, H, WALL)
        else:
            self.box(x0, y0 - t, 0, x1, y0, H, WALL)
        self.furnish(rid)
        c = CAB[rid]
        self.box(c[0], c[1], 0, c[2], c[3], 1.45, CABC)
        self.poly([(c[0] + 0.1, c[3] + 0.005, 0.12), (c[2] - 0.1, c[3] + 0.005, 0.12),
                   (c[2] - 0.1, c[3] + 0.005, 1.32), (c[0] + 0.1, c[3] + 0.005, 1.32)], "#eef2f4")
        k = 0
        for j in range(SLOT_ROWS):
            for i in range(SLOT_COLS):
                self.slot(c, i, j, SLOT_COLS, SLOT_ROWS, "#dfe6e9", dyn="slot", loc=rid, k=k)
                k += 1
        sk = 0.32
        if r["row"] == "back":
            self.box(x0, y1, 0, door - 0.75, y1 + t, sk, WALL)
            self.box(door + 0.75, y1, 0, x1, y1 + t, sk, WALL)
        else:
            self.box(x0, y1, 0, x1, y1 + t, sk, WALL)
        self.box(x1, y0, 0, x1 + t, y1 + t, sk, WALL)


def _build():
    sc = _Scene()
    sc.box(-0.6, -0.6, -0.35, 22.6, 17.6, 0, ("#eef3f4", "#c3ced3", "#d3dde1"))
    sc.poly([(8.2, 17.6, 0), (13.8, 17.6, 0), (13.8, 21, 0), (8.2, 21, 0)], "#d7dee2")
    for i in range(4):
        sc.poly([(8.8 + i * 1.3, 18, 0.01), (9.3 + i * 1.3, 18, 0.01), (9.3 + i * 1.3, 18.3, 0.01),
                 (8.8 + i * 1.3, 18.3, 0.01)], "#e8d48a")
    sc.poly([(0, 7, 0.01), (22, 7, 0.01), (22, 10, 0.01), (0, 10, 0.01)], "#f8fafa")
    sc.poly([(10, 0, 0.01), (12, 0, 0.01), (12, 7, 0.01), (10, 7, 0.01)], "#f1f5f6")
    sc.poly([(8, 10, 0.01), (9, 10, 0.01), (9, 17, 0.01), (8, 17, 0.01)], "#f1f5f6")
    sc.poly([(13, 10, 0.01), (14, 10, 0.01), (14, 17, 0.01), (13, 17, 0.01)], "#f1f5f6")
    sc.poly([(0.4, CORR_Y - 0.04, 0.02), (21.6, CORR_Y - 0.04, 0.02), (21.6, CORR_Y + 0.04, 0.02),
             (0.4, CORR_Y + 0.04, 0.02)], "#0d8a7c", op=0.35)
    for rid in ("D01", "D03", "D02", "PH01", "D04"):
        sc.room(rid)
    sc.box(9.0, 18.6, 0.28, 12.0, 19.9, 1.55, ("#ffffff", "#dfe5e8", "#cad3d8"))
    sc.box(12.0, 18.75, 0.28, 13.05, 19.85, 1.15, ("#9fb0bc", "#8597a4", "#778a97"))
    sc.box(12.05, 18.8, 0.85, 12.95, 19.8, 1.1, ("#d5e6f2", "#c1d6e5", "#b3cadb"))
    for wx, wy in ((9.4, 19.8), (11.1, 19.8), (12.4, 19.75)):
        sc.box(wx, wy, 0, wx + 0.45, wy + 0.12, 0.3, ("#2a3a42", "#2a3a42", "#1f2c33"))
    return sc.items


SCENE = _build()          # built once at import: about 1 200 polygons


# Three people walking along the main corridor, as in the reference (Main.dc.html: same figures,
# start points and paths; classes mf-wa / mf-wb / mf-wc -> ml-walk-a / b / c in style.py). Pure
# decoration: they are not linked to data, so they never change a state or a number on screen.
# The inner group adds a small step bounce; the CSS stops everything with prefers-reduced-motion.
_PERSON = ('<g class="ml-step"><ellipse cx="0" cy="2" rx="7" ry="3" fill="#14262e" opacity="0.15"/>'
           '<rect x="-4.5" y="-17" width="9" height="18" rx="4" fill="{body}"{stroke}/>'
           '<circle cx="0" cy="-21" r="4.2" fill="{head}"/></g>')
PEOPLE = (("ml-walk-a", 353, 268, "#ffffff", ' stroke="#c5cfd5"', "#c99b7d"),
          ("ml-walk-b", 334, 291, "#9cc9c1", "", "#8d6a52"),
          ("ml-walk-c", 312, 291, "#d6dde1", "", "#e0b896"))
PEOPLE_SVG = '<g class="ml-people" aria-hidden="true">' + "".join(
    f'<g class="{cls}"><g transform="translate({x} {y})">' + _PERSON.format(body=body, stroke=stroke, head=head)
    + "</g></g>" for cls, x, y, body, stroke, head in PEOPLE) + "</g>"


def _num(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def hospital_svg(view, state_of, medication_label=""):
    """The whole SVG. view = data.hospital_view(...) {loc: {location, unit, stock, min, max, alert_types,
    request}}; state_of(alert_types) -> (label, tone) (zones.stock_state, the Stock page rule)."""
    e = html.escape
    out = ['<svg class="ml-hosp-svg" viewBox="70 95 960 600" role="img" '
           f'aria-label="Live hospital: {e(medication_label)}" xmlns="http://www.w3.org/2000/svg">'
           '<defs><filter id="mlCard" x="-20%" y="-30%" width="140%" height="180%"><feDropShadow dx="0" dy="6" '
           'stdDeviation="6" flood-color="#14262e" flood-opacity=".16"/></filter>'
           '<filter id="mlGlow" x="-200%" y="-200%" width="500%" height="500%"><feGaussianBlur stdDeviation="5"/>'
           '</filter></defs><ellipse cx="507" cy="445" rx="470" ry="160" fill="#14262e" opacity="0.06"/>']
    states = {}
    for loc in LOC_IDS:
        v = view.get(loc)
        states[loc] = state_of(v["alert_types"]) if v else ("—", "none")
    for g in SCENE:
        fill, op = g["fill"], g["op"]
        if g["dyn"] == "tint":
            tone = states[g["loc"]][1]
            fill, op = TONES[tone][0], (0.16 if tone in ("warn", "bad") else 0)
        elif g["dyn"] == "slot":
            v = view.get(g["loc"])
            stock, mx, mn = (_num(v["stock"]), _num(v["max"]), _num(v["min"])) if v else (None, None, None)
            if stock is None or not mx:
                fill = "#dfe6e9"
            else:
                n = max(0, min(SLOTS, round(stock / max(1.0, mx) * SLOTS)))
                fill = ("#f08a8d" if mn is not None and stock < mn else "#4fbfa9") if g["k"] < n else "#dfe6e9"
        if op == 0:
            continue
        out.append(f'<polygon points="{g["pts"]}" fill="{fill}"' + (f' opacity="{op}"' if op != 1 else "") + "/>")
    out.append('<text x="0" y="0" font-family="JetBrains Mono, monospace" font-size="8.5" letter-spacing="1.6" '
               'fill="#5f7179" opacity="0.75" transform="matrix(0.866 0.5 -0.866 0.5 315 294)">MAIN CORRIDOR</text>'
               '<text x="307" y="485" text-anchor="middle" font-family="Bricolage Grotesque, sans-serif" '
               'font-weight="800" font-size="11" fill="#9aa9b0">SUPPLIER</text>')
    for loc in LOC_IDS:                                     # beacons (pulse when the state is bad)
        r, tone = ROOMS[loc], states[loc][1]
        x, y = P(r["x0"] + 0.35, r["y0"] + 0.05, H + 0.32)
        colour = TONES[tone][0] if tone in ("warn", "bad") else "#c5cfd5"
        halo = ' class="ml-halo"' if tone == "bad" else ""
        out.append(f'<rect x="{x - 1.2:.1f}" y="{y + 2:.1f}" width="2.4" height="8" fill="#c5cfd5"/>'
                   f'<circle cx="{x:.1f}" cy="{y:.1f}" r="15" fill="{colour}" opacity="0"{halo} filter="url(#mlGlow)"/>'
                   f'<circle cx="{x:.1f}" cy="{y:.1f}" r="5.4" fill="{colour}" stroke="#ffffff" stroke-width="1.5"/>')
    out.append(PEOPLE_SVG)                                  # walkers in the corridor, under the cards
    for loc in LOC_IDS:                                     # label cards
        r = ROOMS[loc]
        v = view.get(loc)
        label, tone = states[loc]
        dot, text_colour = TONES[tone]
        cx, cy = (r["x0"] + r["x1"]) / 2, (r["y0"] + r["y1"]) / 2
        ax, ay = P(cx, cy, H + (2.1 if r["row"] == "back" else 1.9))
        fx, fy = P(cx, cy, H + 0.2)
        if v:
            name = v["location"]
            sub = f'{loc} · {_fmt(v["stock"])} {v["unit"]} · min {_fmt(v["min"])}'
            status = label + (f' · {v["request"]} pending' if v.get("request") else "")
        else:
            name, sub, status = loc, f"{loc} · no threshold", "—"
        out.append(f'<g transform="translate({ax:.1f} {ay:.1f})"><line x1="0" y1="18" x2="{fx - ax:.1f}" '
                   f'y2="{fy - ay:.1f}" stroke="#14262e" stroke-opacity="0.14" stroke-dasharray="2 3"/>'
                   f'<circle cx="{fx - ax:.1f}" cy="{fy - ay:.1f}" r="2.5" fill="#14262e" opacity="0.2"/>'
                   '<g filter="url(#mlCard)"><rect x="-92" y="-31" width="184" height="62" rx="12" fill="#ffffff"/>'
                   f'<rect x="-92" y="-31" width="5" height="62" rx="2.5" fill="{dot}"/>'
                   '<text x="-78" y="-12" font-family="Bricolage Grotesque, sans-serif" font-weight="800" '
                   f'font-size="13.5" fill="#14262e">{e(name)}</text>'
                   '<text x="-78" y="3" font-family="Figtree, sans-serif" font-weight="500" font-size="10.5" '
                   f'fill="#5f7179">{e(sub)}</text><circle cx="-75" cy="16" r="3.2" fill="{dot}"/>'
                   '<text x="-68" y="19.5" font-family="Figtree, sans-serif" font-weight="700" font-size="10.5" '
                   f'fill="{text_colour}">{e(status)}</text></g></g>')
    out.append("</svg>")
    return "".join(out)


def _fmt(value):
    number = _num(value)
    if number is None:
        return "—"
    return str(int(number)) if number.is_integer() else f"{number:g}"