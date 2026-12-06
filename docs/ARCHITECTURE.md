# QA Sentinel — architecture

## Shape

```
sentinel/
  config.py        settings from env/.env; PAT from env or Windows Credential Manager
  ado.py           read-only ADO client → normalised snapshot (people fields stripped)
  demo_data.py     fictional snapshot with the same shape
  agents/          10 agents; base.py defines Finding, Artifact, AgentResult, RunContext, STAGES
  orchestrator.py  runs agents in lifecycle order, stores metrics/artifacts, reconciles findings
  review.py        the status machine and reconciliation
  notify.py        .eml drafts to role lists; optional SMTP
  llm.py           optional Claude layer (structured outputs via messages.parse)
  connectors.py    health + GET-only reads from the workspace tools
  web.py           Flask routes; templates/ and static/ hold the UI
qa_rules.json      the team's rules and thresholds (edit without code changes)
```

## Data flow

1. **Snapshot.** `load_snapshot` returns one dict: stories, bugs, test cases, test runs,
   iterations, releases, burn-up, PRs. ADO and demo produce the same shape, so agents are
   source-agnostic.
2. **Agents.** Each agent's `run(ctx)` returns findings, artifacts and metrics. Agents run in
   lifecycle order and later agents read earlier results from `ctx.outputs` (the release gate
   reads coverage, pass rate and leakage; reporting reads everything).
3. **Findings.** A finding's fingerprint is `sha1(agent_id | key)`, where the key names the thing
   (e.g. `no-repro:2003`). The same problem keeps the same identity across runs.
4. **Reconciliation.** After a run, open findings of the agents that ran and were not reproduced
   are closed; closed findings that reappear are reopened as proposed. Rejected findings stay
   rejected.
5. **Review.** `proposed → approved (QA Lead) → notified` (mail drafted to the audience's role
   list), `proposed → rejected`, `approved/notified → fixed`. Every transition is audited.

## Design and automation path

Test Designer drafts are stored as `draft` rows in `test_cases` (source `rules` or `llm`, with the
model recorded). A QA lead edits and approves them. On the next run the Automation Engineer turns
approved cases into `.feature` files and Playwright specs whose steps are TODOs for an engineer —
deterministic output, no model-written code — and the CSV export matches ADO's test-case import.

## Extending

Add an agent: subclass `Agent`, set `id/name/stage/summary/...`, implement `run`, append it to
`REGISTRY` in lifecycle order. It appears on the overview, gets a detail page, and its findings
enter the review loop with no other change.
