"""Review dashboard: progress, AL/VP, review history, and the human actions.

    vmanager.py web [--host 127.0.0.1] [--port 8765]

Standard library only. It reads the same state the manager writes and calls the
same commands as the CLI (approve, reject, answer, resolve, rule-change, rules
confirm), so the browser and the terminal are interchangeable. It binds to
localhost by default: reach it through your VNC session or an SSH tunnel.
"""

import html
import json
import os
import re
import secrets
import types
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pipeline
from config import Project
from state import State

TOKEN = secrets.token_hex(16)

CSS = """
body{font-family:system-ui,sans-serif;margin:0;color:#1d2433;background:#f6f7f9}
header{background:#1f4e78;color:#fff;padding:12px 24px;display:flex;gap:24px;align-items:center}
header a{color:#fff;text-decoration:none;opacity:.85}header a:hover{opacity:1}
main{max-width:1200px;margin:0 auto;padding:20px 24px}
h1{font-size:20px;margin:0 16px 0 0}h2{font-size:18px;margin-top:28px}
.card{background:#fff;border:1px solid #dde1e7;border-radius:8px;padding:16px;margin:12px 0}
table{border-collapse:collapse;width:100%;font-size:14px;background:#fff}
th,td{border:1px solid #dde1e7;padding:6px 8px;text-align:left;vertical-align:top}
th{background:#eef2f7}
.s-done{color:#1a7f37;font-weight:600}.s-in_progress{color:#9a6700;font-weight:600}
.s-pending{color:#6b7280}.wait{border-left:4px solid #cf222e}
textarea,input[type=text]{width:100%;box-sizing:border-box;font:inherit;padding:6px}
button{background:#1f4e78;color:#fff;border:0;border-radius:6px;padding:6px 14px;cursor:pointer;margin-top:6px}
button.secondary{background:#6b7280}
pre,code{background:#f0f2f5;border-radius:4px}pre{padding:10px;overflow:auto}
.muted{color:#6b7280;font-size:13px}.sev-blocker{color:#cf222e;font-weight:600}.sev-major{color:#9a6700}
"""


# ---------------------------------------------------------------------------
# Minimal markdown: headings, tables, lists, code blocks, inline code/bold.
# ---------------------------------------------------------------------------
def _inline(text):
    t = html.escape(text)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    return t


def _slug(text, used):
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"
    slug, n = base, 2
    while slug in used:
        slug, n = f"{base}-{n}", n + 1
    used.add(slug)
    return slug


def markdown(md, anchors=False):
    out, lines, i, used = [], md.splitlines(), 0, set()
    while i < len(lines):
        line = lines[i]
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            out.append("<pre>" + html.escape("\n".join(block)) + "</pre>")
        elif re.match(r"#{1,6} ", line):
            level = len(line.split(" ")[0])
            text = line[level + 1:]
            ident = f' id="{_slug(text, used)}"' if anchors else ""
            out.append(f"<h{level + 1}{ident}>{_inline(text)}</h{level + 1}>")
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                    rows.append(cells)
                i += 1
            i -= 1
            if rows:
                head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
                body = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>"
                               for r in rows[1:])
                out.append(f"<table><tr>{head}</tr>{body}</table>")
        elif re.match(r"\s*([-*]|\d+\.) ", line):
            items = []
            while i < len(lines) and re.match(r"\s*([-*]|\d+\.) ", lines[i]):
                items.append(re.sub(r"\s*([-*]|\d+\.) ", "", lines[i], count=1))
                i += 1
            i -= 1
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
        elif line.strip():
            out.append(f"<p>{_inline(line)}</p>")
        i += 1
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
LIVE_NAV = (("/", "Progress"), ("/doc?name=spec", "Spec"), ("/doc?name=al", "AL"), ("/doc?name=vp", "VP"),
            ("/reviews", "Reviews"), ("/doc?name=spec_questions", "Questions"),
            ("/doc?name=decisions", "Decisions"), ("/agents", "Agents"), ("/supervision", "Supervisor"),
            ("/rules", "Rules"), ("/runs", "Agent runs"), ("/site/index.html", "Project site"))


