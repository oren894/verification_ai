"""Block diagrams in the style of a verification plan: groups of described boxes, orthogonal arrows.

    title: CTRL environment
    group Stimulus [sequence]:
      Virtual sequence | program kind · test type | builds + loads + runs
      Program builder | CFG · SCC · loop guards
    group APB agent (master, clk input) [master]:
      Sequencer | pulls apb items from the active sequence
      Driver | word -> APB writes | idle gaps between transfers
      Monitor | broadcasts every transfer to RM + scoreboard
    box DUT - CTRL stage [dut] | APB slave | inst mem (2 banks x 128) | PC + dual-read fetch
    group Scoreboards [scoreboard]:
      Bus scoreboard | 4 buses / cycle | predicted vs observed
    row
    group Checking [model]:
      Reference model | cycle-accurate ISS
    Virtual sequence -> Sequencer {stimulus}
    Monitor ..> Reference model {stream} : APB items
    Reference model -> Bus scoreboard {model} : predicted
    edge stimulus: Stimulus / APB flow
    edge stream: Streams to the reference model

- `group Title [kind]:` then its boxes, one per indented line: `Title [kind] | line | line`
  (the box takes the group's kind unless it names its own).
- `box Title [kind] | lines` is a box on its own (no frame), e.g. the DUT.
- Groups go left to right; `row` starts a new row of groups below. `group T [kind] under X:` (or
  `box T [kind] under X | ...`) centres it in the column of box or group X; the reference model goes
  under the DUT by default.
- Arrows by box title: `->` solid, `..>` dashed, `<->` both ways, `--` / `..` plain lines;
  `{kind}` sets the colour (and the legend line), `: text` a label.
- `edge kind: legend text` names a kind of arrow in the legend.
"""

import html
import re

# fill, border, title, text, frame title
KIND = {
    "sequence":   ("#eef0ff", "#6366c9", "#3730a3", "#4b4f9e", "#6366c9"),
    "test":       ("#eef0ff", "#6366c9", "#3730a3", "#4b4f9e", "#6366c9"),
    "master":     ("#e6f6f1", "#2e9e83", "#11624f", "#2d7a68", "#2e9e83"),
    "agent":      ("#e6f6f1", "#2e9e83", "#11624f", "#2d7a68", "#2e9e83"),
    "input":      ("#e6f6f1", "#2e9e83", "#11624f", "#2d7a68", "#2e9e83"),
    "slave":      ("#fbeae4", "#d0643c", "#9a3412", "#b4532a", "#d0643c"),
    "output":     ("#fbeae4", "#d0643c", "#9a3412", "#b4532a", "#d0643c"),
    "passive":    ("#fbeae4", "#d0643c", "#9a3412", "#b4532a", "#d0643c"),
    "reactive":   ("#fbeae4", "#d0643c", "#9a3412", "#b4532a", "#d0643c"),
    "dut":        ("#f4f4f5", "#3f3f46", "#18181b", "#3f3f46", "#3f3f46"),
    "tb":         ("#f4f4f5", "#52525b", "#18181b", "#3f3f46", "#52525b"),
    "model":      ("#e8f0fb", "#2d6bb5", "#1e3a8a", "#2d5a9a", "#2d6bb5"),
    "scoreboard": ("#eaf5e3", "#4a9a3a", "#2f6b22", "#3f7f31", "#4a9a3a"),
    "coverage":   ("#fbe6ef", "#c2185b", "#880e4f", "#a1355f", "#c2185b"),
    "config":     ("#fdf1de", "#c98a2b", "#8a5a00", "#9a6a1e", "#c98a2b"),
    "sva":        ("#fdf1de", "#c98a2b", "#8a5a00", "#9a6a1e", "#c98a2b"),
    "check":      ("#fdf1de", "#c98a2b", "#8a5a00", "#9a6a1e", "#c98a2b"),
    "sync":       ("#fdf1de", "#c98a2b", "#8a5a00", "#9a6a1e", "#c98a2b"),
    "if":         ("#ffffff", "#94a3b8", "#334155", "#475569", "#94a3b8"),
    "":           ("#ffffff", "#94a3b8", "#1f2937", "#475569", "#94a3b8"),
}
KIND_LABEL = {"sequence": "Sequences", "test": "Tests", "master": "Input agents", "agent": "Agents",
              "input": "Input agents", "slave": "Output agents", "output": "Output agents",
              "passive": "Passive agents", "reactive": "Reactive agents", "dut": "DUT", "tb": "TB",
              "model": "Reference model", "scoreboard": "Scoreboards", "coverage": "Coverage",
              "config": "Config", "sva": "Assertions", "check": "Checks", "sync": "Sync", "if": "Interfaces"}
