"""The draft backstop for rule R7, started by the paging workflow, not by the agent or its runner.

The runner builds a draft by code when the agent ends without submitting one. That covers an agent that fails, stalls
at its step limit or agrees to stay quiet, but not a runner that crashes, is throttled or never starts: the code that
would build the draft is the code that is down (found by the fourth judging panel). So the paging workflow, as it
starts, also invokes this function asynchronously (it never delays a page). It watches the run and, if no draft is in
front of the officer once the agent is over, builds one with the same code.

The agent is "over" when the runner recorded that it finished (plus a grace period, so the runner's own fallback goes
first), when it has been running longer than the runner can live, or when it never started at all. Its IAM role reads
and writes the drafts table only, and is denied the live topic, the approvals table and the sender like every other
agent-side role.
"""
from __future__ import annotations

import time

from boto3.dynamodb.conditions import Key

from common import T_DRAFTS, from_ddb, metric, now, table

POLL = 10            # seconds between looks
GRACE = 30           # after the agent finished: the runner's own fallback goes first
NEVER_STARTED = 120  # no sign of the runner by then: it is not coming
RUNNER_MAX = 620     # the runner Lambda's timeout is 600 seconds
LIFETIME = 840       # this function's timeout is 900


def in_review(run_id: str) -> bool:
    items = table(T_DRAFTS).query(KeyConditionExpression=Key("pk").eq(f"RUN#{run_id}"))["Items"]
    return any(i["sk"].startswith("DRAFT#") and i.get("status") == "in_review" for i in items)


def verdict(cfg: dict, t: float) -> str | None:
    """Why the agent is over with no draft, or None if it may still deliver one."""
    status, started, finished = cfg.get("agent_status"), cfg.get("agent_started"), cfg.get("agent_finished")
    created = float(cfg.get("created") or t)
    if status in ("done", "error"):
        if finished is None or t - float(finished) >= GRACE:
            return "the agent finished without a draft in review" if status == "done" else "the agent stopped with an error"
        return None
    if status == "running":
        return "the agent's runner did not finish" if t - float(started or created) > RUNNER_MAX else None
    return "the agent's runner never started" if t - created > NEVER_STARTED else None


def handler(event, _context):
    run_id = event["run_id"]
    t_end = time.time() + LIFETIME
    while time.time() < t_end:
        if in_review(run_id):
            return {"run_id": run_id, "action": "none", "why": "a draft is in front of the officer"}
        cfg = from_ddb(table(T_DRAFTS).get_item(Key={"pk": f"RUN#{run_id}", "sk": "CONFIG"}).get("Item") or {})
        if not cfg:
            return {"run_id": run_id, "action": "none", "why": "no such run"}
        why = verdict(cfg, now())
        if why:
            import tools
            out = tools.fallback_draft(cfg, why + "; built by the paging workflow's backstop")
            metric("BackstopDraft", Why=why.split(" ")[-1])
            return {"run_id": run_id, "action": "drafted" if out else "nothing to draft from", "why": why}
        time.sleep(POLL)
    metric("BackstopGaveUp")
    return {"run_id": run_id, "action": "gave up", "why": "the agent was still running at the end of the watch"}