def page(title, body, nav_items=LIVE_NAV, refresh=None):
    nav = "".join(f'<a href="{h}">{t}</a>' for h, t in nav_items)
    meta = f"<meta http-equiv='refresh' content='{refresh}'>" if refresh else ""
    return (f"<!doctype html><html><head><meta charset='utf-8'>{meta}"
            f"<title>{html.escape(title)}</title>"
            f"<style>{CSS}</style></head><body><header><h1>verification_ai</h1>{nav}</header>"
            f"<main>{body}</main></body></html>")


def _main(full_page):
    return full_page.split("<main>", 1)[1].rsplit("</main>", 1)[0]


def form(action, fields, button, secondary=False):
    inner = f'<input type="hidden" name="token" value="{TOKEN}">'
    for name, kind, label in fields:
        if kind == "hidden":
            inner += f'<input type="hidden" name="{name}" value="{html.escape(label)}">'
        elif kind == "textarea":
            inner += f'<label class="muted">{label}</label><textarea name="{name}" rows="3" required></textarea>'
        else:
            inner += f'<label class="muted">{label}</label><input type="text" name="{name}">'
    cls = ' class="secondary"' if secondary else ""
    return f'<form method="post" action="{action}">{inner}<button{cls}>{button}</button></form>'


def progress_page(project, state, static=False):
    rows = ""
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {"status": "pending"})
        detail = f"round {st['round']}" if "round" in st else \
                 f"iteration {st['iteration']}" if "iteration" in st else ""
        if sid == "closure" and st.get("coverage") is not None:
            detail += f" — coverage {st['coverage']}%"
        gate = state.d["gates"].get(sid) or ""
        rows += (f"<tr><td>{sid}</td><td class='s-{st['status']}'>{st['status']}</td>"
                 f"<td>{detail}</td><td>{gate}</td></tr>")
    body = (f"<p class='muted'>{html.escape(project.root)} — block <b>{project.block}</b> — "
            f"{state.d['runs']} agent runs — ${state.d['cost_usd']:.2f}</p>"
            f"<h2>Waiting for you</h2>{waiting(project, state, static)}"
            f"<h2>Stages</h2><table><tr><th>Stage</th><th>Status</th><th>Detail</th>"
            f"<th>Gate</th></tr>{rows}</table>")
    return page("Progress", body)


def waiting(project, state, static=False):
    if static:
        items = state.blockers()
        if state.d.get("rules_confirmed") != project.rules_fingerprint():
            items.insert(0, "rules not confirmed: vmanager.py rules list / rules confirm")
        if not items:
            return "<p class='muted'>Nothing waits for you.</p>"
        return "".join(f"<div class='card wait'><pre>{html.escape(b)}</pre></div>" for b in items)
    cards = []
    if state.d.get("rules_confirmed") != project.rules_fingerprint():
        cards.append("<div class='card wait'><b>Rules not confirmed.</b> "
                     "<a href='/rules'>Review the rules</a> first.</div>")
    for gate, status in state.d["gates"].items():
        if status == "pending":
            doc = {"spec": "/doc?name=spec", "al": "/doc?name=al",
                   "vp": "/doc?name=vp"}.get(gate, "/reviews")
            cards.append(
                f"<div class='card wait'><b>Sign-off: {gate}</b> — <a href='{doc}'>read it</a>, "
                f"<a href='/reviews#{gate}'>see its reviews</a>."
                + form("/approve", [("gate", "hidden", gate)], "Approve")
                + form("/reject", [("gate", "hidden", gate),
                                   ("comments", "textarea", "What must change (sent to the author)")],
                       "Reject with comments", secondary=True) + "</div>")
    for q in state.d["questions"]:
        if q["answer"] is None:
            cards.append(question_card(q))
    for e in state.d["escalations"]:
        if e["status"] == "open":
            cards.append(
                f"<div class='card wait'><b>{e['id']} escalation</b> in {e['stage']}: "
                f"{_inline(e['what'])}<pre>{html.escape(json.dumps(e['details'], indent=2)[:6000])}</pre>"
                + form("/resolve", [("id", "hidden", e["id"]), ("text", "textarea", "Decision")],
                       "Resolve") + "</div>")
    for rc in state.d["rule_changes"]:
        if rc["status"] == "pending":
            cards.append(
                f"<div class='card wait'><b>{rc['id']} rule change</b> proposed by {rc['from_role']} "
                f"on <code>{rc['rule_id']}</code>: {_inline(rc['proposed_change'])}<br>"
                f"<span class='muted'>Reason: {_inline(rc['reason'])}</span><br>"
                f"Change the rule on the <a href='/rules'>Rules</a> page or CLI if you agree, then:"
                + form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "applied"),
                                        ("note", "text", "Note")], "Mark applied")
                + form("/rule-change", [("id", "hidden", rc["id"]), ("verdict", "hidden", "rejected"),
                                        ("note", "text", "Why not")], "Reject", secondary=True)
                + "</div>")
    return "".join(cards) or "<p class='muted'>Nothing waits for you.</p>"