EDGE_KNOWN = {"stimulus": "#2e9e83", "input": "#2e9e83", "apb": "#2e9e83", "output": "#c4502a",
              "dut": "#c4502a", "scoreboard": "#4a9a3a", "agent": "#4a9a3a", "model": "#2d6bb5",
              "rm": "#2d6bb5", "predicted": "#2d6bb5", "stream": "#6a4fc8", "coverage": "#b03a6a",
              "stall": "#c98a2b", "signal": "#c98a2b", "config": "#c98a2b", "probe": "#c4502a"}
EDGE_PALETTE = ["#2e9e83", "#c4502a", "#4a9a3a", "#2d6bb5", "#6a4fc8", "#b03a6a", "#c98a2b", "#64748b"]

W = 1180
MARGIN = 14
GROUP_PAD = 11
GROUP_TITLE = 24
BOX_GAP = 12
COL_GAP_MIN = 40
ROW_GAP = 58
TITLE_PX, LINE_PX = 12.0, 10.4
BOX_MIN, BOX_MAX = 150, 236
FONT = "Arial,'Liberation Sans',Helvetica,sans-serif"


def _tw(s, px):
    return len(s) * px * 0.55


def _wrap(text, px, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if _tw(t, px) <= width or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines or [""]


def is_blocks(text):
    return bool(re.search(r"^\s*(group\b.*:|box\s)", text, re.M | re.I))


def _split_kind(s):
    m = re.search(r"\[([^\]]*)\]\s*$", s.strip())
    return (s.strip()[:m.start()].strip(), m.group(1).strip().lower()) if m else (s.strip(), "")


def _split_under(s):
    """`Model [model] under DUT - CTRL stage` -> ("Model [model]", "dut - ctrl stage")."""
    m = re.match(r"(.*?)\s+under\s+(.+)$", s.strip(), re.I)
    return (m.group(1), m.group(2).strip().lower()) if m else (s, "")


def parse(text):
    title, rows, edges, legend = "", [[]], [], {}
    group = None
    for raw in text.splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        line = raw.strip()
        m = re.match(r"title\s*:\s*(.+)$", line, re.I)
        if m:
            title = m.group(1).strip()
            continue
        if re.fullmatch(r"row", line, re.I):
            if rows[-1]:
                rows.append([])
            group = None
            continue
        m = re.match(r"edge\s+(\w+)\s*:\s*(.+)$", line, re.I)
        if m:
            legend[m.group(1).lower()] = m.group(2).strip()
            continue
        m = re.match(r"group\b\s*(.*?):\s*$", line, re.I)
        if m:
            head, under = _split_under(m.group(1))
            name, kind = _split_kind(head)
            group = {"title": name, "kind": kind, "boxes": [], "frame": True, "under": under}
            rows[-1].append(group)
            continue
        m = re.match(r"box\s+(.+)$", line, re.I)
        if m:
            parts = [p.strip() for p in m.group(1).split("|")]
            head, under = _split_under(parts[0])
            name, kind = _split_kind(head)
            rows[-1].append({"title": "", "kind": kind, "frame": False, "under": under,
                             "boxes": [{"name": name, "kind": kind, "lines": [p for p in parts[1:] if p]}]})
            group = None
            continue
        m = re.match(r"(.+?)\s*(<->|\.\.>|->|--|\.\.)\s*(.+)$", line)
        if m and not raw[:1].isspace():
            rest = m.group(3)
            k = re.search(r"\{(\w+)\}", rest)
            ekind = k.group(1).lower() if k else ""
            rest = re.sub(r"\s*\{\w+\}\s*", " ", rest).strip()
            b, _, label = rest.partition(":")
            edges.append({"a": m.group(1).strip(), "b": b.strip(), "op": m.group(2),
                          "kind": ekind, "label": label.strip()})
            continue
        if group is not None:
            parts = [p.strip() for p in line.lstrip("-* ").split("|")]
            name, kind = _split_kind(parts[0])
            group["boxes"].append({"name": name, "kind": kind or group["kind"],
                                   "lines": [p for p in parts[1:] if p]})
    rows = [r for r in rows if r]
    return title, rows, edges, legend


def _layout(rows, title):
    """Positions: every group and box gets x, y, w, h."""
    top = MARGIN + (30 if title else 0)
    width = W
    for r in rows:
        # box width per group from its texts; shrink until the row fits
        cap = BOX_MAX
        while True:
            for g in r:
                need = 0
                for b in g["boxes"]:
                    need = max(need, _tw(b["name"], TITLE_PX) + 22,
                               max([min(_tw(t, LINE_PX), cap) for t in b["lines"]] or [0]) + 18)
                if g["frame"]:
                    need = max(need, _tw(g["title"], 12) + 10 - 2 * GROUP_PAD)
                g["bw"] = max(BOX_MIN if cap >= BOX_MIN else cap, min(cap, need))
                g["w"] = g["bw"] + (2 * GROUP_PAD if g["frame"] else 0)
            total = sum(g["w"] for g in r) + COL_GAP_MIN * (len(r) - 1)
            if total <= W - 2 * MARGIN or cap <= 118:
                break
            cap -= 8
        width = max(width, total + 2 * MARGIN)
    placed = {}                       # title (lower) -> (centre x) of boxes and groups already laid out
    dut_centre = None
    for ri, r in enumerate(rows):
        total = sum(g["w"] for g in r)
        gap = COL_GAP_MIN if len(r) == 1 else max(COL_GAP_MIN, min(96, (width - 2 * MARGIN - total) / (len(r) - 1)))
        x = (width - (total + gap * (len(r) - 1))) / 2
        xs = _positions(r, placed, dut_centre, width, gap) if ri else None
        row_h = 0
        for gi, g in enumerate(r):
            if xs is not None:
                x = xs[gi]
            y = top + (GROUP_TITLE if g["frame"] else 0)
            for b in g["boxes"]:
                inner = g["bw"] - 16
                b["wrapped"] = [ln for t in b["lines"] for ln in _wrap(t, LINE_PX, inner)]
                b["title_lines"] = _wrap(b["name"], TITLE_PX, inner)
                b["h"] = 12 + 15 * len(b["title_lines"]) + 13 * len(b["wrapped"]) + (6 if b["wrapped"] else 2)
                b["x"], b["y"], b["w"] = x + (GROUP_PAD if g["frame"] else 0), y, g["bw"]
                b["group"] = g
                y += b["h"] + BOX_GAP
            g["x"], g["y"] = x, top
            g["h"] = y - BOX_GAP - top + (GROUP_PAD if g["frame"] else 0)
            row_h = max(row_h, g["h"])
            if g["title"]:
                placed[g["title"].lower()] = x + g["w"] / 2
            for b in g["boxes"]:
                placed[b["name"].lower()] = b["x"] + b["w"] / 2
                if b["kind"] == "dut" and dut_centre is None:
                    dut_centre = b["x"] + b["w"] / 2
            x += g["w"] + gap
        for g in r:
            g["row_top"], g["row_h"] = top, row_h
            width = max(width, g["x"] + g["w"] + MARGIN)
        top += row_h + ROW_GAP
    return width, top - ROW_GAP + MARGIN


def _positions(r, placed, dut_centre, width, gap):
    """x of each group in a later row: a group `under` a box (and the reference model, by default under
    the DUT) is centred on that column; the others fill the free space left to right."""
    want = {}
    for i, g in enumerate(r):
        target = g.get("under")
        if target and target in placed:
            want[i] = placed[target]
        elif not target and dut_centre is not None and (g["kind"] == "model" or any(
                b["kind"] == "model" for b in g["boxes"])) and "model" not in [r[j]["kind"] for j in want]:
            want[i] = dut_centre
    xs = [None] * len(r)
    taken = []
    for i, c in want.items():
        x = min(max(MARGIN, c - r[i]["w"] / 2), width - MARGIN - r[i]["w"])
        for (a, b) in taken:               # two anchored groups that would overlap: push right
            if x < b + COL_GAP_MIN and x + r[i]["w"] > a - COL_GAP_MIN:
                x = b + COL_GAP_MIN
        xs[i] = x
        taken.append((x, x + r[i]["w"]))
    free = [i for i in range(len(r)) if xs[i] is None]
    if not taken:
        total = sum(r[i]["w"] for i in free) + gap * (len(free) - 1)
        x = (width - total) / 2
        for i in free:
            xs[i] = x
            x += r[i]["w"] + gap
        return xs
    # the others keep their order: those before the first anchored group go left of it, the rest right
    lo = min(a for a, _ in taken)
    hi = max(b for _, b in taken)
    room = lo - MARGIN                     # in order: left of the column while they fit, then right
    left, right, used = [], [], 0
    for i in free:
        if not right and used + r[i]["w"] + COL_GAP_MIN <= room:
            left.append(i)
            used += r[i]["w"] + COL_GAP_MIN
        else:
            right.append(i)
    x = lo - COL_GAP_MIN
    for i in reversed(left):
        x -= r[i]["w"]
        xs[i] = x
        x -= COL_GAP_MIN
    x = hi + COL_GAP_MIN
    for i in right:
        xs[i] = x
        x += r[i]["w"] + COL_GAP_MIN
    shift = max(0, MARGIN - min(xs))       # keep everything on the page
    return [v + shift for v in xs]


def _rounded(points, r=7):
    """An orthogonal polyline with rounded corners."""
    pts = [p for i, p in enumerate(points) if i == 0 or (abs(p[0] - points[i - 1][0]) > .5 or abs(p[1] - points[i - 1][1]) > .5)]
    d = f"M{pts[0][0]:.1f},{pts[0][1]:.1f}"
    for i in range(1, len(pts) - 1):
        (x0, y0), (x1, y1), (x2, y2) = pts[i - 1], pts[i], pts[i + 1]
        l1, l2 = abs(x1 - x0) + abs(y1 - y0), abs(x2 - x1) + abs(y2 - y1)
        rr = min(r, l1 / 2, l2 / 2)
        ax = x1 - (rr if x1 > x0 else -rr if x1 < x0 else 0)
        ay = y1 - (rr if y1 > y0 else -rr if y1 < y0 else 0)
        bx = x1 + (rr if x2 > x1 else -rr if x2 < x1 else 0)
        by = y1 + (rr if y2 > y1 else -rr if y2 < y1 else 0)
        d += f" L{ax:.1f},{ay:.1f} Q{x1:.1f},{y1:.1f} {bx:.1f},{by:.1f}"
    d += f" L{pts[-1][0]:.1f},{pts[-1][1]:.1f}"
    return d, pts


def _crosses(pts, boxes, a, b):
    """True when a segment of the route passes through a box other than its two ends."""
    for (p, q) in zip(pts, pts[1:]):
        x0, x1 = sorted((p[0], q[0]))
        y0, y1 = sorted((p[1], q[1]))
        for bx in boxes.values():
            if bx is a or bx is b:
                continue
            if x0 < bx["x"] + bx["w"] - 1 and bx["x"] + 1 < x1 + (1 if x0 == x1 else 0) and \
               y0 < bx["y"] + bx["h"] - 1 and bx["y"] + 1 < y1 + (1 if y0 == y1 else 0):
                return True
    return False


def svg(text):
    title, rows, edges, legend_text = parse(text)
    if not rows:
        raise ValueError("no groups")
    width, height = _layout(rows, title)
    boxes = {}
    for r in rows:
        for g in r:
            for b in g["boxes"]:
                boxes[b["name"].lower()] = b
    # arrow colours
    kinds_used, colour = [], {}
    for e in edges:
        k = e["kind"] or "flow"
        if k not in colour:
            colour[k] = EDGE_KNOWN.get(k) or EDGE_PALETTE[len(colour) % len(EDGE_PALETTE)]
            kinds_used.append(k)
    # sides and anchor spreading
    plan, sides = [], {}
    for n, e in enumerate(edges):
        a, b = boxes.get(e["a"].lower()), boxes.get(e["b"].lower())
        if not a or not b or a is b:
            continue
        if b["x"] >= a["x"] + a["w"] + 6:
            sa, sb = "r", "l"
        elif b["x"] + b["w"] <= a["x"] - 6:
            sa, sb = "l", "r"
        elif b["y"] > a["y"]:
            sa, sb = "b", "t"
        else:
            sa, sb = "t", "b"
        plan.append((n, e, a, b, sa, sb))
        sides.setdefault((id(a), sa), []).append((n, b))
        sides.setdefault((id(b), sb), []).append((n, a))
    for key, lst in sides.items():
        horiz = key[1] in ("t", "b")
        lst.sort(key=lambda t: (t[1]["x"] + t[1]["w"] / 2) if horiz else (t[1]["y"] + t[1]["h"] / 2))

    def anchor(bx, side, n):
        lst = sides[(id(bx), side)]
        i = [t[0] for t in lst].index(n)
        f = (i + 1) / (len(lst) + 1)
        if side == "r":
            return bx["x"] + bx["w"], bx["y"] + min(bx["h"] - 8, max(8, bx["h"] * f))
        if side == "l":
            return bx["x"], bx["y"] + min(bx["h"] - 8, max(8, bx["h"] * f))
        if side == "b":
            return bx["x"] + bx["w"] * f, bx["y"] + bx["h"]
        if len(lst) == 1 and bx["group"]["frame"] and bx is bx["group"]["boxes"][0]:
            f = 0.82                      # clear of the frame's title
        return bx["x"] + bx["w"] * f, bx["y"]

    channels = {}

    def lane(key, base):
        k = channels.setdefault(key, [])
        k.append(1)
        i = len(k) - 1
        return base + (0 if i == 0 else (6 * ((i + 1) // 2) * (1 if i % 2 else -1)))

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height:.0f}" '
           f'style="width:100%;height:auto;font-family:{FONT}" role="img" '
           f'aria-label="{html.escape(title or "block diagram")}"><defs>']
    for k in kinds_used:
        c = colour[k]
        out.append(f'<marker id="m{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7.5" markerHeight="7.5" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
    out.append("</defs>")
    if title:
        out.append(f'<text x="{MARGIN}" y="{MARGIN + 16}" font-size="14" font-weight="700" fill="#1f4e89">'
                   f'{html.escape(title)}</text>')
    # group frames
    for r in rows:
        for g in r:
            if not g["frame"]:
                continue
            _f, border, _t, _x, ft = KIND.get(g["kind"], KIND[""])
            fh = g["row_h"] if g["h"] >= 0.6 * g["row_h"] else g["h"]
            out.append(f'<rect x="{g["x"]:.1f}" y="{g["y"]:.1f}" width="{g["w"]:.1f}" height="{fh:.1f}" rx="9" '
                       f'fill="#ffffff" stroke="{border}" stroke-opacity=".7" stroke-dasharray="5 4"/>')
            out.append(f'<text x="{g["x"] + g["w"] / 2:.1f}" y="{g["y"] + 16:.1f}" text-anchor="middle" font-size="12" '
                       f'font-weight="700" fill="{ft}">{html.escape(g["title"])}</text>')
    # arrows
    labels, taken = [], [(b["x"] - 2, b["y"] - 2, b["x"] + b["w"] + 2, b["y"] + b["h"] + 2) for b in boxes.values()]
    for n, e, a, b, sa, sb in plan:
        x1, y1 = anchor(a, sa, n)
        x2, y2 = anchor(b, sb, n)
        if sa in ("r", "l") and a["group"]["row_top"] != b["group"]["row_top"]:
            ga, gb = a["group"], b["group"]
            upper = ga if ga["row_top"] < gb["row_top"] else gb
            gap_y = upper["row_top"] + upper["row_h"] + ROW_GAP / 2
            yg = lane(("h", round(gap_y)), gap_y)
            na = ga["x"] + ga["w"] + 14 if sa == "r" else ga["x"] - 14
            nb = gb["x"] - 14 if sb == "l" else gb["x"] + gb["w"] + 14
            na = lane(("v", round(na)), na)
            nb = lane(("v", round(nb)), nb)
            pts = [(x1, y1), (na, y1), (na, yg), (nb, yg), (nb, y2), (x2, y2)]
        elif sa in ("r", "l"):
            ga, gb = a["group"], b["group"]
            if sa == "r":
                base = (gb["x"] - (gb["x"] - (ga["x"] + ga["w"])) / 2) if gb is not ga else (x1 + x2) / 2
                if gb["row_top"] != ga["row_top"]:
                    base = gb["x"] - COL_GAP_MIN / 2
            else:
                base = (gb["x"] + gb["w"] + (ga["x"] - (gb["x"] + gb["w"])) / 2) if gb is not ga else (x1 + x2) / 2
                if gb["row_top"] != ga["row_top"]:
                    base = gb["x"] + gb["w"] + COL_GAP_MIN / 2
            xm = lane(("v", round(base)), base)
            pts = [(x1, y1), (xm, y1), (xm, y2), (x2, y2)]
            if _crosses(pts, boxes, a, b):
                # try the channel right after the source's group, then around below the row
                g = a["group"]
                near = g["x"] + g["w"] + 14 if sa == "r" else g["x"] - 14
                alt = [(x1, y1), (near, y1), (near, y2), (x2, y2)]
                if not _crosses(alt, boxes, a, b):
                    pts = alt
                else:
                    low = max(ga["row_top"] + ga["row_h"], gb["row_top"] + gb["row_h"]) + ROW_GAP / 2 - 8
                    yl = lane(("h", round(low)), low)
                    far = gb["x"] - 14 if sa == "r" else gb["x"] + gb["w"] + 14
                    pts = [(x1, y1), (near, y1), (near, yl), (far, yl), (far, y2), (x2, y2)]
        else:
            if a["group"]["row_top"] != b["group"]["row_top"]:
                upper, lower = (a, b) if sa == "b" else (b, a)
                base = upper["group"]["row_top"] + upper["group"]["row_h"] + ROW_GAP / 2
                ym = lane(("h", round(base)), base)
                down = sa == "b"

                def facing(bx, toward_down):     # the box of its group that faces the other row
                    gb_ = bx["group"]["boxes"]
                    return bx is (gb_[-1] if toward_down else gb_[0])
                pts = []
                if facing(a, down):
                    pts += [(x1, y1), (x1, ym)]
                else:                            # out of the side of a stack, down/up its right channel
                    g = a["group"]
                    xc = lane(("v", round(g["x"] + g["w"] + 14)), g["x"] + g["w"] + 14)
                    pts += [(a["x"] + a["w"], a["y"] + a["h"] / 2), (xc, a["y"] + a["h"] / 2), (xc, ym)]
                if facing(b, not down):
                    pts += [(x2, ym), (x2, y2)]
                else:                            # into the side of a stack, from its left channel
                    g = b["group"]
                    xc = lane(("v", round(g["x"] - 14)), g["x"] - 14)
                    ty = b["y"] + b["h"] / 2
                    pts += [(xc, ym), (xc, ty), (b["x"], ty)]
            else:
                base = (y1 + y2) / 2
                ym = lane(("h", round(base)), base)
                pts = [(x1, y1), (x1, ym), (x2, ym), (x2, y2)]
        d, pts = _rounded(pts)
        c = colour[e["kind"] or "flow"]
        dash = ' stroke-dasharray="5 4"' if e["op"] in ("..>", "..") else ""
        ends = ""
        if e["op"] in ("->", "..>", "<->"):
            ends += f' marker-end="url(#m{e["kind"] or "flow"})"'
        if e["op"] == "<->":
            ends += f' marker-start="url(#m{e["kind"] or "flow"})"'
        out.append(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="1.6"{dash}{ends}/>')
        if e["label"]:
            lw, lh = _tw(e["label"], 10) + 10, 15
            segs = sorted(zip(pts, pts[1:]), key=lambda s: -(abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1])))
            spot = None
            for (p, q) in segs:
                for t in (0.5, 0.3, 0.7, 0.2, 0.8):
                    mx, my = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
                    rect = (mx - lw / 2, my - lh / 2, mx + lw / 2, my + lh / 2)
                    if not any(rect[0] < o[2] and o[0] < rect[2] and rect[1] < o[3] and o[1] < rect[3] for o in taken):
                        spot = (mx, my, rect)
                        break
                if spot:
                    break
            if spot:
                taken.append(spot[2])
                labels.append((spot[0], spot[1], e["label"], c, lw))
    # boxes
    for b in boxes.values():
        fill, border, tcol, xcol, _ = KIND.get(b["kind"], KIND[""])
        out.append(f'<rect x="{b["x"]:.1f}" y="{b["y"]:.1f}" width="{b["w"]:.1f}" height="{b["h"]:.1f}" rx="6" '
                   f'fill="{fill}" stroke="{border}" stroke-width="1.3"/>')
        cx, y = b["x"] + b["w"] / 2, b["y"] + 18
        for t in b["title_lines"]:
            out.append(f'<text x="{cx:.1f}" y="{y:.1f}" text-anchor="middle" font-size="{TITLE_PX}" font-weight="700" '
                       f'fill="{tcol}">{html.escape(t)}</text>')
            y += 15
        y += 1
        for t in b["wrapped"]:
            out.append(f'<text x="{cx:.1f}" y="{y:.1f}" text-anchor="middle" font-size="{LINE_PX}" fill="{xcol}">'
                       f'{html.escape(t)}</text>')
            y += 13
    for mx, my, label, c, lw in labels:
        out.append(f'<rect x="{mx - lw / 2:.1f}" y="{my - 7.5:.1f}" width="{lw:.1f}" height="15" rx="3" fill="#ffffff" '
                   f'stroke="{c}" stroke-opacity=".5"/><text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" '
                   f'font-size="10" fill="#1f2937">{html.escape(label)}</text>')
    out.append("</svg>")
    return "".join(out), _legend(rows, kinds_used, colour, legend_text, edges)


def _legend(rows, kinds_used, colour, legend_text, edges):
    """The legend under the diagram: box colours, then arrow kinds."""
    seen = []
    for r in rows:
        for g in r:
            for b in g["boxes"]:
                lab = KIND_LABEL.get(b["kind"])
                if lab and (b["kind"], lab) not in seen and lab not in [s[1] for s in seen]:
                    seen.append((b["kind"], lab))
    item = ("display:inline-flex;align-items:center;gap:7px;margin:3px 18px 3px 0;font-size:11.5px;color:#333;"
            f"font-family:{FONT}")
    boxes = "".join(
        f"<span style='{item}'><span style='width:22px;height:12px;border-radius:3px;background:{KIND[k][0]};"
        f"border:1.3px solid {KIND[k][1]}'></span>{html.escape(lab)}</span>" for k, lab in seen)
    lines = ""
    for k in kinds_used:
        dashed = any((e["kind"] or "flow") == k and e["op"] in ("..>", "..") for e in edges)
        text = legend_text.get(k) or k.replace("_", " ").capitalize()
        c = colour[k]
        da = ' stroke-dasharray="5 3"' if dashed else ""
        lines += (f"<span style='{item}'><svg width='34' height='10'><line x1='1' y1='5' x2='27' y2='5' stroke='{c}' "
                  f"stroke-width='2'{da}/><path d='M26,1 L33,5 L26,9 z' "
                  f"fill='{c}'/></svg>{html.escape(text)}</span>")
    return (f"<div style='margin-top:10px;border:1px solid #d7dde6;border-radius:6px;padding:8px 12px'>"
            f"<b style='font:700 12px {FONT};color:#1f2937;margin-right:12px'>Legend</b>"
            f"<div>{boxes}</div><div>{lines}</div></div>")
