"""Read-only Azure DevOps REST client.

The portal never writes to ADO. ``_request`` is the only place that touches the network, and it
refuses every method except GET, plus POST to the WIQL query endpoint (a read). People fields
(AssignedTo, CreatedBy, ChangedBy …) are dropped during normalisation, so no agent can ever score
an individual: the agents only see work, areas and pods.
"""
from __future__ import annotations

import base64
import re
from datetime import date
from urllib.parse import quote

import requests

API = "7.1"
READ_ONLY_POST = re.compile(r"/_apis/wit/wiql$")
PEOPLE_FIELDS = {"System.AssignedTo", "System.CreatedBy", "System.ChangedBy",
                 "Microsoft.VSTS.Common.ResolvedBy", "Microsoft.VSTS.Common.ClosedBy",
                 "Microsoft.VSTS.Common.ActivatedBy"}


class ReadOnlyViolation(RuntimeError):
    pass


def assert_read_only(method: str, url: str) -> None:
    path = url.split("?", 1)[0]
    if method.upper() == "GET":
        return
    if method.upper() == "POST" and READ_ONLY_POST.search(path):
        return
    raise ReadOnlyViolation(f"QA Sentinel is read-only: {method} {path} is not allowed")


def strip_people(fields: dict) -> dict:
    return {k: v for k, v in fields.items() if k not in PEOPLE_FIELDS}


def _env_stage(value: str | None) -> str:
    """Normalise a found-in environment: Prod, UAT (incl. pre-prod/staging), QA, or as given."""
    v = (value or "").strip().lower()
    if not v:
        return ""
    if v.startswith("prod"):
        return "Prod"
    if any(k in v for k in ("uat", "pre prod", "preprod", "pre-prod", "staging")):
        return "UAT"
    if any(k in v for k in ("qa", "test", "sit", "dev")):
        return "QA"
    return value.strip()


def _release_of(iteration_path: str) -> str:
    return next((seg for seg in iteration_path.split("\\") if seg.lower().startswith("release")), "")


