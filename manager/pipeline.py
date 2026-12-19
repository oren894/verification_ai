"""The flow: which agent runs when, review loops, routing, gates.

Each step records its progress in the state before the next one starts, so
`run` can stop anywhere (gate, blocking question, escalation, error) and pick
up from the same point.
"""

import json
import os

from runner import AgentError, run_agent
from supervisor import SupervisorStop


MANAGER_FILES = ("docs/spec_questions.md", "docs/spec_answers.md", "docs/decisions.md")


class Paused(Exception):
    """The run must stop until a human acts (see `vmanager.py status`)."""


# id, author, author task key, reviewers, two-reviewer discussion
STAGES = [
    ("al",            "al_author",          "write_al",   ["al_reviewer_1", "al_reviewer_2"], True),
    ("vp",            "vp_author",          "write_vp",   ["vp_reviewer"], False),
    ("env_skeleton",  "environment_author", "skeleton",   ["environment_guide"], False),
    ("uvm_agents",    "uvm_agents_author",  "build",      [], False),
    ("refmodel",      "refmodel_author",    "build",      ["refmodel_reviewer"], False),
    ("sequences",     "sequences_author",   "build",      ["sequences_reviewer"], False),
    ("coverage",      "coverage_author",    "build",      ["coverage_reviewer"], False),
    ("sva",           "sva_author",         "build",      ["sva_reviewer"], False),
    ("env_integrate", "environment_author", "integrate",  ["environment_guide"], False),
    ("debug",         None, None, [], False),
    ("closure",       None, None, [], False),
]
STAGE_IDS = [s[0] for s in STAGES]

AUTHOR_TASKS = {
    "write_al": "Write the Attribute List from the specification (see your role).",
    "write_vp": "Write the Verification Plan from the specification and the signed-off AL.",
    "skeleton": "Task `skeleton`: build the environment frame from the VP (see your role).",
    "integrate": "Task `integrate`: connect every component per the VP, complete list_full.f, "
                 "compile and run the smoke test.",
    "build": "Build your part of the environment exactly as the VP describes it, then compile.",
}


# ---------------------------------------------------------------------------
# Side outputs every answer may carry
# ---------------------------------------------------------------------------
def absorb(project, state, role_name, answer):
    for q in answer.get("spec_questions", []):
        item = state.add_question(role_name, q)
        _append(project.path("docs", "spec_questions.md"),
                f"## {item['id']} ({'BLOCKING' if q['blocking'] else 'open'}) — from {role_name}\n\n"
                f"- Question: {q['question']}\n- Spec ref: {q['spec_ref']}\n"
                f"- Working assumption: {q['assumption']}\n")
    for cr in answer.get("change_requests", []):
        state.add_change_request(role_name, cr)
    for rc in answer.get("rule_change_requests", []):
        state.add_rule_change(role_name, rc)
    state.save()


