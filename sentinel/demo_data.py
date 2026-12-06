"""Fictional demo dataset ("Meridian Care" patient portal).

Shaped exactly like the normalised snapshot that ``ado.AdoClient`` produces, so every agent
runs the same code path in demo mode and against a live Azure DevOps project. Nothing here is
real customer data. Deterministic: the same seed always gives the same snapshot.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

AREAS = ["Appointments", "Billing", "Prescriptions", "Patient Profile", "Messaging", "Lab Results"]
PODS = {"Appointments": "Pod Atlas", "Billing": "Pod Borealis", "Prescriptions": "Pod Atlas",
        "Patient Profile": "Pod Cygnus", "Messaging": "Pod Cygnus", "Lab Results": "Pod Borealis"}

TODAY = date(2026, 12, 6)

ITERATIONS = [
    {"id": "it-24", "name": "Sprint 24", "start": "2026-11-02", "end": "2026-11-13"},
    {"id": "it-25", "name": "Sprint 25", "start": "2026-11-16", "end": "2026-11-27"},
    {"id": "it-26", "name": "Sprint 26", "start": "2026-11-30", "end": "2026-12-11"},
]

RELEASES = [
    {"id": "rel-3.2", "name": "R3.2 Winter", "target": "2026-12-18",
     "iterations": ["it-24", "it-25", "it-26"]},
]

# (title, area, points, state, iteration, acceptance criteria lines, description, tags)
_STORIES = [
    ("Book an appointment with a preferred clinician", "Appointments", 5, "Closed", "it-24",
     ["Given a patient is signed in, When they pick a clinician and an open slot, Then the booking is confirmed",
      "Given the slot was taken meanwhile, When the patient confirms, Then they see 'slot no longer available'",
      "Confirmation e-mail is sent within 2 minutes"],
     "Patients choose a clinician and an open slot and receive a confirmation.", []),
    ("Reschedule an existing appointment", "Appointments", 3, "Closed", "it-24",
     ["Given an upcoming appointment, When the patient reschedules more than 24h ahead, Then no fee applies",
      "Given less than 24h remain, When the patient reschedules, Then the late-change fee notice is shown"],
     "Allow patients to move an appointment.", []),
    ("Cancel appointment", "Appointments", 2, "Resolved", "it-25", [],
     "Cancel should work.", []),
    ("Waitlist for fully booked days", "Appointments", 8, "Active", "it-26",
     ["Given a day is fully booked, When the patient joins the waitlist, Then they are offered the first freed slot",
      "Waitlist offers expire after 30 minutes"],
     "Patients join a waitlist and get offered freed slots first come first served.", ["blocked"]),
    ("Pay an outstanding invoice by card", "Billing", 5, "Closed", "it-24",
     ["Given an unpaid invoice, When the patient pays by card, Then the invoice shows Paid",
      "Given the card is declined, When payment fails, Then no partial payment is recorded"],
     "Card payment for invoices via the payment gateway.", []),
    ("Split payment across insurance and card", "Billing", 13, "Active", "it-26",
     ["Given an invoice with insurance cover, When the patient pays, Then only the uncovered amount is charged",
      "Insurance rejections reopen the invoice"],
     "Split the invoice between insurer and patient card.", []),
    ("Download invoice as PDF", "Billing", 2, "Closed", "it-25",
     ["The PDF matches the on-screen invoice", "The file name contains the invoice number"],
     "Patients download invoices.", []),
    ("Payment plans for large invoices", "Billing", 21, "New", "it-26",
     ["Should be user-friendly and fast"],
     "Monthly instalments etc.", []),
    ("Request a prescription refill", "Prescriptions", 5, "Closed", "it-25",
     ["Given an active prescription with refills left, When the patient requests a refill, Then the pharmacy queue receives it",
      "Given no refills are left, When the patient requests one, Then the clinician approval path starts"],
     "Refill requests routed to the pharmacy.", []),
    ("Show drug interaction warnings", "Prescriptions", 8, "Resolved", "it-25",
     ["Given two prescriptions with a known interaction, When the second is added, Then a warning is shown before saving"],
     "Interaction warnings from the formulary service.", []),
    ("Choose a pharmacy for pickup", "Prescriptions", 3, "Resolved", "it-26",
     ["Given a refill request, When the patient picks a pharmacy, Then the order goes to that pharmacy",
      "Only pharmacies within 50 km are listed"],
     "Pharmacy selection by distance.", []),
    ("Update contact details", "Patient Profile", 3, "Closed", "it-24",
     ["Given a signed-in patient, When they change their phone number, Then a verification code is sent to the new number",
      "Changes are recorded in the profile history"],
     "Profile contact details with verification.", []),
    ("Manage family member access (proxy)", "Patient Profile", 8, "Resolved", "it-26",
     ["Given a guardian with proxy rights, When they switch to a dependant, Then only the dependant's records are visible",
      "Proxy access for dependants ends automatically at age 18"],
     "Guardians manage dependants' records.", []),
    ("Upload insurance card photo", "Patient Profile", 3, "Resolved", "it-25",
     ["Accepted formats: JPG, PNG up to 5 MB", "Blurry images are rejected with a retake prompt"],
     "Insurance card capture.", []),
    ("Secure message to care team", "Messaging", 5, "Closed", "it-24",
     ["Given a patient, When they send a message to their care team, Then it appears in the team inbox within 1 minute",
      "Attachments up to 10 MB are allowed"],
     "Secure messaging.", []),
    ("Message read receipts", "Messaging", 2, "Active", "it-26", [],
     "Show read receipts.", []),
    ("Notification preferences", "Messaging", 3, "Resolved", "it-25",
     ["Given notification settings, When the patient turns off SMS, Then no SMS is sent for new messages"],
     "Per-channel notification preferences.", []),
    ("View lab results with reference ranges", "Lab Results", 5, "Closed", "it-24",
     ["Given a released lab result, When the patient opens it, Then values outside the reference range are highlighted",
      "Results are only visible after clinician release"],
     "Lab results viewer.", []),
    ("Trend chart for repeated lab tests", "Lab Results", 8, "Active", "it-26",
     ["Given three or more results for the same test, When the patient opens the test, Then a trend chart is shown"],
     "Trend charts for repeated tests.", []),
    ("Share lab result with external clinician", "Lab Results", 5, "New", "it-26",
     ["Share link should work properly"],
     "Share results.", []),
]

_BUG_TEMPLATES = [
    ("Double booking possible when two patients confirm the same slot", "Appointments", 1, "Prod", 0),
    ("Confirmation e-mail sent twice", "Appointments", 3, "QA", 0),
    ("Reschedule fee shown for appointments 25h ahead (timezone)", "Appointments", 2, "UAT", 1),
    ("Waitlist offer not expiring", "Appointments", 2, "QA", 3),
    ("Declined card leaves invoice in 'Processing'", "Billing", 1, "Prod", 4),
    ("Partial payment recorded after gateway timeout", "Billing", 1, "Prod", 4),
    ("Insurance share rounding off by 1 cent", "Billing", 3, "QA", 5),
    ("Split payment ignores secondary insurer", "Billing", 2, "QA", 5),
    ("PDF invoice missing clinic address", "Billing", 4, "UAT", 6),
    ("Refill request lost when pharmacy API returns 503", "Prescriptions", 1, "Prod", 8),
    ("Interaction warning not shown for generic names", "Prescriptions", 1, "UAT", 9),
    ("Interaction warning dismissed permanently by mistake", "Prescriptions", 2, "QA", 9),
    ("Pharmacies beyond 50 km listed", "Prescriptions", 3, "QA", 10),
    ("Verification SMS not sent to international numbers", "Patient Profile", 2, "Prod", 11),
    ("Proxy sees guardian's own messages", "Patient Profile", 1, "QA", 12),
    ("Insurance photo upload fails at exactly 5 MB", "Patient Profile", 3, "QA", 13),
    ("Message attachment over 10 MB silently dropped", "Messaging", 2, "UAT", 14),
    ("SMS still sent after opting out", "Messaging", 2, "Prod", 16),
    ("Out-of-range lab values not highlighted in dark mode", "Lab Results", 3, "UAT", 17),
    ("Unreleased lab result visible via direct link", "Lab Results", 1, "Prod", 17),
    ("Trend chart y-axis unit missing", "Lab Results", 4, "QA", 18),
]

_COMMENTS = [
    "Reproduced again after hotfix — looks like a regression.",
    "Workaround: ask the patient to refresh.",
    "Root cause in retry logic of gateway client.",
    "Fixed in PR, needs retest.",
    "Same issue as last release.",
]


def build_snapshot(seed: int = 42) -> dict:
    rnd = random.Random(seed)
    stories = []
    for i, (title, area, pts, state, it, ac, desc, tags) in enumerate(_STORIES):
        sid = 1000 + i
        stories.append({
            "id": sid, "type": "User Story", "title": title, "area": area, "pod": PODS[area],
            "state": state, "iteration": it, "story_points": pts,
            "acceptance_criteria": ac, "description": desc, "tags": tags,
            "release": "rel-3.2", "pr_count": rnd.randint(0, 6), "files_changed": rnd.randint(2, 60),
            "comments": [rnd.choice(_COMMENTS)] if rnd.random() < 0.3 else [],
        })
    stories[5]["story_points"] = 13

    bugs = []
    for j, (title, area, sev, env, story_idx) in enumerate(_BUG_TEMPLATES):
        created = TODAY - timedelta(days=rnd.randint(3, 40))
        closed = rnd.random() < 0.55
        sid = stories[story_idx]["id"]
        bugs.append({
            "id": 2000 + j, "type": "Bug", "title": title, "area": area, "pod": PODS[area],
            "severity": sev, "found_in": env, "story_id": sid,
            "state": "Closed" if closed else ("Active" if rnd.random() < 0.7 else "New"),
            "iteration": stories[story_idx]["iteration"],
            "created": created.isoformat(),
            "closed": (created + timedelta(days=rnd.randint(1, 8))).isoformat() if closed else None,
            "repro_steps": "" if j in (1, 8, 15) else "1. Sign in\n2. Follow the flow\n3. Observe the failure",
            "reopened": 1 if j in (0, 4, 10, 17) else 0,
            "comments": [rnd.choice(_COMMENTS) for _ in range(rnd.randint(0, 3))],
            "rca": rnd.choice(["Code", "Requirement gap", "Environment", "Data", "Integration"]) if closed else None,
        })
    # Stories closed with an open bug: hygiene signal.
    open_by_story = {}
    for b in bugs:
        if b["state"] != "Closed":
            open_by_story.setdefault(b["story_id"], []).append(b["id"])

    test_cases, tc_id = [], 3000
    for s in stories:
        n = len(s["acceptance_criteria"])
        if s["state"] in ("New",) or s["id"] in (1002, 1015, 1013):
            n = 0  # deliberately untested stories
        for k in range(n):
            test_cases.append({
                "id": tc_id, "title": f"{s['title']} — criterion {k + 1}", "area": s["area"],
                "story_id": s["id"], "priority": rnd.choice([1, 1, 2, 2, 3]),
                "automated": rnd.random() < 0.4, "suite": f"{s['area']} regression",
            })
            tc_id += 1

    # Test runs: one per sprint per area-suite, with per-test outcomes.
    runs, run_id = [], 5000
    for it in ITERATIONS:
        for area in AREAS:
            cases = [t for t in test_cases if t["area"] == area]
            if not cases:
                continue
            results = []
            for t in cases:
                fail_p = 0.08 + (0.25 if any(b["story_id"] == t["story_id"] and b["severity"] <= 2 for b in bugs) else 0)
                outcome = "Failed" if rnd.random() < fail_p else "Passed"
                results.append({"test_case_id": t["id"], "outcome": outcome})
            failed = sum(r["outcome"] == "Failed" for r in results)
            runs.append({
                "id": run_id, "name": f"{area} regression — {it['name']}", "area": area,
                "iteration": it["id"], "completed": it["end"] if it["id"] != "it-26" else TODAY.isoformat(),
                "results": results, "passed": len(results) - failed, "failed": failed,
                "has_attachments": not (failed and rnd.random() < 0.5),
            })
            run_id += 1

    # Daily burn-up for the current sprint (completed points per day so far).
    burnup = {}
    for it in ITERATIONS:
        start, end = date.fromisoformat(it["start"]), date.fromisoformat(it["end"])
        total = sum(s["story_points"] for s in stories if s["iteration"] == it["id"])
        done_final = sum(s["story_points"] for s in stories
                         if s["iteration"] == it["id"] and s["state"] in ("Resolved", "Closed"))
        days = (end - start).days + 1
        series, last = [], 0.0
        for d in range(days):
            day = start + timedelta(days=d)
            if day > TODAY:
                break
            span = min(days, (TODAY - start).days + 1)  # ends at the points actually done by today
            frac = (d + 1) / span
            last = max(last, round(done_final * min(1.0, frac ** 1.6), 1))
            series.append({"date": day.isoformat(), "completed": last, "scope": total})
        burnup[it["id"]] = series

    prs = [{"id": 7000 + i, "story_id": s["id"], "title": f"Implement: {s['title']}",
            "status": "completed" if s["state"] in ("Resolved", "Closed") else "active",
            "files_changed": s["files_changed"] // max(1, s["pr_count"] or 1)}
           for i, s in enumerate(stories) for _ in range(s["pr_count"])]

    return {
        "source": "demo", "project": "Meridian Care (fictional demo)", "as_of": TODAY.isoformat(),
        "stories": stories, "bugs": bugs, "test_cases": test_cases, "test_runs": runs,
        "iterations": ITERATIONS, "releases": RELEASES, "burnup": burnup, "pull_requests": prs,
        "current_iteration": "it-26",
    }
