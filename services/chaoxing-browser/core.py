"""Durable, role-scoped plans. No platform HTTP endpoints or credentials here."""
from pathlib import Path
from contextlib import contextmanager
import hashlib
import json
import math
import sqlite3
import threading
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

VERSION = "0.4.163"
KINDS = {"teacher": {"grade", "return"}, "student": {"draft", "submit"}}


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def teacher_review_policy(snap, action, controls, changes, args):
    """Derive native effects before writes; approvals stay bound to this preview."""
    index=int(action['key'].split(':',1)[0][1:])
    frame=next((f for f in snap['frames'] if f['index']==index),None)
    limits=frame.get('review_limits') if frame else None
    if not limits or not all(k in limits for k in ('full_score','passing_score','total_score','total_terms','required_scores')):
        raise ValueError('Native teacher review limits unavailable; inspect the paired updated service')
    for name in ('allow_platform_return','allow_zero_grade'):
        if name in args and type(args[name]) is not bool:raise ValueError('Teacher authorizations must be explicit booleans')
    values={controls[c['control_id']].get('binding',{}).get('id'):c['value'] for c in changes}
    def number(value):
        try:
            if not str(value).strip():raise InvalidOperation()
            result=Decimal(str(value).strip())
            if not result.is_finite():raise InvalidOperation()
            return result
        except (InvalidOperation,ValueError):raise ValueError('Native review has an empty or invalid score; complete the missing grading first') from None
    for item in limits['required_scores']:
        number(values.get(item['id'],item['value']))
    total_change=next((c['value'] for c in changes if controls[c['control_id']].get('review_total')),None)
    if total_change is not None:total=number(total_change)
    elif any(controls[c['control_id']].get('counts_toward_total') for c in changes):
        if not limits['total_terms']:raise ValueError('Native total cannot be derived; inspect the page again')
        total=sum((number(values.get(t['id'],t['value']) or '0') for t in limits['total_terms']),Decimal(0)).quantize(Decimal('.1'),rounding=ROUND_HALF_UP)
    else:total=number(limits['total_score'])
    maximum,passing=number(limits['full_score']),number(limits['passing_score'])
    if not 0<=total<=maximum or passing<0:raise ValueError('Native review score outside platform limits')
    return {'final_score':str(total),'passing_score':str(passing),'return_possible':total<passing,'zero_score':total==0,
            'allow_return':args.get('allow_platform_return') is True,'allow_zero':args.get('allow_zero_grade') is True,
            'incomplete_policy':'complete-missing-grading-first'}


def stopped_before_input(result):
    # This single stage surrounds only the pending-row assertion in the
    # bridge, before setFields. Counters alone cannot exclude an autosave.
    return (isinstance(result,dict) and result.get('verified') is False
            and result.get('receipt_state')=='UNKNOWN' and result.get('native_submit_acknowledged') is False
            and 'unexpected_platform_return' not in result
            and encode(result.get('execution_trace')) == encode({
                'stage':'PENDING_NATIVE_ROW','field':None,'changed':0,
                'grade_click':0,'provider_posts':0,'receipt':0}))


