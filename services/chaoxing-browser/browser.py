"""Launch only owned profiles; extract a pinned dependency without running installers."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.request
import re
import uuid

# Import by this file's directory also when loaded for isolated diagnostics.
import importlib.util
_spec = importlib.util.spec_from_file_location("chaoxing_accounts",Path(__file__).with_name("accounts.py"))
_accounts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_accounts)
_session_spec = importlib.util.spec_from_file_location("chaoxing_sessions",Path(__file__).with_name("session_store.py"))
_sessions = importlib.util.module_from_spec(_session_spec)
_session_spec.loader.exec_module(_sessions)
_stage_spec = importlib.util.spec_from_file_location("chaoxing_resource_stage",Path(__file__).with_name("resource_stage.py"))
_stage = importlib.util.module_from_spec(_stage_spec)
_stage_spec.loader.exec_module(_stage)
_credential_spec = importlib.util.spec_from_file_location("chaoxing_local_credential_vault",Path(__file__).with_name("credential_vault.py"))
_credentials = importlib.util.module_from_spec(_credential_spec)
_credential_spec.loader.exec_module(_credentials)
_login_intent = ContextVar("chaoxing_explicit_login",default=None)

ROOT = Path(__file__).resolve().parent


class RosterPageRefusal(ValueError):
    """Only the fixed, validated roster shape receipt has a larger wire budget."""
    def __init__(self, probe):
        detail = review_probe_summary(probe, option=True)
        self.wire_message = 'ASSIGNMENT_TARGET_MISMATCH: ' + detail
        super().__init__(self.wire_message)


def review_probe_summary(probe, *, option=False):
    """Only fixed failure phases and aggregate counts cross the service boundary."""
    phases = ("SETUP","SOURCE","GET_GATE","RESPONSE","BODY_READ","CONTINUE","RESPONSE_GATE",
              "HTTP_STATUS","REDIRECT","HTML_POLICY","DOCUMENT","SESSION","CSP_HEADER","ORIGIN_CHECK","URL_CHANGED","ORIGIN","NAVIGATION",
              "POPUP","EVALUATE","AUTH","MARKERS","SESSION_RECHECK","CLOSE","ROSTER_FREEZE","ROSTER_EVALUATE","ROSTER_BODY",
              "ROSTER_SHELL_BIND","ROSTER_CAPTURE","ROSTER_FILTER","ROSTER_FIRST_GET","ROSTER_FIRST_BIND",
              "ROSTER_FIRST_DECLARATION","ROSTER_FIRST_SCRIPT","ROSTER_FIRST_TEMPLATE","ROSTER_PAGE_GET","ROSTER_PAGE_SCOPE",
              "ROSTER_SOURCE","ROSTER_SESSION","ROSTER_ORIGIN","ROSTER_BASE","ROSTER_BINDING","ROSTER_LIMIT","ROSTER_DUPLICATE")
    if not isinstance(probe,dict) or probe.get("stage") not in phases:
        return ""
    fields = {"get_allowed":1,"document":1,"http_class":5,"html":1,"closed":1,"cookie_header":1,"policy_seen":1,
              "scripts":64,"styles":64,"excluded":160,"security":99999,"errors":99999,"blocked":99999}
    if any(type(probe.get(k)) is not int or not 0 <= probe[k] <= limit for k,limit in fields.items()):
        return ""
    receipt = "stage=" + probe["stage"] + " " + " ".join(f"{k}={probe[k]}" for k in fields)
    capture = probe.get("capture")
    if (option and probe["stage"]=="ROSTER_CAPTURE" and probe["closed"]==1 and isinstance(capture,dict)
            and capture.get("gate") in ("TAKE","SHELL_REFUSED","SOURCE_UNBOUND","SHELL_TABLE","SHELL_PENDING",
                "UNOBSERVED","AMBIGUOUS","DECLARATION","ROUTE","SHAPE","BINDING","EXTENSION","FILTER","TRANSPORT_SEEN",
                "ROUTE_MISSING","ROUTE_AMBIGUOUS","ROUTE_MISMATCH","ROUTE_UNCONFIRMED","GET_UNCONFIRMED","OBSERVED","CONTROL_SCOPE")
            and capture.get("stop") in ("PRECHECK","GUARD_SOURCE","GUARD_SESSION","PAGE_UNVERIFIED","ROW_UNBOUND")):
        receipt += " capture=" + capture["gate"] + " stop=" + capture["stop"]
    if option and probe["stage"] in ("ROSTER_SHELL_BIND","ROSTER_FIRST_BIND","ROSTER_PAGE_SCOPE","ROSTER_BODY") and (
            probe.get("roster_cause") in ("DOCUMENT_BOUNDS","CDP_TERMINATED","CDP_TIMEOUT","CDP_REFUSED",
                                          "SCRIPT_EXCEPTION","EMPTY_RESULT")):
        receipt += " cause=" + probe["roster_cause"]
    if option and probe["stage"]=="ROSTER_PAGE_SCOPE" and probe.get("roster_cause") in (
            "ROSTER_ORIGIN","AUTH","ROSTER_BASE","ROSTER_BINDING","ROSTER_LIMIT","ROSTER_DUPLICATE","ROSTER_ROW_CHANGED",
            "ACTIVE_PAGE","FRAGMENT_REFUSED","DECLARED_PAGE","DECLARED_SIZE","DECLARED_PAGES","DECLARED_TOTAL",
            "PAGER_INITIALIZATION","PAGER_SCRIPT","NO_NATIVE_ROWS","FIRST_MEMBERS_MISSING","PAGE_MEMBERS_MISSING",
            "MEMBER_OVERLAP","ROW_LIMIT"):
        receipt += " cause=" + probe["roster_cause"]
    page = probe.get("page_shape")
    if (option and probe["stage"]=="ROSTER_PAGE_SCOPE" and probe.get("roster_cause")=="NO_NATIVE_ROWS"
            and probe["closed"]==1 and isinstance(page,dict)
            and page.get("layout") in ("MIXED_HINTS","LOGIN_HINT","LOADING_HINT","ROW_MARKUP","EMPTY_LABEL","OTHER_LAYOUT","UNCLASSIFIED")
            and page.get("cardinality") in ("CONFLICT","UNAVAILABLE","ZERO","BELOW_WINDOW","AT_BOUNDARY","OVER_CAPACITY","ROWS_EXPECTED")
            and page.get("position") in ("LAST","INTERIOR") and page.get("active") in ("AMBIGUOUS","MATCH","ABSENT")):
        receipt += " " + " ".join(key+"="+page[key] for key in ("layout","cardinality","position","active"))
        counters = page.get("row_signals")
        keys = ("hidden","header","empty_label","loading","blank","student_shape","status_only","unmatched",
                "table_rows","list_rows","role_rows","indicators","native_calls","bound_links","ambiguous","conflicts","blocked","limited")
        if (page["layout"] in ("ROW_MARKUP","MIXED_HINTS") and isinstance(counters,dict)
                and all(type(counters.get(k)) is int and 0<=counters[k]<=(1 if k=="limited" else 99) for k in keys)
                and sum(counters[k] for k in keys[:8]) == sum(counters[k] for k in keys[8:11]) <= 99):
            precheck = page.get("precheck")
            gates = ("pending","graded","unknown","review","view","other","scope","grid","limit","missing",
                     "multiple","element","concealed","caption","container","parsed","excluded")
            if (isinstance(precheck,dict) and counters["student_shape"] and
                    all(type(precheck.get(k)) is int and 0<=precheck[k]<=99 for k in gates) and
                    all(sum(precheck[k] for k in group)==counters["student_shape"]
                        for group in (gates[:3],gates[3:6],gates[6:]))):
                # Put the bounded, nonzero classifications before the longer structural receipt.
                receipt += " precheck=" + ",".join(k+":"+str(precheck[k]) for k in gates if precheck[k])
                state = page.get("unresolved_state")
                kinds = ("submitted","finished","not_submitted","returned","pending_alias","compact_pending",
                         "compact_graded","missing_cell","hidden_cell","blank_cell","other_cell",
                         "sixth","elsewhere","several","ten_cells","score_widget","view_return")
                if (precheck["unknown"] and isinstance(state,dict) and
                        all(type(state.get(k)) is int and 0<=state[k]<=precheck["unknown"] for k in kinds) and
                        sum(state[k] for k in kinds[:11])==sum(state[k] for k in kinds[11:14])==precheck["unknown"] and
                        max(state["score_widget"],state["view_return"])<=state["ten_cells"]):
                    receipt += " state=" + ",".join(k+":"+str(state[k]) for k in kinds if state[k])
                    signals = page.get("row_keys")
                    slots = ("data","bound","answer","person","answer_pair","person_pair","row_echo","duplicate","conflict","both_unique")
                    if (state["finished"] and isinstance(signals,dict) and
                            all(type(signals.get(k)) is int and 0<=signals[k]<=state["finished"] for k in slots) and
                            signals["bound"]<=signals["data"] and signals["conflict"]<=signals["data"] and
                            signals["duplicate"]+signals["both_unique"]<=signals["bound"] and
                            max(signals["answer_pair"],signals["row_echo"])<=signals["answer"]<=signals["bound"] and
                            signals["person_pair"]<=signals["person"]<=signals["bound"] and
                            signals["both_unique"]<=min(signals["answer_pair"],signals["person_pair"])):
                        receipt += " keys=" + ",".join(k+":"+str(signals[k]) for k in slots)
            receipt += " " + " ".join(k+"="+str(counters[k]) for k in keys)
    scope = probe.get("roster")
    if option and probe["stage"].startswith("ROSTER_") and isinstance(scope,dict):
        flags = ("title","label","title_leaf","class_leaf","selected")
        bindings = ("work","group","id","work_id","clazz","filter","course","cpi")
        shapes = ("absent","zero","other","mixed","different","match","repeat")
        for key in ("raw","live"):
            info = scope.get(key)
            if (isinstance(info,dict) and all(type(info.get(k)) is int and 0<=info[k]<=2 for k in flags)
                    and all(info.get(k) in shapes for k in bindings)):
                receipt += " " + key + "=" + "".join(str(info[k]) for k in flags) + "/" + ",".join(info[k] for k in bindings)
        grid = scope.get("grid")
        keys = ("raw","live","frames","head","name","group","status","action","link","base","raw_base")
        if isinstance(grid,dict) and all(type(grid.get(k)) is int and 0<=grid[k]<=9 for k in keys):
            receipt += " grid=" + "".join(str(grid[k]) for k in keys)
        return receipt
    nav = probe.get("navigation")
    if option and isinstance(nav,dict):
        limits = {"opt_get":200,"opt_other":200,"opt_nav":200,"nav_get":1,"nav_https":1,"nav_origin":1,
                  "nav_mark":1,"nav_list":1,"nav_course":1,"nav_cpi":1,"nav_work":1,"nav_class":1,"nav_unique":1,"nav_only_class":1}
        if all(type(nav.get(k)) is int and 0 <= nav[k] <= limit for k,limit in limits.items()):
            # This class-option refusal also passes through a 500-character
            # service error boundary. Keep the GET/closure evidence and reserve
            # room for all identity checks, including the longest fixed labels.
            if nav["opt_nav"] and probe["stage"]=="NAVIGATION":
                receipt = "stage=NAVIGATION " + " ".join(f"{k}={probe[k]}" for k in
                    ("get_allowed","document","http_class","html","closed","cookie_header","policy_seen","blocked"))
            receipt += " " + " ".join(f"{k}={nav[k]}" for k in limits)
            extras = ("opt_xhr","opt_fetch","opt_asset","opt_external","opt_misc","opt_data_img","work_get")
            if all(type(nav.get(k)) is int and 0 <= nav[k] <= 200 for k in extras):
                receipt += " " + " ".join(f"{k}={nav[k]}" for k in extras)
            shapes = ("absent","duplicate","empty","zero","unsupported","equal","different")
            if (nav["opt_nav"] == nav["nav_https"] == nav["nav_origin"] == nav["nav_mark"] == 1
                    and nav.get("work_shape") in shapes and nav.get("work_alias") in shapes
                    and all(type(nav.get(k)) is int and nav[k] in (0,1) for k in ("rest_same","alias_bound"))):
                receipt += f' work_shape={nav["work_shape"]} work_alias={nav["work_alias"]} rest_same={nav["rest_same"]} alias_bound={nav["alias_bound"]}'
                bits = nav.get("binding")
                keys = ("hidden","attribute","handler","raw_handler","raw_review","live_review")
                flags = ("raw_title","raw_group","raw_scope","raw_table","raw_pending","handler_class")
                fields = [*flags,"native_target",*(key+suffix for key in keys for suffix in ("_source","_target"))]
                if (probe["stage"] == "NAVIGATION" and nav["nav_get"] == nav["nav_class"] == nav["nav_course"] ==
                        nav["nav_cpi"] == nav["nav_unique"] == 1 and nav["work_shape"] in ("equal","different")
                        and nav["work_alias"] == "absent" and isinstance(bits,dict)
                        and all(type(bits.get(k)) is int and 0 <= bits[k] <= 1 for k in fields)):
                    receipt = "stage=NAVIGATION " + " ".join(f"{k}={probe[k]}" for k in ("get_allowed","closed","blocked"))
                    receipt += " " + " ".join(f"{k}={nav[k]}" for k in limits)
                    receipt += f' work_shape={nav["work_shape"]} work_alias=absent rest_same={nav["rest_same"]} alias_bound=0'
                    receipt += " " + " ".join(f"{k}={bits[k]}" for k in flags)
                    receipt += " " + " ".join(f"{k}={bits[k+'_source']}{bits[k+'_target']}" for k in keys)
                    receipt += f' native_target={bits["native_target"]}'
                    reason = nav.get("roster_refusal")
                    accepted = ("TRAFFIC","NATIVE_SCOPE","SOURCE_TEMPLATE","HIDDEN_MISSING","HIDDEN_AMBIGUOUS",
                                "HIDDEN_CHANGED","HIDDEN_ROLE","DOCUMENT_METHOD","QUERY_FORM","UNKNOWN_FIELD",
                                "SCOPE_FIELD","SOURCE_FIELD","OPAQUE_FIELD")
                    inputs, template = bits.get("work_inputs"), nav.get("template")
                    def valid(data, caps):
                        return isinstance(data,dict) and all(type(data.get(k)) is int and 0 <= data[k] <= maximum
                                                            for k,maximum in caps.items())
                    shape_caps = {"fields":9,"dedicated":9,"unique":1}
                    wire_caps = {"wire":1,"unknown":10,"source_shape":1,"bodyless":1,"scope_fixed":1,
                                 "from_empty":1,"extension_equal":1,"missing":12,"changed":12}
                    if (reason in accepted and valid(inputs,{"stable":1,"safe":1,"raw_equal":1,"live_equal":1})
                            and valid(inputs.get("raw"),shape_caps) and valid(inputs.get("live"),shape_caps)
                            and valid(template,wire_caps)):
                        receipt = "stage=NAVIGATION " + " ".join(f"{k}={probe[k]}" for k in ("get_allowed","closed","blocked"))
                        receipt += " " + " ".join(f"{k}={nav[k]}" for k in ("opt_nav","opt_get","opt_other","opt_data_img","nav_get",
                            "nav_origin","nav_course","nav_cpi","nav_class","nav_unique","nav_work"))
                        receipt += f' guard={reason} native_target={bits["native_target"]}'
                        for label in ("raw","live"):
                            shape = inputs[label]
                            receipt += f' {label}_fields={shape["fields"]} {label}_work={shape["dedicated"]} {label}_unique={shape["unique"]} {label}_equal={inputs[label+"_equal"]}'
                        receipt += f' stable={inputs["stable"]} safe={inputs["safe"]} '
                        receipt += " ".join(f"{k}={template[k]}" for k in wire_caps)
                        observed = nav.get("native_form")
                        labels = ("status","workStatus","reviewStatus","answerStatus","submitStatus","correctStatus",
                                  "markStatus","selectClassid","selectClazzid","order","sort","sortType","orderBy",
                                  "page","pages","size","pageSize","pageNum","start","end","isShow","showAll",
                                  "showScore","isNew","type","workType","listType","showType","newMooc","hideHead",
                                  "pageHeader","viewType","displayType","timestamp","t","_t","_","key","enc","enc2",
                                  "openc","ut","search","keyword","other")
                        categories = ("blank","number","minus","boolean","text","unsupported")
                        sources = ("bound","changed","literal","unknown")
                        caps = {**dict.fromkeys(("pairs","hidden","changed","literal","unknown"),24),
                                **dict.fromkeys(("shape","link","form","read","forbidden"),1)}
                        if (reason in ("QUERY_FORM","UNKNOWN_FIELD","OPAQUE_FIELD") and valid(observed,caps)
                                and isinstance(observed.get("parts"),list) and len(observed["parts"])<=24
                                and all(isinstance(piece,dict) and piece.get("name") in labels
                                        and piece.get("where") in sources and piece.get("shape") in categories
                                        for piece in observed["parts"])):
                            receipt = "stage=NAVIGATION guard=" + reason
                            receipt += f' closed={probe["closed"]} native_target={bits["native_target"]}'
                            receipt += " " + " ".join(f"{k}={observed[k]}" for k in caps)
                            slots=observed.get("slots")
                            order=("courseid","clazzid","id","cpi","evaluation","from","v","prePageNum","topicid","perspectiveType","extension")
                            values=("missing","same","bound","changed")
                            if (isinstance(slots,list) and len(slots)==len(order)
                                    and all(isinstance(slot,dict) and slot.get("key") in order
                                            and slot.get("state") in values for slot in slots)
                                    and sorted(slot["key"] for slot in slots)==sorted(order)):
                                state={slot["key"]:slot["state"] for slot in slots}
                                receipt += " source=" + "".join("MSBC"[values.index(state[k])] for k in order)
                            parts=observed["parts"]
                            checks=observed.get("checks")
                            if (isinstance(checks,str) and re.fullmatch("[01]{16}",checks) and len(parts)<=10 and
                                    all(isinstance(x.get("checks"),str) and re.fullmatch("[01]{6}",x["checks"]) for x in parts)):
                                # Fixed positions, no original field names or values.
                                receipt += " gates=" + checks + " inputs=" + ",".join(x["checks"] for x in parts)
                                reasons=("PASS","AUTH","TOKEN","SESSION","IDENTITY","SCOPE_ALIAS","RECORD","ACTOR","SWITCH","REDIRECT","RESERVED","SENSITIVE",
                                         "BARE","ACTIVE","INACTIVE","OPERATION","MUTATION","SECOND","SECOND_GRADE","SECOND_CHANGE","SECOND_COMMAND","SCORE",
                                         "VERB_PREFIX","VERB_SUFFIX","OTHER_ACTION")
                                if all(x.get("cause") in reasons for x in parts):
                                    receipt += " stops=" + ",".join(
                                        str(i)+"_"+x["cause"] for i,x in enumerate(parts,1) if x["cause"]!="PASS")
                                    scope=observed.get("native_scope")
                                    vocab={"field":("SUBMIT","COMMIT"),"control":("AMBIGUOUS","CONFLICT","HIDDEN","CHOICE","BUTTON","OTHER"),
                                           "form":("MARK_GET","NON_GET","EXTERNAL","OTHER","NONE"),
                                           "label":("SUBMISSION_FILTER","REVIEW_FILTER","WRITE_LABEL","NONE"),
                                           "branch":("WRITE_REF","MARK_ROUTE","NAV_QUERY","QUERY_REF","UNKNOWN")}
                                    flags=("changed","statusUse","otherGet","otherPost")
                                    if (isinstance(scope,dict) and all(scope.get(k) in v for k,v in vocab.items())
                                            and valid(scope,dict.fromkeys(flags,1)) and any(x["cause"]=="ACTIVE" for x in parts)):
                                        receipt += " native=" + "/".join(scope[k] for k in vocab)
                                        receipt += " refs=" + "".join(str(scope[k]) for k in flags)
                            text = ",".join(f'{part["name"]}/{part["shape"]}/{part["where"]}' for part in parts)
                            if len(receipt)+len(text)>415:
                                # Fixed-width, position-preserving form for long templates.
                                text = ",".join(f'{labels.index(part["name"]):02d}{"ENMBTU"[categories.index(part["shape"])]}{"HCLU"[sources.index(part["where"])]}'
                                                for part in parts)
                            receipt += " fields=" + text
                            purposes = ("submission","marking","sorting","mode","paging","filter","credential",
                                        "identity","action","assessment","flag","hint","other")
                            roles = ("absent","control","get","foreign","submission","marking","sorting","conflict")
                            if parts and all(piece.get("semantic") in purposes and piece.get("role") in roles for piece in parts):
                                # Fixed vocabulary only. Never render an unfamiliar key or its contents.
                                roles_text = ",".join(part["semantic"]+"/"+part["role"] for part in parts)
                                if len(receipt)+len(roles_text)>480:
                                    roles_text = ",".join("SMODPFKIAQBHX"[purposes.index(part["semantic"])] +
                                                          "NCGXSROT"[roles.index(part["role"])] for part in parts)
                                receipt += " roles=" + roles_text
                                usage = ("none","getter","query","forward")
                                kinds = ("submission_term","marking_term","release_term","change_term","command_term",
                                         "blocked","identifier","switch","display","search_term","unclassified")
                                domains = ("empty","logical","switch_number","counter","opaque")
                                if len(parts)<=10 and all(x.get("usage") in usage and x.get("kind") in kinds and
                                        x.get("disposition") in domains and x.get("attached") in roles for x in parts):
                                    # Preserve the native event order, with no raw identifiers.
                                    receipt += " chain=" + ",".join(
                                        "SMRWCXIBDFU"[kinds.index(x["kind"])] + "ELNCO"[domains.index(x["disposition"])] +
                                        "NGQF"[usage.index(x["usage"])] + "NCGXSROT"[roles.index(x["attached"])] for x in parts)
    return receipt


def redirect_summary(shape):
    """Rebuild the public diagnostic from fixed labels, never from bridge error text."""
    if not isinstance(shape,dict):
        return ""
    domains=("chaoxing.com","xuexitong.com")
    hosts=("mooc1","mooc2-ans","mooc1-ans","mooc2","i","passport2","passport","sso","other")
    paths=("/course/isNewCourse","/mooc2-ans/mycourse/tch","/mooc2-ans/mycourse/stu",
           "/mycourse/teachercourse","/mycourse/studentcourse","/base","/login","other")
    keys=("courseId","courseid","clazzid","clazzId","classId","classid","cpi","enc","enc2","t","id","pageHeader","v",
          "hideHead","perspectiveType","single","edit","ut","openc","role","type","isTeacher","from","fid","?")
    states=("absent","duplicate","match","different")
    fields=shape.get("fields")
    omitted=shape.get("omitted")
    if (shape.get("family") not in domains or shape.get("host") not in hosts or shape.get("path") not in paths or
            shape.get("courseId") not in states or shape.get("cpi") not in states or
            not isinstance(fields,list) or len(fields)>16 or type(omitted) is not int or not 0<=omitted<=1000000):
        return ""
    labels=[]
    for item in fields:
        if not isinstance(item,list) or len(item)!=3:
            return ""
        key,kind,size=item
        if key not in keys or kind not in ("int","hex","word","other","empty") or type(size) is not int or not 0<=size<=3000000:
            return ""
        labels.append(f"{key}:{kind}({size})")
    prefix=f"{shape['host']}.{shape['family']}{shape['path']} courseId={shape['courseId']} cpi={shape['cpi']}"
    if "segments" in shape:
        forms=("lower","camel","number","empty","other")
        literals=("course","mycourse","mooc2-ans","isNewCourse","tch","stu","teachercourse","studentcourse",
                  "visit","stucoursemiddle","courses","list","studentstudy","work","base","login")
        segments=shape["segments"]
        unknown=shape.get("unknownKeys")
        matches=shape.get("sameCourseAt")
        more=shape.get("moreSegments")
        if (not isinstance(segments,list) or len(segments)>6 or type(more) is not bool or
                not isinstance(unknown,list) or len(unknown)>16 or not isinstance(matches,list) or len(matches)>16 or
                any(type(i) is not int or not 1<=i<=len(fields) for i in matches) or sorted(set(matches))!=matches):
            return ""
        route=[]
        for part in segments:
            if not isinstance(part,list) or len(part)!=2:
                return ""
            name,size=part
            if type(size) is not int or not 0<=size<=3000000:
                return ""
            if name in literals and len(name)==size:
                route.append(name)
            elif name in forms:
                route.append(f"{name}({size})")
            else:
                return ""
        if (shape["path"]=="other")!=bool(route) or (more and len(route)!=6):
            return ""
        if route:
            prefix+=" segments="+"/".join(route)+("/..." if more else "")
        if matches:
            prefix+=" course_equal_at="+",".join(map(str,matches))
        indices=[i for i,item in enumerate(fields,1) if item[0]=="?"]
        if len(indices)!=len(unknown):
            return ""
        for index,record in zip(indices,unknown):
            if (not isinstance(record,list) or len(record)!=3 or type(record[0]) is not int or record[0]!=index or
                    record[1] not in forms or type(record[2]) is not int or not 0<=record[2]<=3000000):
                return ""
            labels[index-1]=f"?{record[1]}({record[2]})"+labels[index-1][1:]
    # Older bridges omit the pair. Never project a partial, malformed or
    # provider-supplied spelling as a public URL diagnostic.
    if "teacherTemplate" in shape or "courseKey" in shape:
        template=shape.get("teacherTemplate")
        course_key=shape.get("courseKey")
        if (type(template) is not str or template not in ("EXACT","OTHER") or
                type(course_key) is not str or course_key not in ("CAMEL","LOWER","OTHER_CASE","ABSENT","DUPLICATE")):
            return ""
        prefix+=f" teacher_template={template} course_key={course_key}"
    evidence=("moocCourseMatch","directHop","optionsAligned","sameOrigin")
    if any(key in shape for key in evidence):
        if any(type(shape.get(key)) is not bool for key in evidence):
            return ""
        prefix+=" course_candidate="+("match" if shape["moocCourseMatch"] else "unconfirmed")
        prefix+=" entry_redirect="+("direct" if shape["directHop"] else "unconfirmed")
        prefix+=" entry_options="+("match" if shape["optionsAligned"] else "unconfirmed")
        prefix+=" entry_origin="+("same" if shape["sameOrigin"] else "different")
    if "sourceProof" in shape:
        proof=shape["sourceProof"]
        checks=("card","archive","selected","panel","script")
        labels_allowed=("HIDDEN","CONTROL","TEXT","READ","QUERY","ASSIGN","WRITE_NEAR","ACTION","SECRET")
        if (not isinstance(proof,dict) or set(proof)!={"frame","slots",*checks} or
                proof["frame"] not in ("ABSENT","AMBIGUOUS","NO_LINK","UNIQUE") or
                any(type(proof[k]) is not bool for k in checks) or not isinstance(proof["slots"],list) or
                len(proof["slots"])!=(3 if proof["frame"]=="UNIQUE" else 0)):
            return ""
        prefix+=" portal_frame="+proof["frame"]+" "+" ".join(k+"="+str(int(proof[k])) for k in checks)
        for offset,flags in enumerate(proof["slots"],7):
            if (not isinstance(flags,list) or len(flags)>len(labels_allowed) or
                    flags!=[item for item in labels_allowed if item in flags]):
                return ""
            prefix+=f" slot{offset}="+("+".join(flags) or "NONE")
    return prefix+" fields="+",".join(labels)+f" omitted={omitted}"


# A write can run an internal inspect before executing. Only direct reads
# receive the extra connection budget, never a write's preflight or readback.
_read_operation = ContextVar("chaoxing_direct_read",default=None)

PLAYER_OPERATIONS = frozenset({"play_video", "pause_video", "video_status", "video_alternate_line"})


def player_arguments(role, operation, args):
    ids = {"page_id", "resource_id"}
    allowed = ids | {"line"} if operation == "video_alternate_line" else ids
    if (role != "student" or not isinstance(args, dict) or not ids <= set(args) <= allowed
            or not isinstance(args["page_id"], str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", args["page_id"])
            or not isinstance(args["resource_id"], str) or not re.fullmatch(r"[a-f0-9]{64}", args["resource_id"])
            or ("line" in args and args["line"] not in ("公网1", "公网2"))):
        raise ValueError("VIDEO_ARGUMENTS: use explicit student chapter page and player IDs; native line accepts only 公网1 or 公网2")


@contextmanager
def bridge_budget(operation):
    direct = operation if operation in ("account_status","list_pages","inspect","browse","screenshot","read_resource","download_resource") else None
    token = _read_operation.set(direct)
    try:
        yield
    finally:
        _read_operation.reset(token)


_ROSTER_SETUP_PHASES = ("SHELL_ATTACH","SHELL_FRAME","SHELL_BLOCK_LIST","SHELL_NETWORK","SHELL_BYPASS",
                        "SHELL_CACHE","SHELL_RUNTIME","SHELL_WEBSOCKET","SHELL_ROUTE","SHELL_FETCH",
                        "SHELL_BIND_LIST","SHELL_BIND_COURSE","SHELL_BIND_CLASS")


class BrowserEndpoint(str):
    def __new__(cls, url, mode, *, audit_socket=None):
        value = super().__new__(cls, url)
        value.mode = mode
        value.audit_socket = audit_socket
        return value


class DownloadBridgeError(ValueError):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code


class Browser:
    def __init__(self, data_dir):
        self.data = Path(data_dir)
        self.children = {}
        self.accounts = _accounts.Accounts(self.data)

    def account_generation(self):
        return self.accounts.generation()

    def node(self):
        node = os.environ.get("CHAOXING_NODE") or shutil.which("node")
        if not node or not Path(node).is_file():
            raise ValueError("Node.js >=20 required; set CHAOXING_NODE to its absolute executable path")
        major = int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"], timeout=10, text=True,
                                            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0).strip())
        if major < 20:
            raise ValueError("Node.js >=20 required")
        return node

    def browser_path(self):
        configured = os.environ.get("CHAOXING_BROWSER")
        paths = [configured] if configured else []
        for base in [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]:
            if base:
                paths += [str(Path(base) / suffix) for suffix in ["Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"]]
        paths += [shutil.which(n) for n in ["google-chrome", "chromium", "chromium-browser", "microsoft-edge"]]
        if os.name != "nt":
            paths += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
        for path in paths:
            if path and Path(path).is_file():
                return str(Path(path).resolve())
        raise ValueError("Chrome or Edge required; set CHAOXING_BROWSER to its absolute executable path")

    def package(self):
        metadata = json.loads((ROOT / "vendor/playwright.json").read_text())
        archive = ROOT / "vendor/playwright-core.tgz"
        if hashlib.sha256(archive.read_bytes()).hexdigest() != metadata["sha256"]:
            raise ValueError("Bundled Playwright digest mismatch")
        dest = self.data / "dependencies" / metadata["sha256"]
        marker = dest / ".complete"
        if not marker.exists():
            dest.mkdir(parents=True, exist_ok=True)
            with tarfile.open(archive, "r:gz") as tar:
                members = tar.getmembers()
                if len(members) > 1000 or sum(m.size for m in members) > 64 * 1024 * 1024:
                    raise ValueError("Dependency archive exceeds limits")
                for member in members:
                    parts = Path(member.name).parts
                    if not parts or parts[0] != "package" or member.issym() or member.islnk() or not (member.isdir() or member.isfile()):
                        raise ValueError("Unsafe dependency entry")
                    target = (dest / member.name).resolve()
                    if not target.is_relative_to(dest.resolve()):
                        raise ValueError("Dependency path escape")
                    if member.isfile():
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(tar.extractfile(member).read())
                marker.write_text(metadata["version"])
        return dest / "package/index.js"

    def endpoint(self, role):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        generation = self.accounts.ready()
        mode = self._mode_state()["generations"].get(generation,{})
        if mode.get("pending"):
            raise ValueError("BROWSER_MODE_PENDING: retry the original set_browser_mode request_id")
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            if not self.accounts.profile(generation).exists():
                raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login to open the shared authentication window when ready") from None
            self._open(generation,"background")
            return self._endpoint(generation)
        if mode.get("ready") is False:
            if mode.get("mode") == "visible":
                raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login to resume the unfinished authentication window when ready")
            self._open(generation,"background")
            endpoint = self._endpoint(generation)
        return endpoint

    def _endpoint(self, generation):
        receipt = self.accounts.profile(generation) / "DevToolsActivePort"
        try:
            lines = receipt.read_text().splitlines()
            port = int(lines[0])
            if not 1 <= port <= 65535 or not lines[1].startswith("/devtools/browser/"):
                raise ValueError()
            url = f"http://127.0.0.1:{port}"
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url + "/json/version", timeout=2) as response:
                version = json.load(response)
            if version["webSocketDebuggerUrl"] != f"ws://127.0.0.1:{port}{lines[1]}":
                raise ValueError()
            agent = version.get("User-Agent", "")
            if "HeadlessChrome/" in agent:
                mode = "background"
            elif "Chrome/" in agent:
                mode = "visible"
            else:
                mode = "unknown"
            return BrowserEndpoint(url, mode, audit_socket=version["webSocketDebuggerUrl"])
        except (OSError, ValueError, KeyError, IndexError):
            raise ValueError("Shared browser is not running; call login from either role") from None

    def login(self, role):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        generation = self.accounts.ready()
        # Try current-session recovery without showing a window. A request to
        # ensure login is not a request to reopen an already authenticated UI.
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
            if self.accounts.profile(generation).exists() and not self._mode_state()["generations"].get(generation,{}).get("pending"):
                self._open(generation,"background")
                endpoint = self._endpoint(generation)
        pending = self._mode_state()["generations"].get(generation,{}).get("pending")
        if endpoint and not pending:
            details = self._authentication_status(role,endpoint)
            if details.get("login_state") == "session_present" and details.get("authenticated_page_ready"):
                if not details.get("human_input_required") and not details.get("authentication_family_mismatch") and not details.get("authentication_tab_present"):
                    _credentials.Vault(self.data).confirmed(generation)
                self.maintain_background()
                endpoint = self._endpoint(generation)
                return {"opened":False,"account_scope":"shared","account_generation":generation,
                        "browser_mode":endpoint.mode,"login_state":"session_present",
                        "authenticated_page_ready":bool(details.get("authenticated_page_ready")),
                        "message":"Existing shared login reused without opening an authentication window"}
        request_id = pending if pending and pending.startswith("login-") else "login-" + uuid.uuid4().hex
        token = _login_intent.set(generation if not pending else None)
        try:
            result = self.set_browser_mode(role,"visible",request_id)
        finally:
            _login_intent.reset(token)
        return {**result,"login_state":result.get("login_state","login_required"),
                "interaction_required":result.get("login_state") != "session_present","login_tool":"login"}

    def _authentication_status(self, role, endpoint):
        details = self._bridge({"role":role,"operation":"account_status","args":{},"endpoint":endpoint})
        if details.get("account_identity_conflict"):
            raise ValueError("SESSION_UID_CONFLICT: multiple different UID values in the selected official site family; no login window opened")
        if endpoint.mode == "background" and not details.get("authenticated_page_ready") and (
                details.get("authentication_family_mismatch") or details.get("login_state") == "session_present"):
            details = self._bridge({"role":role,"operation":"verify_authentication","args":{},"endpoint":endpoint,"browser_mode":"background"})
            if details.get("login_state") != "login_required" and not details.get("authenticated_page_ready"):
                raise ValueError("AUTHENTICATION_UNVERIFIED: background read did not verify the active account; no login window opened")
        return details

    def _mode_state(self):
        path = self.data / "browser-modes.json"
        if not path.exists():
            return {"schema":1,"generations":{},"requests":{}}
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
            if state["schema"] != 1 or not isinstance(state["generations"],dict) or not isinstance(state["requests"],dict):
                raise ValueError()
            return state
        except (OSError,ValueError,KeyError,TypeError):
            raise ValueError("Browser mode state is unreadable; preserve it instead of resetting the session") from None

    def _save_modes(self, state):
        fd, temporary = tempfile.mkstemp(prefix=".mode-",dir=self.data)
        try:
            with os.fdopen(fd,"w",encoding="utf-8") as stream:
                json.dump(state,stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary,self.data / "browser-modes.json")
        finally:
            if Path(temporary).exists():
                Path(temporary).unlink()

    def _checkpoint(self, generation, endpoint, page_id=None):
        session = self._bridge({"role":"student","operation":"capture_session","args":{"page_id":page_id} if page_id else {},"endpoint":endpoint})
        store = _sessions.SessionStore(self.data,generation)
        if not session.get("tabs"):
            previous = store.load()
            if previous and previous.get("tabs"):
                session["tabs"] = previous["tabs"]
        store.save(session)

    def _process_exited(self, pid):
        if not pid:
            return True
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
            kernel.OpenProcess.restype = wintypes.HANDLE
            kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel.WaitForSingleObject.restype = wintypes.DWORD
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE only.
            if not handle:
                return ctypes.get_last_error() == 87  # Invalid PID; already gone.
            try:
                return kernel.WaitForSingleObject(handle, 0) == 0
            finally:
                kernel.CloseHandle(handle)
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        return False

    def _browser_pid(self, endpoint, role="student"):
        process = self._bridge({"role":role,"operation":"browser_process","args":{},"endpoint":endpoint})
        pid = process.get("pid")
        if not isinstance(pid,int) or pid <= 0:
            raise ValueError("BROWSER_MODE_PENDING: owned browser process could not be verified; retry the same request_id")
        return pid

    def _visible_window_exists(self, pid):
        if os.name != "nt":
            return None  # CDP confirms the window, without Win32 taskbar evidence.
        import ctypes
        from ctypes import wintypes
        user = ctypes.WinDLL("user32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
        user.EnumWindows.argtypes = [callback_type,wintypes.LPARAM]
        user.GetWindow.argtypes = [wintypes.HWND,wintypes.UINT]
        user.GetWindow.restype = wintypes.HWND
        user.GetWindowLongW.argtypes = [wintypes.HWND,ctypes.c_int]
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        user.IsWindowVisible.argtypes = [wintypes.HWND]
        user.GetClassNameW.argtypes = [wintypes.HWND,wintypes.LPWSTR,ctypes.c_int]
        found = False
        @callback_type
        def visit(hwnd, _):
            nonlocal found
            owner_pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner_pid))
            if owner_pid.value == pid and user.IsWindowVisible(hwnd) and not user.GetWindow(hwnd,4):
                name = ctypes.create_unicode_buffer(256)
                user.GetClassNameW(hwnd,name,len(name))
                # An owned Chrome frame with no tool-window or topmost flag is
                # eligible for a normal taskbar entry. Never activate it.
                if name.value == "Chrome_WidgetWin_1" and not (user.GetWindowLongW(hwnd,-20) & 0x88):
                    found = True
                    return False
            return True
        user.EnumWindows(visit,0)
        return found

    def _confirm_window(self, pid):
        for _ in range(20):
            verified = self._visible_window_exists(pid)
            if verified is not False:
                return verified
            time.sleep(.1)
        raise ValueError("INACTIVE_BROWSER_WINDOW_UNAVAILABLE: no visible owned browser window was verified; retry the same request")

    def _wait_closed(self, generation, pid=None):
        for _ in range(80):
            try:
                self._endpoint(generation)
            except ValueError:
                child = self.children.get(generation)
                if child is not None:
                    try:
                        child.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        raise ValueError("BROWSER_MODE_PENDING: browser has not exited; retry the same request_id") from None
                if self._process_exited(pid):
                    return
            time.sleep(.1)
        raise ValueError("BROWSER_MODE_PENDING: browser has not closed; retry the same request_id")

    def maintain_background(self):
        """Called under the service lock; never interrupts an in-flight edit."""
        generation = self.accounts.ready()
        state = self._mode_state()
        current = state["generations"].get(generation,{})
        pending = current.get("pending")
        if pending:
            # Resume only OUR own durable transition. Do not take over a user's
            # pending manual-mode or account request.
            if pending.startswith("auto-background-"):
                return self.set_browser_mode("student","background",pending)
            return {"changed":False}
        if current.get("purpose","authentication") == "manual":
            return {"changed":False}
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            return {"changed":False}
        if getattr(endpoint,"mode","unknown") != "visible":
            return {"changed":False}
        details = self._bridge({"role":"student","operation":"account_status","args":{},"endpoint":endpoint})
        if (details.get("login_state") != "session_present" or details.get("human_input_required")
                or details.get("page_recovery_required") or details.get("authentication_tab_present")
                or not details.get("authenticated_page_ready")):
            return {"changed":False}
        _credentials.Vault(self.data).confirmed(generation)
        return self.set_browser_mode("student","background","auto-background-" + uuid.uuid4().hex)

    def set_browser_mode(self, role, mode, request_id, purpose="authentication"):
        if role not in {"teacher","student"} or mode not in {"visible","background"}:
            raise ValueError("Choose visible or background browser mode")
        if not isinstance(request_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,128}",request_id):
            raise ValueError("set_browser_mode requires a stable request_id of 8-128 letters, digits, underscore or hyphen")
        if purpose not in {"authentication","manual"}:
            raise ValueError("Visible mode purpose must be authentication or explicit manual interaction")
        generation = self.accounts.ready()
        state = self._mode_state()
        previous = state["requests"].get(request_id)
        if previous:
            if previous["generation"] != generation or previous["mode"] != mode or previous.get("purpose","authentication") != purpose:
                raise ValueError("Browser mode request belongs to another account session or mode")
            if previous["result"] is not None:
                return {**previous["result"],"replayed":True}
        current = state["generations"].setdefault(generation,{"mode":"unknown","pending":None})
        if current["pending"] not in {None,request_id}:
            raise ValueError("BROWSER_MODE_PENDING: retry the original set_browser_mode request_id")
        if mode == "background" and not self.accounts.profile(generation).exists():
            raise ValueError("LOGIN_REQUIRED: interaction_required=true; call login before switching to background")
        if mode == "visible" and purpose == "authentication" and not previous:
            try:
                active = self._endpoint(generation)
            except ValueError:
                active = None
            if active:
                details = self._authentication_status(role,active)
                if (details.get("login_state") == "session_present" and not details.get("human_input_required")
                        and details.get("authenticated_page_ready")):
                    raise ValueError("AUTHENTICATION_NOT_REQUIRED: reuse the background session; visible manual interaction requires an explicit user request and purpose=manual")
        record = previous or {"generation":generation,"mode":mode,"purpose":purpose,"phase":"prepare","result":None}
        state["requests"][request_id] = record
        current["pending"] = request_id
        current["purpose"] = purpose if mode == "visible" else None
        self._save_modes(state)
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
        if endpoint and record["phase"] != "closing" and endpoint.mode != mode:
            if endpoint.mode == "unknown":
                raise ValueError("BROWSER_MODE_PENDING: actual browser mode could not be verified; retry the same request_id")
            # Persist even session-only cookies BEFORE closing the same profile.
            pid = self._browser_pid(endpoint,role)
            self._checkpoint(generation,endpoint)
            record["phase"] = "closing"
            record["closing_pid"] = pid
            self._save_modes(state)
        if record["phase"] == "closing":
            if endpoint:
                self._bridge({"role":role,"operation":"suspend_shared_browser","args":{},"endpoint":endpoint})
            self._wait_closed(generation,record.get("closing_pid"))
            record["phase"] = "opening"
            self._save_modes(state)
        opened = self._open(generation,mode)
        if mode == "visible" and purpose == "authentication":
            opened.update(self._prepare_authentication(generation,role))
        # _open updates the actual mode; reload instead of overwriting it.
        state = self._mode_state()
        state["generations"][generation]["pending"] = None
        result = {**opened,"request_id":request_id,"replayed":False}
        if mode == "visible":
            result["window_activation"] = "The browser uses inactive target creation; no activation is requested."
        state["requests"][request_id]["result"] = result
        self._save_modes(state)
        return result

    def _open(self, generation, mode="background"):
        # Validate the complete runtime before opening any window.
        self.node()
        self.package()
        try:
            endpoint = self._endpoint(generation)
        except ValueError:
            endpoint = None
        state = self._mode_state()
        current = state["generations"].setdefault(generation,{"mode":"unknown","pending":None})
        if endpoint:
            if endpoint.mode != mode:
                raise ValueError("BROWSER_MODE_PENDING: requested browser mode was not verified; retry the same request_id")
            current["mode"] = endpoint.mode
            self._save_modes(state)
            pid = self._browser_pid(endpoint) if mode == "visible" else None
            if current.get("ready") is False or (mode == "visible" and self._visible_window_exists(pid) is False):
                self._restore(generation,endpoint)
            result = {"opened":False,"account_scope":"shared","account_generation":generation,
                    "browser_mode":endpoint.mode,
                    "message":"Existing shared browser available to teacher and student tools"}
            if mode == "visible":
                result["window_verified"] = self._confirm_window(pid)
            return result
        profile = self.accounts.profile(generation).resolve()
        profile.mkdir(parents=True, exist_ok=True)
        recovery = _sessions.SessionStore(self.data,generation).load()
        current.update(mode=mode,ready=False,purpose=(current.get("purpose") or "authentication") if mode == "visible" else None)
        self._save_modes(state)  # Startup/restore can be resumed after service restart.
        child = self.children.get(generation)
        if child is None or child.poll() is not None:
            self.children[generation] = subprocess.Popen([self.browser_path(), "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1", "--user-data-dir=" + str(profile),
                "--no-first-run", "--no-default-browser-check", "--disable-session-crashed-bubble",
                *(["--headless=new","--window-size=1440,1000","about:blank"] if mode == "background" else ["--no-startup-window"])],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        for _ in range(80):
            try:
                endpoint = self._endpoint(generation)
            except ValueError:
                time.sleep(.1)
                continue
            if endpoint.mode != mode:
                raise ValueError("BROWSER_MODE_PENDING: requested browser mode was not verified; retry the same request_id")
            self._restore(generation,endpoint,recovery)
            result = {"opened":True,"account_scope":"shared","account_generation":generation,
                    "browser_mode":endpoint.mode,"message":"Shared account browser ready; complete authentication in visible mode when required"}
            if mode == "visible":
                result["window_verified"] = self._confirm_window(self._browser_pid(endpoint))
            return result
        raise ValueError("Isolated browser did not expose its loopback debugging endpoint")

    def _prepare_authentication(self, generation, role):
        return self._window_bridge(generation,role,"ensure_authentication_page",self._endpoint(generation),{})

    def _window_bridge(self, generation, role, operation, endpoint, args):
        request = {"role":role,"operation":operation,"args":args,"endpoint":endpoint,"browser_mode":endpoint.mode}
        if endpoint.mode != "visible":
            return self._bridge(request)
        pid = self._browser_pid(endpoint,role)
        state = self._mode_state()
        current = state["generations"].setdefault(generation,{"mode":"visible","pending":None})
        attempts = current.setdefault("inactive_windows",{})
        previous = attempts.get(operation)
        retry = bool(previous and previous["pid"] == pid)
        key = previous["key"] if retry else uuid.uuid4().hex
        attempts[operation] = {"key":key,"pid":pid}
        self._save_modes(state)
        request["args"] = {**args,"window_key":key,"window_retry":retry}
        try:
            if (operation=="ensure_authentication_page" and not retry and
                    _login_intent.get()==generation and self.accounts.ready()==generation):
                pair=_credentials.Vault(self.data).claim(generation)
                if pair:
                    result=self._local_login_bridge(request,pair)
                    if (result.get('login_state')=='login_required' and
                            ((result.get('authentication_page_ready') is True and
                              result.get('local_assistance') in ('CONSENT_REQUIRED','FOCUS_REQUIRED','CHALLENGE','INELIGIBLE','EXISTING_LOGIN_PAGE')) or
                             (result.get('authentication_page_ready') is False and result.get('local_assistance')=='IDENTITY_UNCONFIRMED')) and
                            self.accounts.ready()==generation):
                        # Only explicit, pre-dispatch refusal, not a timeout,
                        # rejection or unknown click, permits a future login.
                        _credentials.Vault(self.data).confirmed(generation)
                else:
                    result=self._bridge(request)
            else:
                result=self._bridge(request)
        except ValueError as error:
            if not str(error).startswith(("INACTIVE_BROWSER_WINDOW_UNAVAILABLE:","AUTHENTICATION_PAGE_RETRYABLE:")):
                raise  # Unknown result: preserve the marker and original request.
            attempts.pop(operation,None)  # Explicit protocol rejection or verified owned-target cleanup.
            self._save_modes(state)
            raise
        attempts.pop(operation,None)
        self._save_modes(state)
        return result

    def _restore(self, generation, endpoint, recovery=None):
        recovery = recovery if recovery is not None else _sessions.SessionStore(self.data,generation).load()
        self._window_bridge(generation,"student","restore_session",endpoint,{"session":recovery or {}})
        state = self._mode_state()
        state["generations"][generation]["ready"] = True
        self._save_modes(state)

    def retire_answer_snapshots(self, role, arguments):
        return self.audit_answer_snapshots(role,arguments,retire=True)

    def audit_answer_snapshots(self, role, arguments, *, retire=False):
        """Read counts for exact, caller-bound static previews without attaching to any page."""
        if role != "teacher" or not isinstance(arguments,dict) or set(arguments) != {"account_generation","pairs"}:
            raise ValueError("SNAPSHOT_AUDIT_SCOPE_INVALID")
        generation = self.accounts.ready()
        if generation != arguments["account_generation"]:
            raise ValueError("SNAPSHOT_AUDIT_GENERATION_CHANGED")
        pairs = arguments["pairs"]
        if not isinstance(pairs,list) or not 1 <= len(pairs) <= 256:
            raise ValueError("SNAPSHOT_AUDIT_SCOPE_INVALID")
        seen = set()
        for pair in pairs:
            if (not isinstance(pair,dict) or set(pair) != {"page_id","snapshot_id"} or
                    not isinstance(pair["page_id"],str) or not re.fullmatch(r"[A-F0-9]{32}",pair["page_id"]) or
                    not isinstance(pair["snapshot_id"],str) or not re.fullmatch(r"[a-f0-9]{64}",pair["snapshot_id"]) or
                    pair["page_id"] in seen):
                raise ValueError("SNAPSHOT_AUDIT_SCOPE_INVALID")
            seen.add(pair["page_id"])
        try:
            # Do not open, restore, suspend or switch the existing browser.
            endpoint = self._endpoint(generation)
            if endpoint.mode != "background" or not endpoint.audit_socket:
                raise ValueError()
            payload = {"generation":generation,"expected_generation":arguments["account_generation"],
                       "pairs":pairs,"owned_socket":endpoint.audit_socket}
            if retire:
                mode = self._mode_state()["generations"].get(generation,{})
                if mode.get("pending") or mode.get("mode")!="background" or mode.get("ready") is not True:
                    raise ValueError()
                receipts=self.data / "snapshot-retire-receipts"
                receipts.mkdir(mode=0o700,exist_ok=True)
                if receipts.resolve().parent != self.data.resolve() or receipts.is_symlink():
                    raise ValueError()
                payload["receipt_dir"]=str(receipts.resolve())
            worker = "snapshot-retire.cjs" if retire else "snapshot-audit.cjs"
            process = subprocess.run([self.node(),str(ROOT / worker)],
                input=json.dumps(payload), capture_output=True, encoding="utf-8", timeout=64 if retire else 24,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            counts = json.loads(process.stdout)
            fields = ({"requested","closed","refused","unavailable","already_attempted","unknown"} if retire else
                      {"requested","metadata_only","attached_or_unknown","refused","unavailable"})
            if (process.returncode or not isinstance(counts,dict) or set(counts) != fields or
                    any(type(n) is not int or not 0 <= n <= len(pairs) for n in counts.values()) or
                    counts["requested"] != len(pairs) or sum(counts.values()) != 2*len(pairs) or
                    self.accounts.ready() != generation or self._endpoint(generation).audit_socket != endpoint.audit_socket):
                raise ValueError()
            return counts
        except (OSError,ValueError,AttributeError,TypeError,subprocess.TimeoutExpired):
            if retire:
                raise ValueError("SNAPSHOT_RETIRE_UNKNOWN: re-audit current targets; do not repeat a closure") from None
            raise ValueError("SNAPSHOT_AUDIT_UNAVAILABLE") from None

    def account_status(self):
        state = self.accounts.load()
        result = {"account_scope":"shared","account_generation":state["generation"],
                  "transition_pending":bool(state["pending"]),"browser_running":False,
                  "login_state":"browser_closed"}
        mode = self._mode_state()["generations"].get(state["generation"],{})
        result.update(browser_mode=mode.get("mode","unknown"),mode_transition_pending=bool(mode.get("pending")),
                      foreground_purpose=mode.get("purpose"),automatic_background=True,
                      pending_mode_request_id=mode.get("pending"),
                      pending_browser_mode=self._mode_state()["requests"].get(mode.get("pending"),{}).get("mode"),
                      can_resume_background=self.accounts.profile(state["generation"]).exists())
        if state["pending"]:
            return {**result,"pending_request_id":state["pending"]}
        try:
            endpoint = self._endpoint(state["generation"])
        except ValueError:
            if not result["can_resume_background"]:
                result.update(interaction_required=True,login_tool="login")
            return result
        details = self._bridge({"role":"student","operation":"account_status","args":{},"endpoint":endpoint})
        if details.get("login_state") == "login_required":
            result.update(interaction_required=True,login_tool="login")
        else:
            result["interaction_required"] = False
        if details.get("page_recovery_required"):
            # Do not replace the existing tab/storage checkpoint with an empty
            # tab list before the next explicit read recovers a page.
            result["session_checkpoint_saved"] = False
        elif details.get("login_state") == "session_present" and not mode.get("pending"):
            try:
                self._checkpoint(state["generation"],endpoint)
                result["session_checkpoint_saved"] = True
            except (OSError,ValueError):
                result["session_checkpoint_saved"] = False
        return {**result,**details,"browser_mode":getattr(endpoint,"mode","unknown"),"browser_running":True}

    def account_action(self, role, action, request_id):
        if role not in {"teacher","student"}:
            raise ValueError("Unknown role")
        record = self.accounts.begin(action,request_id)
        if record["result"] is not None:
            return {**record["result"],"replayed":True}
        try:
            endpoint = self._endpoint(record["old_generation"])
        except ValueError:
            endpoint = None
        if endpoint:
            self._bridge({"role":role,"operation":"close_shared_browser","args":{},"endpoint":endpoint})
            for _ in range(40):
                try:
                    self._endpoint(record["old_generation"])
                except ValueError:
                    break
                time.sleep(.1)
            else:
                raise ValueError("ACCOUNT_CHANGE_PENDING: shared browser has not closed; retry the same request_id")
        result = {"account_scope":"shared","account_generation":record["generation"],
                  "request_id":request_id,"action":action,"replayed":False,
                  "login_state":"browser_closed","previous_session_disconnected":True}
        old_session = _sessions.SessionStore(self.data,record["old_generation"])
        if old_session.path.exists():
            old_session.save({"cookies":[],"tabs":[]})  # Keep the receipt, revoke its recovery payload.
        if action == "relogin":
            result.update(self._open(record["generation"],"visible"))
            result.update(self._prepare_authentication(record["generation"],role))
            result.update(login_state="login_required",interaction_required=True,login_tool="login",
                          window_activation="The browser uses inactive target creation; no activation is requested.")
        return self.accounts.finish(request_id,result)

    def call(self, role, operation, args):
        if operation in PLAYER_OPERATIONS:
            player_arguments(role, operation, args)
            generation = self.accounts.ready()
            try:
                endpoint = self._endpoint(generation)
            except ValueError:
                raise ValueError("VIDEO_BINDING_CHANGED: the original browser is unavailable") from None
            return self._bridge({"role":role,"operation":operation,"args":args,"endpoint":endpoint,
                                 "account_generation":generation})
        if operation == "download_resource":
            _stage.download_arguments(role, args)
        if operation == "download_status":
            _stage.download_status_arguments(role, args)
        generation = self.accounts.ready()
        request = {"role":role,"operation":operation,"args":args}
        if operation == "download_resource":
            return self._download_resource(request, generation)
        if operation == "download_status":
            directory = _stage.download_directory(self.data)
            ident = _stage.operation_id(generation, args["request_id"])
            receipt = _stage.read_receipt(directory, ident)
            if receipt is None:
                return {"state":"not_found", "request_id":args["request_id"]}
            return self._view_download_receipt(request, directory, ident, receipt, args["request_id"])
        request = self._browser_request(request, generation)
        result = self._bridge(request)
        if isinstance(result,dict):
            result["account_generation"] = generation
            if operation in {"inspect","browse","verify"} and not (operation=="browse" and (args.get("course_shell_only") is True or args.get("view") in ("review_readonly","review_dynamic_readonly","review_class_readonly","review_class_option_readonly","review_roster_readonly","review_native_answer","review_native_grade"))):
                try:
                    self._checkpoint(generation,request["endpoint"],result.get("page_id"))
                    result["session_checkpoint_saved"] = True
                except (OSError,ValueError):
                    result["session_checkpoint_saved"] = False
        return result

    def _browser_request(self, request, generation):
        self.maintain_background()
        endpoint = self.endpoint(request["role"])
        mode = self._mode_state()["generations"].get(generation,{})
        return {**request, "endpoint":endpoint, "browser_mode":getattr(endpoint,"mode",mode.get("mode")),
                **({"account_generation":generation} if request["operation"] in {"inspect","browse"} else {})}

    def _view_download_receipt(self, request, directory, ident, receipt, request_id):
        if receipt.get("state") == "failed":
            return {"state":"failed", "request_id":request_id, "code":receipt["code"]}
        if receipt.get("state") not in ("completed", "prepared"):
            return {"state":"unknown", "request_id":request_id}
        page_id, session = receipt.get("page_id"), receipt.get("account_session")
        if not isinstance(page_id,str) or not isinstance(session,str) or not re.fullmatch(r"[a-f0-9]{64}", session):
            raise ValueError("RESOURCE_OUTPUT_ERROR: invalid receipt binding")
        current = self._bridge({**self._browser_request(request, self.accounts.ready()),
                                "operation":"inspect", "args":{"page_id":page_id}})
        if current.get("page_id") != page_id or current.get("session") != session:
            raise ValueError("RESOURCE_NOT_FOUND: the original page or account changed")
        recovered = _stage.recover_delivery(directory, ident, receipt)
        if recovered is None:
            return {"state":"unknown", "request_id":request_id}
        if receipt.get("state") == "prepared":
            receipt = {**receipt, **recovered, "state":"completed"}
            _stage.write_receipt(directory, ident, receipt)
        return {key:receipt[key] for key in ("state","path","bytes","sha256","operation_id","kind","mimeType") if key in receipt} | {"request_id":request_id}

    def _download_resource(self, request, generation):
        args = request["args"]
        try:
            directory = _stage.download_directory(self.data)
            ident = _stage.operation_id(generation, args["request_id"])
            binding_digest = hashlib.sha256(json.dumps([args["page_id"],args["resource_id"]],separators=(",", ":")).encode("utf-8")).hexdigest()
            old = _stage.read_receipt(directory, ident)
            if old is not None:
                if old.get("binding") != binding_digest:
                    raise ValueError("RESOURCE_REQUEST_CONFLICT: request_id is already bound to another resource")
                if old.get("state") in ("completed", "prepared"):
                    return self._view_download_receipt(request, directory, ident, old, args["request_id"])
                if old.get("state") == "failed":
                    raise ValueError("RESOURCE_REQUEST_FAILED: inspect download_status; the original request will not be replayed")
                raise ValueError("RESOURCE_REQUEST_UNKNOWN: inspect download_status; the original request will not be replayed")
            bridge_request = self._browser_request(request, generation)
            bridge_args = {"page_id":args["page_id"], "resource_id":args["resource_id"]}
            _stage.write_receipt(directory, ident, {"state":"running", "binding":binding_digest}, create=True)
            with _stage.ResourceStage(directory, _stage.DOWNLOAD_LIMIT, time.monotonic() + 130, external=True, ident=ident) as stage:
                binding = {"directory":str(directory), "operation_id":stage.operation_id}
                try:
                    receipt = self._bridge({**bridge_request, "args":bridge_args, "download_stage":binding})
                except DownloadBridgeError as exc:
                    _stage.write_receipt(directory, ident, {"state":"failed", "binding":binding_digest, "code":exc.code})
                    raise
                if (not isinstance(receipt, dict) or receipt.get("page_id") != args["page_id"]
                        or receipt.get("resource_id") != args["resource_id"]
                        or receipt.get("kind") not in ("attachment", "video")
                        or not isinstance(receipt.get("extension"), str)
                        or not re.fullmatch(r"[a-z0-9]{1,5}", receipt["extension"])
                        or not isinstance(receipt.get("mimeType"), str)
                        or not isinstance(receipt.get("account_session"), str)
                        or not re.fullmatch(r"[a-f0-9]{64}", receipt["account_session"])
                        or not re.fullmatch(r"[a-z0-9][a-z0-9.+-]{0,80}/[a-z0-9][a-z0-9.+-]{0,100}", receipt["mimeType"])
                        or (receipt["kind"] == "video" and (receipt["extension"], receipt["mimeType"]) != ("mp4", "video/mp4"))):
                    raise ValueError("RESOURCE_OUTPUT_ERROR: invalid download receipt")
                prepared = {"state":"prepared", "binding":binding_digest, "page_id":args["page_id"],
                            "account_session":receipt["account_session"], "operation_id":ident,
                            "extension":receipt["extension"], "bytes":receipt["bytes"], "sha256":receipt["sha256"],
                            "kind":receipt["kind"], "mimeType":receipt["mimeType"]}
                _stage.write_receipt(directory, ident, prepared)
                saved = stage.deliver(stage.operation_id + "." + receipt["extension"],
                                      lambda: self.accounts.ready() == generation, streamed=receipt)
                result = {**prepared, **saved, "state":"completed"}
                _stage.write_receipt(directory, ident, result)
                return {key:result[key] for key in ("state","path","bytes","sha256","operation_id","kind","mimeType")} | {"request_id":args["request_id"]}
        except TimeoutError:
            raise ValueError("RESOURCE_DOWNLOAD_TIMEOUT: the local download did not complete") from None
        except OSError:
            raise ValueError("RESOURCE_OUTPUT_ERROR: could not stage or deliver the local download") from None

    def _local_login_bridge(self,request,pair):
        # No credential-bearing argv, environment, HTTP, MCP payload, stdout
        # replay or exception details. Only the new browser child receives
        # this one-shot envelope over its inherited anonymous stdin pipe.
        if (request.get("operation")!="ensure_authentication_page" or request.get("browser_mode")!="visible" or
                request.get("args",{}).get("window_retry") is not False):
            raise ValueError("LOCAL_LOGIN_SCOPE_REFUSED")
        try:
            runtime=self.node()
            package=self.package()
            envelope={**request,"local_login":pair}
            process=subprocess.run([runtime,str(ROOT/"bridge.cjs"),str(package)],
                input=json.dumps(envelope,ensure_ascii=True).encode("ascii"),stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,timeout=65,
                env={k:v for k,v in os.environ.items() if k.upper() in {
                    "WINDIR","SYSTEMROOT","SYSTEMDRIVE","TEMP","TMP","USERPROFILE","LOCALAPPDATA","APPDATA","PATH","PATHEXT"}})
            if process.returncode or len(process.stdout)>1600:
                raise ValueError()
            reply=json.loads(process.stdout)
            result=reply.get("result",{})
            if reply.get("ok") is True and result.get("login_state") in ("session_present","login_required") and type(result.get("authentication_page_ready")) is bool:
                if result["login_state"]=="session_present":
                    if result.get("authenticated_page_ready") is not True or result["authentication_page_ready"]:
                        raise ValueError()
                    return {"login_state":"session_present","authenticated_page_ready":True,"authentication_page_ready":False}
                known=("OFFICIAL_ACTION","MANUAL","CHALLENGE","CONSENT_REQUIRED","FOCUS_REQUIRED","INELIGIBLE","IDENTITY_UNCONFIRMED","EXISTING_LOGIN_PAGE")
                return {"login_state":"login_required","authentication_page_ready":result["authentication_page_ready"],
                        "local_assistance":result.get("local_assistance") if result.get("local_assistance") in known else "MANUAL"}
        except Exception:
            pass
        raise ValueError("LOCAL_LOGIN_UNCONFIRMED: inspect the official window; no automatic retry") from None

    def _bridge(self, request):
        direct = _read_operation.get()
        slow_read = direct is not None and direct == request.get("operation")
        request = {**request,"slow_read":slow_read}
        env = os.environ.copy()
        env.pop("CHAOXING_MENU_RECEIPT_DIR",None)
        if request.get("operation") == "video_alternate_line":
            # Protocol debugging can dump raw CDP events before redaction.
            for name in ("DEBUG", "PWDEBUG", "NODE_DEBUG"):
                env.pop(name, None)
        if request.get("role") == "teacher":
            scope = hashlib.sha256(str(self.accounts.ready()).encode("utf-8")).hexdigest()
            env["CHAOXING_MENU_RECEIPT_DIR"] = str(self.data / "teacher-list-documents" / scope)
        try:
            process = subprocess.run([self.node(), str(ROOT / "bridge.cjs"), str(self.package())],
                input=json.dumps(request), env=env, capture_output=True, encoding="utf-8", timeout=125 if slow_read else 80,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        except subprocess.TimeoutExpired as exc:
            if request.get("operation") == "video_alternate_line":
                raise ValueError("VIDEO_OUTCOME_UNKNOWN: inspect_page again before any further action; no action was retried") from None
            if request.get("operation") in {"play_video", "pause_video"}:
                raise ValueError("VIDEO_OUTCOME_UNKNOWN: use video_status on the original binding; no action was retried") from None
            if (slow_read and request.get("role")=="teacher" and request.get("operation")=="browse"
                    and request.get("args",{}).get("view")=="review_roster_readonly"):
                # subprocess.TimeoutExpired may carry bytes even in text mode.
                stream=exc.stderr or b""
                if isinstance(stream,bytes):
                    stream=stream.decode("ascii","replace")
                phases=re.findall(
                    r"(?m)^CX_ROSTER_STAGE=(CONNECT|SELECT_PAGE|CHECK_LOGIN|LIST_BIND|CLASS_BIND|SHELL_NEW|"
                    r"SHELL_ATTACH|SHELL_FRAME|SHELL_BLOCK_LIST|SHELL_NETWORK|SHELL_BYPASS|SHELL_CACHE|"
                    r"SHELL_RUNTIME|SHELL_WEBSOCKET|SHELL_ROUTE|SHELL_FETCH|SHELL_BIND_LIST|SHELL_BIND_COURSE|SHELL_BIND_CLASS|"
                    r"SHELL_GET|SHELL_DOCUMENT|FREEZE|(?:FIRST|PAGE)_(?:GET|NEW|ATTACH|NAV|BODY|CLOSE|BIND)|"
                    r"ANSWER|SOURCE_RECHECK|SHELL_CLOSE|SERIALIZE)\r?$",stream)
                stage=phases[-1] if phases else "NO_MARKER"
                raise ValueError(f"BROWSER_TIMEOUT: roster stage={stage}; inspect current state before retrying") from None
            raise ValueError("BROWSER_TIMEOUT: bridge timed out; inspect actual state before retrying, login expiry is not assumed") from None
        try:
            result = json.loads(process.stdout)
        except (ValueError, TypeError):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned no valid JSON; raw stderr was not exposed") from None
        if not isinstance(result, dict):
            raise ValueError("BRIDGE_PROTOCOL_ERROR: bridge returned an invalid response")
        if process.returncode or not result.get("ok"):
            messages = {
                "LOGIN_REQUIRED":"interaction_required=true; role browser requires authentication. Call login to open or resume its shared login window when ready",
                "PAGE_NOT_READY":"Frames are still navigating; retry the read after the page settles",
                "PAGE_TIMEOUT":"Page/navigation timed out; login expiry is not assumed",
                "VIDEO_ARGUMENTS":"Explicit student chapter page and player resource IDs are required",
                "VIDEO_BINDING_CHANGED":"The original student chapter player is no longer bound; inspect the current page",
                "VIDEO_OUTCOME_UNKNOWN":"Use video_status on the original binding; no action was retried",
                "PAGE_SELECTION_REQUIRED":"Multiple owned tabs are present; use list_pages then pass page_id",
                "PAGE_NOT_FOUND":"Selected page is no longer present; list owned pages again",
                "PAGE_REQUIRED":"No owned Chaoxing page; use list_courses or browse with a recognized URL in the background browser first",
                "PAGE_RECOVERY_FAILED":"The shared background browser could not create a read page; check account_status and list_pages",
                "BROWSER_CONNECTION_FAILED":"Could not connect to the owned browser; check account_status before retrying",
                "BROWSER_CONTEXT_UNAVAILABLE":"The owned browser has no accessible shared context; check account_status",
                "AUTHENTICATION_PAGE_NOT_READY":"Could not verify the official authentication page; check account_status and retry login",
                "AUTHENTICATION_UNVERIFIED":"Background read did not verify the active account or a provider authentication challenge; no login window opened",
                "SESSION_UID_CONFLICT":"Multiple different UID values were detected in the selected official site family; no account change or write was attempted",
                "INACTIVE_BROWSER_WINDOW_UNAVAILABLE":"Chrome or Edge did not verify inactive window creation; retry with a browser supporting inactive targets",
                "INACTIVE_BROWSER_WINDOW_PENDING":"The original inactive window outcome is unverified; retry the same request_id to recover its existing target",
                "AUTHENTICATION_PAGE_RETRYABLE":"Official authentication page could not be verified; retry the same request after the failed owned page was closed",
                "RENDER_TIMEOUT":"Selected page rendering timed out; fonts or renderer may be pending, login expiry is not assumed",
                "IMAGE_NOT_LOADED":"Observed image has not loaded; no image content was invented",
                "IMAGE_FORMAT_UNSUPPORTED":"Source bytes are not a supported image; no potentially occluded page crop was substituted",
                "RESOURCE_NOT_FOUND":"Resource is no longer on the selected page/account; inspect again",
                "RESOURCE_TOO_LARGE":"Observed resource exceeds the bounded read/capture limit",
                "RESOURCE_ORIGIN_UNSUPPORTED":"Resource origin is outside the inspected HTTPS provider scope",
                "RESOURCE_METADATA_INVALID":"Native attachment metadata did not match the observed object",
                "RESOURCE_HTTP_ERROR":"Observed resource could not be read; redirects, TLS, status or network require inspection",
                "RESOURCE_ENCODING_UNSUPPORTED":"Text resource is not UTF-8; no text encoding was guessed",
                "RESOURCE_DOWNLOAD_ARGUMENTS":"Student page and resource IDs from the same inspection are required",
                "VIDEO_DIAGNOSTIC_ONLY":"Video metadata is diagnostic only; no media URL or DRM access was authorized",
                "VIDEO_CONTAINER_UNSUPPORTED":"The service could not verify a supported clear, non-fragmented MP4 container",
                "VIDEO_DRM_UNSUPPORTED":"The player or container indicates encrypted or protected video",
                "RESOURCE_DOWNLOAD_UNSUPPORTED":"No matching student download template was recognized; inspect this course or assignment page",
                "RESOURCE_DOWNLOAD_REQUIRED":"Use the student download_resource tool to validate and save this resource",
                "RESOURCE_OUTPUT_ERROR":"The service could not write its private download stage",
                "NAVIGATION_NOT_FOUND":"Native course navigation was not found; inspect the page or provide its read-page URL",
                "NAVIGATION_AMBIGUOUS":"Multiple native navigation targets match; inspect the page instead of guessing",
                "ASSIGNMENT_SELECTION_REQUIRED":"Inspect the teacher assignment_list and use its exact page, assignment, title and class. Missing, unsupported or ambiguous targets are refused",
                "ASSIGNMENT_LIST_CHANGED":"The teacher list, account or selected page changed. Inspect the list again before navigating",
                "ASSIGNMENT_PAGE_INVALID":"Unavailable or unconfirmed page change. Inspect the actual current list before continuing",
                "ASSIGNMENT_TARGET_MISMATCH":"The review destination, course, work ID, class or visible title could not be confirmed. Inspect owned pages before continuing",
                "ASSIGNMENT_BACKGROUND_REQUIRED":"Use background mode for a new assignment review tab",
                "NAVIGATION_NOT_READY":"Requested list did not become readable; inspect the page, login expiry is not assumed",
                "NAVIGATION_FAILED":"Read-page navigation failed; inspect actual browser state, login expiry is not assumed",
                "NAVIGATION_HTTP_ERROR":"The provider rejected the requested read page; login expiry is not assumed",
                "NAVIGATION_TARGET_UNSUPPORTED":"Navigation left the supported Chaoxing HTTPS pages",
                "COURSE_REDIRECT_REFUSED":"A course redirect did not match the verified URL, role, course or site family. Inspect owned pages before continuing",
                "COURSE_REQUEST_UNCONFIRMED":"The background tab could not confirm the course request. Inspect owned pages before continuing",
                "COURSE_BINDING_CHANGED":"Unexpected account, URL or course during readback. Inspect owned pages and confirm the account",
                "COURSE_LINK_UNCONFIRMED":"The observed teacher link may have expired or its page is unreadable. Obtain a fresh native link from the course list",
                "UNSUPPORTED_VIEW":"Unsupported view for this role",
                "UNSUPPORTED_URL":"Only recognized read-page HTTPS Chaoxing URLs are accepted",
                "UNSUPPORTED_PAGE":"Browser operation failed on the current page; inspect its template and role browser"
            }
            if (slow_read and request.get("role")=="teacher" and request.get("operation")=="browse"
                    and request.get("args",{}).get("view")=="review_roster_readonly"
                    and (request["args"].get("roster_only") is True or
                         re.fullmatch("[a-f0-9]{64}",str(request["args"].get("read_only_row",""))))
                    and result.get("code")=="ROSTER_SETUP_TIMEOUT"
                    and result.get("setup_phase") in _ROSTER_SETUP_PHASES):
                raise ValueError("ROSTER_SETUP_TIMEOUT: stage="+result["setup_phase"]+"; no roster navigation was dispatched")
            reported_code = result.get("code")
            code = reported_code if isinstance(reported_code, str) and reported_code in messages else "UNSUPPORTED_PAGE"
            message = messages[code]
            if code == "BROWSER_CONNECTION_FAILED" and isinstance(result.get("connection"),dict):
                connection = result["connection"]
                kind, elapsed = connection.get("kind"), connection.get("elapsed")
                if kind in ("timeout","other") and elapsed in ("under_1s","1_to_15s","15_to_60s","60s_plus"):
                    message = f"stage=connect kind={kind} elapsed={elapsed}"
            if request.get("operation") == "download_resource" and result.get("ok") is False and code != "UNSUPPORTED_PAGE":
                # Only explicit, classified bridge failures can finalize the receipt.
                raise DownloadBridgeError(code, message)
            if request.get("role") == "teacher" and request.get("operation") == "browse":
                view = request.get("args",{}).get("view")
                if (view == "assignment_class_filter" and code == "ASSIGNMENT_SELECTION_REQUIRED"
                        and result.get("selection_stage") in ("ROW","TITLE","LABEL","PAGER","FILTER_MODE","FILTER_COURSE",
                                                             "FILTER","FRAME_SCOPE","LIST_FRAME","SELECTION_FIELDS")):
                    raise ValueError(code + ": stage=" + result["selection_stage"])
                controls = ("COURSEID","CLAZZID","CPI","RECYCLE","PID","STATUS","SIZE","SELECTCLASSID","SEARCH","V",
                            "TOPICID","PERSPECTIVETYPE")
                stages = ("MODE","PAGE_NOT_LISTED","SCOPE","UNBOUND_CLASS","TEMPLATE","HEADER","OPTION","PAGE","EVENT",
                          "ROWS","PAGER","SOURCE_CHANGED","READBACK_SCOPE","READBACK_CLASS","FINAL","NATIVE_FIELDS",
                          "ADDRESS","PATH","DUPLICATE","COURSE","PAGE_NUMBER","PAGE_SCOPE","FRAME_CLASS","SEARCH","SIZE","DRIFT")
                if (view in ("assignment_class_filter","assignment_page") and code == "ASSIGNMENT_PAGE_INVALID"
                        and result.get("control_stage") in (*stages,*("CONTROL_"+k for k in controls),
                            *("READBACK_"+k for k in ("HTTP","REQUEST","HTML","MIME","GUARD","READBACK","SCOPE",
                               "ROWS_UNCONFIRMED","ROW_SCOPE","BINDING","TRANSITION","TITLE","ACCOUNT","SESSION_CHANGED",
                               "UNSAFE_BODY","CHILD_SCOPE","DESTINATION","DENIED","DOCUMENT","REDIRECT","GET")))):
                    raise ValueError(code + ": stage=" + result["control_stage"])
            if (code == "ASSIGNMENT_SELECTION_REQUIRED" and request.get("role") == "teacher"
                    and request.get("operation") == "browse" and request.get("args",{}).get("view")=="review_roster_readonly"
                    and result.get("selection_stage") in ("ROW","TITLE","LABEL","PAGER","HEADER_MISSING","HEADER_CONFLICT",
                                                          "HEADER_LABEL","FILTER","SOURCE","ACCOUNT","SHELL_SCOPE","FRAME_SCOPE",
                                                          "LIST_FRAME","SELECTION_FIELDS","GRADED_FILTER","GRADED_STATUS")):
                raise ValueError(code + ": stage=" + result["selection_stage"])
            if (code == "ASSIGNMENT_TARGET_MISMATCH" and request.get("role") == "teacher"
                    and request.get("operation") == "browse" and request.get("args",{}).get("view") in ("review_dynamic_readonly","review_class_readonly","review_class_option_readonly","review_roster_readonly","review_native_answer","review_native_grade")):
                detail = review_probe_summary(result.get("review_probe"),option=request["args"]["view"] in ("review_class_option_readonly","review_roster_readonly","review_native_answer","review_native_grade"))
                if detail:
                    probe=result["review_probe"]
                    if (request["args"]["view"]=="review_roster_readonly" and probe.get("stage")=="ROSTER_PAGE_SCOPE"
                            and probe.get("roster_cause")=="NO_NATIVE_ROWS" and probe.get("closed")==1):
                        raise RosterPageRefusal(probe)
                    raise ValueError(code + ": " + detail)
            if (code == "COURSE_LINK_UNCONFIRMED" and request.get("operation")=="browse" and request.get("role")=="teacher"
                    and request.get("args",{}).get("course_link_digest") and type(result.get("course_stage")) is str):
                stage=result["course_stage"]
                gates=("SOURCE","PORTAL","MULTIPLE_FRAMES","NO_FRAME","ACCOUNT","FRAME_HIDDEN","FRAME_ORIGIN",
                       "LINK_LIMIT","NO_ANCHORS","DIGEST","NO_TEMPLATE","ENTRY_TEMPLATE","DUPLICATE","CARD","LINK_HIDDEN",
                       "LINK_CONTEXT","DOWNLOAD","FRAME_CHANGED","SESSION_CHANGED")
                if (stage in ("BINDING_EXPIRED","ENTRY_UNSEEN","ENTRY_REPEATED","ENTRY_NO_REDIRECT","ENTRY_HTTP_ERROR","ENTRY_FAILED")
                        or any(stage==phase+"_"+gate for phase in ("SOURCE","RECHECK") for gate in gates)):
                    counts=result.get("anchor_counts")
                    extra=""
                    if (stage in ("SOURCE_DUPLICATE","RECHECK_DUPLICATE") and isinstance(counts,list)
                            and len(counts)==3 and all(v in ("ZERO","ONE","MANY") for v in counts)):
                        extra=f" visible={counts[0]} hidden={counts[1]} uncertain={counts[2]}"
                    card=result.get("card_shape")
                    if (stage in ("SOURCE_DUPLICATE","RECHECK_DUPLICATE","SOURCE_CARD","RECHECK_CARD")
                            and card in ("LAYOUT","CONTEXT","MULTIPLE_CARDS","CARD_LAYOUT","OTHER_URL","NO_BADGE","MANY_BADGES",
                                         "COMMON_DIV","COMMON_UL","COMMON_OL","COMMON_SECTION","COMMON_BODY","COMMON_LI","COMMON_ARTICLE","COMMON_OTHER")):
                        extra+=" card_shape="+card
                        gate=result.get("card_gate")
                        if gate in ("TEMPLATE","BODY_CHILD","LINK_DEPTH","WRAPPER","OUTER_CONTEXT","NESTED_CARD","FORM_CONTROL",
                                    "EMBED","INTERACTIVE","SHADOW","EMPTY_ANCHOR","OTHER_HREF","ANCHOR_CONTEXT",
                                    "ANCHOR_LAYOUT","BADGE_CONTEXT","BADGE_DEPTH"):
                            extra+=" card_gate="+gate
                        audit=result.get("card_audit")
                        tests=("LAYOUT","CONTEXT","TEMPLATE","BODY_CHILD","LINK_DEPTH","WRAPPER","OUTER_CONTEXT",
                               "NESTED_CARD","FORM_CONTROL","EMBED","INTERACTIVE","SHADOW","EMPTY_ANCHOR","OTHER_HREF",
                               "ANCHOR_CONTEXT","ANCHOR_LAYOUT","CARD_LAYOUT","ONE_BADGE","BADGE_CONTEXT","BADGE_DEPTH")
                        if (isinstance(audit,list) and len(audit)==2
                                and audit[0] in ("ZERO","ONE","TWO","THREE","FOUR","FIVE","SIX","SEVEN","EIGHT","OVER_EIGHT")
                                and isinstance(audit[1],list) and 0<len(audit[1])<=len(tests)
                                and audit[1]==[key for key in tests if key in audit[1]]):
                            extra+=" max_depth="+audit[0]+" failed="+"+".join(audit[1])
                        structure=result.get("card_structure")
                        if isinstance(structure,dict) and set(structure) in ({"controls","nested"},{"controls","nested","menu"}):
                            controls=structure["controls"]
                            nested=structure["nested"]
                            fixed=("FORM","HIDDEN_STATIC","HIDDEN_BOUND","INPUT_VISIBLE","INPUT_CONCEALED",
                                   "INPUT_UNCERTAIN","BUTTON","TEXTAREA","SELECT")
                            shapes=tuple(k+"_"+scope+"_"+gate for k in ("UL","OL","LI","COURSE_CARD","SEMANTIC")
                                         for scope in ("TARGET","OUTSIDE") for gate in ("PASSIVE","ISOLATED","REFUSED"))
                            if (isinstance(controls,list) and len(controls)<=len(fixed)
                                    and all(isinstance(row,list) and len(row)==2 and row[0] in fixed
                                            and row[1] in ("ONE","MANY") for row in controls)
                                    and len({row[0] for row in controls})==len(controls)
                                    and isinstance(nested,list) and len(nested)<=len(shapes)
                                    and all(isinstance(row,list) and len(row)==3 and row[0] in shapes
                                            and row[1] in ("ONE","MANY") and row[2] in ("ZERO","ONE","MANY") for row in nested)
                                    and len({row[0] for row in nested})==len(nested)):
                                extra+=" control_types="+(",".join(":".join(row) for row in controls) or "NONE")
                                extra+=" nested_types="+(",".join(":".join(row) for row in nested) or "NONE")
                                flags=structure.get("menu")
                                dictionary=("ACTION","ANCHOR","BADGE","CONTROLS","CROSS","EVENT","GADGET","HIDDEN",
                                            "MENU_ROLE","NESTED","SHAPE","TARGET","UNSET_LAYOUT","VISIBLE","WRAPPED")
                                if (isinstance(flags,list) and 0<len(flags)<=len(dictionary)
                                        and flags==[key for key in dictionary if key in flags]):
                                    extra+=" menu_flags="+"+".join(flags)
                        common=result.get("card_common")
                        if (isinstance(common,list) and len(common)==5
                                and common[0] in ("DIV","UL","OL","SECTION","BODY","LI","ARTICLE","MAIN","SPAN","TABLE","TR","TD","OTHER")
                                and common[1] in ("ONE","TWO","THREE","FOUR","FIVE","SIX_PLUS")
                                and all(v in ("ZERO","ONE","MANY") for v in common[2:])):
                            extra+=f" ancestor={common[0]} depth={common[1]} courses={common[2]} badges={common[3]} cards={common[4]}"
                    raise ValueError(code + ": stage=" + stage + extra)
            if code == "COURSE_REDIRECT_REFUSED":
                detail = redirect_summary(result.get("redirect_shape"))
                if detail:
                    raise ValueError(code + ": " + detail)
            raise ValueError(code + ": " + message)
        return result["result"]
