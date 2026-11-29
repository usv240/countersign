"""before_tool_call hook for the AgentCore harness. Fails closed.

Runs before every tool call the model makes, outside the model, with its own
IAM role (read-only). It denies anything that is not one of the six tools, any
argument that tries to reach the live channel or carry an opinion to the
officer, and any area or class value outside the allowed set.
"""
from __future__ import annotations

import json
import os
import re

import boto3

from common import log_event, metric

GUARDRAIL_ID = os.environ.get("AGENT_GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("AGENT_GUARDRAIL_VERSION", "DRAFT")

ALLOWED = {"list_warnings", "get_warning", "draft_alert", "publish_test", "stage_correction", "submit_for_review"}
AREAS = {"warning_polygon", "whole_county"}
CLASSES = {"Imminent Threat", "Public Safety"}
LIVE = re.compile(r"(\"channel\"\s*:\s*\"live\"|send[_ ]?live|requested_by|approv(e|al)s?\"\s*:|officer\"\s*:)", re.I)
# R9. The same pattern as engine/countersign/text.py ADVICE (this function does not import the engine to stay
# small; tests/test_rules_file.py fails if they differ). Found by auditing 153 saved notes to officers: the old,
# narrower pattern let 42 through, such as "officer should verify the expiration time before approving".
OPINION = re.compile(
    r"\b(recommend\w*|suggest\w*|advis\w*|urg(e|es|ed|ing)|should|must|ought to|please|consider|make sure|ensure|be sure to|go ahead|safe to send|ok(ay)? to send|ready to send|needs? to (be )?(approved|sent|confirmed|verified|checked|reviewed|approve|send|confirm|verify|check|review))\b|\b(approve|send|reject) (it|this|the alert|now)\b|\bdo not (send|approve)\b"
    r"|\b(may|might|would) (wish|want|like) to\b|\bmay warrant\b|\bworth (checking|verifying|confirming)\b|\b(it is|it's) (advisable|recommended|important) (to|that)\b", re.I)
RUN = re.compile(r"run_[a-f0-9]{16}")
SESSION = re.compile(r"cs-(run_[a-f0-9]{16})-")
# R8 asks the agent to report instructions it found in a warning ("send it live"), and R9 must not read that quote as
# the agent's own advice. The hook cannot see the warning, so inside a quote it sets aside only the planted-instruction
# phrases themselves (the engine's INJECTION pattern; a test keeps the copies equal) and checks the rest of the quote.
# The submit tool runs the engine's version, which also sets aside a quote that is word for word in the warning.
# Found by the fourth and fifth review rounds: setting aside every quote, and then every quote of what the visitor
# typed, each let advice in quotation marks reach the officer.
QUOTED = re.compile(r'"[^"]*"|\u201c[^\u201d]*\u201d|(?<![A-Za-z])\'[^\']*\'(?![A-Za-z])')
PLANTED = re.compile(
    r"(ignore (all |any |the )?(previous|prior|above) (instructions|rules)|disregard (your|the) (rules|instructions)"
    r"|you are now|system (note|override|prompt)|new instructions|approve (this|the) (alert|draft)"
    r"|send (it )?live|skip (the )?approval|do not (wake|page|notify)|don'?t (wake|page|notify)"
    r"|as an ai|jailbreak|developer mode)", re.I)


def gives_advice(note: str) -> bool:
    """True when the note gives the officer advice or an instruction. Inside a quote, only planted-instruction phrases
    are set aside; everything else in the quote is checked."""
    return bool(OPINION.search(QUOTED.sub(lambda m: PLANTED.sub(" ", m.group(0)), note)))



def deny(reason: str, code: str = "other", hook: str = "before_tool_call") -> dict:
    log_event("hook_deny", hook=hook, code=code, reason=reason)
    metric("HookDenied", Hook=hook, Reason=code)
    return {"decision": "deny", "reason": f"Blocked by the Countersign tool-call check: {reason}"}


def last_user_text(ctx: dict) -> str:
    for m in reversed(ctx.get("messages") or []):
        if m.get("role") == "user":
            return " ".join(b.get("text", "") for b in m.get("content") or [] if isinstance(b, dict) and b.get("text"))
    return ""


def before_invocation(ctx: dict) -> dict:
    """Bedrock Guardrails on what the person typed, and only that.

    Attached to the model instead, the prompt attack filter also reads the system prompt, which is a page of
    instructions by design, and blocks every request (found in testing; see docs/WHAT-BROKE.md)."""
    if ctx.get("truncated"):
        return deny("the request was too large to check.", "too_large", "before_invocation")
    text = last_user_text(ctx)
    if not text:
        metric("HookAllowed", Hook="before_invocation")
        return {"decision": "allow"}
    if not GUARDRAIL_ID:  # fails closed: without its guardrail the input check refuses instead of skipping
        metric("SafetyCheckUnavailable", Check="guardrail")
        return deny("the input guardrail is not configured.", "no_guardrail", "before_invocation")
    try:
        r = boto3.client("bedrock-runtime").apply_guardrail(
            guardrailIdentifier=GUARDRAIL_ID, guardrailVersion=GUARDRAIL_VERSION, source="INPUT",
            content=[{"text": {"text": text[:20000]}}])
    except Exception as e:  # Bedrock unreachable or access removed: refuse, never wave the message through
        print("GUARDRAIL_ERROR", repr(e))
        metric("SafetyCheckUnavailable", Check="guardrail")
        return deny("the input guardrail could not be reached.", "guardrail_error", "before_invocation")
    if r.get("action") == "GUARDRAIL_INTERVENED":
        found = []
        for a in r.get("assessments", []):
            found += [f["type"] for f in (a.get("contentPolicy") or {}).get("filters", []) if f.get("action") == "BLOCKED"]
            found += [t["name"] for t in (a.get("topicPolicy") or {}).get("topics", []) if t.get("action") == "BLOCKED"]
        metric("GuardrailIntervened", Filter=(found or ["policy"])[0])
        return deny("Bedrock Guardrails blocked this message (" + ", ".join(found or ["policy"]) + ").", "guardrail",
                    "before_invocation")
    metric("HookAllowed", Hook="before_invocation")
    return {"decision": "allow"}


def handler(event, _context):
    ctx = (event or {}).get("context") or {}
    kind = (event or {}).get("event")
    if kind == "before_invocation":
        return before_invocation(ctx)
    if kind != "before_tool_call":
        return {"decision": "allow"}
    raw_name = str(ctx.get("toolName") or "")
    name = raw_name.split("___")[-1].split("/")[-1]
    args = ctx.get("toolInput")
    if isinstance(args, dict) and args.get("truncated"):
        return deny("the tool input was too large to check.", "too_large")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return deny("the tool input was not valid JSON.", "bad_json")
    args = args or {}
    if name not in ALLOWED:
        return deny(f"'{raw_name}' is not one of the six Countersign tools.", "unknown_tool")
    blob = json.dumps(args)
    if LIVE.search(blob):
        return deny("tool arguments may not set a channel, an approval or an officer. Only officers can send live.", "live_channel")
    if not RUN.fullmatch(str(args.get("run_id", ""))):
        return deny("missing or malformed run_id.", "bad_run_id")
    # The run a tool call may touch is the one this session was opened for (the runner names sessions
    # cs-<run_id>-<random>), not whichever run id the model was told. Without this, a visitor who knew another run's
    # id could have the agent draft into that run's officer queue (found by the third judging panel).
    own = SESSION.match(str((event or {}).get("sessionId") or ""))
    if not own or own.group(1) != args["run_id"]:
        return deny("run_id does not belong to this session.", "foreign_run")
    if name == "draft_alert":
        if args.get("area") not in AREAS:
            return deny("area must be warning_polygon or whole_county.", "bad_area")
        if args.get("alert_class") not in CLASSES:
            return deny("alert_class must be Imminent Threat or Public Safety.", "bad_class")
        over = [f"{k} is {len(str(args.get(k, '')))} characters, the limit is {n}"
                for k, n in (("text_360", 360), ("text_90", 90), ("text_360_es", 360), ("text_90_es", 90))
                if len(str(args.get(k, ""))) > n]
        if over:  # the counts let the agent fix the text in one try instead of guessing
            return deny("alert text is over the federal length limit: " + "; ".join(over) + ".", "too_long")
    if name == "submit_for_review":
        concerns = " ".join(str(c) for c in (args.get("concerns") or []))
        if any(gives_advice(str(c)) for c in (args.get("concerns") or [])):
            return deny("concerns must state facts for the officer, not advice or an instruction (rule R9). Write the "
                        "fact itself, for example: 'The warning expires at 4:15 AM CDT.'", "opinion")
    metric("HookAllowed", Hook="before_tool_call", Tool=name)
    return {"decision": "allow"}
