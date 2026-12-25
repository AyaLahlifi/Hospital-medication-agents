"""Live hospital: the robot that walks an approved transfer, once, in the Live hospital view.

The stock was already moved by the approval (one transaction in the Stock Agent): the walk only
SHOWS that recorded movement and never writes anything. Read only.

Queue (session data, filled by zones._dispatch after a successful approval):
    {id_reco: {"moves": [(source, destination, quantity, medicine name)], "start": None}}
- "start" stays None while the walk is WAITING: nothing is drawn and no clock runs, so the walk
  can never finish before the pharmacist opens the Live hospital view.
- When the Live hospital view is opened (courier_svg(..., play=True)), every waiting walk gets a
  start time, one after the other in approval order: one robot walk at a time.
- A finished walk is removed from the queue: it is never played again, and replaying it never
  calls the approval again (the queue only holds the movements already recorded).

The former restart() (it rebuilt the database with seed_database(reset=True) and shifted every
date) was removed on 24/12: the dashboard must never reset or overwrite the database. "Reset view"
in the menu only clears interface state."""
import html
import re
import time
from contextlib import closing

from dashboard import data, hospital

SECONDS = 9.0          # walking time of one robot, source room -> destination room
GAP = 1.0              # pause before the next walk of the queue
FADE = 1.5             # the robot and its trace then fade out
STEP = SECONDS + GAP
CORRIDOR_Y = 8.5


def transfers(id_reco, db_path):
    """Movements really recorded for one approved recommendation: [(source, destination, qty, medication)]."""
    with closing(data.read_only_connection(db_path)) as conn:      # read only (mode=ro)
        rows = conn.execute(
            "SELECT o.id_department, i.id_department, o.quantity, m.nom_reference "
            "FROM stock_movement o JOIN stock_movement i ON i.reference = o.reference "
            "AND i.id_batch IS NOT NULL AND i.movement_type = 'TRANSFER_IN' AND i.quantity = o.quantity "
            "AND i.id_med = o.id_med JOIN medication m ON m.id_med = o.id_med "
            "WHERE o.movement_type = 'TRANSFER_OUT' AND o.reference = ?", (id_reco,)).fetchall()
    merged = {}
    for source, destination, qty, name in set(rows):
        key = (source, destination, name)
        merged[key] = merged.get(key, 0) + qty
    return [(s, d, q, n) for (s, d, n), q in sorted(merged.items())]


def route(source, destination):
    """Screen points of the robot's path: inside the source room, its door, the main corridor,
    the destination door, inside the destination room."""
    def inside(loc, x):
        y = hospital.ROOMS[loc]["door"][1]
        return (x, y - 2) if hospital.ROOMS[loc]["row"] == "back" else (x, y + 2)
    a, b = hospital.ROOMS[source]["door"], hospital.ROOMS[destination]["door"]
    plan = [inside(source, a[0]), a, (a[0], CORRIDOR_Y), (b[0], CORRIDOR_Y), b, inside(destination, b[0])]
    return [hospital.P(x, y) for x, y in plan]


def queue_walk(queue, id_reco, moves):
    """Add the walk of ONE approved recommendation, waiting (start None). A recommendation
    already in the queue is kept as it is: one approval = one walk, never two."""
    moves = [tuple(m) for m in moves or []
             if m and m[0] in hospital.ROOMS and m[1] in hospital.ROOMS and m[0] != m[1]]
    if moves and id_reco not in queue:
        queue[id_reco] = {"moves": moves, "start": None}
    return queue


def _length(item):
    return len(item["moves"]) * STEP - GAP


def waiting(queue):
    """Walks approved but not shown yet (the Live hospital view has not been opened since)."""
    return [k for k, item in (queue or {}).items() if item.get("start") is None]


