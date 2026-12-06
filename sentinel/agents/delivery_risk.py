"""Plan stage: Delivery Risk (agent 2 in the reference design). Sprint risk, pod status, release burn-up."""
from __future__ import annotations

from datetime import date

from .base import Agent, AgentResult, Artifact, Finding

DONE = ("Resolved", "Closed")


class DeliveryRisk(Agent):
    id = "delivery_risk"
    name = "Delivery Risk"
    stage = "plan"
    color = "orange"
    summary = ("Sprint risk, pod status and release burn-up, for sprint teams and release boards alike. "
               "Compares completed points with the ideal line and flags blocked work.")
    reads = ["Iterations", "Story points", "Release boards", "Tags"]
    produces = "risk · burn-up"
    audience = "Release Manager"
    builds_on = ["SprintGuard utilization agent (reference design)"]

    def run(self, ctx) -> AgentResult:
        snap, rules = ctx.snapshot, ctx.rules["delivery"]
        res = AgentResult()
        today = date.fromisoformat(snap["as_of"])
        cur = snap.get("current_iteration")
        it = next((i for i in snap["iterations"] if i["id"] == cur), None)
        pods = {}
        if it:
            start, end = date.fromisoformat(it["start"]), date.fromisoformat(it["end"])
            total_days = max(1, (end - start).days + 1)
            elapsed = min(total_days, max(0, (today - start).days + 1))
            stories = [s for s in snap["stories"] if s["iteration"] == cur]
            scope = sum(s["story_points"] or 0 for s in stories)
            done = sum(s["story_points"] or 0 for s in stories if s["state"] in DONE)
            ideal = round(scope * elapsed / total_days, 1)
            gap = round(ideal - done, 1)
            for s in stories:
                p = pods.setdefault(s["pod"], {"scope": 0, "done": 0, "blocked": 0})
                p["scope"] += s["story_points"] or 0
                p["done"] += (s["story_points"] or 0) if s["state"] in DONE else 0
                p["blocked"] += rules["blocked_tag"] in [t.lower() for t in s["tags"]]
            res.metrics = {"sprint": it["name"], "scope_points": scope, "done_points": done,
                           "ideal_points_today": ideal, "gap_points": gap,
                           "days_left": total_days - elapsed, "pods": pods}
            if gap >= rules["at_risk_gap_points"]:
                res.findings.append(Finding(
                    self.id, f"sprint-gap:{cur}", f"{it['name']} is {gap} points behind the ideal line",
                    f"{done}/{scope} points done with {total_days - elapsed} day(s) left; ideal today is {ideal}.",
                    "high" if gap >= 2 * rules["at_risk_gap_points"] else "medium", "Release Manager", it["name"],
                    "Agree scope to drop or move in the next stand-up; tell the release board.",
                    {"done": done, "scope": scope, "ideal": ideal}))
            for s in stories:
                if rules["blocked_tag"] in [t.lower() for t in s["tags"]]:
                    res.findings.append(Finding(
                        self.id, f"blocked:{s['id']}", f"#{s['id']} is blocked in {it['name']}",
                        f"'{s['title']}' ({s['pod']}) carries the blocked tag.", "medium", "Release Manager",
                        f"#{s['id']}", "Name the blocker and its owner team on the board."))
            for pod, p in pods.items():
                if p["scope"] and p["done"] / p["scope"] < 0.25 and elapsed / total_days > 0.4:
                    res.findings.append(Finding(
                        self.id, f"pod-slow:{cur}:{pod}", f"{pod} has delivered {p['done']}/{p['scope']} points",
                        f"Past 40% of {it['name']}, {pod} has under 25% of its points done. This is pod-level "
                        "delivery status, not a measure of any person.", "medium", "Release Manager", pod,
                        "Check whether the pod is waiting on another team or environment."))
        for rel in snap.get("releases", []):
            st = [s for s in snap["stories"] if s.get("release") == rel["id"]]
            scope = sum(s["story_points"] or 0 for s in st)
            done = sum(s["story_points"] or 0 for s in st if s["state"] in DONE)
            days_left = (date.fromisoformat(rel["target"]) - today).days
            res.metrics.setdefault("releases", {})[rel["name"]] = {"scope": scope, "done": done, "days_left": days_left}
            if scope and done / scope < 0.7 and days_left <= 14:
                res.findings.append(Finding(
                    self.id, f"release-burnup:{rel['id']}", f"{rel['name']}: {done}/{scope} points with {days_left} days left",
                    "Release burn-up is under 70% inside the last two weeks.", "high", "Release Manager", rel["name"],
                    "Take a scope decision to the release board this week."))
        series = snap.get("burnup", {}).get(cur, [])
        if series:
            csv = "date,completed,scope\n" + "\n".join(f"{p['date']},{p['completed']},{p['scope']}" for p in series)
            res.artifacts.append(Artifact("csv", f"burnup-{cur}.csv", csv))
        return res
