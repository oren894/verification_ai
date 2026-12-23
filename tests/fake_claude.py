#!/usr/bin/env python3
"""A stand-in for `claude -p` in the tests: answers by the schema it is given.

FAKE_LOG: append one line per call (role and kind).
FAKE_USAGE_ONCE: a file path; on the first call (file absent) answer with a usage-limit error.
"""
import json
import os
import re
import sys
import time

args = sys.argv[1:]
prompt = sys.stdin.read()
role = re.search(r"You are `([^`]+)`", prompt).group(1)
props = json.loads(args[args.index("--json-schema") + 1])["properties"]
COMMON = {"spec_questions": [], "change_requests": [], "rule_change_requests": []}
if os.environ.get("FAKE_LOG"):
    with open(os.environ["FAKE_LOG"], "a") as f:
        f.write(f"{role} {sorted(props)[0]}\n")
once = os.environ.get("FAKE_USAGE_ONCE")
if once and not os.path.exists(once):
    open(once, "w").close()
    print(json.dumps({"is_error": True, "subtype": "error",
                      "result": f"Claude AI usage limit reached|{int(time.time()) + 1}"}))
    sys.exit(1)


def out(o):
    print(json.dumps({"is_error": False, "structured_output": o, "total_cost_usd": 0.0}))
    sys.exit(0)


m = re.search(r"```json\n(.*)\n```", prompt, re.S)
payload = json.loads(m.group(1)) if m else {}

if "gaps" in props:                       # spec_analyst: three gaps in the sweep, then nothing
    os.makedirs("docs/spec", exist_ok=True)
    with open("docs/spec/ctr_verification_spec.md", "w") as f:
        f.write("# CTR verification spec\n1. The block shall count when en=1. [src: 2.1]\n")
    gaps = []
    if payload.get("mode") == "sweep":
        gaps = [dict(category="corner_case", severity="major", where="MAS 2.1 / Table 3",
                     issue="wr_en while FULL is not defined", why_it_matters="model cannot predict",
                     question="FULL&&wr_en: drop or ERR?", options=["drop, no ERR", "drop and set ERR", "overwrite oldest"],
                     recommended="drop and set ERR"),
                dict(category="reset_and_init", severity="critical", where="MAS 5",
                     issue="reset value of CNT not given", why_it_matters="first compare",
                     question="CNT rst val?", options=["0", "0xFF"], recommended="0"),
                dict(category="ambiguity", severity="minor", where="MAS 2.2",
                     issue="wrap", why_it_matters="corner", question="wrap at 255?",
                     options=["wrap to 0", "saturate"], recommended="wrap to 0")]
    out(dict(summary="gaps", status="done", files_written=["docs/spec/ctr_verification_spec.md"], gaps=gaps,
             answers_applied=[], coverage_of_source="all", **COMMON))

if role == "question_writer":
    if os.environ.get("FAKE_CLARIFY_FAIL"):
        print(json.dumps({"is_error": True, "subtype": "error_during_execution", "result": "boom"}))
        sys.exit(1)
    qs = []
    for q in payload["questions"]:
        if q.get("kind") in ("rule_change", "escalation"):
            single = q.get("kind") == "rule_change" and os.environ.get("FAKE_SETTING")
            qs.append(dict(id=q["id"], title=f"Plain title {q['id']}",
                           plain_question=f"Should we allow it? ({q['id']} explained)",
                           background="The agent tried something and was stopped.", spec_quote="",
                           example="before: 15 runs; after: one regression", why_it_matters="run time",
                           options=[dict(text="Yes, allow it", meaning="one regression",
                                         consequence="same checks, less work"),
                                    dict(text="No, keep it", meaning="15 runs", consequence="slower")],
                           recommended_option=1, recommendation_reason="It saves runs.", terms=[],
                           maybe_answered_in_spec="",
                           how_to_apply=("One setting: run_limits max_jobs_per_call=40" if single else
                                         "A change in manager/vai_sim.py by the maintainer"),
                           setting=(dict(rule_id="run_limits", key="max_jobs_per_call", value="40") if single
                                    else dict(rule_id="", key="", value=""))))
            continue
        opts = q.get("options") or ["hold the value", "clear to 0"]
        if os.environ.get("FAKE_CLARIFY_SHORT"):
            opts = opts[:1]
        rec = (opts.index(q["recommended"]) + 1) if q.get("recommended") in opts else 1
        qs.append(dict(id=q["id"], title=f"Plain title {q['id']}",
                       plain_question=f"In plain words, {q['question']} (explained)",
                       background="The counter counts events. The spec does not say this case.",
                       spec_quote='MAS 2.1: "The counter counts when en=1."',
                       example="cycle 1: CNT=255, en=1; cycle 2: CNT=?",
                       why_it_matters="The model cannot predict the value.",
                       options=[dict(text=f"plain {o}", meaning=f"the design does {o}",
                                     consequence=f"we check {o}") for o in opts],
                       recommended_option=rec, recommendation_reason="Because the spec implies it.",
                       terms=[dict(term="CNT", meaning="the count register")], maybe_answered_in_spec="",
                       how_to_apply="", setting=dict(rule_id="", key="", value="")))
    out(dict(summary="explained", questions=qs))


if "merged_notes" in props:
    out(dict(summary="merged", merged_notes=[], dropped=[]))
if "agree" in props:
    out(dict(summary="ok", agree=True, objections=[]))
if "verdict" in props:
    out(dict(summary="ok", verdict="approve", previous_notes=[], notes=[], **COMMON))
if role == "al_author" and os.environ.get("FAKE_AL_FAIL_ONCE") and not os.path.exists(os.environ["FAKE_AL_FAIL_ONCE"]):
    open(os.environ["FAKE_AL_FAIL_ONCE"], "w").close()
    print(json.dumps({"is_error": True, "subtype": "error_max_turns", "result": "ran out of turns"}))
    sys.exit(1)
if role == "al_author" and os.environ.get("FAKE_AL_FAIL"):
    print(json.dumps({"is_error": True, "subtype": "error_max_turns", "result": "ran out of turns"}))
    sys.exit(1)
if role == "al_author" and os.environ.get("FAKE_RC") and not os.path.exists(os.environ["FAKE_RC"]):
    open(os.environ["FAKE_RC"], "w").close()
    COMMON = dict(COMMON, rule_change_requests=[dict(
        rule_id="run_limits", proposed_change="Let regress accept --plusargs",
        reason="the reduced config needs +define+CTRL_REDUCED_CONFIG")])
if role == "al_author" and os.environ.get("FAKE_AL_Q") and not os.path.exists(os.environ["FAKE_AL_Q"]):
    open(os.environ["FAKE_AL_Q"], "w").close()
    COMMON = dict(COMMON, spec_questions=[dict(
        question="Is ERR sticky until read?", spec_ref="MAS 3.2", assumption="sticky until read",
        blocking=True, options=["sticky until read", "cleared next cycle"], recommended="sticky until read",
        severity="major", category="registers")])
if role == "al_author":
    os.makedirs("docs/al", exist_ok=True)
    with open("docs/al/ctr_attribute_list.md", "w") as f:
        f.write("# CTR Attribute List\n## Counting\n"
                "| ID | Attribute | Notes / Assumptions | Spec ref | Attribute Priority | Coverage Priority "
                "| Implemented | Checked | Coverage (one case per row) |\n"
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- |\n"
                "| CNT-01 | The module shall count when en=1 | | 2.1 | High | High | X | X | random en |\n")
out(dict(summary="done", status="done", files_written=["docs/al/ctr_attribute_list.md"],
         note_responses=[], compiled="not_applicable", **COMMON))
