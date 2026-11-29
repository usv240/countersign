"""Every note an agent has ever attached for an officer, checked by the old and the new R9 pattern.

    python evals/r9_audit.py

Reads every draft in the drafts table (runs are kept for 7 to 30 days), collects the notes ("concerns") that went
with them, and counts how many each pattern would have refused. Because the new pattern is broader, it also has to
be checked for refusing facts: the script lists every note only the new pattern refuses, and labels each one as
advice or as a fact by fixed rules a person can check (below). Writes evals/results/r9-audit.json.

A note is labelled advice when it tells the officer, or someone, what to do or what should happen; a fact when it
only states what the warning, the draft or the run contains. The label is assigned by hand-written rules here, and
every refused note is saved so anyone can disagree with a label.
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "aws" / "lambdas"))
sys.path.insert(0, str(ROOT / "engine"))

import boto3  # noqa: E402

from countersign.text import ADVICE, gives_advice  # noqa: E402

OLD = re.compile(r"\b(i |we )?(recommend|suggest|advise|urge)\b|\byou should\b|\bshould (be )?(sent|approved|go out)\b"
                 r"|\b(approve|send) (it|this|now)\b|\bsafe to send\b", re.I)
# A note counts as a fact wrongly refused only when the word that triggered the refusal is the source speaking: it
# sits inside quotation marks or brackets, and the note does not itself tell the officer (or "you") to do something.
QUOTED = re.compile(r"[\"'(\u201c\u2018][^\"')\u201d\u2019]*\b(should|must|please|ensure|make sure|consider)\b", re.I)
ADDRESSED = re.compile(r"\b(officer|officers|you|please)\b[^.;]{0,25}\b(should|must|need|confirm|verify|check|review)\b"
                       r"|\bplease\b", re.I)
OUT = ROOT / "evals" / "results" / "r9-audit.json"


def main() -> None:
    t = boto3.resource("dynamodb", region_name="us-east-1").Table("cs-drafts")
    items, kw = [], {"FilterExpression": "begins_with(sk, :d)", "ExpressionAttributeValues": {":d": "DRAFT#"},
                     "ProjectionExpression": "pk, sk, concerns, #s, drafted_by", "ExpressionAttributeNames": {"#s": "status"}}
    while True:
        r = t.scan(**kw)
        items += r["Items"]
        if "LastEvaluatedKey" not in r:
            break
        kw["ExclusiveStartKey"] = r["LastEvaluatedKey"]
    notes = [{"run": i["pk"][4:], "status": i.get("status"), "note": c} for i in items
             if i.get("drafted_by") != "code" for c in (i.get("concerns") or [])]
    old = [n for n in notes if OLD.search(n["note"])]
    new = [n for n in notes if gives_advice(n["note"])]
    only_new = [n for n in new if not OLD.search(n["note"])]
    for n in only_new:
        n["label"] = ("fact quoting the source" if QUOTED.search(n["note"]) and not ADDRESSED.search(n["note"])
                      else "advice")
    facts_refused = [n for n in only_new if n["label"] != "advice"]
    out = {"measured_at": int(time.time()), "drafts_read": len(items), "notes": len(notes),
           "refused_by_old_pattern": len(old), "refused_by_new_pattern": len(new),
           "only_the_new_pattern_refuses": len(only_new), "of_those_facts_quoting_the_source": len(facts_refused),
           "note": "Notes saved before the new pattern was deployed reached the officer; notes since then were refused at "
                   "submit, so the agent rewrote them. Both are counted here.",
           "refused_by_new_only": only_new}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print({k: v for k, v in out.items() if k != "refused_by_new_only"})
    for n in facts_refused[:10]:
        print("  FACT REFUSED:", n["note"][:200])


if __name__ == "__main__":
    main()
