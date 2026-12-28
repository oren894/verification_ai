"""JSON schemas for every kind of agent answer (passed to `claude --json-schema`)."""


def _obj(properties, required=None):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required if required is not None else properties.keys()),
        "additionalProperties": False,
    }


def _arr(item):
    return {"type": "array", "items": item}


STR = {"type": "string"}
BOOL = {"type": "boolean"}

SPEC_QUESTION = _obj({
    "question": STR,
    "spec_ref": STR,
    "assumption": STR,
    "blocking": BOOL,
})

CHANGE_REQUEST = _obj({
    "owner_role": STR,
    "file": STR,
    "request": STR,
    "reason": STR,
})

RULE_CHANGE_REQUEST = _obj({
    "rule_id": STR,
    "proposed_change": STR,
    "reason": STR,
})

NOTE = _obj({
    "id": STR,
    "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
    "location": STR,
    "issue": STR,
    "spec_ref": STR,
    "suggestion": STR,
})

NOTE_RESPONSE = _obj({
    "id": STR,
    "action": {"type": "string", "enum": ["fixed", "rejected", "deferred_to_question"]},
    "detail": STR,
})

PREVIOUS_NOTE_STATUS = _obj({
    "id": STR,
    "status": {"type": "string", "enum": ["resolved", "reopened", "accepted_rejection"]},
    "comment": STR,
})

COMMON = {
    "spec_questions": _arr(SPEC_QUESTION),
    "change_requests": _arr(CHANGE_REQUEST),
    "rule_change_requests": _arr(RULE_CHANGE_REQUEST),
}

AUTHOR = _obj(dict({
    "summary": STR,
    "status": {"type": "string", "enum": ["done", "blocked"]},
    "files_written": _arr(STR),
    "note_responses": _arr(NOTE_RESPONSE),
    "compiled": {"type": "string", "enum": ["pass", "fail", "not_applicable"]},
}, **COMMON))

REVIEW = _obj(dict({
    "summary": STR,
    "verdict": {"type": "string", "enum": ["approve", "changes_requested"]},
    "previous_notes": _arr(PREVIOUS_NOTE_STATUS),
    "notes": _arr(NOTE),
}, **COMMON))

MERGE = _obj({
    "summary": STR,
    "merged_notes": _arr(NOTE),
    "dropped": _arr(_obj({"id": STR, "reason": STR})),
})

CONFIRM = _obj({
    "summary": STR,
    "agree": BOOL,
    "objections": _arr(_obj({
        "id": STR,
        "keep": BOOL,
        "reason": STR,
    })),
})

DEBUG = _obj(dict({
    "summary": STR,
    "runs": _arr(_obj({"test": STR, "seed": STR, "result": STR})),
    "status": {"type": "string", "enum": ["clean", "failures_found", "blocked"]},
    "failures": _arr(_obj({
        "id": STR, "test": STR, "seed": STR, "first_error": STR, "log": STR,
        "also_seen_in": _arr(STR),
    })),
    "coverage_percent": {"type": ["number", "null"]},
    "coverage_holes": _arr(_obj({
        "al_id": STR, "coverpoint": STR, "detail": STR,
        "owner_role": {"type": "string", "enum": ["sequences_author", "coverage_author"]},
    })),
    "al_coverage": _arr(_obj({
        "al_id": STR,
        "status": {"type": "string", "enum": ["hit", "partial", "missed", "no coverage"]},
        "percent": {"type": ["number", "null"]},
        "detail": STR,
    })),
}, **COMMON))

SITE = _obj(dict({
    "summary": STR,
    "status": {"type": "string", "enum": ["done", "blocked"]},
    "files_written": _arr(STR),
    "pages": _arr(_obj({"file": STR, "title": STR, "shows": STR})),
    "fact_problems": _arr(_obj({"al_id": STR, "problem": STR})),
}, **COMMON))

SUPERVISE = _obj(dict({
    "summary": STR,
    "findings": _arr(_obj({
        "id": STR,
        "confirmed": BOOL,
        "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
        "what": STR,
        "evidence": STR,
        "reason": STR,
    })),
}, **COMMON))

GAP = _obj({
    "category": {"type": "string", "enum": [
        "undefined_behaviour", "ambiguity", "contradiction", "missing_value", "interface_timing",
        "reset_and_init", "error_handling", "corner_case", "parameter_range", "concurrency",
        "performance", "configuration", "observability", "other"]},
    "severity": {"type": "string", "enum": ["critical", "major", "minor"]},
    "where": STR,
    "issue": STR,
    "why_it_matters": STR,
    "question": STR,
    "options": _arr(STR),
    "recommended": STR,
})

ANALYZE = _obj(dict({
    "summary": STR,
    "status": {"type": "string", "enum": ["done", "blocked"]},
    "files_written": _arr(STR),
    "gaps": _arr(GAP),
    "answers_applied": _arr(_obj({"id": STR, "where_in_spec": STR})),
    "coverage_of_source": STR,
}, **COMMON))

TRIAGE = _obj(dict({
    "summary": STR,
    "files_written": _arr(STR),
    "verdicts": _arr(_obj({
        "failure_id": STR,
        "verdict": {"type": "string", "enum": [
            "env_bug", "dut_bug", "spec_ambiguity", "infrastructure", "needs_more_info"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "title": STR,
        "first_error": STR,
        "expected": STR,
        "observed": STR,
        "spec_ref": STR,
        "al_ids": _arr(STR),
        "evidence": STR,
        "why_not_env": STR,
        "repro": STR,
        "owner_role": STR,
        "next_step": STR,
        "spec_question": STR,
    })),
}, **COMMON))

CHALLENGE = _obj(dict({
    "summary": STR,
    "results": _arr(_obj({
        "failure_id": STR,
        "upheld": BOOL,
        "reason": STR,
        "alternative_cause": STR,
    })),
}, **COMMON))

CLARIFY = _obj({
    "summary": STR,
    "questions": _arr(_obj({
        "id": STR,
        "title": STR,
        "plain_question": STR,
        "background": STR,
        "spec_quote": STR,
        "example": STR,
        "why_it_matters": STR,
        "options": _arr(_obj({"text": STR, "meaning": STR, "consequence": STR})),
        "recommended_option": {"type": "integer"},
        "recommendation_reason": STR,
        "terms": _arr(_obj({"term": STR, "meaning": STR})),
        "maybe_answered_in_spec": STR,
        "how_to_apply": STR,
        "setting": _obj({"rule_id": STR, "key": STR, "value": STR}),
    })),
})

BY_KIND = {
    "triage": TRIAGE,
    "challenge": CHALLENGE,
    "analyze": ANALYZE,
    "clarify": CLARIFY,
    "author": AUTHOR,
    "review": REVIEW,
    "merge": MERGE,
    "confirm": CONFIRM,
    "debug": DEBUG,
    "site": SITE,
    "supervise": SUPERVISE,
}