def schedule(queue, now):
    """Give every waiting walk its start time, after the walks already scheduled, in approval
    order: the robot walks one transfer at a time."""
    free = now
    for item in queue.values():
        if item.get("start") is not None:
            free = max(free, item["start"] + _length(item) + GAP)
    for item in queue.values():
        if item.get("start") is None:
            item["start"] = free
            free += _length(item) + GAP
    return queue


def _walk_svg(uid, move, delay):
    """One robot walk. delay > 0: it waits its turn (hidden); delay < 0: a page rerun resumes
    the walk where it is instead of restarting it. Without animation (prefers-reduced-motion)
    the robot is drawn at the destination."""
    source, destination, qty, name = move
    pts = route(source, destination)
    lengths = [((x2 - x1) ** 2 + (y2 - y1) ** 2) ** .5 for (x1, y1), (x2, y2) in zip(pts, pts[1:])]
    total, done, steps = sum(lengths) or 1, 0.0, []
    for i, (x, y) in enumerate(pts):
        steps.append(f"{100 * done / total:.1f}%{{transform:translate({x:.1f}px,{y:.1f}px)}}")
        done += lengths[i] if i < len(lengths) else 0
    line = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    end = f"transform:translate({pts[-1][0]:.1f}px,{pts[-1][1]:.1f}px)"
    timing = f"{SECONDS}s linear {delay:.2f}s both"
    show = f"mlShow .01s linear {delay:.2f}s both, mlGone {FADE}s linear {delay + SECONDS:.2f}s forwards"
    text = f"{qty} × {name}"
    width = max(90, round(6.4 * len(text)) + 22)
    return (f"<style>@keyframes {uid}w{{{''.join(steps)}}}@keyframes {uid}t{{from{{stroke-dashoffset:1}}"
            "to{stroke-dashoffset:0}}@keyframes mlShow{from{opacity:0}to{opacity:1}}"
            "@keyframes mlGone{to{opacity:0;visibility:hidden}}</style>"
            f'<g class="ml-courier" data-route="{source}-{destination}" style="animation:{show}">'
            f'<polyline points="{line}" fill="none" stroke="#0f8b8d" stroke-width="3" stroke-opacity=".55" '
            'stroke-linejoin="round" stroke-linecap="round" pathLength="1" stroke-dasharray="1" '
            f'style="animation:{uid}t {timing}"/><g style="{end};animation:{uid}w {timing}">'
            '<g transform="scale(1.35)"><ellipse cy="4" rx="9" ry="3.5" fill="#14262e" opacity=".18"/>'
            '<circle cy="-21" r="6" fill="#c99b7d"/><rect x="-6" y="-16" width="12" height="20" rx="5" '
            'fill="#0f8b8d"/><rect x="5" y="-9" width="10" height="9" rx="2" fill="#e0a10a"/></g>'
            f'<rect x="{-width / 2:.0f}" y="-66" width="{width}" height="20" rx="10" fill="#14262e"/>'
            '<text y="-52" text-anchor="middle" font-family="Figtree, sans-serif" font-weight="700" '
            f'font-size="11" fill="#fff">{html.escape(text)}</text></g></g>')


def courier_svg(queue, now=None, play=False):
    """SVG of the robot walks to add before </svg>. play=True only in the Live hospital view:
    waiting walks then get their start times. Waiting walks are never drawn; finished walks are
    removed from the queue (never replayed)."""
    now = time.time() if now is None else now
    if play:
        schedule(queue, now)
    out = []
    for key, item in list(queue.items()):
        start = item.get("start")
        if start is None:
            continue                                   # waiting for the Live hospital view
        if now - start >= _length(item) + FADE:
            del queue[key]                             # finished: shown once, never again
            continue
        for n, move in enumerate(item["moves"]):
            delay = start + n * STEP - now
            if delay + SECONDS + FADE <= 0:
                continue                               # this part of the transfer is already done
            uid = re.sub(r"[^0-9A-Za-z_-]", "", f"ml-{key}-{n}")
            out.append(_walk_svg(uid, move, delay))
    return "".join(out)