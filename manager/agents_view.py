"""The agents view: who is working now, and who said what to whom.

Drawn by the manager from the state (`active`, `last_runs`, `events`, open
items), never by an agent, so it is live and exact. Three places:

- `site/agents.html` in the project site, rewritten on every state save and
  reloading itself every few seconds (manager-written, like site/data/facts.js);
- the dashboard's Agents page (`vmanager.py web`, /agents);
- a section of the static vai_dashboard.html.

Pure SVG + a little vanilla JS, no external resources: it works from file://.
"""

import html
import json
import math
import os

import pipeline

# (x, y) of each node on a 1380 x 620 canvas, and the lanes behind them.
POS = {
    "human": (690, 60),
    "al_author": (130, 250), "al_reviewer_1": (70, 400), "al_reviewer_2": (190, 400),
    "vp_author": (340, 250), "vp_reviewer": (340, 400),
    "environment_author": (510, 250), "environment_guide": (510, 400),
    "uvm_agents_author": (630, 250),
    "refmodel_author": (750, 250), "refmodel_reviewer": (750, 400),
    "sequences_author": (870, 250), "sequences_reviewer": (870, 400),
    "coverage_author": (990, 250), "coverage_reviewer": (990, 400),
    "sva_author": (1110, 250), "sva_reviewer": (1110, 400),
    "debug_runner": (1280, 325),
    "supervisor": (520, 555), "manager": (760, 555), "site_author": (1000, 555),
}
LANES = [("AL", 10, 250), ("VP", 265, 150), ("Build", 440, 735), ("Debug & closure", 1200, 170)]
NODE_W, NODE_H = 112, 44

LABEL = {"human": "You", "manager": "Manager", "al_reviewer_1": "AL reviewer 1",
         "al_reviewer_2": "AL reviewer 2", "environment_author": "Environment",
         "environment_guide": "Env guide", "uvm_agents_author": "UVM agents",
         "refmodel_author": "Ref model", "refmodel_reviewer": "Ref model rev.",
         "sequences_author": "Sequences", "sequences_reviewer": "Sequences rev.",
         "coverage_author": "Coverage", "coverage_reviewer": "Coverage rev.",
         "sva_author": "SVA", "sva_reviewer": "SVA reviewer", "debug_runner": "Run & debug",
         "supervisor": "Supervisor", "site_author": "Site", "al_author": "AL author",
         "vp_author": "VP author", "vp_reviewer": "VP reviewer"}

STATUS_COLOR = {"running": "#2563eb", "waiting": "#d97706", "blocked": "#dc2626",
                "failed": "#dc2626", "done": "#16a34a", "idle": "#9ca3af",
                "needs you": "#dc2626", "ok": "#16a34a"}
KIND_COLOR = {"notes": "#d97706", "approve": "#16a34a", "answers": "#2563eb",
              "handoff": "#6366f1", "input": "#94a3b8", "merge": "#9333ea", "confirm": "#9333ea",
              "change_request": "#0891b2", "cr_answer": "#0891b2", "question": "#db2777",
              "answer": "#db2777", "escalation": "#dc2626", "decision": "#dc2626",
              "finding": "#b91c1c", "gate": "#dc2626", "holes": "#ea580c",
              "ownership": "#b91c1c", "rule_change": "#7c3aed", "fact_problem": "#64748b"}

