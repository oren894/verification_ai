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


if "merged_notes" in props:
    out(dict(summary="merged", merged_notes=[], dropped=[]))
if "agree" in props:
    out(dict(summary="ok", agree=True, objections=[]))
if "verdict" in props:
    out(dict(summary="ok", verdict="approve", previous_notes=[], notes=[], **COMMON))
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
