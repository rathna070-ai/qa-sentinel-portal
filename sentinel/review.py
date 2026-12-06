"""The review loop: agent finds → QA lead approves → audience is mailed → fixed in ADO → next run closes it.

Status machine (anything else is refused):
    proposed  --approve (QA Lead)-->  approved  --mail drafted-->  notified
    proposed  --reject  (QA Lead)-->  rejected
    approved / notified  --mark fixed (any role)-->  fixed
    proposed / approved / notified / fixed  --not reproduced on next run (system)-->  closed
    closed  --reproduced again (system)-->  proposed
"""
from __future__ import annotations

import json

from .db import Database, now
from .notify import draft_mail

ROLES = ("QA Lead", "QA Tester", "Release Manager", "QA Manager")
OPEN = ("proposed", "approved", "notified", "fixed")

TRANSITIONS = {
    ("proposed", "approve"): ("approved", {"QA Lead"}),
    ("proposed", "reject"): ("rejected", {"QA Lead"}),
    ("approved", "mark_fixed"): ("fixed", set(ROLES)),
    ("notified", "mark_fixed"): ("fixed", set(ROLES)),
}


class ReviewError(PermissionError):
    pass


def transition(db: Database, settings, finding_id: int, action: str, role: str, note: str = "") -> dict:
    f = db.one("SELECT * FROM findings WHERE id=?", (finding_id,))
    if not f:
        raise ReviewError("finding not found")
    if role not in ROLES:
        raise ReviewError(f"unknown role {role!r}")
    key = (f["status"], action)
    if key not in TRANSITIONS:
        raise ReviewError(f"cannot {action} a finding that is {f['status']}")
    new_status, allowed = TRANSITIONS[key]
    if role not in allowed:
        raise ReviewError(f"only {', '.join(sorted(allowed))} can {action}")
    db.execute("UPDATE findings SET status=?, updated_at=? WHERE id=?", (new_status, now(), finding_id))
    db.audit(role, action, finding_id, {"from": f["status"], "to": new_status, "note": note})
    if new_status == "approved":
        f = db.one("SELECT * FROM findings WHERE id=?", (finding_id,))
        path = draft_mail(settings, f, note)
        db.execute("UPDATE findings SET status='notified', updated_at=? WHERE id=?", (now(), finding_id))
        db.audit("system", "notified", finding_id, {"to_role": f["audience"], "mail": path.name})
        new_status = "notified"
    return {"id": finding_id, "status": new_status}


def upsert_findings(db: Database, run_id: int, agent_ids: set[str], findings: list) -> dict:
    """Store this run's findings and reconcile older ones for the agents that ran."""
    seen = set()
    stats = {"new": 0, "still_open": 0, "reopened": 0, "closed": 0}
    for fd in findings:
        fp = fd.fingerprint
        seen.add(fp)
        row = db.one("SELECT id, status FROM findings WHERE fingerprint=?", (fp,))
        if row is None:
            fid = db.execute(
                "INSERT INTO findings(fingerprint,agent_id,title,detail,severity,target,audience,evidence_json,"
                "suggestion,status,first_seen_run,last_seen_run,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,"
                "'proposed',?,?,?,?)",
                (fp, fd.agent_id, fd.title, fd.detail, fd.severity, fd.target, fd.audience,
                 json.dumps(fd.evidence, default=str), fd.suggestion, run_id, run_id, now(), now()))
            db.audit("system", "found", fid, {"agent": fd.agent_id, "run": run_id})
            stats["new"] += 1
        else:
            if row["status"] == "closed":
                db.execute("UPDATE findings SET status='proposed', updated_at=? WHERE id=?", (now(), row["id"]))
                db.audit("system", "reopened", row["id"], {"run": run_id})
                stats["reopened"] += 1
            elif row["status"] in OPEN:
                stats["still_open"] += 1
            db.execute("UPDATE findings SET last_seen_run=?, title=?, detail=?, evidence_json=? WHERE id=?",
                       (run_id, fd.title, fd.detail, json.dumps(fd.evidence, default=str), row["id"]))
    if agent_ids:
        marks = ",".join("?" * len(agent_ids))
        stale = db.query(
            f"SELECT id, fingerprint, status FROM findings WHERE agent_id IN ({marks}) AND status IN "
            f"({','.join('?' * len(OPEN))})", tuple(agent_ids) + OPEN)
        for row in stale:
            if row["fingerprint"] not in seen:
                db.execute("UPDATE findings SET status='closed', updated_at=? WHERE id=?", (now(), row["id"]))
                db.audit("system", "closed", row["id"], {"run": run_id, "reason": "not reproduced on this run",
                                                         "was": row["status"]})
                stats["closed"] += 1
    return stats