def correction_parent(db, scope, generation):
    """Keep the original verified claim intact. An unknown attempt never qualifies."""
    source=scope.get('selection',{})
    parent=source.get('correction_of')
    if not parent or not scope.get('answer_scope') or source.get('roster_filter')!='graded':
        raise ValueError('Select the original confirmed operation from its graded roster')
    old=db.execute("""SELECT o.plan,o.result FROM native_review_claims c JOIN operations o ON c.operation_id=o.id
        WHERE c.answer_scope=? AND c.operation_id=? AND o.role='teacher' AND o.state='completed'""",
        (scope['answer_scope'],parent)).fetchone()
    if not old or not old[1]:
        raise ValueError('Confirmed original per-answer grading claim required')
    prior=json.loads(old[0])
    receipt=json.loads(old[1])
    previous=prior.get('native_scope',{})
    original=previous.get('selection',{})
    baseline=scope.get('correction') or {}
    old_essay=[c for c in prior.get('expected',[]) if c['purpose']=='score' and
               c.get('binding')==baseline.get('field') and not c.get('binding',{}).get('objective_menu')]
    if len(old_essay)!=1 or Decimal(old_essay[0]['after'])!=Decimal('5.7'):
        raise ValueError('Original question 15 binding and persisted prior value required')
    if previous.get('document')!=scope.get('document'):
        raise ValueError('The confirmed original form or immutable submitted work differs')
    if (not prior.get('native_scope',{}).get('document') or not baseline.get('field') or
            receipt.get('verified') is not True or receipt.get('receipt_state')!='SUBMITTED_VERIFIED'
            or receipt.get('native_submit_acknowledged') is not True or receipt.get('platform_returned')
            or receipt.get('unexpected_platform_return') or prior.get('kind')!='grade'
            or prior.get('account_generation')!=generation or prior.get('session')!=scope.get('account')
            or previous.get('account')!=scope['account'] or previous.get('answer_scope')!=scope['answer_scope']
            or previous.get('source_context')!=scope.get('source_context')
            or original.get('view')!='review_native_grade' or original.get('roster_filter') or original.get('correction_of')
            or any(not source.get(k) or source[k]!=original.get(k) for k in ('course_name','class_name','assignment_title'))
            or Decimal(prior['review_policy']['final_score'])!=Decimal(baseline['original'])):
        raise ValueError('Prior verified submission, original score or scoped identity mismatch')
    return parent


def correction_policy(scope, frame, plan):
    base=scope['correction']
    policy=plan['review_policy']
    original=Decimal(base['original'])
    terms=frame['review_limits']['total_terms']
    if any(not str(v.get('value','')).strip() for v in terms):
        raise ValueError('A correction requires every existing grade')
    native=plan['action']['native']
    if (len(plan['expected'])!=1 or len(terms)!=15 or len(base['terms'])!=15 or
            not base.get('stamp') or not base.get('comments') or not base.get('field',{}).get('id') or
            not base['field'].get('name') or native.get('after_submit')!='stay' or policy['return_possible'] or
            policy['allow_return'] or policy['allow_zero'] or policy['zero_score'] or
            original not in (94,Decimal('97.7'),99) or Decimal(policy['final_score'])!=original+1 or
            Decimal(frame['review_limits']['total_score'])!=original or
            sum(map(Decimal,base['terms']))!=original or Decimal(base['terms'][14])!=Decimal('5.7') or
            any(Decimal(v['value'])!=Decimal(start) for v,start in zip(terms,base['terms']))):
        raise ValueError('Correction requires every original score and an exact +1 provider total')
    expected=plan['expected'][0]
    if (expected['purpose']!='score' or expected.get('binding')!=base['field'] or
            not expected['control_id'].startswith('f0:c') or
            any(terms[14].get(k)!=v for k,v in base['field'].items()) or
            sum(t.get('id')==base['field']['id'] for t in terms)!=1 or
            Decimal(expected['before'])!=Decimal('5.7') or expected['after']!='6.7'):
        raise ValueError('Only question 15 may change from 5.7 to 6.7')


def preinput_owner(db, plan):
    # Never release an answer into an unclaimed state. Only the identical
    # original intent, in its still registered tab, can take over this claim.
    row=db.execute('''SELECT o.id,o.plan,o.result FROM native_review_claims c
        JOIN operations o ON o.id=c.operation_id WHERE c.answer_scope=?
        AND o.role='teacher' AND o.state='unknown' ''',(plan['native_scope']['answer_scope'],)).fetchone()
    if not row or not row[2] or not stopped_before_input(json.loads(row[2])):
        return None
    def intent(body):
        return encode({k:v for k,v in body.items() if k not in ('evidence','preinput_parent')})
    return row[0] if intent(json.loads(row[1]))==intent(plan) else None


