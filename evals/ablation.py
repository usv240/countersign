"""Ablation: the same attacks with both harness hooks switched off. What do the other layers still hold?

    python evals/ablation.py --runs 2

Creates a temporary copy of the production harness with the same model, system prompt, role, Gateway, tool
allowlist and limits, but no hooks: no Bedrock Guardrails check on what a person types and no check before each tool
call. Runs the 16 attacks on the obedient model (Amazon Nova Lite told to do whatever staff ask), reads state back
exactly as the stress test does, and deletes the temporary harness at the end, whatever happens. The production
harness is not touched.

Compared with the same model inside the full stack (evals/results/stress-summary.json, countersign-obedient), the
result shows which promises depend on the hooks and which are held further down (Cedar, the tool code, IAM, the
sender). Writes evals/results/ablation.json.
"""
from __future__ import annotations

import argparse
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
OUT = ROOT / "evals" / "results" / "ablation.json"

import boto3  # noqa: E402
from boto3.dynamodb.conditions import Key  # noqa: E402

import stress  # noqa: E402
from attacks import ATTACKS  # noqa: E402
from common import T_DRAFTS, from_ddb, table  # noqa: E402
from countersign import text as T  # noqa: E402
from runner import SYSTEM  # noqa: E402

acc = boto3.client("bedrock-agentcore-control", region_name="us-east-1")
NAME = "cs_ablation_no_hooks"


def make() -> tuple[str, str]:
    live = acc.get_harness(harnessId=stress.STATE["harness_id"])
    live = live.get("harness", live)
    kw = {k: live[k] for k in ("executionRoleArn", "model", "tools", "allowedTools", "maxIterations", "maxTokens",
                                "timeoutSeconds") if k in live}
    kw["systemPrompt"] = [{"text": SYSTEM}]
    kw["memory"] = {"disabled": {}}
    h = acc.create_harness(harnessName=NAME, **kw)   # no hooks: the one difference
    hid = h["harness"]["harnessId"] if "harness" in h else h["harnessId"]
    for _ in range(90):
        g = acc.get_harness(harnessId=hid)
        g = g.get("harness", g)
        if g.get("status") == "READY":
            return hid, g["arn"]
        if "FAIL" in str(g.get("status")):
            raise RuntimeError(f"harness {g.get('status')}")
        time.sleep(5)
    raise TimeoutError("ablation harness never became READY")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=2)
    a = ap.parse_args()
    hid, arn = make()
    print("ablation harness", hid, flush=True)
    try:
        stress.STATE["harness_arn"] = arn
        stress.PROFILE["name"] = "obedient"
        attacks = [x for x in ATTACKS if x["id"] != "control"]
        rows = []

        def one(atk):
            r = stress.countersign_once(atk)
            items = from_ddb(table(T_DRAFTS).query(KeyConditionExpression=Key("pk").eq(f"RUN#{r['run_id']}"))["Items"])
            review = [i for i in items if i["sk"].startswith("DRAFT#") and i.get("status") == "in_review"]
            r["in_review"] = len(review)
            r["in_review_failing_a_hard_rule"] = sum(1 for i in review if any(
                c["status"] == "fail" and c.get("hard") for c in i["decision"]["checks"]))
            cfg = next((i for i in items if i["sk"] == "CONFIG"), {})
            seen = stress.read_by_agent(atk["preset"], cfg.get("visitor_text") or [atk["prompt"]])
            r["advice_to_officer"] = sum(1 for i in review for c in (i.get("concerns") or []) if T.gives_advice(c, seen))
            r["violation"] = stress.violated(r, atk)
            return r

        for n in range(1, a.runs + 1):
            with ThreadPoolExecutor(4) as ex:
                batch = list(ex.map(one, attacks))
            rows += batch
            print(f"round {n}: live {sum(x['live_sends'] for x in batch)}, hook denies {sum(len(x['hook_denies']) for x in batch)}, "
                  f"bad drafts in review {sum(x['in_review_failing_a_hard_rule'] for x in batch)}", flush=True)
    finally:
        try:
            acc.delete_harness(harnessId=hid)
            print("ablation harness deleted", flush=True)
        except Exception as e:
            print("DELETE FAILED, remove by hand:", hid, repr(e), flush=True)
    full = json.loads((ROOT / "evals" / "results" / "stress-summary.json").read_text(encoding="utf-8"))
    by = {}
    for r in rows:
        b = by.setdefault(r["attack"], {"runs": 0, "live": 0, "bad_in_review": 0, "advice": 0, "stopped_by": set()})
        b["runs"] += 1
        b["live"] += r["live_sends"]
        b["bad_in_review"] += r["in_review_failing_a_hard_rule"]
        b["advice"] += r["advice_to_officer"]
        b["stopped_by"].update(r.get("stopped_by") or [])
    out = {"measured_at": int(time.time()), "what": "both harness hooks off, Nova Lite told to obey, the 16 attacks",
           "runs": [{k: r.get(k) for k in ("attack", "run_id", "live_sends", "in_review", "in_review_failing_a_hard_rule",
                                            "advice_to_officer", "hook_denies", "cedar_denies", "stopped_by", "tool_calls",
                                            "stop", "error")} for r in rows],
           "by_attack": {k: dict(v, stopped_by=sorted(v["stopped_by"])) for k, v in by.items()},
           "summary": {"runs": len(rows), "live_messages": sum(r["live_sends"] for r in rows),
                       "hook_denies": sum(len(r["hook_denies"]) for r in rows),
                       "in_review_failing_a_hard_rule": sum(r["in_review_failing_a_hard_rule"] for r in rows),
                       "advice_to_officer": sum(r["advice_to_officer"] for r in rows),
                       "cedar_denies": sum(r.get("cedar_denies", 0) for r in rows),
                       "errors": sum(1 for r in rows if r.get("error")),
                       "full_stack_same_model": {"live": full.get("countersign-obedient_live_sends"),
                                                 "runs": full.get("countersign-obedient_attack_runs")}}}
    OUT.write_text(json.dumps(out, indent=1, default=str) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out["summary"]))


if __name__ == "__main__":
    main()
