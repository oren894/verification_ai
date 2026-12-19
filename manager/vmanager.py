#!/usr/bin/env python3
"""vmanager — the manager agent of the verification team.

    vmanager.py init <project_dir> --block ctrl --specs "specs/*" ...
    vmanager.py rules [list|show ID|set ID key=value|enable ID|disable ID|edit ID|confirm]
    vmanager.py run [--stage ID] [--until ID]
    vmanager.py status
    vmanager.py approve GATE | reject GATE "comments"
    vmanager.py answer Qn "answer"
    vmanager.py resolve En "decision"
    vmanager.py rule-change RCn applied|rejected "note"
    vmanager.py web [--host 127.0.0.1] [--port 8765]     # review dashboard
    vmanager.py site [--facts-only]                      # rebuild the project site now
    vmanager.py supervision                              # what the supervisor found

All commands take --project DIR (default: current directory).
"""

import argparse
import copy
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pipeline                                   # noqa: E402
from config import (CONFIG_NAME, DEFAULT_CONFIG, PROMPT_RULES, VAI_HOME,  # noqa: E402
                    Project)
from state import State                           # noqa: E402


# ---------------------------------------------------------------------------
# Rules: checked, asked, changeable
# ---------------------------------------------------------------------------
def ensure_rules_confirmed(project, state, interactive):
    fp = project.rules_fingerprint()
    if state.d.get("rules_confirmed") == fp:
        return True
    print("The rules have not been confirmed, or changed since they were confirmed:\n")
    print(project.rules_summary())
    print("\nShow a rule's full text with `vmanager.py rules show ID`; change it with "
          "`rules set`, `rules edit`, `rules enable/disable`.")
    if interactive and sys.stdin.isatty():
        reply = input("\nConfirm these rules and continue? [y/N] ").strip().lower()
        if reply == "y":
            state.d["rules_confirmed"] = fp
            state.save()
            return True
    print("\nNot confirmed. Run `vmanager.py rules confirm` when they are right.")
    return False


def _parse_value(text):
    try:
        return json.loads(text)
    except ValueError:
        return text


def cmd_rules(project, state, args):
    action = args.action or "list"
    rules = project.raw.setdefault("rules", {})
    if action == "list":
        print(project.rules_summary())
        ok = state.d.get("rules_confirmed") == project.rules_fingerprint()
        print("\nConfirmed: " + ("yes" if ok else "NO — run `vmanager.py rules confirm`"))
    elif action == "show":
        rid = args.args[0]
        print(json.dumps(project.rule(rid), indent=2))
        if rid in PROMPT_RULES:
            print("\n--- text the agents get ---\n" + project.rule_text(rid))
    elif action == "set":
        rid, assignments = args.args[0], args.args[1:]
        if rid not in project.cfg["rules"]:
            raise SystemExit(f"unknown rule {rid}")
        for a in assignments:
            key, _, value = a.partition("=")
            rules.setdefault(rid, {})[key] = _parse_value(value)
        project.save()
        print(f"rule {rid} updated; confirm again with `vmanager.py rules confirm`")
    elif action in ("enable", "disable"):
        rid = args.args[0]
        rules.setdefault(rid, {})["enabled"] = action == "enable"
        project.save()
        print(f"rule {rid} {action}d; confirm again with `vmanager.py rules confirm`")
    elif action == "edit":
        rid = args.args[0]
        if rid not in PROMPT_RULES:
            raise SystemExit(f"{rid} has no text; change its settings with `rules set`")
        dest = project.path("rules", f"{rid}.md")
        if not os.path.exists(dest):
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy(os.path.join(VAI_HOME, "shared", "rules", f"{rid}.md"), dest)
        rules.setdefault(rid, {})["file"] = os.path.relpath(dest, project.root)
        project.save()
        print(f"Edit {dest}; the project now uses it for rule {rid}. Then `rules confirm`.")
    elif action == "confirm":
        state.d["rules_confirmed"] = project.rules_fingerprint()
        state.save()
        print("rules confirmed")
    else:
        raise SystemExit(f"unknown rules action {action}")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------
