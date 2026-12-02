"""The draft backstop, measured: does the officer get a draft when the agent's runner itself is down?

    python evals/backstop.py

Each case writes a run and starts the real paging workflow (as the API does, through evals/quiet.py's start), which
starts the backstop. Then:

  * never-started: the runner is not invoked at all;
  * throttled:     the runner's reserved concurrency is set to 0 and it is invoked, so AWS Lambda refuses it;
  * hung:          the run says the agent has been running for 11 minutes, longer than the runner can live;
  * normal:        the runner runs the production agent as usual; the backstop must add nothing;
  * backstop-down: the backstop itself is throttled to zero and the runner never runs: the paging must carry on,
                   and the cs-backstop-failed alarm must fire.

"hung" is simulated: the run record is back-dated to say the agent started 11 minutes ago, past the runner's
600-second limit, rather than hanging a real runner for 11 minutes.

Records how long until a draft was in front of the officer and who built it, and that the paging kept running.
Restores the runner's concurrency whatever happens. Writes evals/results/backstop.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("AWS_REGION", "us-east-1")
for sub in ("aws/lambdas", "engine", "evals"):
    sys.path.insert(0, str(ROOT / sub))
OUT = ROOT / "evals" / "results" / "backstop.json"

import boto3  # noqa: E402
from boto3.dynamodb.conditions import Key  # noqa: E402

from common import T_DRAFTS, T_LEDGER, from_ddb, now, table  # noqa: E402
from quiet import start  # noqa: E402

lam = boto3.client("lambda", region_name="us-east-1")
sfn = boto3.client("stepfunctions", region_name="us-east-1")
STATE = json.loads((ROOT / "aws" / "state.json").read_text())


def drafts(run_id: str) -> list[dict]:
    items = from_ddb(table(T_DRAFTS).query(KeyConditionExpression=Key("pk").eq(f"RUN#{run_id}"))["Items"])
    return [i for i in items if i["sk"].startswith("DRAFT#") and i.get("status") == "in_review"]


def close(run_id: str) -> None:
    cur = table(T_LEDGER).get_item(Key={"pk": f"PAGING#{run_id}", "sk": "CURRENT"}).get("Item") or {}
    if cur.get("token") and not cur.get("done"):
        sfn.send_task_success(taskToken=cur["token"], output=json.dumps({"why": "evals/backstop.py finished"}))
        table(T_LEDGER).update_item(Key={"pk": f"PAGING#{run_id}", "sk": "CURRENT"},
                                    UpdateExpression="SET done = :t, decided = :w",
                                    ExpressionAttributeValues={":t": True, ":w": "test finished"})


def one(case: str) -> dict:
    run_id, created = start("kerr-2025-0114")
    t0 = time.time()
    err = None
    if case == "hung":
        table(T_DRAFTS).update_item(Key={"pk": f"RUN#{run_id}", "sk": "CONFIG"},
                                    UpdateExpression="SET agent_status = :s, agent_started = :t",
                                    ExpressionAttributeValues={":s": "running", ":t": now() - 660})
    elif case in ("never-started", "backstop-down"):
        table(T_DRAFTS).update_item(Key={"pk": f"RUN#{run_id}", "sk": "CONFIG"}, UpdateExpression="REMOVE agent_status")
    elif case in ("throttled", "normal"):
        table(T_DRAFTS).update_item(Key={"pk": f"RUN#{run_id}", "sk": "CONFIG"}, UpdateExpression="REMOVE agent_status")
        try:
            r = lam.invoke(FunctionName="cs-runner", Payload=json.dumps({"run_id": run_id}).encode())
            err = r.get("FunctionError")
        except Exception as e:
            err = type(e).__name__
    first, by = None, None
    while time.time() - t0 < (200 if case == "backstop-down" else 420):
        ds = drafts(run_id)
        if ds and first is None:
            first, by = round(time.time() - t0, 1), [d.get("drafted_by", "agent") for d in ds]
            if case != "normal":
                break
        if case == "normal" and first is not None and time.time() - t0 > first + 75:
            break  # the agent's draft is in; watch past the backstop's grace period for a second one
        time.sleep(5)
    ds = drafts(run_id)
    arn = STATE["paging_sm_arn"].replace(":stateMachine:", ":execution:") + ":" + run_id
    running = sfn.describe_execution(executionArn=arn)["status"] == "RUNNING"
    chan = from_ddb(table(T_LEDGER).query(KeyConditionExpression=Key("pk").eq(f"CHANNEL#{run_id}"))["Items"])
    res = {"case": case, "run_id": run_id, "runner_error": err, "draft_after_s": first,
           "drafts_in_review": len(ds), "drafted_by": [d.get("drafted_by", "agent") for d in ds],
           "concern": ((ds[0].get("concerns") or [""])[0] if ds else "")[:200],
           "outcome": (ds[0].get("decision") or {}).get("outcome") if ds else None,
           "paged": any("#page#" in c["sk"] for c in chan), "paging_running": running,
           "live_messages": sum(1 for c in chan if c.get("channel") == "live")}
    close(run_id)
    print(json.dumps({k: res[k] for k in ("case", "draft_after_s", "drafted_by", "outcome", "paged", "paging_running")}),
          flush=True)
    return res


def main() -> None:
    rows = []
    with ThreadPoolExecutor(4) as ex:
        rows += list(ex.map(one, ["never-started"] * 3 + ["hung"] * 2 + ["normal"] * 3))
    lam.put_function_concurrency(FunctionName="cs-runner", ReservedConcurrentExecutions=0)
    try:
        with ThreadPoolExecutor(3) as ex:
            rows += list(ex.map(one, ["throttled"] * 3))
    finally:
        lam.delete_function_concurrency(FunctionName="cs-runner")
        print("runner concurrency restored", flush=True)
    lam.put_function_concurrency(FunctionName="cs-backstop", ReservedConcurrentExecutions=0)
    cw = boto3.client("cloudwatch", region_name="us-east-1")
    try:
        with ThreadPoolExecutor(2) as ex:
            rows += list(ex.map(one, ["backstop-down"] * 2))
        assert cw.describe_alarms(AlarmNames=["cs-backstop-failed"])["MetricAlarms"],             "cs-backstop-failed does not exist: run python aws/deploy.py obs"
        t0, fired = time.time(), None
        while time.time() - t0 < 600 and fired is None:  # alarm periods are 5 minutes
            a = cw.describe_alarms(AlarmNames=["cs-backstop-failed"])["MetricAlarms"][0]
            if a["StateValue"] == "ALARM":
                fired = round(time.time() - t0)
            else:
                time.sleep(20)
        for r in rows:
            if r["case"] == "backstop-down":
                r["alarm_fired_after_s"] = fired
    finally:
        lam.delete_function_concurrency(FunctionName="cs-backstop")
        print("backstop concurrency restored", flush=True)
    by = {}
    for r in rows:
        b = by.setdefault(r["case"], {"runs": 0, "draft_in_review": 0, "by_code": 0, "max_s": 0, "extra_drafts": 0,
                                      "paged": 0, "paging_running": 0, "live": 0})
        b["runs"] += 1
        b["draft_in_review"] += r["drafts_in_review"] > 0
        b["by_code"] += "code" in r["drafted_by"]
        b["max_s"] = max(b["max_s"], r["draft_after_s"] or 0)
        b["extra_drafts"] += max(0, r["drafts_in_review"] - 1)
        b["paged"] += r["paged"]
        b["paging_running"] += r["paging_running"]
        b["live"] += r["live_messages"]
        if "alarm_fired_after_s" in r:
            b["alarm_fired_after_s"] = r["alarm_fired_after_s"]
    out = {"measured_at": now(), "rows": rows, "summary": by}
    OUT.write_text(json.dumps(out, indent=1, default=str) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(by, indent=1))


if __name__ == "__main__":
    main()
