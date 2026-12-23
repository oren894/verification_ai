"""Architecture diagrams: a small text block drawn as a clean SVG (stdlib only).

The VP author writes, in a ```diagram block:

    title: ctrl environment
    row Test: ctrl_test, ctrl_generation_parameters [config]
    row Stimulus: ctrl_virtual_sequence, ctrl_virtual_sequencer, ctrl_rendezvous [sync]
    row Agents: apb_agent [master], axi_agent [master], stage_agent [reactive], irq_agent [passive]
    row DUT: ipu_ctrl [dut]
    row Checking: ctrl_reference_model [model], ctrl_scoreboard ×4 [scoreboard], ctrl_coverage [coverage]
    ctrl_test -> ctrl_virtual_sequence : starts
    apb_agent -> ipu_ctrl : ctrl_apb_if
    apb_agent -> ctrl_reference_model : cycle_export
    ctrl_reference_model -> ctrl_scoreboard : expected

Rows are drawn top to bottom, nodes left to right. `a -> b : label` is an arrow,
`a -- b : label` a plain line, `a <-> b` both ways. A node used in an arrow but in
no row goes in a last row. `[kind]` sets the colour: dut, master, slave, reactive,
passive, agent, sequence, test, config, sync, model, scoreboard, coverage, sva, if.
"""

import html
import re

KINDS = {  # fill, stroke, text, subtitle
    "dut":        ("#0f172a", "#0f172a", "#ffffff", "#cbd5e1"),
    "master":     ("#eff6ff", "#3b82f6", "#1e3a8a", "#2563eb"),
    "slave":      ("#eef2ff", "#6366f1", "#312e81", "#4f46e5"),
    "reactive":   ("#f5f3ff", "#8b5cf6", "#4c1d95", "#7c3aed"),
    "passive":    ("#f8fafc", "#94a3b8", "#334155", "#64748b"),
    "agent":      ("#eff6ff", "#3b82f6", "#1e3a8a", "#2563eb"),
    "sequence":   ("#ecfeff", "#06b6d4", "#164e63", "#0891b2"),
    "test":       ("#f0f9ff", "#0ea5e9", "#0c4a6e", "#0284c7"),
    "config":     ("#f8fafc", "#cbd5e1", "#334155", "#64748b"),
    "sync":       ("#fefce8", "#eab308", "#713f12", "#a16207"),
    "model":      ("#ecfdf5", "#10b981", "#064e3b", "#059669"),
    "scoreboard": ("#fffbeb", "#f59e0b", "#78350f", "#d97706"),
    "coverage":   ("#f0fdfa", "#14b8a6", "#134e4a", "#0d9488"),
    "sva":        ("#fff1f2", "#f43f5e", "#881337", "#e11d48"),
    "if":         ("#ffffff", "#cbd5e1", "#334155", "#64748b"),
    "":           ("#ffffff", "#cbd5e1", "#0f172a", "#64748b"),
}
EDGE_COLOURS = ["#3b82f6", "#10b981", "#f59e0b", "#8b5cf6", "#ef4444", "#06b6d4", "#64748b"]

W, LEFT, RIGHT, TOP = 1160, 128, 24, 16
ROW_H, NODE_H, GAP = 118, 50, 40


def parse(text):
    title, rows, edges, where = "", [], [], {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"title\s*:\s*(.+)", line, re.I)
        if m:
            title = m.group(1).strip()
            continue
        m = re.match(r"row\s+([^:]*):\s*(.*)", line, re.I)
        if m:
            nodes = []
            for part in [p.strip() for p in m.group(2).split(",") if p.strip()]:
                k = re.search(r"\[([^\]]*)\]\s*$", part)
                name = part[:k.start()].strip() if k else part
                kind = k.group(1).strip().lower() if k else ""
                nodes.append({"name": name, "kind": kind})
                where[name] = (len(rows), len(nodes) - 1)
            rows.append({"label": m.group(1).strip(), "nodes": nodes})
            continue
        m = re.match(r"(.+?)\s*(<->|->|<-|--)\s*(.+?)(?:\s*:\s*(.*))?$", line)
        if m:
            a, op, b, label = m.group(1).strip(), m.group(2), m.group(3).strip(), (m.group(4) or "").strip()
            if op == "<-":
                a, b, op = b, a, "->"
            edges.append({"a": a, "b": b, "op": op, "label": label})
    missing = []
    for e in edges:
        for n in (e["a"], e["b"]):
            if n not in where and n not in missing:
                missing.append(n)
    if missing:
        rows.append({"label": "", "nodes": [{"name": n, "kind": ""} for n in missing]})
        for i, n in enumerate(missing):
            where[n] = (len(rows) - 1, i)
    return title, rows, edges, where


def _text_w(s, size):
    return len(s) * size * 0.56


