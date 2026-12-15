"""Durable, role-scoped plans. No platform HTTP endpoints or credentials here."""
from pathlib import Path
from contextlib import contextmanager
import hashlib
import json
import math
import sqlite3
import threading
import time

VERSION = "0.4.0"
KINDS = {"teacher": {"grade", "return"}, "student": {"draft", "submit"}}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


class Engine:
    def __init__(self, data_dir, browser):
        self.path = Path(data_dir) / "operations.sqlite3"
        self.browser = browser
        self.lock = threading.RLock()
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, role TEXT, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, role TEXT, plan TEXT, state TEXT, result TEXT)")
            # A process may have died after the platform accepted a click. Never retry it.
            db.execute("UPDATE operations SET state='unknown' WHERE state='executing'")

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def snapshot(self, role, args=None):
        body = self.browser.call(role, "inspect", args or {})
        body["captured_at"] = time.time()
        sid = digest({"role": role, "body": body})
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?)", (sid, role, encode(body)))
        return {"snapshot_id": sid, **body}

    def prepare(self, role, args):
        if args["kind"] not in KINDS[role]:
            raise ValueError("Operation does not belong to this role")
        with self.db() as db:
            row = db.execute("SELECT body FROM snapshots WHERE id=? AND role=?", (args["snapshot_id"], role)).fetchone()
        if not row:
            raise ValueError("Unknown role-scoped snapshot")
        snap = json.loads(row[0])
        if snap.get("account_generation") != self.browser.account_generation():
            raise ValueError("Snapshot belongs to an old account session; inspect and prepare again")
        if time.time() - snap["captured_at"] > 1800:
            raise ValueError("Snapshot expired; inspect the current page again")
        if not snap.get("session"):
            raise ValueError("No authenticated session detected; log in in the isolated browser")
        context = args["context"]
        required = {"course", "assignment"} | ({"student"} if role == "teacher" else set())
        if set(context) != required or any(not isinstance(v, str) or not v.strip() for v in context.values()):
            raise ValueError("Supply visible course, assignment and (teacher) student identifiers")
        evidence = " ".join(f["text"] for f in snap["frames"])
        if any(v not in evidence for v in context.values()):
            raise ValueError("Context identifiers must be present on the inspected page; do not guess")
        controls = {c["key"]: c for f in snap["frames"] for c in f["controls"]}
        actions = {a["key"]: a for f in snap["frames"] for a in f["actions"]}
        action = actions.get(args["action_id"])
        if not action or action["kind"] != args["kind"]:
            raise ValueError("Choose a matching native action from the current snapshot")
        changes = args.get("changes", [])
        if not isinstance(changes, list) or len(changes) > 200:
            raise ValueError("Invalid changes")
        seen = set()
        for change in changes:
            if set(change) != {"control_id", "value"} or not isinstance(change["value"], str) or len(change["value"]) > 50000:
                raise ValueError("Use control_id and a bounded string value")
            key = change["control_id"]
            control = controls.get(key)
            if key in seen or not control or not control["writable"]:
                raise ValueError("Unknown, repeated or non-writable control")
            seen.add(key)
            if role == "teacher" and control["purpose"] not in {"score", "comment"}:
                raise ValueError("Teacher writes are limited to scores and comments")
            if role == "student" and control["purpose"] != "answer":
                raise ValueError("Student writes are limited to answer controls")
            if control["purpose"] == "score":
                try:
                    value, maximum = float(change["value"]), float(args["max_score"])
                    platform_max = float(control["max"]) if control.get("max") else maximum
                except (TypeError, ValueError, KeyError):
                    raise ValueError("Numeric score and rubric max_score required") from None
                if not all(math.isfinite(x) for x in (value, maximum, platform_max)) or not 0 <= value <= min(maximum, platform_max):
                    raise ValueError("Score outside the rubric or platform range")
        if args["kind"] == "grade" and not changes:
            raise ValueError("A grade plan must contain a score/comment change")
        # Fingerprint excludes capture time; repeat preparation of the same intent reuses its journal row.
        plan = {"kind": args["kind"], "url": snap["url"], "session": snap["session"],
                "account_generation":snap["account_generation"],
                "fingerprint": snap["fingerprint"], "context": context,
                "changes": sorted(changes, key=lambda c: c["control_id"]),
                "expected": [{"control_id": c["control_id"], "before": controls[c["control_id"]]["value"],
                              "after": c["value"]} for c in sorted(changes, key=lambda c: c["control_id"])],
                "action": action, "evidence": args.get("rationale", "")[:20000]}
        if snap.get("page_id"):
            plan["page_id"] = snap["page_id"]
        op = digest({"role": role, "plan": {k:v for k,v in plan.items() if k != "evidence"}})
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO operations VALUES (?,?,?,'prepared',NULL)", (op, role, encode(plan)))
            state = db.execute("SELECT state FROM operations WHERE id=?", (op,)).fetchone()[0]
        return {"operation_id": op, "state": state, "preview": plan,
                "requires_user_confirmation": role == "student" and plan["kind"] == "submit"}

    def get(self, role, op):
        with self.db() as db:
            row = db.execute("SELECT plan,state,result FROM operations WHERE id=? AND role=?", (op, role)).fetchone()
        if not row:
            raise ValueError("Unknown role-scoped operation")
        return json.loads(row[0]), row[1], json.loads(row[2]) if row[2] else None

    def account(self, role, action, args):
        with self.lock:
            before = self.browser.account_generation()
            try:
                return self.browser.account_action(role,action,args.get("request_id"))
            finally:
                # Rotation is durable before closing the browser. Even a lost
                # close response must invalidate prepared writes in BOTH roles.
                if self.browser.account_generation() != before:
                    result = encode({"verified":False,"reason":"Account session changed; inspect and prepare a new plan"})
                    with self.db() as db:
                        db.execute("UPDATE operations SET state='invalidated',result=? WHERE state='prepared'",(result,))

    def execute(self, role, args):
        with self.lock:
            op = args["operation_id"]
            plan, state, result = self.get(role, op)
            if state != "prepared":
                return {"operation_id": op, "state": state, "result": result, "replayed": True}
            if plan.get("account_generation") != self.browser.account_generation():
                raise ValueError("Plan belongs to an old account session; inspect and prepare again")
            if role == "student" and plan["kind"] == "submit" and args.get("confirmation") != "user-approved-final-submission":
                raise ValueError("Show the full preview and obtain the user's final-submission approval first")
            # No write occurs until the complete original page and session are checked again.
            current = self.browser.call(role, "inspect", {"page_id":plan["page_id"]} if plan.get("page_id") else {})
            if current["url"] != plan["url"] or current["session"] != plan["session"] or current["fingerprint"] != plan["fingerprint"]:
                raise ValueError("Stale page/session; inspect and prepare a fresh plan")
            with self.db() as db:
                claimed = db.execute("UPDATE operations SET state='executing' WHERE id=? AND state='prepared'", (op,)).rowcount
            if claimed != 1:
                _, state, result = self.get(role, op)
                return {"operation_id":op,"state":state,"result":result,"replayed":True}
            try:
                result = self.browser.call(role, "execute", plan)
                state = "completed" if result.get("verified") is True else "unknown"
            except Exception:
                # Intentionally suppress browser exception text: URLs may contain session tokens.
                state, result = "unknown", {"verified": False, "reason": "Browser response unavailable; reconcile, never resubmit automatically"}
            with self.db() as db:
                db.execute("UPDATE operations SET state=?,result=? WHERE id=?", (state, encode(result), op))
            return {"operation_id": op, "state": state, "result": result, "replayed": False}

    def reconcile(self, role, args):
        with self.lock:
            op = args["operation_id"]
            plan, state, result = self.get(role, op)
            if state in {"unknown", "executing"}:
                if plan.get("account_generation") != self.browser.account_generation():
                    return {"operation_id":op,"state":state,"result":{
                        "verified":False,"reason":"Account session changed; do not verify this operation using another login"}}
                result = self.browser.call(role, "verify", plan)
                if result.get("verified") is True:
                    state = "completed"
                    with self.db() as db:
                        db.execute("UPDATE operations SET state=?,result=? WHERE id=?", (state, encode(result), op))
            return {"operation_id": op, "state": state, "result": result}