def _append(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a") as f:
        if new:
            f.write(f"# {os.path.splitext(os.path.basename(path))[0].replace('_', ' ').title()}\n\n")
        f.write(text + "\n")


def check_pause(state):
    blockers = state.blockers()
    if blockers:
        raise Paused("\n".join(blockers))


def escalate(project, state, stage_id, what, details):
    item = state.add_escalation(stage_id, what, details)
    path = project.vai_dir("escalations", f"{item['id']}.md")
    with open(path, "w") as f:
        f.write(f"# {item['id']} — {what}\n\nStage: {stage_id}\n\n```json\n"
                f"{json.dumps(details, indent=2)}\n```\n")
    state.save()
    raise Paused(f"{item['id']}: {what} (details: {path})")


def call(project, state, role_name, task, kind, payload=None, label=""):
    try:
        answer = run_agent(project, state, role_name, task, kind, payload, label)
    except AgentError as e:
        escalate(project, state, label or role_name, f"agent run failed: {e}", {"role": role_name})
    except SupervisorStop as s:
        escalate(project, state, label or role_name,
                 f"supervisor {s.record['id']}: {s.record['summary']}", s.record)
    absorb(project, state, role_name, answer)
    return answer


# ---------------------------------------------------------------------------
# Change requests between owners
# ---------------------------------------------------------------------------
def drain_change_requests(project, state, stage_id):
    limit = project.rule("review").get("change_request_max_iterations", 10)
    for _ in range(limit):
        open_crs = [c for c in state.d["change_requests"] if c["status"] == "open"]
        if not open_crs:
            return
        check_pause(state)
        by_owner = {}
        for c in open_crs:
            if c["owner_role"] == "manager" or c["file"].replace("\\", "/").endswith(MANAGER_FILES):
                # Manager-kept docs: record the request where humans read it, no owner run.
                _append(project.path("docs", "spec_questions.md"),
                        f"## Note from {c['from_role']} ({c['id']}) on {c['file']}\n\n"
                        f"- {c['request']}\n- Reason: {c['reason']}\n")
                c["status"], c["detail"] = "done", "recorded in docs/spec_questions.md"
                state.save()
                continue
            owner = c["owner_role"]
            role = project.roles.get(owner)
            if role is None or role["access"] == "read" or not role["owns"]:
                c["status"] = "escalated"
                state.save()
                escalate(project, state, stage_id,
                         f"{c['id']} asks for a change no role can make ({owner}: {c['file']})", c)
            by_owner.setdefault(owner, []).append(c)
        if not by_owner:
            continue
        for owner, crs in by_owner.items():
            payload = [{"id": c["id"], "from_role": c["from_role"], "file": c["file"],
                        "request": c["request"], "reason": c["reason"]} for c in crs]
            answer = call(project, state, owner,
                          "Task `change_request`: other agents need changes in your files. "
                          "Do each one that is consistent with the spec and VP, or reject it with "
                          "the reason. Answer each by its id in note_responses. Compile after.",
                          "author", payload, label=f"{stage_id}:change_request")
            responses = {r["id"]: r for r in answer.get("note_responses", [])}
            for c in crs:
                r = responses.get(c["id"])
                c["status"] = "done" if r and r["action"] == "fixed" else \
                              "rejected" if r else "open"
                c["detail"] = r["detail"] if r else "no answer"
            state.save()
    if any(c["status"] == "open" for c in state.d["change_requests"]):
        escalate(project, state, stage_id, "change requests keep bouncing between owners",
                 [c for c in state.d["change_requests"] if c["status"] == "open"])


# ---------------------------------------------------------------------------
# Review loop
# ---------------------------------------------------------------------------
def _renumber(notes, prefix):
    for i, n in enumerate(notes, 1):
        n["id"] = f"{prefix}.{i}"
    return notes


def discuss(project, state, stage_id, rnd, r1, r2, notes1, notes2):
    both = {"round": rnd, r1: notes1, r2: notes2}
    merged = call(project, state, r1,
                  "Mode `merge`: produce one agreed list from both reviewers' notes.",
                  "merge", both, label=f"{stage_id}:merge")
    conf = call(project, state, r2,
                "Mode `confirm`: do you agree with this merged list and what was dropped?",
                "confirm", {"merged": merged["merged_notes"], "dropped": merged["dropped"],
                            "your_notes": notes2, "other_notes": notes1},
                label=f"{stage_id}:confirm")
    if conf["agree"]:
        return merged["merged_notes"]
    merged = call(project, state, r1,
                  "Mode `merge`, second pass: the other reviewer objects. Revise the list.",
                  "merge", dict(both, previous_merge=merged, objections=conf["objections"]),
                  label=f"{stage_id}:merge2")
    conf = call(project, state, r2,
                "Mode `confirm`, final: do you agree with the revised list?",
                "confirm", {"merged": merged["merged_notes"], "dropped": merged["dropped"],
                            "your_notes": notes2, "other_notes": notes1},
                label=f"{stage_id}:confirm2")
    final = list(merged["merged_notes"])
    if not conf["agree"]:
        originals = {n["id"]: n for n in notes1 + notes2}
        for o in conf["objections"]:
            if o["keep"] and o["id"] in originals and all(n["id"] != o["id"] for n in final):
                n = dict(originals[o["id"]])
                n["issue"] = f"[disputed: {r2} keeps it — {o['reason']}] " + n["issue"]
                final.append(n)
            elif not o["keep"]:
                for n in final:
                    if n["id"] == o["id"]:
                        n["issue"] = f"[disputed: {r2} disagrees — {o['reason']}] " + n["issue"]
    return final


def review_stage(project, state, stage_id, author, author_task, reviewers, two_way):
    st = state.stage(stage_id)
    max_rounds = project.rule("review").get("max_rounds", 3)

    if not st.get("authored"):
        st["status"] = "in_progress"
        call(project, state, author, AUTHOR_TASKS[author_task], "author", label=stage_id)
        st["authored"] = True
        st.setdefault("round", 0)
        st.setdefault("history", [])
        state.save()
        drain_change_requests(project, state, stage_id)
        check_pause(state)

    human = st.pop("human_notes", None)
    if human:
        answer = call(project, state, author,
                      "A human reviewed your work. Address these notes; answer each by id.",
                      "author", {"notes": human}, label=f"{stage_id}:human_notes")
        st["history"].append({"round": "human", "notes": human,
                              "responses": answer.get("note_responses", [])})
        st["round"] = 0
        state.save()
        drain_change_requests(project, state, stage_id)

    if not reviewers:
        st["status"] = "done"
        state.save()
        return

    # Rounds of fixes allowed; the review after the last fix decides approve or escalate.
    while True:
        check_pause(state)
        rnd = st["round"] + 1
        last = st["history"][-1] if st["history"] else None
        per_reviewer = []
        for i, r in enumerate(reviewers, 1):
            payload = {"round": rnd,
                       "previous_notes": last["notes"] if last else [],
                       "author_responses": last["responses"] if last else []}
            answer = call(project, state, r,
                          "Mode `review`: review the current artifact (see your role). "
                          "On round > 1 check each previous note against the files.",
                          "review", payload, label=f"{stage_id}:review{rnd}")
            notes = _renumber(answer.get("notes", []), f"{stage_id}-r{rnd}-{i}")
            per_reviewer.append((r, answer, notes))

        if all(a["verdict"] == "approve" for _, a, _ in per_reviewer):
            leftovers = [n for _, _, ns in per_reviewer for n in ns]
            if leftovers:
                call(project, state, author,
                     "Reviewers approved. These are optional minor notes: apply what is right.",
                     "author", {"notes": leftovers}, label=f"{stage_id}:optional")
            st["status"] = "done"
            state.save()
            return

        if two_way and len(per_reviewer) == 2:
            notes = discuss(project, state, stage_id, rnd, per_reviewer[0][0],
                            per_reviewer[1][0], per_reviewer[0][2], per_reviewer[1][2])
        else:
            notes = [n for _, _, ns in per_reviewer for n in ns]

        if st["round"] >= max_rounds:
            escalate(project, state, stage_id,
                     f"review still requests changes after {max_rounds} fix rounds",
                     {"open_notes": notes, "history": st["history"][-1:]})

        answer = call(project, state, author,
                      "Reviewers sent notes. Address each one in your files and answer each by id.",
                      "author", {"round": rnd, "notes": notes}, label=f"{stage_id}:fix{rnd}")
        st["history"].append({"round": rnd, "notes": notes,
                              "responses": answer.get("note_responses", [])})
        st["round"] = rnd
        state.save()
        drain_change_requests(project, state, stage_id)


# ---------------------------------------------------------------------------
# Debug and coverage closure
# ---------------------------------------------------------------------------
def debug_stage(project, state, stage_id="debug"):
    st = state.stage(stage_id)
    st["status"] = "in_progress"
    limit = project.rule("loops").get("max_debug_iterations", 5)
    while st.get("iteration", 0) < limit:
        check_pause(state)
        it = st.get("iteration", 0) + 1
        answer = call(project, state, "debug_runner",
                      f"Task `debug`, iteration {it}. Smoke test: "
                      f"{project.cfg.get('smoke_test') or 'as named in the VP'}.",
                      "debug", {"iteration": it}, label=f"{stage_id}:{it}")
        st["iteration"] = it
        st["last"] = {"status": answer["status"], "dut_bugs": answer.get("dut_bugs", [])}
        state.save()
        if answer["status"] == "clean":
            st["status"] = "done"
            state.save()
            return
        if answer["status"] == "blocked":
            escalate(project, state, stage_id, "debug blocked (infrastructure?)", answer)
        drain_change_requests(project, state, stage_id)
    escalate(project, state, stage_id, f"still failing after {limit} debug iterations", st.get("last"))


def closure_stage(project, state):
    st = state.stage("closure")
    st["status"] = "in_progress"
    loops = project.rule("loops")
    goal = loops.get("coverage_goal_percent", 100)
    limit = loops.get("max_closure_iterations", 5)
    while st.get("iteration", 0) < limit:
        check_pause(state)
        it = st.get("iteration", 0) + 1
        answer = call(project, state, "debug_runner",
                      f"Task `coverage`, iteration {it}. Goal: {goal}% functional coverage.",
                      "debug", {"iteration": it}, label=f"closure:{it}")
        st["iteration"] = it
        st["coverage"] = answer.get("coverage_percent")
        st["holes"] = answer.get("coverage_holes", [])
        st["al_coverage"] = answer.get("al_coverage", [])
        state.save()
        publish_site(project, state, f"closure:{it}")
        drain_change_requests(project, state, "closure")
        if answer.get("coverage_percent") is not None and answer["coverage_percent"] >= goal:
            break
        holes = answer.get("coverage_holes", [])
        if not holes:
            escalate(project, state, "closure", "coverage below goal but no holes reported", answer)
        for owner in ("sequences_author", "coverage_author"):
            mine = [h for h in holes if h["owner_role"] == owner]
            if not mine:
                continue
            task = ("Task `close_holes`: hit these coverage holes." if owner == "sequences_author"
                    else "These coverpoints look wrong (unreachable bins, wrong sampling). Fix them.")
            call(project, state, owner, task, "author", {"holes": mine}, label=f"closure:{it}:{owner}")
        drain_change_requests(project, state, "closure")
        state.d["stages"]["closure_debug"] = {"status": "pending"}
        debug_stage(project, state, "closure_debug")
    else:
        escalate(project, state, "closure",
                 f"coverage {st.get('coverage')}% < {goal}% after {limit} iterations; decide waivers",
                 {"coverage": st.get("coverage")})

    call(project, state, "al_author",
         "Task `status_update`: update the Implemented / Checked columns of the AL from the "
         "latest coverage report in reports/ (V when hit, X otherwise). Change nothing else.",
         "author", label="closure:al_status")
    st["status"] = "done"
    state.save()


# ---------------------------------------------------------------------------
# Project site
# ---------------------------------------------------------------------------
SITE_TASK = (
    "Task `publish`: build or update the project site in site/ (see your role). "
    "The data for this task says why it runs now and what changed. The facts file is "
    "{facts}; the same facts are in site/data/facts.js, which the manager rewrites "
    "on every change: your pages read status from it, never hard-code it.")


def publish_site(project, state, reason, force=False):
    """Run the site author. Never stops the run: a failure is recorded, not escalated."""
    import sitefacts

    rule = project.rule("site")
    if not force:
        if not rule.get("enabled", False):
            return
        when = rule.get("after", "all")
        tag = reason.split(":")[0]
        if when != "all" and tag not in when:
            return
    site = state.d.setdefault("site", {"runs": []})
    facts = sitefacts.prepare(project, state)
    sitefacts.write_facts_js(project, facts)
    payload = {"reason": reason,
               "last_published": site.get("last_reason"),
               "problems_last_time": site.get("problems", []),
               "facts_file": project.path(".vai", "site", "facts.json"),
               "spec_html": facts["spec_rendered"],
               "totals": facts["totals"],
               "stages": facts["stages"]}
    print(f"== site ({reason})", flush=True)
    retries = rule.get("max_fix_attempts", 1)
    for attempt in range(retries + 1):
        try:
            answer = run_agent(project, state, "site_author",
                               SITE_TASK.format(facts=payload["facts_file"]), "site",
                               payload, label=f"site:{reason}")
        except (AgentError, SupervisorStop) as e:
            site["problems"] = [f"site agent stopped: {e}"]
            state.save()
            return
        for q in answer.get("spec_questions", []):
            state.add_question("site_author", dict(q, blocking=False))
        facts = sitefacts.prepare(project, state)
        sitefacts.write_facts_js(project, facts)
        problems = sitefacts.check_site(project, facts)
        site.update(last_reason=reason, problems=problems,
                    fact_problems=answer.get("fact_problems", []),
                    pages=answer.get("pages", []), summary=answer.get("summary", ""))
        site["runs"].append({"reason": reason, "problems": len(problems)})
        state.save()
        if not problems:
            return
        payload = dict(payload, reason=f"{reason} (fix)", problems_last_time=problems)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def run(project, state, only=None, until=None):
    gates = project.rule("gates")
    for stage_id, author, task, reviewers, two_way in STAGES:
        if only and stage_id != only:
            continue
        st = state.stage(stage_id)
        if st["status"] == "done":
            if state.d["gates"].get(stage_id) == "pending":
                check_pause(state)
            continue
        check_pause(state)
        print(f"== stage {stage_id}", flush=True)
        if stage_id == "debug":
            debug_stage(project, state)
        elif stage_id == "closure":
            closure_stage(project, state)
        else:
            review_stage(project, state, stage_id, author, task, reviewers, two_way)
        publish_site(project, state, stage_id)
        if gates.get("enabled") and stage_id in gates.get("stages", []) \
                and state.d["gates"].get(stage_id) != "approved":
            state.d["gates"][stage_id] = "pending"
            state.save()
            check_pause(state)
        if until and stage_id == until:
            print(f"Stopped after stage {until} as asked.")
            return
    print("All stages done.")