CSS = """
.av{font-family:system-ui,sans-serif;color:#1d2433}
.av svg{width:100%;height:auto;background:#fff;border:1px solid #dde1e7;border-radius:10px}
.av .lane{fill:#f3f5f9}.av .lane-t{font-size:13px;fill:#64748b;font-weight:600}
.av .node rect{fill:#fff;stroke-width:2.5;rx:9}
.av .node text{font-size:12.5px;text-anchor:middle;fill:#1d2433}
.av .node .sub{font-size:10.5px;fill:#64748b}
.av .node{cursor:pointer}.av .node.dim{opacity:.25}.av .edge.dim{opacity:.06}
.av .node.running rect{animation:avpulse 1.2s ease-in-out infinite}
@keyframes avpulse{50%{stroke-width:6;filter:drop-shadow(0 0 6px #2563eb)}}
.av .edge{fill:none;opacity:.55}.av .edge.recent{opacity:1;stroke-dasharray:7 5;
 animation:avflow 1s linear infinite}
@keyframes avflow{to{stroke-dashoffset:-24}}
.av .legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;margin:10px 0}
.av .legend span{display:inline-flex;align-items:center;gap:5px}
.av .dot{width:11px;height:11px;border-radius:50%;display:inline-block}
.av .now{padding:10px 14px;border-radius:8px;background:#eff6ff;border:1px solid #bfdbfe;margin:10px 0}
.av table{border-collapse:collapse;width:100%;font-size:13px;background:#fff}
.av th,.av td{border-bottom:1px solid #e5e7eb;padding:5px 8px;text-align:left;vertical-align:top}
.av th{background:#f3f5f9;position:sticky;top:0}
.av .kind{color:#fff;border-radius:4px;padding:1px 6px;font-size:11.5px;white-space:nowrap}
.av .feed{max-height:460px;overflow:auto;border:1px solid #dde1e7;border-radius:8px}
.av .muted{color:#6b7280}.av button{font:inherit;font-size:12.5px;border:1px solid #cbd5e1;
 background:#fff;border-radius:6px;padding:3px 10px;cursor:pointer}
"""

JS = """
(function(){
  var root=document.currentScript.parentNode, sel=null;
  function apply(){
    root.querySelectorAll('.node').forEach(function(n){
      var on=!sel||n.dataset.role===sel||(sel&&root.querySelector('.edge[data-a="'+sel+'"][data-b="'+n.dataset.role+'"],.edge[data-a="'+n.dataset.role+'"][data-b="'+sel+'"]'));
      n.classList.toggle('dim',!on);});
    root.querySelectorAll('.edge').forEach(function(e){
      e.classList.toggle('dim',!!sel&&e.dataset.a!==sel&&e.dataset.b!==sel);});
    root.querySelectorAll('tr[data-a]').forEach(function(r){
      r.style.display=(!sel||r.dataset.a===sel||r.dataset.b===sel)?'':'none';});
    var f=root.querySelector('.filter');
    if(f)f.textContent=sel?('Showing only: '+sel+'  (click again or Esc to show all)'):'Click an agent to see only its messages.';
    try{if(sel)location.hash='agent='+sel;else history.replaceState(null,'',location.pathname+location.search);}catch(e){}
  }
  root.querySelectorAll('.node').forEach(function(n){n.addEventListener('click',function(){
    sel=(sel===n.dataset.role)?null:n.dataset.role;apply();});});
  document.addEventListener('keydown',function(e){if(e.key==='Escape'){sel=null;apply();}});
  var m=location.hash.match(/agent=([\\w]+)/);if(m){sel=m[1];}apply();
  var r=root.dataset.reload;if(r){setTimeout(function(){location.reload();},parseInt(r,10)*1000);}
})();
"""


def _role_stages():
    out = {}
    for sid, author, _task, reviewers, _two in pipeline.STAGES:
        for r in ([author] if author else []) + reviewers:
            out.setdefault(r, []).append(sid)
    out.setdefault("debug_runner", []).extend(["debug", "closure"])
    return out


def statuses(project, state):
    """role -> (status, detail line)."""
    active = state.d.get("active") or {}
    last = state.d.get("last_runs", {})
    stages = state.d["stages"]
    open_esc = {e["stage"].split(":")[0] for e in state.d["escalations"] if e["status"] == "open"}
    open_cr = {}
    for c in state.d["change_requests"]:
        if c["status"] in ("open", "escalated"):
            open_cr[c["owner_role"]] = open_cr.get(c["owner_role"], 0) + 1
    out = {}
    for role, sts in _role_stages().items():
        lr = last.get(role)
        if active.get("role") == role:
            out[role] = ("running", f"{active['label']} since {active['since'][11:]}")
        elif any(s in open_esc for s in sts):
            out[role] = ("blocked", "stage escalated: waits for you")
        elif lr and not lr["ok"]:
            out[role] = ("failed", f"last run failed: {lr['label']}")
        elif open_cr.get(role):
            out[role] = ("waiting", f"{open_cr[role]} change request(s) to do")
        elif any(stages.get(s, {}).get("status") == "in_progress" for s in sts):
            out[role] = ("waiting", "its stage is in progress")
        elif lr and all(stages.get(s, {}).get("status") == "done" for s in sts):
            out[role] = ("done", f"last: {lr['label']} {lr['t'][11:]}")
        elif lr:
            out[role] = ("done", f"last: {lr['label']} {lr['t'][11:]}")
        else:
            out[role] = ("idle", "not run yet")
    for role in ("supervisor", "site_author"):
        lr = last.get(role)
        if active.get("role") == role:
            out[role] = ("running", f"{active['label']}")
        elif lr:
            out[role] = ("done" if lr["ok"] else "failed", f"last: {lr['label']} {lr['t'][11:]}")
        else:
            out[role] = ("idle", "not run yet")
    waits = len(state.blockers())
    out["human"] = ("needs you", f"{waits} item(s) wait for you") if waits else ("ok", "nothing waits for you")
    out["manager"] = ("running" if active else "ok",
                      f"{state.d['runs']} runs · ${state.d['cost_usd']:.2f}")
    return out