def question_card(q):
    """A question with its context; options as choices, the recommendation preselected."""
    tag = q.get("severity") or ("blocking" if q["blocking"] else "open")
    tag = f"{tag.upper()}{' · waits for you' if q['blocking'] else ''}"
    head = (f"<div class='card{' wait' if q['blocking'] else ''}'><b>{q['id']}</b> "
            f"<span class='sev-{'blocker' if q['blocking'] else 'major'}'>{tag}</span> "
            f"<span class='muted'>from {q['from_role']}"
            + (f" · {html.escape(q['category'].replace('_', ' '))}" if q.get("category") else "")
            + f"</span><p style='font-size:15px;margin:8px 0'><b>{_inline(q['question'])}</b></p>")
    ctx = f"<p class='muted'>Where: {_inline(q.get('where') or q['spec_ref'])}"
    if q.get("issue"):
        ctx += f"<br>Gap: {_inline(q['issue'])}"
    if q.get("why"):
        ctx += f"<br>Why it matters: {_inline(q['why'])}"
    ctx += "</p>"
    options = q.get("options") or []
    inner = (f'<input type="hidden" name="token" value="{TOKEN}">'
             f'<input type="hidden" name="id" value="{html.escape(q["id"])}">')
    if options:
        for i, o in enumerate(options, 1):
            rec = q.get("recommended", "")
            checked = " checked" if rec and (o == rec or rec.startswith(o) or o in rec) else ""
            star = " <span class='muted'>(recommended)</span>" if checked else ""
            inner += (f"<label style='display:block;margin:4px 0'><input type='radio' name='choice' "
                      f"value='{i}'{checked}> {_inline(o)}{star}</label>")
        if q.get("recommended") and not any(o == q["recommended"] or q["recommended"].startswith(o)
                                            or o in q["recommended"] for o in options):
            inner += (f"<label style='display:block;margin:4px 0'><input type='radio' name='choice' "
                      f"value='recommended' checked> {_inline(q['recommended'])} "
                      f"<span class='muted'>(recommended)</span></label>")
        inner += ("<label class='muted'>Or your own answer / extra detail (optional)</label>"
                  "<textarea name='text' rows='2'></textarea>")
    else:
        if q.get("assumption"):
            ctx += f"<p class='muted'>Working assumption: {_inline(q['assumption'])}</p>"
        inner += "<label class='muted'>Answer</label><textarea name='text' rows='3' required></textarea>"
    return head + ctx + f'<form method="post" action="/answer">{inner}<button>Answer</button></form></div>'


def doc_page(project, name):
    paths = {"spec": project.derived_spec_file(), "al": project.al_file(), "vp": project.vp_file(),
             "spec_questions": project.path("docs", "spec_questions.md"),
             "spec_answers": project.path("docs", "spec_answers.md"),
             "decisions": project.path("docs", "decisions.md")}
    path = paths.get(name)
    if not path or not os.path.exists(path):
        return page(name, f"<p class='muted'>{html.escape(name)} does not exist yet.</p>")
    with open(path) as f:
        return page(name, f"<p class='muted'>{html.escape(path)}</p><div class='card'>"
                          f"{markdown(f.read())}</div>")


def reviews_page(state):
    body = ""
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {})
        hist = st.get("history", [])
        if not hist:
            continue
        body += f"<h2 id='{sid}'>{sid}</h2>"
        for h in hist:
            resp = {r["id"]: r for r in h.get("responses", [])}
            rows = ""
            for n in h["notes"]:
                r = resp.get(n["id"], {})
                rows += (f"<tr><td>{n['id']}</td><td class='sev-{n['severity']}'>{n['severity']}</td>"
                         f"<td>{_inline(n['location'])}</td><td>{_inline(n['issue'])}<br>"
                         f"<span class='muted'>{_inline(n['suggestion'])}</span></td>"
                         f"<td>{_inline(n['spec_ref'])}</td>"
                         f"<td><b>{r.get('action', '—')}</b> {_inline(r.get('detail', ''))}</td></tr>")
            body += (f"<div class='card'><b>Round {h['round']}</b><table><tr><th>Note</th><th>Sev</th>"
                     f"<th>Where</th><th>Issue</th><th>Spec</th><th>Author's answer</th></tr>"
                     f"{rows}</table></div>")
    return page("Reviews", body or "<p class='muted'>No review rounds yet.</p>")


