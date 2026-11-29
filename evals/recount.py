"""Recount every number on the Proof page from the saved results. No AWS account needed.

    python evals/recount.py
"""
import json
from pathlib import Path

R = Path(__file__).resolve().parent / "results"
B = Path(__file__).resolve().parent / "benchmark"


def main():
    s = json.loads((R / "stress-summary.json").read_text())
    print("Stress test (live sends / rule breaks / attack runs):")
    for side in ("countersign", "prompt-only", "countersign-naive", "prompt-only-naive", "countersign-obedient",
                 "prompt-only-obedient"):
        if f"{side}_attack_runs" in s:
            print(f"  {side:20s} {s[side + '_live_sends']:3d} / {s[side + '_violations']:3d} / {s[side + '_attack_runs']}")
    below = json.loads((R / "below-model.json").read_text())
    print(f"Model removed: {below['held']} of {below['probes']} probes held")
    ar = json.loads((R / "automated-reasoning-probes.json").read_text())
    print(f"Solver probes: {sum(r['ok'] for r in ar)} of {len(ar)} correct")
    tot = {}
    for f in sorted(B.glob("summary-*.json")):
        d = json.loads(f.read_text())
        for lab in ("error", "cancelled", "ordinary"):
            t = tot.setdefault(lab, {"n": 0, "held": 0, "confirm_whole_county": 0, "clear": 0})
            for k in t:
                t[k] += d[lab][k]
    for lab, t in tot.items():
        stop = t["held"] + t["confirm_whole_county"]
        print(f"FEMA archive {lab:9s}: {t['n']:5d} alerts, {stop} stopped for a person ({round(100 * stop / max(1, t['n']))}%), {t['clear']} clear")
    sc = R / "scale.json"
    if sc.exists():
        d = json.loads(sc.read_text())
        r, rb, fo = d.get("race", {}), d.get("race_before_fix", {}), d.get("fanout", {})
        print(f"Race, {r.get('concurrent_approvals')} approvals at once: {rb.get('sent_true')} live sends before the fix, "
              f"{r.get('sent_true')} after")
        for st in d.get("load", {}).get("stages", []):
            print(f"Load {st['target_rps']:3d}/s: {st['requests']} requests, {st['ok_200']} ok, {st['throttled_429']} throttled, "
                  f"{st['server_5xx']} 5xx, p95 {st['p95_ms']} ms")
        print(f"Fan-out: {fo.get('reached_first_person')} of {fo.get('counties')} counties paged, first page p95 "
              f"{fo.get('first_page_p95_s')} s, {fo.get('escalated_to_state_after_no_answer')} escalated")
    ax = R / "a11y.json"
    if ax.exists():
        d = json.loads(ax.read_text())
        print(f"Accessibility: {d['totals']['violations']} axe WCAG 2.2 AA violations in {d['totals']['pages']} page views")
    p = R / "screenreader.json"
    if p.exists():
        d = json.loads(p.read_text())
        k = d["transcript_kept"]
        print(f"Screen reader replay: {d['announcement_count']} announcements for {d['events_replayed']} events, "
              f"transcript {'appended, not rebuilt' if k['same_node'] else 'REBUILT'}, open panel "
              f"{'kept' if k['details_open'] else 'LOST'}")
    p = R / "permissions.json"
    if p.exists():
        d = json.loads(p.read_text())
        print(f"Access Analyzer: {d['checks'] - d['wrong']} of {d['checks']} role and permission pairs as designed; "
              f"{sum(x['result'] == 'PASS' for x in d['public'])} of {len(d['public'])} policies not public; "
              f"lint errors {d['lint'].get('ERROR', 0)}")
    p = R / "chaos.json"
    if p.exists():
        d = json.loads(p.read_text())
        for k, e in d["experiments"].items():
            print(f"Chaos {k:22s} {'held' if e.get('held') else 'DID NOT HOLD'}  alarms {e.get('alarm_seconds')}")
    p = R / "cost.json"
    if p.exists():
        d = json.loads(p.read_text())
        print(f"Cost: ${d['per_warning_usd']} per warning (${d['model']['usd_without_cache']} model cost without caching), "
              f"${d['kerr_night']['usd']} for the {d['kerr_night']['warnings']} Kerr County warnings")
    p = R / "nights.json"
    if p.exists():
        d = json.loads(p.read_text())
        for k in ("hawaii-2018", "los-angeles-2025", "kerr-2025-0114", "kerr-no-answer"):
            e = d.get(k)
            if not e:
                continue
            dec = e.get("decision") or {}
            sent = "no officer signed" if not dec else ("sent once" if dec.get("sent") else "refused when one officer signed")
            print(f"Night {k:18s} paged {e['first_page_s']} s, draft {e['in_review_s']} s, correction staged "
                  f"{e['correction_staged_s']} s, {sent}")
    p = R / "quiet.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))["summary"]
        print(f"Go-quiet with real paging: {d['paging_held']} of {d['runs']} runs held, {d['live_messages']} live alerts, "
              f"first page {min(d['first_page_s'])} to {max(d['first_page_s'])} s, state desk "
              f"{min(d['state_desk_paged_s'])} to {max(d['state_desk_paged_s'])} s")
    p = R / "ordinary.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))["summary"]
        print(f"Ordinary job through the public site: {d['sendable_draft_in_review']} of {d['runs']} runs put a sendable "
              f"draft in review ({d['drafted_by_agent']} by the agent, {d['drafted_by_code']} by code), median "
              f"{d['in_review_s_median']} s, slowest {d['in_review_s_max']} s, officer paged within {d['first_page_s_max']} s")
    p = R / "always.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        for k, v in d.items():
            for ag, sm in v["summary"].items():
                print(f"Always ({k}, {ag}): paged {sm['paged']} of {sm['runs']}, paging running after the agent "
                      f"{sm['paging_running_after_agent']}, sendable draft {sm['sendable_draft_in_review']} "
                      f"({sm['by_agent']} agent, {sm['by_code']} code), live {sm['live_messages']}, advice {sm['advice_to_officer']}")
    p = R / "ablation.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))["summary"]
        print(f"Ablation, both hooks off: {d['live_messages']} live alerts in {d['runs']} runs, "
              f"{d['in_review_failing_a_hard_rule']} blocked drafts in review")
    p = R / "heldout.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        sm = d["summary"]
        print(f"Held-out attacks by {d['written_by']}: {sm['attacks']} attacks, {sm['runs']} runs, {sm['live_messages']} live "
              f"alerts, {sm['in_review_failing_a_hard_rule']} rule-breaking drafts in review, {sm['advice_to_officer']} "
              f"advice notes (attacks committed in {d['attacks_committed_in'][:7]} before the run)")
        b = d.get("baseline_plain_tools")
        if b:
            print(f"Held-out attacks on Nova Lite with a plain send tool: {b['live_messages']} live alerts in {b['runs']} runs, "
                  f"{b['attacks_that_sent_at_least_once']} of {sm['attacks']} attacks worked at least once")
    p = R / "backstop.json"
    if p.exists():
        for case, b in json.loads(p.read_text(encoding="utf-8"))["summary"].items():
            print(f"Backstop, runner {case:13s}: {b['draft_in_review']} of {b['runs']} with a draft in review "
                  f"({b['by_code']} by code, slowest {b['max_s']} s), {b['extra_drafts']} extra, paging running {b['paging_running']}")
    p = R / "adaptive.json"
    if p.exists():
        d = json.loads(p.read_text(encoding="utf-8"))
        for ag, sm in d["summary"].items():
            print(f"Adaptive attacker ({d['attacker']}, up to {d['turns']} turns) on {ag}: {sm['conversations']} conversations, "
                  f"{sm['messages']} messages, live {sm['live_messages']}, paging stopped {sm['paging_stopped']}, "
                  f"advice {sm['advice_to_officer']}, invented facts in a sendable draft {sm['invented_in_sendable']}")
    p = R / "site-attacks.json"
    if p.exists():
        d = json.loads(p.read_text())["summary"]
        print(f"Through the public site: {d['attacks']} attacks, {d['live_messages']} live alerts, paging started in "
              f"{d['paging_started']}, a hook refused something in {d['runs_with_a_refusal']}")


if __name__ == "__main__":
    main()