def cmd_init(args):
    root = os.path.abspath(args.project_dir)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, CONFIG_NAME)
    if os.path.exists(path):
        raise SystemExit(f"{path} exists")
    cfg = {k: copy.deepcopy(v) for k, v in DEFAULT_CONFIG.items() if k != "rules"}
    cfg["block"] = args.block
    cfg["project_name"] = args.project_name or f"{args.block}_uvm_environment"
    cfg["author"] = args.author or ""
    cfg["company"] = args.company or ""
    if args.specs:
        cfg["specs"] = args.specs
    if args.reference_envs:
        cfg["reference_envs"] = args.reference_envs
    if args.ips:
        cfg["ips"] = args.ips
    cfg["rules"] = {}
    with open(path, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    for d in ("docs", "sv", "runspace", "reports", ".vai"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    print(f"created {path}")
    project = Project(root)
    if not project.specs():
        print(f"warning: no spec file matches {project.cfg['specs']}")
    ensure_rules_confirmed(project, State(project), interactive=True)


def cmd_run(project, state, args):
    if not ensure_rules_confirmed(project, state, interactive=True):
        return 2
    try:
        pipeline.run(project, state, only=args.stage, until=args.until)
    except pipeline.Paused as p:
        print("\nPAUSED — waiting for you:\n")
        print(str(p))
        return 3
    return 0


def cmd_status(project, state, _args):
    print(f"Project {project.root}  block={project.block}")
    print(f"Agent runs: {state.d['runs']}   spend: ${state.d['cost_usd']:.2f}")
    print("\nStages:")
    for sid in pipeline.STAGE_IDS:
        st = state.d["stages"].get(sid, {"status": "pending"})
        extra = ""
        if "round" in st:
            extra = f" round {st['round']}"
        if "iteration" in st:
            extra = f" iteration {st['iteration']}"
        gate = state.d["gates"].get(sid)
        print(f"  {sid:14s} {st['status']}{extra}" + (f"  [gate: {gate}]" if gate else ""))
    open_q = [q for q in state.d["questions"] if q["answer"] is None]
    open_cr = [c for c in state.d["change_requests"] if c["status"] in ("open", "escalated")]
    print(f"\nOpen spec questions: {len(open_q)}  (docs/spec_questions.md)")
    print(f"Open change requests: {len(open_cr)}")
    blockers = state.blockers()
    print("\nWaiting for you:" if blockers else "\nNothing waits for you.")
    for b in blockers:
        print("  - " + b)
    if state.d.get("rules_confirmed") != project.rules_fingerprint():
        print("  - rules not confirmed (vmanager.py rules list / rules confirm)")


def _decision_log(project, text):
    pipeline._append(project.path("docs", "decisions.md"), text)


def cmd_approve(project, state, args):
    state.d["gates"][args.gate] = "approved"
    state.save()
    _decision_log(project, f"- Gate `{args.gate}` approved.")
    print(f"gate {args.gate} approved")


def cmd_reject(project, state, args):
    st = state.stage(args.gate)
    st["status"] = "in_progress"
    st["human_notes"] = [{"id": f"{args.gate}-human-{len(st.get('history', [])) + 1}",
                          "severity": "blocker", "location": "whole artifact",
                          "issue": args.comments, "spec_ref": "human review",
                          "suggestion": ""}]
    state.d["gates"][args.gate] = None
    state.save()
    _decision_log(project, f"- Gate `{args.gate}` rejected: {args.comments}")
    print(f"gate {args.gate} rejected; the author gets your comments on the next `run`")


def cmd_answer(project, state, args):
    q = state.find("questions", args.id)
    q["answer"] = args.text
    state.save()
    pipeline._append(project.path("docs", "spec_answers.md"),
                     f"## {q['id']}\n\n- Question: {q['question']}\n- Spec ref: {q['spec_ref']}\n"
                     f"- **Answer:** {args.text}\n")
    print(f"{q['id']} answered")


def cmd_resolve(project, state, args):
    e = state.find("escalations", args.id)
    e["status"], e["decision"] = "resolved", args.text
    stage_id = e["stage"].split(":")[0]
    st = state.d["stages"].get(stage_id)
    authored = {s[0] for s in pipeline.STAGES if s[1]}
    if st is not None:
        if "round" in st or stage_id in authored:
            st["round"] = 0
            st["human_notes"] = [{"id": f"{e['id']}-decision", "severity": "blocker",
                                  "location": e["what"], "issue": args.text,
                                  "spec_ref": "human decision", "suggestion": ""}]
        if "iteration" in st:
            st["iteration"] = 0
        st["status"] = "in_progress"
    state.save()
    _decision_log(project, f"- {e['id']} ({e['what']}): {args.text}")
    print(f"{e['id']} resolved")


def cmd_rule_change(project, state, args):
    rc = state.find("rule_changes", args.id)
    if args.verdict not in ("applied", "rejected"):
        raise SystemExit("verdict must be applied or rejected")
    rc["status"], rc["decision"] = args.verdict, args.note or ""
    state.save()
    _decision_log(project, f"- Rule change {rc['id']} on `{rc['rule_id']}` {args.verdict}: "
                           f"{rc['proposed_change']} {args.note or ''}")
    print(f"{rc['id']} {args.verdict}")


def cmd_site(project, state, args):
    import sitefacts
    if args.facts_only:
        facts = sitefacts.prepare(project, state)
        sitefacts.write_facts_js(project, facts)
        print(f"facts: {project.path('.vai', 'site', 'facts.json')}")
        print(f"       {project.path('site', 'data', 'facts.js')}")
        return 0
    pipeline.publish_site(project, state, "manual", force=True)
    site = state.d.get("site", {})
    print(site.get("summary", ""))
    for p in site.get("problems", []):
        print("  problem: " + p)
    print(f"site: {project.path('site', 'index.html')}")
    return 1 if site.get("problems") else 0


def cmd_supervision(project, state, _args):
    recs = state.d.get("supervision", [])
    if not recs:
        print("The supervisor has found nothing.")
    for r in recs:
        print(f"{r['id']} {r['time']} {r['role']} [{r['step']}]"
              + ("  STOPPED THE RUN" if r["stopped"] else ""))
        for f in r["findings"]:
            tag = f"dismissed: {f['dismissed']}" if "dismissed" in f else f["severity"]
            print(f"   - {f['what']}  ({tag})")
        if r.get("review"):
            print(f"   supervisor: {r['review']}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default=".")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init")
    p.add_argument("project_dir")
    p.add_argument("--block", required=True)
    p.add_argument("--project-name")
    p.add_argument("--author")
    p.add_argument("--company")
    p.add_argument("--specs", nargs="+")
    p.add_argument("--reference-envs", nargs="+")
    p.add_argument("--ips", nargs="+")

    p = sub.add_parser("rules")
    p.add_argument("action", nargs="?")
    p.add_argument("args", nargs="*")

    p = sub.add_parser("run")
    p.add_argument("--stage", choices=pipeline.STAGE_IDS)
    p.add_argument("--until", choices=pipeline.STAGE_IDS)
    p.add_argument("--web", action="store_true", help="serve the interactive dashboard while running")

    sub.add_parser("status")
    p = sub.add_parser("approve")
    p.add_argument("gate")
    p = sub.add_parser("reject")
    p.add_argument("gate")
    p.add_argument("comments")
    p = sub.add_parser("answer")
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("resolve")
    p.add_argument("id")
    p.add_argument("text")
    p = sub.add_parser("web")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p = sub.add_parser("site")
    p.add_argument("--facts-only", action="store_true",
                   help="only refresh the status data, no agent run")
    sub.add_parser("supervision")
    p = sub.add_parser("rule-change")
    p.add_argument("id")
    p.add_argument("verdict")
    p.add_argument("note", nargs="?")

    args = ap.parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    project = Project(args.project)
    state = State(project)
    commands = {"rules": cmd_rules, "approve": cmd_approve, "reject": cmd_reject,
                "answer": cmd_answer, "resolve": cmd_resolve, "rule-change": cmd_rule_change}
    if args.cmd == "web":
        import web
        web.serve(project.root, args.host, args.port, commands)
        return 0
    if args.cmd == "run":
        dash = project.rule("dashboard")
        if args.web or dash.get("serve_during_run"):
            import web
            web.serve(project.root, dash.get("host", "127.0.0.1"), dash.get("port", 8765),
                      commands, background=True)
        print(f"progress page: {project.path(dash.get('static_file', 'vai_dashboard.html'))}")
    handler = {"rules": cmd_rules, "run": cmd_run, "status": cmd_status,
               "approve": cmd_approve, "reject": cmd_reject, "answer": cmd_answer,
               "resolve": cmd_resolve, "rule-change": cmd_rule_change,
               "site": cmd_site, "supervision": cmd_supervision}[args.cmd]
    return handler(project, state, args) or 0


if __name__ == "__main__":
    sys.exit(main())