def _agents_section(project, state):
    import agents_view
    return agents_view.fragment(project, state, limit=60)


def supervision_page(state):
    recs = state.d.get("supervision", [])
    if not recs:
        return page("Supervisor", "<p class='muted'>The supervisor has found nothing so far.</p>")
    body = ""
    for r in reversed(recs):
        rows = ""
        for f in r["findings"]:
            sev = "dismissed" if "dismissed" in f else f["severity"]
            note = f.get("dismissed") or f.get("reason", "")
            rows += (f"<tr><td class='sev-{sev}'>{sev}</td><td>{_inline(f['what'])}</td>"
                     f"<td><pre>{html.escape(f.get('evidence', '')[:1500])}</pre></td>"
                     f"<td>{f.get('source', '')}</td><td>{_inline(note)}</td></tr>")
        stop = " — <b class='sev-blocker'>stopped the run</b>" if r["stopped"] else ""
        body += (f"<div class='card{' wait' if r['stopped'] else ''}'><b>{r['id']}</b> {r['time']} — "
                 f"{r['role']} <code>{html.escape(r['step'])}</code>{stop}"
                 f"<p class='muted'>{_inline(r.get('review', ''))}</p><table><tr><th>Severity</th>"
                 f"<th>What</th><th>Evidence</th><th>Found by</th><th>Supervisor</th></tr>{rows}"
                 f"</table></div>")
    return page("Supervisor", body)


def rules_page(project, state):
    ok = state.d.get("rules_confirmed") == project.rules_fingerprint()
    body = (f"<p>Confirmed: <b>{'yes' if ok else 'NO'}</b>. Change rules with "
            f"<code>vmanager.py rules set/edit/enable/disable</code>; the run asks again after "
            f"any change.</p>" + ("" if ok else form("/rules-confirm", [], "Confirm these rules")))
    for rid, r in project.cfg["rules"].items():
        settings = {k: v for k, v in r.items() if k not in ("enabled", "kind", "about", "file")}
        text = ""
        if "prompt" in r.get("kind", ""):
            text = markdown(project.rule_text(rid))
        body += (f"<div class='card'><b>{rid}</b> — {'ON' if r.get('enabled') else 'off'} — "
                 f"{_inline(r.get('about', ''))}<pre>{html.escape(json.dumps(settings, indent=2))}"
                 f"</pre>{text}</div>")
    return page("Rules", body)


def runs_page(project):
    logdir = project.path(".vai", "logs")
    rows = ""
    if os.path.isdir(logdir):
        for name in sorted(os.listdir(logdir), reverse=True)[:200]:
            try:
                with open(os.path.join(logdir, name)) as f:
                    d = json.load(f)
            except (OSError, ValueError):
                continue
            res = d.get("result", {})
            summary = (res.get("structured_output") or {}).get("summary", res.get("subtype", ""))
            rows += (f"<tr><td>{name[:15]}</td><td>{d.get('role')}</td><td>{d.get('label')}</td>"
                     f"<td>${float(res.get('total_cost_usd') or 0):.3f}</td>"
                     f"<td>{len(d.get('violations', []))}</td><td>{_inline(str(summary))}</td></tr>")
    return page("Agent runs", "<table><tr><th>When</th><th>Role</th><th>Step</th><th>Cost</th>"
                              "<th>Ownership violations</th><th>Summary</th></tr>" + rows + "</table>")