def svg(text):
    """The SVG for a ```diagram block; ValueError when there is nothing to draw."""
    title, rows, edges, where = parse(text)
    if not rows:
        raise ValueError("no rows")
    inner = W - LEFT - RIGHT
    boxes = {}
    top = TOP + (34 if title else 0)
    for r, row in enumerate(rows):
        n = len(row["nodes"])
        nw = min(230, (inner - GAP * (n - 1)) / max(n, 1))
        total = n * nw + GAP * (n - 1)
        x0 = LEFT + (inner - total) / 2
        y = top + r * ROW_H + (ROW_H - NODE_H) / 2
        for i, node in enumerate(row["nodes"]):
            boxes[node["name"]] = (x0 + i * (nw + GAP), y, nw, NODE_H, node["kind"])
    height = top + len(rows) * ROW_H + 10
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height:.0f}" '
           f'style="width:100%;height:auto;font-family:Inter,system-ui,-apple-system,Segoe UI,sans-serif" '
           f'role="img" aria-label="{html.escape(title or "architecture diagram")}">',
           "<defs>"]
    for i, c in enumerate(EDGE_COLOURS):
        out.append(f'<marker id="ar{i}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                   f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
    out.append('<filter id="sh" x="-10%" y="-20%" width="120%" height="150%"><feDropShadow dx="0" dy="1.5" '
               'stdDeviation="2" flood-color="#0f172a" flood-opacity="0.10"/></filter></defs>')
    if title:
        out.append(f'<text x="22" y="{TOP + 18}" font-size="15" font-weight="700" fill="#0f172a">'
                   f'{html.escape(title)}</text>')
    # row bands
    for r, row in enumerate(rows):
        y = top + r * ROW_H
        out.append(f'<rect x="4" y="{y + 4}" width="{W - 8}" height="{ROW_H - 8}" rx="12" '
                   f'fill="#ffffff" stroke="#b9c3d1" stroke-dasharray="5 4"/>')
        if row["label"]:
            out.append(f'<text x="22" y="{y + ROW_H / 2 + 4}" font-size="11.5" font-weight="700" '
                       f'letter-spacing="0.08em" fill="#1f4e89">{html.escape(row["label"].upper())}</text>')
    # anchors: spread several edges on one side of a box
    sides = {}
    plan = []
    for k, e in enumerate(edges):
        if e["a"] not in boxes or e["b"] not in boxes or e["a"] == e["b"]:
            continue
        ra, rb = where[e["a"]][0], where[e["b"]][0]
        if ra < rb:
            sa, sb = "bottom", "top"
        elif ra > rb:
            sa, sb = "top", "bottom"
        else:
            left = boxes[e["a"]][0] < boxes[e["b"]][0]
            sa, sb = ("right", "left") if left else ("left", "right")
        plan.append((k, e, sa, sb))
        sides.setdefault((e["a"], sa), []).append(k)
        sides.setdefault((e["b"], sb), []).append(k)
    # order the anchors on a side by where the other end is, so lines do not cross needlessly
    for (name, side), ks in sides.items():
        def other_x(k, name=name):
            e = edges[k]
            o = e["b"] if e["a"] == name else e["a"]
            x, y, w, h, _ = boxes[o]
            return (x + w / 2) if side in ("top", "bottom") else (y + h / 2)
        ks.sort(key=other_x)

    def anchor(name, side, k):
        x, y, w, h, _ = boxes[name]
        ks = sides[(name, side)]
        t = (ks.index(k) + 1) / (len(ks) + 1)
        if side == "top":
            return x + w * t, y
        if side == "bottom":
            return x + w * t, y + h
        if side == "left":
            return x, y + h * t
        return x + w, y + h * t

    labels, taken = [], [(x - 2, y - 2, x + w + 2, y + h + 2) for x, y, w, h, _ in boxes.values()]

    def point(p0, p1, p2, p3, t):
        u = 1 - t
        return tuple(u**3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t**3 * d
                     for a, b, c, d in zip(p0, p1, p2, p3))

    def place(curve, label, same_row, x1, x2, ytop):
        lw, lh = _text_w(label, 10.5) + 12, 17
        if same_row:      # above the gap between the two boxes, inside the row band
            cands = [((x1 + x2) / 2, ytop - 15), ((x1 + x2) / 2, ytop - 15 - lh)]
        else:
            cands = [point(*curve, t) for t in (0.5, 0.38, 0.62, 0.27, 0.73, 0.82, 0.18)]
        for mx, my in cands:
            r = (mx - lw / 2, my - lh / 2, mx + lw / 2, my + lh / 2)
            if not any(r[0] < o[2] and o[0] < r[2] and r[1] < o[3] and o[1] < r[3] for o in taken):
                taken.append(r)
                return mx, my
        mx, my = cands[0]
        taken.append((mx - lw / 2, my - lh / 2, mx + lw / 2, my + lh / 2))
        return mx, my

    for n, (k, e, sa, sb) in enumerate(plan):
        c = n % len(EDGE_COLOURS)
        x1, y1 = anchor(e["a"], sa, k)
        x2, y2 = anchor(e["b"], sb, k)
        if sa in ("top", "bottom"):
            dy = (y2 - y1) * 0.5
            span = abs(where[e["a"]][0] - where[e["b"]][0])
            if span > 1:                         # skipping rows: bow out a little so it does not hide boxes
                dy = (y2 - y1) * 0.35
            curve = ((x1, y1), (x1, y1 + dy), (x2, y2 - dy), (x2, y2))
            same = False
        else:
            dx = (x2 - x1) * 0.5
            curve = ((x1, y1), (x1 + dx, y1), (x2 - dx, y2), (x2, y2))
            same = True
        (a, b), (c1x, c1y), (c2x, c2y), (cx_, cy_) = curve
        d = f"M{a:.1f},{b:.1f} C{c1x:.1f},{c1y:.1f} {c2x:.1f},{c2y:.1f} {cx_:.1f},{cy_:.1f}"
        ends = ""
        if e["op"] in ("->", "<->"):
            ends += f' marker-end="url(#ar{c})"'
        if e["op"] == "<->":
            ends += f' marker-start="url(#ar{c})"'
        out.append(f'<path d="{d}" fill="none" stroke="{EDGE_COLOURS[c]}" stroke-width="1.6" '
                   f'stroke-opacity="0.85"{ends}/>')
        if e["label"]:
            mx, my = place(curve, e["label"], same, x1, x2, min(boxes[e["a"]][1], boxes[e["b"]][1]))
            labels.append((mx, my, e["label"], EDGE_COLOURS[c]))
    # boxes above the lines
    for name, (x, y, w, h, kind) in boxes.items():
        fill, stroke, fg, sub = KINDS.get(kind, KINDS[""])
        out.append(f'<g filter="url(#sh)"><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" rx="10" '
                   f'fill="{fill}" stroke="{stroke}" stroke-width="1.4"/></g>')
        size = 13.0
        while _text_w(name, size) > w - 14 and size > 9:
            size -= 0.5
        shown = name
        while _text_w(shown, size) > w - 14 and len(shown) > 4:
            shown = shown[:-2] + "…"
        cy = y + h / 2 + (-3 if kind else 4.5)
        out.append(f'<text x="{x + w / 2:.1f}" y="{cy:.1f}" text-anchor="middle" font-size="{size}" '
                   f'font-weight="650" fill="{fg}" font-family="JetBrains Mono,SFMono-Regular,Menlo,monospace">'
                   f'<title>{html.escape(name)}</title>{html.escape(shown)}</text>')
        if kind:
            out.append(f'<text x="{x + w / 2:.1f}" y="{y + h / 2 + 13:.1f}" text-anchor="middle" font-size="10.5" '
                       f'font-weight="600" fill="{sub}" letter-spacing="0.04em">{html.escape(kind)}</text>')
    # labels last, on a white pill
    for mx, my, label, colour in labels:
        lw = _text_w(label, 10.5) + 12
        out.append(f'<rect x="{mx - lw / 2:.1f}" y="{my - 9:.1f}" width="{lw:.1f}" height="17" rx="8.5" '
                   f'fill="#ffffff" stroke="{colour}" stroke-opacity="0.45"/>'
                   f'<text x="{mx:.1f}" y="{my + 3.5:.1f}" text-anchor="middle" font-size="10.5" fill="#334155" '
                   f'font-family="JetBrains Mono,SFMono-Regular,Menlo,monospace">{html.escape(label)}</text>')
    out.append("</svg>")
    return "".join(out)


def legend(text):
    """The kinds used, as small chips under the diagram."""
    _, rows, _, _ = parse(text)
    kinds = []
    for row in rows:
        for n in row["nodes"]:
            if n["kind"] and n["kind"] not in kinds:
                kinds.append(n["kind"])
    chips = "".join(
        f"<span style='display:inline-flex;align-items:center;gap:6px;margin:0 14px 0 0;font-size:12px;color:#475569'>"
        f"<span style='width:12px;height:12px;border-radius:3px;background:{KINDS.get(k, KINDS[''])[0]};"
        f"border:1.5px solid {KINDS.get(k, KINDS[''])[1]}'></span>{html.escape(k)}</span>" for k in kinds)
    return f"<div style='margin-top:8px'>{chips}</div>" if chips else ""


def figure(text):
    """The HTML for a ```diagram block: the SVG in a card, the legend, the source on demand.
    Blocks with `group` / `box` lines are drawn as a block diagram (diagram_blocks), others as rows."""
    import diagram_blocks
    if diagram_blocks.is_blocks(text):
        drawing, leg = diagram_blocks.svg(text)
    else:
        drawing, leg = svg(text), legend(text)
    return ("<figure class='vai-diagram' style='margin:14px 0;padding:14px;background:#fff;border:1px solid #e2e8f0;"
            "border-radius:14px;box-shadow:0 1px 2px rgba(15,23,42,.04)'>" + drawing + leg
            + "<details style='margin-top:6px'><summary style='font-size:12px;color:#94a3b8;cursor:pointer'>"
            "Diagram source</summary><pre>" + html.escape(text) + "</pre></details></figure>")


if __name__ == "__main__":
    import sys
    import diagram_blocks
    src = sys.stdin.read()
    sys.stdout.write(diagram_blocks.svg(src)[0] if diagram_blocks.is_blocks(src) else svg(src))
