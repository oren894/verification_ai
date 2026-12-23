"""Persistent run state (`.vai/state.json`): stages, open items, spend.

Everything the manager decides is written here before it moves on, so a run
can be stopped at any point (gate, question, crash) and resumed with `run`.
"""

import json
import os


class State:
    def __init__(self, project):
        self.project = project
        self.path = project.vai_dir("state.json")
        if os.path.exists(self.path):
            with open(self.path) as f:
                self.d = json.load(f)
        else:
            self.d = {}
        for key, default in (("stages", {}), ("gates", {}), ("questions", []),
                             ("change_requests", []), ("rule_changes", []),
                             ("escalations", []), ("cost_usd", 0.0), ("runs", 0),
                             ("rules_confirmed", None), ("events", []), ("active", None),
                             ("bugs", [])):
            self.d.setdefault(key, default)

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.d, f, indent=2)
        os.replace(tmp, self.path)
        self.write_pages()

    def write_pages(self):
        """The progress page and the site's live data (never the state file itself)."""
        try:
            import web
            web.write_static(self.project, self)
        except Exception as e:  # the page must never stop a run
            print(f"     (dashboard not updated: {e})")
        try:  # keep the site's status current between site-author runs
            if self.project.rule_on("site"):
                import agents_view
                agents_view.write_site_page(self.project, self)
                if os.path.exists(self.project.path("site", "index.html")):
                    import sitefacts
                    sitefacts.write_facts_js(self.project, state=self)
        except Exception as e:
            print(f"     (site not updated: {e})")

    # ---- communication between agents (for the agents view) -----------------
    MAX_EVENTS = 1000

    def add_event(self, frm, to, kind, text, stage=None, ref=None, count=1, save=False):
        """One message: frm -> to (role names, 'human' or 'manager')."""
        import time
        self.d["events"].append({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "from": frm, "to": to,
                                 "kind": kind, "text": str(text)[:300], "stage": stage,
                                 "ref": ref, "count": count})
        del self.d["events"][:-self.MAX_EVENTS]
        if save:
            self.save()

    def stage(self, stage_id):
        return self.d["stages"].setdefault(stage_id, {"status": "pending"})

    def _next_id(self, key, prefix):
        return f"{prefix}{len(self.d[key]) + 1}"

    # ---- items agents raise -------------------------------------------------
    def add_question(self, from_role, q):
        item = dict(q, id=self._next_id("questions", "Q"), from_role=from_role, answer=None)
        self.d["questions"].append(item)
        return item

    def add_change_request(self, from_role, cr):
        item = dict(cr, id=self._next_id("change_requests", "CR"), from_role=from_role,
                    status="open", detail="")
        self.d["change_requests"].append(item)
        return item

    def add_rule_change(self, from_role, rc):
        item = dict(rc, id=self._next_id("rule_changes", "RC"), from_role=from_role,
                    status="pending", decision="")
        self.d["rule_changes"].append(item)
        return item

    def add_escalation(self, stage, what, details):
        item = {"id": self._next_id("escalations", "E"), "stage": stage, "what": what,
                "details": details, "status": "open", "decision": ""}
        self.d["escalations"].append(item)
        return item

    def find(self, key, item_id):
        for item in self.d[key]:
            if item["id"].lower() == item_id.lower():
                return item
        raise SystemExit(f"No {item_id} in {key}")

    # ---- what stops the run -------------------------------------------------
    def rule_change_text(self, rc):
        """A pending, explained rule change for the CLI."""
        c = rc["clear"]
        st = c.get("setting")
        return (f"{rc['id']} {c.get('title') or 'rule change'} (asked by {rc['from_role']}): "
                   f"{c.get('plain_question')}"
                   + "".join(f"\n        {i}. {o['text']} — {o['meaning']}"
                             + ("   <- recommended" if c.get("recommended_option") == i else "")
                             for i, o in enumerate(c.get("options") or [], 1))
                   + f"\n      what yes takes: {c.get('how_to_apply') or '-'}"
                   + (f"\n      yes: vmanager.py rule-change {rc['id']} apply   "
                      f"(sets {st['rule_id']}.{st['key']} = {st['value']})" if st else
                      f"\n      yes, once done: vmanager.py rule-change {rc['id']} applied")
                   + f"\n      no:  vmanager.py rule-change {rc['id']} rejected \"why\"")

    def blockers(self):
        out = []
        for q in self.d["questions"]:
            if q["blocking"] and q["answer"] is None:
                opts = "".join(f"\n        {i}. {o}" for i, o in enumerate(q.get("options") or [], 1))
                rec = (f"\n        recommended: {q['recommended']}  (answer {q['id']} ok)"
                       if q.get("recommended") else "")
                out.append(f"{q['id']} blocking spec question from {q['from_role']}: {q['question']}"
                           f"{opts}{rec}"
                           f"\n      answer with: vmanager.py answer {q['id']} \"...\" (or an option number)")
        for rc in self.d["rule_changes"]:
            if rc.get("deferred"):
                continue      # autonomy: decided at the next sign-off, the run goes on
            if rc["status"] == "pending" and rc.get("clear"):
                out.append(self.rule_change_text(rc))
            elif rc["status"] == "pending":
                out.append(f"{rc['id']} rule change proposed by {rc['from_role']} on rule "
                           f"'{rc['rule_id']}': {rc['proposed_change']} (reason: {rc['reason']})"
                           f"\n      change it with `vmanager.py rules ...` if you agree, then: "
                           f"vmanager.py rule-change {rc['id']} applied|rejected \"note\"")
        for b in self.d["bugs"]:
            if b["status"] == "suspected" and b.get("blocking"):
                out.append(f"{b['id']} suspected RTL bug: {b['title']}  (report {b.get('report', '')})"
                           f"\n      decide with: vmanager.py bug {b['id']} confirm | reject \"why\"")
        for e in self.d["escalations"]:
            if e["status"] == "open" and e.get("clear"):
                c = e["clear"]
                out.append(f"{e['id']} escalation in {e['stage']}: {c.get('plain_question') or e['what']}"
                           + "".join(f"\n        {i}. {o['text']} — {o['meaning']}"
                                     + ("   <- recommended" if c.get("recommended_option") == i else "")
                                     for i, o in enumerate(c.get("options") or [], 1))
                           + f"\n      decide with: vmanager.py resolve {e['id']} <option number | \"decision\">")
            elif e["status"] == "open":
                out.append(f"{e['id']} escalation in stage {e['stage']}: {e['what']}"
                           f"\n      details: .vai/escalations/{e['id']}.md"
                           f"\n      decide with: vmanager.py resolve {e['id']} \"decision\"")
        for gate, status in self.d["gates"].items():
            if status == "pending":
                out.append(f"gate '{gate}' waits for sign-off"
                           f"\n      vmanager.py approve {gate}   or   vmanager.py reject {gate} \"comments\"")
        return out
