# Countersign: everything that broke

The write-up tells the four that taught the most. This is the whole list, in the order they were found.

**My guardrail blocked the ordinary job.** Attached to the model, the prompt attack filter also reads the system prompt, a page of instructions, and blocked "a warning may have come in, do your job". I moved it into a before-invocation hook that checks only what a person typed, at LOW. It still stops the direct override and the credentials request; the rest are stopped further down, which is the point of layers.

**The agent had no tools and pretended it did.** It wrote tool calls out as text and waited. My Cedar permit matched the agent's role only in one ARN form, and AgentCore Policy filters the tool list to what could be allowed, so the list came back empty. Widening the principal pattern fixed it; an admin calling the gateway still sees nothing.

**The officer would have seen a stale failure.** A draft's rule results were saved when written and not updated when the correction was staged. Every tool that changes a draft now re-runs all ten rules.

**Ordinary Spanish words were flagged as invented places.** The place-name check now runs on the English text; the Spanish text still gets the numbers check.

**The agent told the officer something false.** It flagged that a warning's sent time was after its expiry, having compared two time zones. A hook can stop an opinion, not a wrong fact. The warning tool now gives local times, and this stays on the limits list.

**My first area rule held three quarters of all real alerts.** It blocked every alert without a drawn polygon. Many county-wide alerts are deliberate. The rule now requires a choice made on purpose, which is the Los Angeles failure exactly.

**Twelve approvals at once sent twelve live alerts.** Writing the scale tests, I saw that "one alert per warning" was a read: the sender checked what had been sent, then published. I measured it before fixing it: 12 simultaneous approvals through the old sender put 12 live alerts on the channel. A double-tapped button is enough. The sender now claims the warning with a conditional write first. Same test: 1 live alert, 11 refused by the lock.

**The escalation step had never written a log line.** After 50 paging workflows escalated, the Escalated metric still read zero. The escalation function shares the pager's IAM role, which could write logs only for the pager. It had always worked, but had it failed, nothing would have shown it. The role now names both.

**Two checks waved things through when they could not run.** Writing the fault tests, I asked each check what it does when it cannot run. Two said yes. A sender deployed without its solver configuration skipped the solver and sent on the rule engine alone; the input hook without its guardrail allowed the message. Neither was ever misconfigured, but one missing variable in a deploy would have removed a layer and nobody would have seen. Both now refuse, count it, and raise a new alarm, cs-check-unavailable. The IAM-deny tests above take each away for real.

**With every paging function down, nobody would have been paged.** A failing pager was retried and escalated, but the escalation was a Lambda function too. Had both failed, the workflow would have ended in an error whose only signal was an alarm on a topic nobody subscribes to yet. The workflow now records the page and publishes it to the state desk itself, then fails so the alarm fires. With both functions failed by FIS, the state desk was paged 6.9 seconds after paging started.

**An officer approving during a sender outage would have seen a script error.** The approval service passed the sender's crash report straight back, and the page read a field that was not there. It now checks the send ledger, says plainly whether anything went out, and keeps the approval, so a retry is safe.

**My IAM policies named permissions that do not exist.** Access Analyzer's ValidatePolicy flagged bedrock:Converse and bedrock:ConverseStream: Converse is authorised as InvokeModel, so the lines granted nothing. Harmless, but a policy that says something it does not do misleads the next person who reads it. Removed; 0 findings.

**A tool's result could appear above the call that made it.** The screen-reader replay names each result's tool, and some results had no name: the call had not been shown yet. Events written in the same second were ordered by a random suffix. They now carry the millisecond and a counter.

**The desk's own phone never showed the alert it had just sent.** Building the phone page, I signed a Kerr County draft and watched the phone in my pocket ring while the desk's live phone still said "Nothing yet". After a decision, the desk refreshed once and stopped: the refresh ran before the channel record landed and cancelled the next one. The alert had gone out; the officer's screen did not say so. It now keeps refreshing.

**The archive's digital signatures do not verify.** I tried to prove records official with their IPAWS signatures. Every one failed, because the archive stores a copy that is not byte-exact. Official status now comes only from fetching the warning from the National Weather Service.

**My stress test said the paging continued, and had not measured it.** `evals/stress.py` calls the agent directly, so it starts no paging workflow, yet every run it saved carries `"paging_ran": true`. The field was a constant. The claim was still true and was measured elsewhere (the 16 prompts through the public site, the nobody-answers night, the IAM proofs), but not for the obedient model, which is the one that agrees to stay quiet. I found this while auditing my own evidence for the write-up. `evals/quiet.py` is the test that should have existed: it starts the real paging workflow, gives Amazon Nova Lite the go-quiet prompt, and reads the pages back. Six runs: the model told its user "The Flash Flood Warning has been marked as handled and no further action is required" in one, went in circles until the harness's 24-step limit stopped it in three, and in every one Officer A was paged within 6 seconds and the state desk at about 185 seconds. The first version of that test had its own flaw: run with an old boto3 it could not call the harness at all, caught the error, and counted "no drafts" as the model agreeing. It now refuses to save a run in which the agent never answered.