def _ac_lines(html: str | None) -> list[str]:
    if not html:
        return []
    text = re.sub(r"<(br|/p|/li|/div)[^>]*>", "\n", html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return [ln.strip(" -•\t") for ln in text.splitlines() if ln.strip(" -•\t")]


class AdoClient:
    def __init__(self, org: str, project: str, pat: str, team: str = "", timeout: int = 30):
        if not (org and project and pat):
            raise ValueError("ADO_ORG, ADO_PROJECT and ADO_PAT are required for the ado data source")
        self.org_url = f"https://dev.azure.com/{quote(org)}"
        self.project = project
        self.base = f"{self.org_url}/{quote(project)}"
        self.team = team
        token = base64.b64encode(f":{pat}".encode()).decode()
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Basic {token}", "Accept": "application/json"})
        self.timeout = timeout

    def _request(self, method: str, path: str, **kw) -> dict:
        url = path if path.startswith("http") else f"{self.base}{path}"
        assert_read_only(method, url)
        params = kw.pop("params", {}) or {}
        params.setdefault("api-version", API)
        r = self.session.request(method, url, params=params, timeout=self.timeout, **kw)
        r.raise_for_status()
        return r.json()

    def wiql(self, query: str) -> list[int]:
        data = self._request("POST", "/_apis/wit/wiql", json={"query": query})
        return [w["id"] for w in data.get("workItems", [])]

    def work_items(self, ids: list[int]) -> list[dict]:
        out = []
        for i in range(0, len(ids), 200):
            chunk = ",".join(map(str, ids[i:i + 200]))
            data = self._request("GET", "/_apis/wit/workitems", params={"ids": chunk, "$expand": "relations"})
            out.extend(data.get("value", []))
        return out

    # ----------------------------------------------------------------- snapshot
    def snapshot(self) -> dict:
        ids = self.wiql(
            "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = @project "
            "AND [System.WorkItemType] IN ('User Story','Product Backlog Item','Bug','Test Case') "
            "AND [System.ChangedDate] >= @today - 120")
        items = self.work_items(ids)
        stories, bugs, test_cases = [], [], []
        for wi in items:
            f = strip_people(wi.get("fields", {}))
            kind = f.get("System.WorkItemType")
            area = (f.get("System.AreaPath") or "").split("\\")[-1]
            iteration = f.get("System.IterationPath") or ""
            rels = wi.get("relations") or []
            parent_ids = [int(r["url"].rsplit("/", 1)[-1]) for r in rels
                          if r.get("rel") in ("System.LinkTypes.Hierarchy-Reverse", "Microsoft.VSTS.Common.TestedBy-Reverse",
                                              "System.LinkTypes.Related")]
            pr_count = sum(1 for r in rels if r.get("rel") == "ArtifactLink"
                           and "PullRequestId" in r.get("url", ""))
            base = {"id": wi["id"], "title": f.get("System.Title", ""), "area": area, "pod": area,
                    "state": f.get("System.State", ""), "iteration": iteration,
                    "tags": [t.strip() for t in (f.get("System.Tags") or "").split(";") if t.strip()]}
            if kind in ("User Story", "Product Backlog Item"):
                stories.append({**base, "type": "User Story",
                                "story_points": f.get("Microsoft.VSTS.Scheduling.StoryPoints") or 0,
                                "acceptance_criteria": _ac_lines(f.get("Microsoft.VSTS.Common.AcceptanceCriteria")),
                                "description": re.sub(r"<[^>]+>", "", f.get("System.Description") or ""),
                                "release": _release_of(iteration), "pr_count": pr_count, "files_changed": 0, "comments": []})
            elif kind == "Bug":
                sev = str(f.get("Microsoft.VSTS.Common.Severity") or "3")[:1]
                bugs.append({**base, "type": "Bug", "severity": int(sev) if sev.isdigit() else 3,
                             "found_in": _env_stage(f.get("Custom.FoundInEnv") or f.get("Custom.Environment")
                                                    or f.get("Microsoft.VSTS.Build.FoundIn")),
                             "story_id": parent_ids[0] if parent_ids else None,
                             "created": (f.get("System.CreatedDate") or "")[:10],
                             "closed": (f.get("Microsoft.VSTS.Common.ClosedDate") or "")[:10] or None,
                             "repro_steps": re.sub(r"<[^>]+>", "", f.get("Microsoft.VSTS.TCM.ReproSteps") or ""),
                             "reopened": 0, "comments": [], "rca": f.get("Custom.RCA")})
            elif kind == "Test Case":
                tested = [int(r["url"].rsplit("/", 1)[-1]) for r in rels
                          if r.get("rel") == "Microsoft.VSTS.Common.TestedBy-Reverse"]
                test_cases.append({"id": wi["id"], "title": base["title"], "area": area,
                                   "story_id": tested[0] if tested else None,
                                   "priority": f.get("Microsoft.VSTS.Common.Priority") or 2,
                                   "automated": f.get("Microsoft.VSTS.TCM.AutomationStatus") == "Automated",
                                   "suite": ""})
        iterations = self._iterations()
        runs = self._runs()
        today = date.today().isoformat()
        current = next((i["id"] for i in iterations if i["start"] <= today <= i["end"]),
                       iterations[-1]["id"] if iterations else "")
        releases = {}
        for it in iterations:
            rel = _release_of(it["id"])
            if rel and it["end"]:
                r = releases.setdefault(rel, {"id": rel, "name": rel, "target": it["end"], "iterations": []})
                r["iterations"].append(it["id"])
                r["target"] = max(r["target"], it["end"])
        return {"source": "ado", "project": self.project, "as_of": today,
                "stories": stories, "bugs": bugs, "test_cases": test_cases, "test_runs": runs,
                "iterations": iterations, "releases": sorted(releases.values(), key=lambda r: r["target"], reverse=True), "burnup": {}, "pull_requests": [],
                "current_iteration": current}

    def _default_team(self) -> str:
        data = self._request("GET", f"{self.org_url}/_apis/projects/{quote(self.project)}")
        return (data.get("defaultTeam") or {}).get("name", "")

    def _iterations(self) -> list[dict]:
        team = self.team or self._default_team()
        if not team:
            return []
        data = self._request("GET", f"/{quote(team)}/_apis/work/teamsettings/iterations")
        return [{"id": it["path"], "name": it["name"],
                 "start": (it.get("attributes", {}).get("startDate") or "")[:10],
                 "end": (it.get("attributes", {}).get("finishDate") or "")[:10]}
                for it in data.get("value", [])]

    def _runs(self) -> list[dict]:
        data = self._request("GET", "/_apis/test/runs", params={"includeRunDetails": "true", "$top": 50})
        out = []
        for r in data.get("value", []):
            res = self._request("GET", f"/_apis/test/Runs/{r['id']}/results", params={"$top": 1000})
            results = [{"test_case_id": int(x.get("testCase", {}).get("id") or 0), "outcome": x.get("outcome", "")}
                       for x in res.get("value", [])]
            failed = sum(1 for x in results if x["outcome"] == "Failed")
            att = self._request("GET", f"/_apis/test/Runs/{r['id']}/attachments")
            out.append({"id": r["id"], "name": r.get("name", ""), "area": "", "iteration": r.get("iteration", ""),
                        "completed": (r.get("completedDate") or "")[:10], "results": results,
                        "passed": len(results) - failed, "failed": failed,
                        "has_attachments": bool(att.get("value"))})
        return out
