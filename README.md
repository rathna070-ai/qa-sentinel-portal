# QA Sentinel Portal

![QA Sentinel Portal: ten agents across six QA stages over read-only Azure DevOps](docs/linkedin/qa-sentinel-overview.png)

One portal, ten QA agents, from test design to release. The agents read Azure DevOps (read-only),
turn the data into findings, test cases, automation skeletons and release evidence, and a QA lead
approves every finding before anyone is mailed.

```
Azure DevOps (read-only) ──► 10 agents in 6 stages ──► Review inbox ──► team mail ──► fixed in ADO ──► next run closes it
                               │
                               └─ hands off to the tools already in this workspace when they are running
```

## The lifecycle and its agents

| Stage | Agent | What it does | For | Builds on (your tools) |
|---|---|---|---|---|
| 1 Plan | Requirement Readiness | Definition-of-ready checks: AC present and testable, vague wording, size. Optional Claude deep review per story. | QA Lead | `ui US reviewer`, user-story review prompt |
| 1 Plan | Delivery Risk | Sprint burn-up vs ideal, pod status, blocked work, release burn-up. | Release Manager | SprintGuard utilization agent (reference design) |
| 2 Design | Test Designer | Drafts positive / negative / boundary / security cases from AC (rules or Claude); flags stories built with no tests. | QA Lead | `user-story-to-tests`, `enterprise-testcase-gen`, AI test case generator |
| 2 Design | Hygiene Reviewer | Team QA rules: bugs without repro steps, resolved-without-tests, closed-over-open-bugs, failed runs with no evidence. | QA Lead / Tester | SprintGuard ADO reviewer (reference design) |
| 3 Automate | Automation Engineer | Ranks manual tests worth automating; turns approved cases into Gherkin + Playwright skeletons. | QA Tester | `WebTestToolkit`, Selenium→Playwright convertor |
| 3 Automate | Exploratory Scout | Charters where defects cluster and coverage is thin; pulls the exploratory agent's findings. | QA Tester | `-exploratory-testing-agent` |
| 4 Execute | Execution Analyst | Pass rate by area, failures with no bug, flaky tests; reads the toolkit's latest run. | QA Tester | `WebTestToolkit` execution + failure analysis |
| 5 Analyze | Defect Intelligence | Per-story defect risk (severity, reopens, PR churn, comments), leakage by area, RCA mix. | QA Manager | `DefectDNA`, `ADO-LLM-defect-analyzer`, `AI_Defect_Triage` |
| 6 Release | Regression & Reporting | Regression pack ranked by defect history, weekly digest, QBR pack. | QA Manager | defect analyzer trend narrative |
| 6 Release | Release Readiness Gate | Go / no-go recommendation against `qa_rules.json` thresholds; adds the GenAI gate when configured. | Release Manager | `llm-eval-platform` |

Every agent has a **built-in mode** (works alone, on demo data or ADO) and a **connected mode** when
its tool is running locally (set `TOOL_…_URL` in `.env`). Connectors only send GET requests.

## Run it

```powershell
.\run.ps1                    # creates .venv, installs, starts http://127.0.0.1:5050 on demo data
.\.venv\Scripts\python -m pytest -q      # 20 tests
.\.venv\Scripts\python -m sentinel run   # one headless run, e.g. from Windows Task Scheduler
```

The demo data is a fictional project ("Meridian Care"). To read a real project:

```powershell
copy .env.example .env       # set SENTINEL_DATA_SOURCE=ado, ADO_ORG, ADO_PROJECT, ADO_TEAM
.\.venv\Scripts\python -m sentinel store-pat   # PAT goes to Windows Credential Manager, never to a file
```

Use a PAT with read scopes only: Work Items (Read), Test Management (Read), Code (Read).

To let Claude draft story reviews and test cases, set `SENTINEL_LLM=anthropic` and sign in with
`ant auth login` (or set `ANTHROPIC_API_KEY`). The default model is `claude-opus-5-5`. Without it,
every agent still runs on rules.

## Guarantees, and where they are enforced

| Guarantee | Enforced in | Test |
|---|---|---|
| Never writes to ADO | `ado.assert_read_only` refuses everything except GET and the WIQL query POST | `test_ado_client_refuses_writes` |
| No individual scoring | `ado.strip_people` drops AssignedTo/CreatedBy/… before any agent sees data; reports are per area and pod | `test_people_fields_are_dropped`, `test_no_finding_or_metric_names_a_person` |
| No mail without a QA lead's yes | `review.transition`: only QA Lead may approve; mail is drafted only on approval, to a role list | `test_only_qa_lead_can_approve_and_approval_mails`, `test_tester_role_cannot_approve_via_web` |
| Next run closes fixed work | `review.upsert_findings` closes open findings that no longer reproduce, reopens ones that come back | `test_next_run_closes_what_no_longer_reproduces` |
| Tamper-evident trail | SQLite triggers reject UPDATE/DELETE on `audit` | `test_audit_is_append_only` |
| LLM never writes code or acts | Automation skeletons are deterministic; Claude only drafts data a person reviews | `test_approved_cases_become_gherkin_and_playwright` |

## Known limits

- The ADO data source is written against the REST API (7.1) but has **not been run against a live
  organisation yet**; the demo source exercises every agent. Release burn-up from ADO needs a
  release convention (tag or area) — the release list is empty in ADO mode for now.
- "Acting as" is a role switch for a local, single-user tool. There is no sign-in; put it behind
  SSO before sharing it.
- Mail is written to `outbox/*.eml`; it is only sent when `SENTINEL_SMTP_HOST` is set.
- The server-side refusal fallback (`fallbacks`) is not enabled: `messages.parse` in SDK 2.17 does
  not expose it. A refusal surfaces as "the model declined this request" and the rules engine
  remains available.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the design.