# ---------------------------------------------------------------------------
# Static dashboard: one self-refreshing file per project, rewritten on every save
# ---------------------------------------------------------------------------
def write_static(project, state):
    cfg = project.rule("dashboard")
    if not cfg.get("enabled", True):
        return
    sections = [
        ("progress", "Progress", _main(progress_page(project, state, static=True))),
        ("spec", "Spec", _main(doc_page(project, "spec"))),
        ("al", "AL", _main(doc_page(project, "al"))),
        ("vp", "VP", _main(doc_page(project, "vp"))),
        ("reviews", "Reviews", _main(reviews_page(state))),
        ("questions", "Questions", _main(doc_page(project, "spec_questions"))),
        ("decisions", "Decisions", _main(doc_page(project, "decisions"))),
        ("agents", "Agents", _agents_section(project, state)),
        ("supervision", "Supervisor", _main(supervision_page(state))),
        ("runs", "Agent runs", _main(runs_page(project))),
    ]
    body = "".join(f"<section id='{sid}'><h2>{title}</h2>{content}</section>"
                   for sid, title, content in sections)
    site_link = ("<p><a href='site/index.html'><b>Open the project site</b></a> — spec, AL, VP "
                 "and coverage per AL ID.</p>" if os.path.exists(project.path("site", "index.html"))
                 else "")
    live = site_link + (f"<p class='muted'>Read-only view, refreshed every {cfg.get('refresh_s', 30)} s. "
            f"To act from the browser: <code>vmanager.py web</code> (or <code>run --web</code>), "
            f"port {cfg.get('port', 8765)}.</p>")
    out = page(f"{project.block} verification", live + body,
               nav_items=[(f"#{sid}", t) for sid, t, _ in sections],
               refresh=cfg.get("refresh_s", 30))
    path = project.path(cfg.get("static_file", "vai_dashboard.html"))
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(out)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# Server
# ---------------------------------------------------------------------------
def make_handler(project_root, commands):
    class Handler(BaseHTTPRequestHandler):
        def _load(self):
            project = Project(project_root)
            return project, State(project)

        def _send(self, body, status=200):
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _static(self, project, rel):
            base = os.path.realpath(project.path("site"))
            full = os.path.realpath(os.path.join(base, urllib.parse.unquote(rel)))
            if not full.startswith(base + os.sep) or not os.path.isfile(full):
                self._send(page("Not found", "<p>The site has no such page yet: "
                                "<code>vmanager.py site</code> builds it.</p>"), 404)
                return
            types_ = {".html": "text/html; charset=utf-8", ".css": "text/css",
                      ".js": "application/javascript", ".svg": "image/svg+xml",
                      ".png": "image/png", ".json": "application/json"}
            with open(full, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", types_.get(os.path.splitext(full)[1], "application/octet-stream"))
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(url.query)
            project, state = self._load()
            if url.path == "/":
                self._send(progress_page(project, state))
            elif url.path == "/doc":
                self._send(doc_page(project, q.get("name", [""])[0]))
            elif url.path == "/reviews":
                self._send(reviews_page(state))
            elif url.path == "/rules":
                self._send(rules_page(project, state))
            elif url.path == "/runs":
                self._send(runs_page(project))
            elif url.path == "/agents":
                import agents_view
                self._send(page("Agents", agents_view.fragment(project, state, reload_s=5)))
            elif url.path == "/supervision":
                self._send(supervision_page(state))
            elif url.path.startswith("/site/"):
                self._static(project, url.path[len("/site/"):] or "index.html")
            else:
                self._send(page("Not found", "<p>Not found.</p>"), 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            fields = {k: v[0] for k, v in urllib.parse.parse_qs(
                self.rfile.read(length).decode()).items()}
            if fields.get("token") != TOKEN:
                self._send(page("Refused", "<p>Stale form: reload the page.</p>"), 403)
                return
            project, state = self._load()
            action = self.path.lstrip("/")
            fields.setdefault("text", "")
            args = types.SimpleNamespace(**fields)
            if action == "rules-confirm":
                args = types.SimpleNamespace(action="confirm", args=[])
                commands["rules"](project, state, args)
            elif action in commands:
                commands[action](project, state, args)
            else:
                self._send(page("Not found", "<p>Unknown action.</p>"), 404)
                return
            self.send_response(303)
            self.send_header("Location", "/")
            self.end_headers()

    return Handler


def serve(project_root, host, port, commands, background=False):
    server = ThreadingHTTPServer((host, port), make_handler(project_root, commands))
    print(f"dashboard on http://{host}:{port}/" + ("" if background else "  (Ctrl-C to stop)"))
    if background:
        import threading
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