def _edges(events):
    agg = {}
    n = len(events)
    for i, e in enumerate(events):
        a, b = e["from"], e["to"]
        if a not in POS or b not in POS or a == b:
            continue
        g = agg.setdefault((a, b), {"count": 0, "kinds": {}, "last": None, "recent": False})
        g["count"] += int(e.get("count") or 1)
        g["kinds"][e["kind"]] = g["kinds"].get(e["kind"], 0) + 1
        g["last"] = e
        if i >= n - 6:
            g["recent"] = True
    return agg


def _edge_path(a, b, both):
    (x1, y1), (x2, y2) = POS[a], POS[b]
    dx, dy = x2 - x1, y2 - y1
    d = math.hypot(dx, dy) or 1
    # stop at the node border
    sx, sy = x1 + dx / d * 30, y1 + dy / d * 26
    ex, ey = x2 - dx / d * 34, y2 - dy / d * 30
    bend = 0.18 if both else 0.08
    mx, my = (sx + ex) / 2 - dy * bend, (sy + ey) / 2 + dx * bend
    return f"M{sx:.0f},{sy:.0f} Q{mx:.0f},{my:.0f} {ex:.0f},{ey:.0f}"


def svg(project, state):
    st = statuses(project, state)
    agg = _edges(state.d.get("events", []))
    parts = ['<svg viewBox="0 0 1380 620" xmlns="http://www.w3.org/2000/svg">',
             "<defs>"]
    for k, c in list(KIND_COLOR.items()) + [("default", "#64748b")]:
        parts.append(f'<marker id="av-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
                     f'markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" '
                     f'fill="{c}"/></marker>')
    parts.append("</defs>")
    for name, x, w in LANES:
        parts.append(f'<rect class="lane" x="{x}" y="160" width="{w}" height="310" rx="12"/>'
                     f'<text class="lane-t" x="{x + 12}" y="182">{name}</text>')
    for (a, b), g in sorted(agg.items(), key=lambda kv: kv[1]["recent"]):
        kind = max(g["kinds"], key=g["kinds"].get)
        color = KIND_COLOR.get(kind, "#64748b")
        width = 1.5 + min(6, math.log2(1 + g["count"]))
        last = g["last"]
        tip = (f"{LABEL.get(a, a)} → {LABEL.get(b, b)}: {g['count']} message(s) "
               f"({', '.join(f'{k} {v}' for k, v in g['kinds'].items())})\n"
               f"last {last['t']}: [{last['kind']}] {last['text']}")
        parts.append(f'<path class="edge{" recent" if g["recent"] else ""}" data-a="{a}" data-b="{b}" '
                     f'd="{_edge_path(a, b, (b, a) in agg)}" stroke="{color}" stroke-width="{width:.1f}" '
                     f'marker-end="url(#av-{kind if kind in KIND_COLOR else "default"})">'
                     f"<title>{html.escape(tip)}</title></path>")
    for role, (x, y) in POS.items():
        status, detail = st.get(role, ("idle", ""))
        color = STATUS_COLOR.get(status, "#9ca3af")
        label = LABEL.get(role, role)
        parts.append(
            f'<g class="node {status.replace(" ", "-")}" data-role="{role}">'
            f'<title>{html.escape(f"{label} ({role}) — {status}: {detail}")}</title>'
            f'<rect x="{x - NODE_W / 2}" y="{y - NODE_H / 2}" width="{NODE_W}" height="{NODE_H}" '
            f'stroke="{color}"/>'
            f'<circle cx="{x - NODE_W / 2 + 11}" cy="{y - 8}" r="5" fill="{color}"/>'
            f'<text x="{x + 5}" y="{y - 3}">{html.escape(label)}</text>'
            f'<text class="sub" x="{x}" y="{y + 13}">{html.escape(status)}</text></g>')
    parts.append("</svg>")
    return "".join(parts)