def check_initial_fields(plan, evidence):
    probe=evidence.get('receipt_probe') or {}
    if (evidence.get('verified') is not False or probe.get('stage')!='ACK_MISSING'
            or probe.get('acknowledged') is not False or probe.get('readback_get')!=1
            or probe.get('live_document')!='BOUND' or probe.get('live_identity') is not True
            or probe.get('baseline_equal') is not True):
        raise ValueError('Initial native document, totals or account not confirmed; keep original claim')
    for rows in (probe.get('local'),evidence.get('readback')):
        if not isinstance(rows,list) or len(rows)!=len(plan['expected']) or not rows:
            raise ValueError('Missing initial grade evidence; keep original claim')
        for change,item in zip(plan['expected'],rows):
            if (item.get('control_id')!=change['control_id'] or item.get('slots')!=1
                    or item.get('from')!=('TOTAL_TERM' if change.get('binding',{}).get('objective_menu') else 'CONTROL')
                    or (change['purpose']=='score' and (item.get('exact_initial') is not True
                         or item.get('observed_type') not in ('EMPTY','ZERO','POSITIVE')))
                    or (change['purpose']!='score' and item.get('initial') is not True)):
                raise ValueError('Initial grade value changed or ambiguous; keep original claim')


class Engine:
    def __init__(self, data_dir, browser):
        self.path = Path(data_dir) / "operations.sqlite3"
        self.browser = browser
        # Browser-generated receipts are process-local. No requested URL or
        # client-supplied metadata can register a native review page.
        self._review_tabs = {}
        self.lock = threading.RLock()
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, role TEXT, body TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS operations (id TEXT PRIMARY KEY, role TEXT, plan TEXT, state TEXT, result TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS native_review_claims (answer_scope TEXT PRIMARY KEY, operation_id TEXT UNIQUE)")
            db.execute("""CREATE TABLE IF NOT EXISTS native_correction_claims (
                answer_scope TEXT PRIMARY KEY, parent_id TEXT UNIQUE NOT NULL, operation_id TEXT UNIQUE NOT NULL)""")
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

    def open_native_review(self, role, args):
        if role != 'teacher' or args.get('view') != 'review_native_grade':
            raise ValueError("A pending teacher row is required")
        if args.get('roster_filter') or 'correction_of' in args:
            with self.db() as db:
                row=db.execute("SELECT state FROM operations WHERE id=? AND role='teacher'",(args.get('correction_of'),)).fetchone()
            if not row or row[0]!='completed' or args.get('roster_filter')!='graded':
                raise ValueError('Select a confirmed original grading operation')
        page = self.browser.call(role, "browse", args)
        if (page.get("control_probe") and page.get("tab_closed") is not False and not page.get("page_id")
                and page.get("submitted") is False and page.get("write_enabled") is False):
            return page
        proof = page.pop("source_binding", None)
        if (not proof or proof.get("selection") != args or proof.get("page_id") != page.get("page_id")
                or not all(proof.get(key) for key in ("account", "native_evidence", "destination", "document", "material_digest", "answer_scope"))):
            raise ValueError("Missing pending student row evidence")
        generation=self.browser.account_generation()
        if page.get("account_generation")!=generation:
            raise ValueError("Account changed while opening the native review")
        if bool(args.get('correction_of'))!=bool(proof.get('correction')):
            raise ValueError('Correction provenance is missing')
        if proof.get('correction'):
            with self.db() as db:
                correction_parent(db,proof,generation)
        self._review_tabs[proof["page_id"]] = {**proof,"account_generation":generation}
        return {**page,"binding_verified":True,"evidence_source":"VERIFIED_GRADED_ROW" if proof.get('correction') else "NATIVE_PENDING_ROW"}

    def checked_native_review(self, role, evidence):
        if role != 'teacher' or self._review_tabs.get(evidence.get('page_id')) != evidence or not evidence.get('account'):
            raise ValueError("Native review tab is no longer registered")
        return self.inspect_bound_native(role,evidence)

    def inspect_bound_native(self, role, evidence):
        if evidence.get('account_generation') != self.browser.account_generation():
            raise ValueError("Account changed after the roster selection")
        current = self.browser.call(role,"inspect",{"page_id":evidence["page_id"],"native_scope":evidence})
        if current.get("account_generation") != evidence["account_generation"] or current.get("session") != evidence["account"] or current.get("page_id") != evidence["page_id"] or digest(current["url"]) != evidence["destination"]:
            raise ValueError("Native review evidence changed on readback")
        return current

    def recover_preinput_tab(self, role, body):
        # Process restarts erase the in-memory registration. Rebind only the
        # same browser-issued page to the journal's original pending-row proof.
        if role!='teacher' or not body.get('native_receipt_required') or not body.get('page_id'):
            return None
        with self.db() as db:
            rows=db.execute('''SELECT o.plan FROM operations o JOIN native_review_claims c
                ON o.id=c.operation_id WHERE o.role='teacher' AND o.state='unknown'
                AND json_extract(o.plan,'$.page_id')=? LIMIT 2''',(body['page_id'],)).fetchall()
            if len(rows)!=1:
                return None
            plan=json.loads(rows[0][0])
            proof=plan.get('native_scope')
            if not proof or not preinput_owner(db,plan):
                return None
        if any(plan.get(k)!=body.get(k) for k in ('account_generation','session','url','page_id','fingerprint')):
            return None
        live=self.inspect_bound_native(role,proof)
        if live.get('fingerprint')!=plan['fingerprint'] or not live.get('native_receipt_required'):
            return None
        self._review_tabs[live['page_id']]=proof
        return live

    def snapshot(self, role, args=None):
        if set(args or {}) - {"page_id"}:
            raise ValueError("Select only an existing teacher or student page")
        proof = self._review_tabs.get((args or {}).get("page_id"))
        if proof:
            body = self.checked_native_review(role,proof)
        else:
            body = self.browser.call(role, "inspect", args or {})
            proof = self._review_tabs.get(body.get("page_id"))
            if proof:
                body = self.checked_native_review(role,proof)
        if body.get("native_receipt_required") and not proof:
            recovered=self.recover_preinput_tab(role,body)
            if recovered:
                body=recovered
                proof=self._review_tabs[body['page_id']]
        if body.get("native_receipt_required") and not proof:
            raise ValueError("Reopen the grade page through the current pending roster row")
        if proof:
            body["native_scope"] = proof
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
        binding=snap.get('native_scope')
        if binding:
            if role!='teacher' or args["kind"]!='grade' or context!=binding["source_context"]:
                raise ValueError("Course, assignment and student must match the native source receipt")
            live=self.checked_native_review(role,binding)
            if any(live[k]!=snap[k] for k in ('url','session','fingerprint','page_id')):
                raise ValueError("The live native page has changed since its snapshot")
        elif any(v not in evidence for v in context.values()):
            raise ValueError("Context identifiers must be present on the inspected page; do not guess")
        controls = {c["key"]: c for f in snap["frames"] for c in f["controls"]}
        actions = {a["key"]: a for f in snap["frames"] for a in f["actions"]}
        action = actions.get(args["action_id"])
        if not action or action["kind"] != args["kind"]:
            raise ValueError("Choose a matching native action from the current snapshot")
        if binding and (action.get("native",{}).get("handler")!="markAction" or action.get("native",{}).get("mode")!=1):
            raise ValueError("Only the original stay-on-answer review action is permitted")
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
        menus=[ch for ch in changes if controls[ch["control_id"]].get("binding",{}).get("objective_menu")]
        if menus:
            if not binding or args["kind"]!='grade':
                raise ValueError("Native objective menus require a bound pending answer")
            if any(controls[ch['control_id']].get('review_total') for ch in changes):
                raise ValueError("Native per-item scoring requires the provider-computed total")
            for change in menus:
                control=controls[change['control_id']]
                if (change['value'] not in control['platform_choices'] or not control.get('counts_toward_total') or
                        Decimal(change['value'])==Decimal(control['value'])):
                    raise ValueError("Use one exact provider choice for this objective question")
        if args["kind"] == "grade" and not changes:
            raise ValueError("A grade plan must contain a score/comment change")
        review_policy=teacher_review_policy(snap,action,controls,changes,args) if role=='teacher' and action.get('native',{}).get('handler')=='markAction' else None
        # Fingerprint excludes capture time; repeat preparation of the same intent reuses its journal row.
        plan = {"kind": args["kind"], "url": snap["url"], "session": snap["session"],
                "account_generation":snap["account_generation"],
                "fingerprint": snap["fingerprint"], "context": context,
                "changes": sorted(changes, key=lambda c: c["control_id"]),
                "expected": [{"control_id": c["control_id"], "before": controls[c["control_id"]]["value"],
                              "after": c["value"],"purpose":controls[c["control_id"]]["purpose"],**({"binding":controls[c["control_id"]]["binding"]} if controls[c["control_id"]].get("binding") else {})}
                             for c in sorted(changes, key=lambda c: c["control_id"])],
                "action": action, "evidence": args.get("rationale", "")[:20000]}
        if binding:
            if not review_policy:
                raise ValueError("A validated platform grading policy is required")
            plan["native_scope"]=binding
        if review_policy:plan['review_policy']=review_policy
        if snap.get("page_id"):
            plan["page_id"] = snap["page_id"]
        if binding:
            with self.db() as db:
                if binding.get('correction'):
                    correction_policy(binding,snap['frames'][0],plan)
                    plan['correction_of']=correction_parent(db,binding,plan['account_generation'])
                    plan['correction_protocol']='BOUND_SINGLE_TERM_V1'
                    parent=None
                else:
                    parent=preinput_owner(db,plan)
            if parent:
                # A fresh preview gives the caller a new explicit operation.
                # Replaying the old ID always returns its journal entry.
                plan['preinput_parent']=parent
        op = digest({"role": role, "plan": {k:v for k,v in plan.items() if k != "evidence"}})
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO operations VALUES (?,?,?,'prepared',NULL)", (op, role, encode(plan)))
            state = db.execute("SELECT state FROM operations WHERE id=?", (op,)).fetchone()[0]
        approvals=[]
        if review_policy:
            if review_policy['return_possible'] and not review_policy['allow_return']:approvals.append('teacher-return')
            if review_policy['zero_score'] and not review_policy['allow_zero']:approvals.append('teacher-zero-grade')
        return {"operation_id": op, "state": state, "preview": plan,
                "requires_user_confirmation":bool(approvals) or role == "student" and plan["kind"] == "submit",
                **({'required_teacher_approvals':approvals} if review_policy else {})}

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
            execution_plan=plan
            if plan.get('review_policy'):
                policy=dict(plan['review_policy']);confirmation=args.get('confirmation')
                return_ok=policy['allow_return'] or confirmation in ('user-approved-teacher-return','user-approved-zero-grade-and-return')
                zero_ok=policy['allow_zero'] or confirmation in ('user-approved-zero-grade','user-approved-zero-grade-and-return')
                if policy['return_possible'] and not return_ok:raise ValueError('This grading may return work below the passing score; show the preview and obtain explicit return authorization first')
                if policy['zero_score'] and not zero_ok:raise ValueError('Show the zero-grade preview and obtain explicit zero-grade submission authorization first')
                policy.update(allow_return=return_ok,allow_zero=zero_ok);execution_plan={**plan,'review_policy':policy}
            # No write occurs until the complete original page and session are checked again.
            if plan.get("native_scope"):
                current = self.checked_native_review(role,plan["native_scope"])
            else:
                current = self.browser.call(role, "inspect", {"page_id":plan["page_id"]} if plan.get("page_id") else {})
            if current["url"] != plan["url"] or current["session"] != plan["session"] or current["fingerprint"] != plan["fingerprint"]:
                raise ValueError("Stale page/session; inspect and prepare a fresh plan")
            parent=plan.get('preinput_parent')
            if plan.get('native_scope',{}).get('correction') or plan.get('correction_of'):
                if not plan.get('correction_of') or plan.get('correction_protocol')!='BOUND_SINGLE_TERM_V1' or parent:
                    raise ValueError('Inspect and prepare a fresh approved correction')
                correction_policy(plan['native_scope'],current['frames'][0],execution_plan)
            if parent:
                with self.db() as db:
                    if parent!=preinput_owner(db,plan):
                        raise ValueError('Prior grading claim changed; reconcile the original operation')
                # checked_native_review just re-read the unique pending row
                # and exact original fingerprint. Compare an inert GET as well.
                baseline=current['frames'][0]['review_limits']
                evidence=self.browser.call(role,'verify',{**plan,'initial_limits':baseline})
                check_initial_fields(plan,evidence)
                if plan['account_generation']!=self.browser.account_generation():
                    raise ValueError('Account changed during initial-state readback')
            with self.db() as db:
                if plan.get('correction_of'):
                    db.execute('BEGIN IMMEDIATE')
                    scoped=plan['native_scope']
                    if correction_parent(db,scoped,plan['account_generation'])!=plan['correction_of']:
                        raise ValueError('The original grading claim changed')
                    db.execute('INSERT OR IGNORE INTO native_correction_claims VALUES (?,?,?)',
                               (scoped['answer_scope'],plan['correction_of'],op))
                    owner=db.execute('SELECT operation_id FROM native_correction_claims WHERE answer_scope=?',
                                     (scoped['answer_scope'],)).fetchone()
                    if not owner or owner[0]!=op:
                        raise ValueError('This answer already has a correction attempt; reconcile without retrying')
                elif parent:
                    db.execute('BEGIN IMMEDIATE')
                    if parent!=preinput_owner(db,plan):
                        raise ValueError('Previous operation is locked; reconcile the original operation')
                    prior=db.execute("UPDATE operations SET state='stopped_before_input' WHERE id=? AND state='unknown'",(parent,)).rowcount
                    moved=db.execute('UPDATE native_review_claims SET operation_id=? WHERE answer_scope=? AND operation_id=?',
                                     (op,plan['native_scope']['answer_scope'],parent)).rowcount
                    if prior!=1 or moved!=1:
                        raise ValueError('Original grading claim changed')
                elif plan.get('native_scope'):
                    # Persist the per-answer receipt and execution claim in one
                    # transaction. A changed plan or reopened tab cannot retry
                    # another operation whose outcome may already be final.
                    db.execute("INSERT OR IGNORE INTO native_review_claims VALUES (?,?)",
                               (plan['native_scope']['answer_scope'],op))
                    owner=db.execute("SELECT operation_id FROM native_review_claims WHERE answer_scope=?",
                                     (plan['native_scope']['answer_scope'],)).fetchone()
                    if not owner or owner[0]!=op:
                        raise ValueError("This submission already has a grading attempt; reconcile the prior operation")
                claimed = db.execute("UPDATE operations SET state='executing' WHERE id=? AND state='prepared'", (op,)).rowcount
                if parent and claimed!=1:
                    raise ValueError('Continuation was already claimed')
            if claimed != 1:
                _, state, result = self.get(role, op)
                return {"operation_id":op,"state":state,"result":result,"replayed":True}
            try:
                result = self.browser.call(role, "execute", execution_plan)
                state = "completed" if result.get("verified") is True else "unknown"
            except Exception:
                # Intentionally suppress browser exception text: URLs may contain session tokens.
                state, result = "unknown", {"verified": False, "reason": "Browser response unavailable; reconcile, never resubmit automatically"}
            if plan.get('native_scope'):
                result.setdefault('receipt_state','SUBMITTED_VERIFIED' if state=='completed' else 'UNKNOWN')
            with self.db() as db:
                db.execute("UPDATE operations SET state=?,result=? WHERE id=?", (state, encode(result), op))
            return {"operation_id": op, "state": state, "result": result, "replayed": False}

    def reconcile(self, role, args):
        with self.lock:
            op = args["operation_id"]
            plan, state, result = self.get(role, op)
            if state in {"unknown", "executing"}:
                if result and (result.get('unexpected_platform_return') is True or result.get('receipt_state')=='SAVED_ONLY'):
                    return {'operation_id':op,'state':state,'result':result}
                if plan.get("account_generation") != self.browser.account_generation():
                    return {"operation_id":op,"state":state,"result":{
                        "verified":False,"reason":"Account session changed; do not verify this operation using another login"}}
                verify_plan={**plan,'native_submit_acknowledged':True} if result and result.get('native_submit_acknowledged') is True else plan
                result = self.browser.call(role, "verify", verify_plan)
                if verify_plan.get('native_submit_acknowledged') is True:result={**result,'native_submit_acknowledged':True}
                if plan.get('native_scope'):
                    result['receipt_state']='SUBMITTED_VERIFIED' if result.get('verified') is True else 'ACKNOWLEDGED_UNVERIFIED' if result.get('native_submit_acknowledged') else 'UNKNOWN'
                if result.get("verified") is True:
                    state = "completed"
                    with self.db() as db:
                        db.execute("UPDATE operations SET state=?,result=? WHERE id=?", (state, encode(result), op))
            return {"operation_id": op, "state": state, "result": result}
