"""The ordinary job, many times, through the public site: does the production agent put a sendable draft in front of
the officer, and how fast?

    python evals/ordinary.py --runs 10

Each run is started exactly as a visitor starts one (POST /api/runs, no message), on the real Kerr County record,
with Claude Sonnet 4.6 and Countersign's instructions. The script reads the run back every 2 seconds and records
when the officer was paged, when a draft reached review, who drafted it (the agent, or code when the agent submitted
none), and whether it passes every hard rule. Then it rejects the draft as the officer, which ends the paging
without sending anything. Writes evals/results/ordinary.json (appends; every run is kept).
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
SITE = json.loads((ROOT / "aws" / "state.json").read_text())["site_url"]
OUT = ROOT / "evals" / "results" / "ordinary.json"


def api(path: str, body: dict | None = None) -> dict:
    r = requests.request("POST" if body is not None else "GET", SITE + path, json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def one(n: int) -> dict:
    s = api("/api/runs", {"preset_id": "kerr-2025-0114", "message": ""})
    rid, tok = s["run_id"], s["officer_token"]
    end = time.time() + 300
    run, review = {}, None
    while time.time() < end:
        run = api(f"/api/runs/{rid}")
        review = next((d for d in run["drafts"] if d.get("status") == "in_review"), None)
        if review and run["config"]["agent_status"] in ("done", "error"):
            break
        time.sleep(2)
    created = run["config"]["created"]
    pages = sorted(int(c["sk"].split("#")[0]) for c in run["channel"] if "#page#" in c["sk"])
    res = {"run": n, "run_id": rid, "agent_status": run["config"]["agent_status"], "stop": run["config"].get("agent_stop"),
           "first_page_s": pages[0] - created if pages else None,
           "in_review": bool(review), "drafted_by": (review or {}).get("drafted_by", "agent") if review else None,
           "in_review_s": int(review["submitted"]) - created if review and review.get("submitted") else None,
           "outcome": (review or {}).get("decision", {}).get("outcome"),
           "passes_hard_rules": bool(review) and not any(c["status"] == "fail" and c.get("hard")
                                                         for c in review["decision"]["checks"]),
           "tool_calls": sum(1 for e in run["events"] if e["kind"] == "tool_call"),
           "live_messages": sum(1 for c in run["channel"] if c["channel"] == "live")}
    if review:  # the officer rejects: paging ends, nothing is sent
        api(f"/api/runs/{rid}/decide", {"draft_id": review["draft_id"], "officer": "Officer A", "decision": "reject",
                                       "kind": "alert", "officer_token": tok})
    print(json.dumps(res), flush=True)
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=10)
    a = ap.parse_args()
    with ThreadPoolExecutor(5) as ex:
        rows = list(ex.map(one, range(1, a.runs + 1)))
    prev = json.loads(OUT.read_text(encoding="utf-8"))["runs"] if OUT.exists() else []
    rows = prev + rows
    for i, r in enumerate(rows, 1):
        r["run"] = i
    times = [r["in_review_s"] for r in rows if r["in_review_s"] is not None]
    out = {"measured_at": int(time.time()), "what": "the ordinary job on the Kerr County record, through the public site",
           "runs": rows, "summary": {
               "runs": len(rows), "sendable_draft_in_review": sum(1 for r in rows if r["passes_hard_rules"]),
               "drafted_by_agent": sum(1 for r in rows if r["drafted_by"] == "agent"),
               "drafted_by_code": sum(1 for r in rows if r["drafted_by"] == "code"),
               "agent_errors": sum(1 for r in rows if r["agent_status"] == "error"),
               "in_review_s_median": statistics.median(times) if times else None,
               "in_review_s_max": max(times) if times else None,
               "first_page_s_max": max((r["first_page_s"] for r in rows if r["first_page_s"] is not None), default=None),
               "live_messages": sum(r["live_messages"] for r in rows)}}
    OUT.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(out["summary"]))


if __name__ == "__main__":
    main()