def fragment(project, state, reload_s=None, limit=150):
    st = statuses(project, state)
    active = state.d.get("active")
    if active:
        now = (f"<div class='now'><b>Working now:</b> {html.escape(LABEL.get(active['role'], active['role']))} "
               f"— <code>{html.escape(active['label'])}</code> since {active['since']}"
               + (f" (attempt {active['attempt']})" if active.get("attempt", 1) > 1 else "") + "</div>")
    else:
        waits = st["human"][0] == "needs you"
        now = ("<div class='now'>" + ("<b>Stopped: waiting for you.</b> " + html.escape(st['human'][1])
                                      if waits else "No agent is running.") + "</div>")
    legend = "".join(f"<span><i class='dot' style='background:{c}'></i>{k}</span>"
                     for k, c in STATUS_COLOR.items() if k not in ("ok",))
    kinds = "".join(f"<span><i class='dot' style='background:{c};border-radius:2px'></i>{k}</span>"
                    for k, c in KIND_COLOR.items())
    rows = ""
    for e in reversed(state.d.get("events", [])[-limit:]):
        c = KIND_COLOR.get(e["kind"], "#64748b")
        rows += (f"<tr data-a='{html.escape(e['from'])}' data-b='{html.escape(e['to'])}'>"
                 f"<td class='muted'>{e['t'][5:]}</td>"
                 f"<td><b>{html.escape(LABEL.get(e['from'], e['from']))}</b> → "
                 f"{html.escape(LABEL.get(e['to'], e['to']))}</td>"
                 f"<td><span class='kind' style='background:{c}'>{html.escape(e['kind'])}</span></td>"
                 f"<td>{html.escape(e['text'])}</td><td class='muted'>{html.escape(e.get('stage') or '')}</td></tr>")
    table = ("<div class='feed'><table><tr><th>When</th><th>From → to</th><th>Kind</th><th>Message</th>"
             f"<th>Stage</th></tr>{rows or '<tr><td colspan=5 class=muted>No messages yet.</td></tr>'}"
             "</table></div>")
    reload_attr = f" data-reload='{reload_s}'" if reload_s else ""
    return (f"<div class='av'{reload_attr}><style>{CSS}</style>{now}"
            f"<div class='legend'><b>Agent:</b>{legend}</div>{svg(project, state)}"
            f"<div class='legend'><b>Message:</b>{kinds}</div>"
            "<p class='muted filter'></p>"
            "<p class='muted'>Arrow thickness = number of messages; moving arrows = the latest ones. "
            "Hover an arrow or an agent for details.</p>"
            f"<h3>Messages</h3>{table}<script>{JS}</script></div>")


SITE_PAGE = "site/agents.html"


def write_site_page(project, state):
    """site/agents.html: a full page in the project site, rewritten by the manager."""
    path = project.path(*SITE_PAGE.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    nav = ("<a href='index.html'>← project site</a>" if os.path.exists(project.path("site", "index.html"))
           else "")
    body = (f"<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{html.escape(project.block)} — agents</title>"
            "<style>body{margin:0;background:#f6f7f9;font-family:system-ui,sans-serif}"
            "header{background:#1f4e78;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}"
            "header a{color:#fff}main{max-width:1400px;margin:0 auto;padding:16px 24px}</style></head>"
            f"<body><header><b>{html.escape(project.block)} verification — agents</b>{nav}"
            f"<span style='opacity:.7'>updated live by the manager</span></header><main>"
            f"{fragment(project, state, reload_s=project.rule('site').get('agents_refresh_s', 5))}"
            "</main></body></html>")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(body)
    os.replace(tmp, path)


def summary_json(project, state):
    """Statuses for facts.js, so the site's own pages can show them too."""
    return {role: {"status": s, "detail": d} for role, (s, d) in statuses(project, state).items()}
