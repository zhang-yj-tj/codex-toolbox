from pathlib import Path
import importlib.util
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cx_background", ROOT / "services/chaoxing-browser/browser.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
service_spec = importlib.util.spec_from_file_location("cx_foreground_monitor",ROOT / "services/chaoxing-browser/main.py")
service = importlib.util.module_from_spec(service_spec)
with patch.dict(sys.modules,{"browser":module,"core":SimpleNamespace(Engine=object,VERSION="test")}):
    service_spec.loader.exec_module(service)


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="cx-background-")
        self.data = Path(self.temp.name)
        self.browser = module.Browser(self.data)

    def tearDown(self):
        self.temp.cleanup()

    def test_review_probe_is_fixed_and_dynamic_only(self):
        probe = dict(stage="MARKERS",get_allowed=1,document=1,http_class=2,html=1,closed=1,
                     cookie_header=0,policy_seen=1,scripts=1,styles=1,excluded=2,security=3,errors=4,blocked=5,url="private")
        def run(data,view="review_dynamic_readonly"):
            result = {"ok":False,"code":"ASSIGNMENT_TARGET_MISMATCH","error":"private","review_probe":data}
            with patch.object(self.browser,"package",return_value="fixture"),patch.object(self.browser,"node",return_value="node"), \
                 patch.object(subprocess,"run",return_value=SimpleNamespace(returncode=1,stdout=json.dumps(result))) as call:
                with self.assertRaises(ValueError) as error:
                    self.browser._bridge({"role":"teacher","operation":"browse","args":{"view":view}})
                call.assert_called_once()
            self.assertNotIn("private",str(error.exception))
            return str(error.exception)
        self.assertIn("stage=MARKERS get_allowed=1 document=1 http_class=2 html=1 closed=1",run(probe))
        for phase in ("CSP_HEADER","URL_CHANGED","ORIGIN_CHECK","ORIGIN"):
            self.assertIn("stage="+phase+" ",run({**probe,"stage":phase}))
        for phase in ("ROSTER_SHELL_BIND","ROSTER_CAPTURE","ROSTER_FILTER","ROSTER_FIRST_GET","ROSTER_FIRST_BIND",
                      "ROSTER_FIRST_DECLARATION","ROSTER_FIRST_SCRIPT","ROSTER_FIRST_TEMPLATE","ROSTER_PAGE_GET","ROSTER_PAGE_SCOPE"):
            self.assertIn("stage="+phase+" ",run({**probe,"stage":phase},"review_roster_readonly"))
        captured={**probe,"stage":"ROSTER_CAPTURE"}
        def note(values,**extra):
            return run({**captured,"capture":values,**extra},"review_roster_readonly")
        for cause,stop in (("UNOBSERVED","ROW_UNBOUND"),("BINDING","PAGE_UNVERIFIED"),("SHELL_REFUSED","PRECHECK"),
                           ("SHELL_TABLE","PAGE_UNVERIFIED"),("SHELL_PENDING","ROW_UNBOUND"),("OBSERVED","GUARD_SOURCE"),
                           ("OBSERVED","GUARD_SESSION"),("CONTROL_SCOPE","ROW_UNBOUND")):
            pair=dict(gate=cause,stop=stop,private="private")
            self.assertIn("capture="+cause+" stop="+stop,note(pair))
            self.assertNotIn("capture=",note(pair,closed=0))
            self.assertNotIn("capture=",note(pair,stage="ROSTER_PAGE_SCOPE"))
            self.assertNotIn("capture=",run({**captured,"capture":pair}))
        for bad in ({"gate":"private"},{"stop":"private"},{"stop":False},{"gate":[]},{"stop":{}}):
            self.assertNotIn("capture=",note({**pair,**bad}))
        roster={**probe,"stage":"ROSTER_FIRST_BIND","roster_cause":"CDP_TERMINATED"}
        self.assertIn("cause=CDP_TERMINATED",run(roster,"review_roster_readonly"))
        self.assertNotIn("cause=",run(roster))
        for cause in ("ROSTER_ORIGIN","AUTH","ROSTER_BASE","ROSTER_BINDING","ROSTER_LIMIT","ROSTER_DUPLICATE",
                      "ROSTER_ROW_CHANGED","ACTIVE_PAGE","FRAGMENT_REFUSED","DECLARED_PAGE","DECLARED_SIZE",
                      "DECLARED_PAGES","DECLARED_TOTAL","PAGER_INITIALIZATION","PAGER_SCRIPT","NO_NATIVE_ROWS",
                      "FIRST_MEMBERS_MISSING","PAGE_MEMBERS_MISSING","MEMBER_OVERLAP","ROW_LIMIT"):
            scoped={**roster,"stage":"ROSTER_PAGE_SCOPE","roster_cause":cause}
            self.assertIn("cause="+cause,run(scoped,"review_roster_readonly"))
            self.assertNotIn("cause=",run({**scoped,"stage":"ROSTER_FIRST_BIND"},"review_roster_readonly"))
            self.assertNotIn("cause=",run(scoped))
        page={**roster,"stage":"ROSTER_PAGE_SCOPE","roster_cause":"NO_NATIVE_ROWS"}
        shape=dict(layout="EMPTY_LABEL",cardinality="AT_BOUNDARY",position="LAST",active="ABSENT",private="private")
        observed={**page,"page_shape":shape}
        self.assertIn("layout=EMPTY_LABEL cardinality=AT_BOUNDARY position=LAST active=ABSENT",
                      run(observed,"review_roster_readonly"))
        for change in ({"stage":"ROSTER_FIRST_BIND"},{"roster_cause":"MEMBER_OVERLAP"},{"closed":0},{"page_shape":[]}):
            self.assertNotIn("layout=",run({**observed,**change},"review_roster_readonly"))
        self.assertNotIn("layout=",run(observed))
        for key in ("layout","cardinality","position","active"):
            for invalid in ("private",None,False,[],{}):
                self.assertNotIn("layout=",run({**page,"page_shape":{**shape,key:invalid}},"review_roster_readonly"))
        counts=dict(hidden=0,header=0,empty_label=1,loading=0,blank=0,student_shape=1,status_only=0,unmatched=0,
                    table_rows=1,list_rows=1,role_rows=0,indicators=1,native_calls=0,bound_links=0,
                    ambiguous=0,conflicts=0,blocked=0,limited=0,private="private")
        def summary(fields,**extra):
            note={**shape,"layout":"ROW_MARKUP","row_signals":fields}
            return run({**page,"page_shape":note,**extra},"review_roster_readonly")
        classifications=dict(pending=0,graded=1,unknown=0,review=0,view=1,other=0,
            scope=0,grid=0,limit=0,missing=0,multiple=0,element=0,concealed=0,caption=1,container=0,
            parsed=0,excluded=0,secret="private")
        def classify(values):
            note={**shape,"layout":"ROW_MARKUP","row_signals":counts,"precheck":values}
            return run({**page,"page_shape":note},"review_roster_readonly")
        self.assertIn("precheck=graded:1,view:1,caption:1",classify(classifications))
        for bad in ({"pending":True},{"caption":0},{"other":1},{"parsed":100},{"graded":"private"},{"view":[]},{"unknown":-1}):
            self.assertNotIn("precheck=",classify({**classifications,**bad}))
        status_facts=dict(submitted=1,finished=0,not_submitted=0,returned=0,pending_alias=0,compact_pending=0,
            compact_graded=0,missing_cell=0,hidden_cell=0,blank_cell=0,other_cell=0,
            sixth=1,elsewhere=0,several=0,ten_cells=1,score_widget=1,view_return=1,private="private")
        def diagnose(flags,precheck=None):
            note={**shape,"layout":"ROW_MARKUP","row_signals":counts,
                  "precheck":precheck or {**classifications,"graded":0,"unknown":1},"unresolved_state":flags}
            return run({**page,"page_shape":note},"review_roster_readonly")
        self.assertIn("state=submitted:1,sixth:1,ten_cells:1,score_widget:1,view_return:1",diagnose(status_facts))
        self.assertNotIn(" state=",diagnose(status_facts,classifications))
        for invalid in ({"submitted":True},{"submitted":0},{"submitted":"private"},{"elsewhere":1},{"several":[]},
                        {"ten_cells":0},{"view_return":2},{"score_widget":-1},{"graded":"private","sixth":{}}):
            self.assertNotIn(" state=",diagnose({**status_facts,**invalid}))
        key_counts=dict(data=1,bound=1,answer=1,person=1,answer_pair=1,person_pair=1,row_echo=0,
                        duplicate=0,conflict=0,both_unique=1,extra="private")
        def report_keys(values):
            note={**shape,"layout":"ROW_MARKUP","row_signals":counts,"row_keys":values,
                  "precheck":{**classifications,"graded":0,"unknown":1},
                  "unresolved_state":{**status_facts,"submitted":0,"finished":1}}
            return run({**page,"page_shape":note},"review_roster_readonly")
        self.assertIn("keys=data:1,bound:1,answer:1,person:1,answer_pair:1,person_pair:1",report_keys(key_counts))
        # The real terminal refusal is larger than the generic HTTP cap.
        # It must remain an error, with *all* consistency counters intact.
        full=dict(counts,empty_label=0,student_shape=20,table_rows=0,list_rows=20,indicators=20,native_calls=20)
        pre={**dict.fromkeys(classifications,0),'unknown':20,'view':20,'caption':20}
        state={k:0 for k in status_facts}
        state.update(finished=20,sixth=20,ten_cells=20,score_widget=20,view_return=20)
        keys={k:0 for k in key_counts}
        keys.update(data=20,bound=20,answer=20,row_echo=20)
        shape20={**shape,'layout':'ROW_MARKUP','row_signals':full,'precheck':pre,'unresolved_state':state,'row_keys':keys}
        fixed={**page,'page_shape':shape20}
        wire=run(fixed,'review_roster_readonly')
        self.assertGreater(len(wire),500)
        self.assertIn(' conflict',wire.replace(',', ' '))
        self.assertIn('both_unique:0',wire)
        self.assertTrue(wire.endswith('blocked=0 limited=0'))
        self.assertNotIn('private',wire)
        self.assertEqual(service.client_error(module.RosterPageRefusal(fixed)),wire)
        generic=ValueError(wire+'private')
        self.assertEqual(service.client_error(generic),wire[:500])
        self.assertEqual(len(service.client_error(ValueError('x'*1400))),500)
        malformed={**fixed,'page_shape':{**shape20,'row_keys':{**keys,'duplicate':-1}}}
        self.assertNotIn('keys=',service.client_error(module.RosterPageRefusal(malformed)))
        for invalid in ({"answer":0},{"person_pair":0},{"bound":False},{"conflict":2},{"row_echo":"private"},
                        {"person":[]},{"data":0},{"duplicate":1},{"both_unique":-1}):
            self.assertNotIn(" keys=",report_keys({**key_counts,**invalid}))
        self.assertIn("empty_label=1",summary(counts))
        self.assertNotIn("empty_label=",summary(counts,closed=0))
        self.assertNotIn("empty_label=",summary(counts,roster_cause="MEMBER_OVERLAP"))
        for update in ({"student_shape":2},{"hidden":True},{"native_calls":"private"},{"limited":2},{"blocked":100},
                       {"bound_links":-1},{"role_rows":[]},{"status_only":{}}):
            self.assertNotIn("empty_label=",summary({**counts,**update}))
        for value in ("NO_NATIVE_ROWS private",False,None,[],{}):
            self.assertNotIn("cause=",run({**scoped,"roster_cause":value},"review_roster_readonly"))
        for cause in ("CDP_TIMEOUT private",[],None,False):
            self.assertNotIn("cause=",run({**roster,"roster_cause":cause},"review_roster_readonly"))
        self.assertNotIn("stage=",run(probe,"review_readonly"))
        for change in ({"stage":"private"},{"stage":[]},{"closed":True},{"get_allowed":2},
                       {"http_class":6},{"errors":-1},{"blocked":"private"}):
            self.assertNotIn("stage=",run({**probe,**change}))

        evidence=dict(title=1,label=1,title_leaf=0,class_leaf=1,selected=0,work="match",group="mixed",id="absent",
                      work_id="match",clazz="different",filter="match",course="zero",cpi="absent",text="private")
        grid=dict(raw=1,live=1,frames=0,head=4,name=1,group=1,status=1,action=1,link=1,base=0,raw_base=0)
        fail={**probe,"stage":"ROSTER_BINDING","roster":{"raw":evidence,"live":evidence,"grid":grid}}
        detail=run(fail,"review_roster_readonly")
        self.assertIn("raw=11010/match,mixed,absent,match,different,match,zero,absent",detail)
        self.assertIn("grid=11041111100",detail)
        self.assertLess(len(detail),500)
        self.assertNotIn("raw=",run({**fail,"roster":{"raw":{**evidence,"work":"private"}}},"review_roster_readonly"))
        self.assertNotIn("grid=",run({**fail,"roster":{"grid":{**grid,"head":True}}},"review_roster_readonly"))

        nav=dict(opt_get=1,opt_other=0,opt_nav=1,nav_get=1,nav_https=1,nav_origin=1,nav_mark=1,nav_list=0,
                 nav_course=1,nav_cpi=1,nav_work=1,nav_class=1,nav_unique=1,nav_only_class=1,raw="private")
        self.assertIn("nav_only_class=1",run({**probe,"stage":"NAVIGATION","navigation":nav},"review_class_option_readonly"))
        self.assertNotIn("nav_only_class=",run({**probe,"stage":"NAVIGATION","navigation":nav}))
        for change in ({"opt_nav":-1},{"nav_get":True},{"nav_origin":"private"},{"nav_course":2}):
            details={**probe,"stage":"NAVIGATION","navigation":{**nav,**change}}
            self.assertNotIn("opt_nav=",run(details,"review_class_option_readonly"))

        extended={**nav,"work_shape":"absent","work_alias":"equal","rest_same":1,"alias_bound":1,
                  "nav_work":0,"nav_only_class":0,"opt_get":4,"opt_xhr":1,"opt_fetch":1,"opt_asset":1,
                  "opt_external":0,"opt_misc":0,"opt_data_img":0,"work_get":2}
        def receipt(change):
            return run({**probe,"stage":"NAVIGATION","navigation":{**extended,**change}},"review_class_option_readonly")
        self.assertIn("work_shape=absent work_alias=equal rest_same=1 alias_bound=1",receipt({}))
        self.assertIn("opt_xhr=1 opt_fetch=1 opt_asset=1 opt_external=0 opt_misc=0 opt_data_img=0 work_get=2",receipt({}))
        self.assertLess(len(receipt({"work_shape":"unsupported","work_alias":"unsupported","opt_get":200,
                                      "opt_asset":200,"opt_data_img":200,"opt_xhr":200,"opt_fetch":200,
                                      "opt_external":200,"opt_misc":200,"work_get":200})),500)
        for change in ({"opt_nav":2},{"work_alias":"private"},{"work_shape":[]},{"alias_bound":True},{"nav_origin":0}):
            self.assertNotIn("alias_bound=",receipt(change))
        self.assertNotIn("opt_xhr=",receipt({"opt_xhr":"private"}))

        binding={"raw_title":1,"raw_group":1,"raw_scope":1,"raw_table":1,"raw_pending":1,
                 "handler_class":1,"native_target":0,"private":"private"}
        for field in ("hidden","attribute","handler","raw_handler","raw_review","live_review"):
            binding[field+"_source"]=1
            binding[field+"_target"]=0
        details={"work_shape":"different","work_alias":"absent","alias_bound":0,"binding":binding}
        self.assertIn("raw_review=10 live_review=10 native_target=0",receipt(details))
        self.assertLess(len(receipt(details)),500)
        self.assertNotIn("raw_review=",receipt({**details,"binding":{**binding,"raw_title":"private"}}))
        self.assertNotIn("raw_review=",receipt({**details,"nav_class":0}))

        fixed={"fields":2,"dedicated":1,"unique":1,"private":"private"}
        work_inputs={"raw":fixed,"live":fixed,"stable":1,"safe":1,"raw_equal":1,"live_equal":1}
        template={"wire":1,"unknown":0,"source_shape":1,"bodyless":1,"scope_fixed":1,"from_empty":1,
                  "extension_equal":0,"missing":1,"changed":1,"extra":"private"}
        case={**details,"binding":{**binding,"work_inputs":work_inputs},"template":template,"roster_refusal":"OPAQUE_FIELD"}
        self.assertIn("guard=OPAQUE_FIELD",receipt(case))
        self.assertLess(len(receipt(case)),500)
        for bad in ({"roster_refusal":"private"},{"template":{**template,"wire":"private"}},
                    {"binding":{**binding,"work_inputs":{**work_inputs,"stable":True}}}):
            self.assertNotIn("guard=",receipt({**case,**bad}))

        native = dict(pairs=17,shape=1,link=0,form=0,hidden=4,changed=1,literal=2,unknown=0,read=0,forbidden=0,
                      parts=[dict(name="status",shape="minus",where="bound",private="private"),
                             dict(name="other",shape="blank",where="literal")])
        scoped={**case,"roster_refusal":"QUERY_FORM","native_form":native}
        self.assertIn("fields=status/minus/bound,other/blank/literal",receipt(scoped))
        typed={**native,"parts":[dict(name="other",shape="number",where="bound",semantic="submission",role="control")]}
        self.assertIn("roles=submission/control",receipt({**scoped,"native_form":typed}))
        coded={**typed,"parts":[dict(name="other",shape="boolean",where="bound",semantic="action",role="control",
                  kind="submission_term",usage="forward",disposition="logical",attached="absent")]}
        self.assertIn("chain=SLFN",receipt({**scoped,"native_form":coded}))
        gated={**coded,"checks":"1"*15+"0","parts":[{**coded["parts"][0],"checks":"111100"}]}
        self.assertIn("gates="+"1"*15+"0 inputs=111100",receipt({**scoped,"native_form":gated}))
        reasons={**gated,"parts":[{**gated["parts"][0],"cause":"SCORE"},
                   {**gated["parts"][0],"cause":"PASS"},{**gated["parts"][0],"cause":"ACTOR"}]}
        self.assertIn("stops=1_SCORE,3_ACTOR",receipt({**scoped,"native_form":reasons}))
        for code in ("ACTIVE","INACTIVE"):
            switch={**gated,"parts":[{**gated["parts"][0],"cause":code}]}
            self.assertIn("stops=1_"+code,receipt({**scoped,"native_form":switch}))
        forged={**reasons,"parts":[{**gated["parts"][0],"cause":"sensitive_untrusted_value"}]}
        self.assertNotIn(" stops=",receipt({**scoped,"native_form":forged}))
        proof={"field":"SUBMIT","control":"HIDDEN","form":"NONE","label":"NONE","branch":"NAV_QUERY",
               "changed":0,"statusUse":1,"otherGet":1,"otherPost":0}
        armed={**gated,"native_scope":proof,"parts":[{**gated["parts"][0],"cause":"ACTIVE"}]}
        self.assertIn("native=SUBMIT/HIDDEN/NONE/NONE/NAV_QUERY refs=0110",receipt({**scoped,"native_form":armed}))
        for k in proof:
            forged={**armed,"native_scope":{**proof,k:"privateData"}}
            self.assertNotIn(" native=",receipt({**scoped,"native_form":forged}))
        for broken in ({**gated,"checks":"privateValue"},{**gated,"parts":[{**gated["parts"][0],"checks":"999999"}]}):
            self.assertNotIn(" gates=",receipt({**scoped,"native_form":broken}))
        for key in ("kind","usage","disposition","attached"):
            muted={**coded,"parts":[{**coded["parts"][0],key:"privateData"}]}
            self.assertNotIn(" chain=",receipt({**scoped,"native_form":muted}))
        for altered in ({"semantic":"privateField"},{"role":"privateValue"}):
            flagged={**typed,"parts":[{**typed["parts"][0],**altered}]}
            self.assertNotIn(" roles=",receipt({**scoped,"native_form":flagged}))
        for change in ({"parts":[{"name":"private","shape":"number","where":"bound"}]},
                       {"read":True},{"pairs":999},{"parts":[{"name":[],"shape":0}]}):
            self.assertNotIn(" fields=",receipt({**scoped,"native_form":{**native,**change}}))

        slots=[{"key":k,"state":"same"} for k in ("courseid","clazzid","id","cpi","evaluation","from",
            "v","prePageNum","topicid","perspectiveType","extension")]
        slots[5]["state"]="missing"
        receipt_long=receipt({**scoped,"native_form":{**native,"slots":slots,
                 "parts":[{"name":"reviewStatus","shape":"unsupported","where":"literal"}]*20}})
        self.assertIn("source=SSSSSMSSSSS",receipt_long)
        self.assertEqual(len(receipt_long.split(" fields=")[1].split(",")),20)
        self.assertLess(len(receipt_long),500)

    def test_bound_teacher_shell_schema_is_explicit_and_isolated(self):
        spec=importlib.util.spec_from_file_location("course_shell_tools",ROOT/"plugins/chaoxing-toolbox/main.py")
        plugin=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(plugin)
        def schema(role):
            return next(t["inputSchema"] for t in plugin.tools(role) if t["name"]=="browse")
        self.assertEqual(schema("teacher")["properties"]["assignment_menu_probe"]["enum"],[True])
        self.assertEqual(schema("teacher")["properties"]["assignment_menu_replay"]["enum"],[True])
        self.assertEqual(schema("teacher")["properties"]["assignment_menu_read"]["enum"],[True])
        self.assertNotIn("assignment_menu_read",schema("student")["properties"])
        self.assertNotIn("assignment_menu_replay",schema("student")["properties"])
        self.assertNotIn("assignment_menu_probe",schema("student")["properties"])
        teacher=schema("teacher")
        student=schema("student")
        self.assertIs(teacher["additionalProperties"],False)
        self.assertEqual(teacher["properties"]["course_shell_only"]["type"],"boolean")
        self.assertEqual(teacher["properties"]["course_shell_only"]["enum"],[True])
        self.assertEqual(teacher["properties"]["course_link_digest"]["pattern"],"^[a-f0-9]{64}$")
        self.assertNotIn("course_shell_only",teacher["required"])
        self.assertNotIn("course_shell_only",student["properties"])
        self.assertNotIn("course_link_digest",student["properties"])
        self.assertIs(student["additionalProperties"],False)

    def test_bound_course_diagnostic_is_enumerated_and_scoped(self):
        def run(stage,role="teacher",args=None,counts=None,card=None,common=None,gate=None,audit=None,structure=None):
            payload={"ok":False,"error":"private","code":"COURSE_LINK_UNCONFIRMED","course_stage":stage,"anchor_counts":counts,"card_shape":card,"card_common":common,"card_gate":gate,"card_audit":audit,"card_structure":structure}
            with patch.object(self.browser,"package",return_value="fixture"),patch.object(self.browser,"node",return_value="node"), \
                 patch.object(subprocess,"run",return_value=SimpleNamespace(returncode=1,stdout=json.dumps(payload))):
                with self.assertRaises(ValueError) as error:
                    self.browser._bridge({"operation":"browse","role":role,"args":{"course_link_digest":"a"*64} if args is None else args})
            self.assertNotIn("private",str(error.exception))
            return str(error.exception)
        layout={"controls":[["HIDDEN_STATIC","ONE"],["BUTTON","MANY"]],
                "nested":[["UL_OUTSIDE_PASSIVE","ONE","ZERO"],["COURSE_CARD_TARGET_REFUSED","ONE","ONE"]]}
        self.assertIn("control_types=HIDDEN_STATIC:ONE,BUTTON:MANY nested_types=UL_OUTSIDE_PASSIVE:ONE:ZERO,COURSE_CARD_TARGET_REFUSED:ONE:ONE",
                      run("SOURCE_DUPLICATE",card="COMMON_DIV",structure=layout))
        self.assertIn("menu_flags=ACTION+EVENT+HIDDEN",
                      run("SOURCE_DUPLICATE",card="COMMON_DIV",structure={**layout,"menu":["ACTION","EVENT","HIDDEN"]}))
        for bad in (["private"],["HIDDEN","HIDDEN"],["VISIBLE","EVENT"],[0],False,None):
            self.assertNotIn("menu_flags=",run("SOURCE_DUPLICATE",card="COMMON_DIV",structure={**layout,"menu":bad}))
        for forged in ({"controls":[["private","ONE"]]}, {"nested":[["private","ONE","ZERO"]]}, {"nested":"private"},
                       {"controls":[["FORM","ONE"],["FORM","ONE"]]}, {"extra":"private"}):
            self.assertNotIn("control_types=",run("SOURCE_DUPLICATE",card="COMMON_DIV",structure={**layout,**forged}))
        self.assertIn("max_depth=EIGHT failed=FORM_CONTROL+BADGE_DEPTH",
                      run("SOURCE_DUPLICATE",card="COMMON_DIV",audit=["EIGHT",["FORM_CONTROL","BADGE_DEPTH"]]))
        for bad in (["private",["WRAPPER"]],["ONE",["private"]],["SIX",["EMBED","EMBED"]],["ONE",[]],["ONE",[None]]):
            self.assertNotIn("max_depth=",run("SOURCE_DUPLICATE",card="COMMON_DIV",audit=bad))
        self.assertIn("card_gate=BADGE_CONTEXT",run("SOURCE_DUPLICATE",card="COMMON_DIV",gate="BADGE_CONTEXT"))
        for bad in ("private","OTHER_HREF=private",["NESTED_CARD"],None,False):
            self.assertNotIn("card_gate=",run("SOURCE_DUPLICATE",card="COMMON_DIV",gate=bad))
        self.assertNotIn("card_gate=",run("SOURCE_DIGEST",card="COMMON_DIV",gate="FORM_CONTROL"))
        self.assertIn("ancestor=DIV depth=TWO courses=ONE badges=ONE cards=ZERO",
                      run("SOURCE_DUPLICATE",card="COMMON_DIV",common=["DIV","TWO","ONE","ONE","ZERO"]))
        self.assertNotIn("ancestor=",run("SOURCE_DUPLICATE",card="COMMON_DIV",common=["private","TWO","ONE","ONE","ZERO"]))
        self.assertIn("card_shape=NO_BADGE",run("RECHECK_CARD",card="NO_BADGE"))
        for bad in ("private",1,["MULTIPLE_CARDS"],None):
            self.assertNotIn("card_shape",run("SOURCE_DUPLICATE",card=bad))
        self.assertNotIn("card_shape",run("SOURCE_DIGEST",card="COMMON_DIV"))
        self.assertIn("visible=ONE hidden=MANY uncertain=ZERO",run("SOURCE_DUPLICATE",counts=["ONE","MANY","ZERO"]))
        for bad in (["private","ZERO","ZERO"],["MANY"],None,["ONE",1,"MANY"]):
            self.assertNotIn("visible=",run("SOURCE_DUPLICATE",counts=bad))
        self.assertNotIn("visible=",run("SOURCE_DIGEST",counts=["ONE","MANY","ZERO"]))
        for stage in ("SOURCE_LINK_HIDDEN","SOURCE_DIGEST","RECHECK_DUPLICATE","ENTRY_NO_REDIRECT","ENTRY_HTTP_ERROR"):
            self.assertEqual(run(stage),"COURSE_LINK_UNCONFIRMED: stage="+stage)
        for stage in ("SOURCE_private","private",1,["SOURCE_DIGEST"],None):
            self.assertNotIn("stage=",run(stage))
        self.assertNotIn("stage=",run("SOURCE_DIGEST","student"))
        self.assertNotIn("stage=",run("SOURCE_DIGEST",args={}))

    def test_redirect_diagnostic_rejects_raw_or_forged_protocol_data(self):
        shape = {"family":"xuexitong.com","host":"mooc2-ans","path":"/mooc2-ans/mycourse/tch",
                 "courseId":"match","cpi":"different","fields":[["enc","hex",32],["perspectiveType","empty",0]],"omitted":0}
        def run(data,code="COURSE_REDIRECT_REFUSED"):
            payload = {"ok":False,"code":code,"error":"private-provider-output","redirect_shape":data}
            with patch.object(self.browser,"package",return_value="fixture"),patch.object(self.browser,"node",return_value="node"), \
                 patch.object(subprocess,"run",return_value=SimpleNamespace(returncode=1,stdout=json.dumps(payload))):
                with self.assertRaises(ValueError) as error:
                    self.browser._bridge({"operation":"browse"})
            self.assertNotIn("private",str(error.exception))
            return str(error.exception)
        self.assertIn("courseId=match cpi=different fields=enc:hex(32),perspectiveType:empty(0)",run(shape))
        for change in [{"host":"private"},{"path":"/private"},{"fields":[["private","word",32]]},
                       {"fields":[["enc","private",32]]},{"cpi":"private"},{"fields":[["enc","word","private"]]}]:
            self.assertNotIn("fields=",run({**shape,**change}))
        self.assertNotIn("fields=",run(shape,"LOGIN_REQUIRED"))
        extended={**shape,"path":"other","segments":[["course",6],["camel",11],["empty",0]],
                  "fields":[["?","int",9],["id","int",1],["cpi","int",9]],"moreSegments":False,
                  "sameCourseAt":[1],"unknownKeys":[[1,"camel",10]]}
        self.assertIn("segments=course/camel(11)/empty(0) course_equal_at=1 fields=?camel(10):int(9),id:int(1)",run(extended))
        self.assertNotIn("teacher_template=",run(extended))
        self.assertNotIn("course_key=",run(shape))
        for template in ("EXACT","OTHER"):
            for key in ("CAMEL","LOWER","OTHER_CASE","ABSENT","DUPLICATE"):
                public=run({**extended,"teacherTemplate":template,"courseKey":key,
                            "extra":"private-provider-query","url":"https://private.invalid/?courseId=123456789"})
                self.assertIn(f"teacher_template={template} course_key={key}",public)
                self.assertNotRegex(public,r"https:|123456789|[?&]courseId=")
        proof={**extended,"teacherTemplate":"EXACT","courseKey":"ABSENT","moocCourseMatch":True,
               "directHop":True,"optionsAligned":True,"sameOrigin":True}
        self.assertIn("course_candidate=match entry_redirect=direct entry_options=match entry_origin=same",run(proof))
        self.assertIn("course_candidate=unconfirmed entry_redirect=unconfirmed entry_options=unconfirmed entry_origin=different",
                      run({**proof,"moocCourseMatch":False,"directHop":False,"optionsAligned":False,"sameOrigin":False}))
        for key in ("moocCourseMatch","directHop","optionsAligned","sameOrigin"):
            for bad in (None,1,"private",["private"]):
                self.assertNotIn("fields=",run({**proof,key:bad}))
            self.assertNotIn("fields=",run({k:v for k,v in proof.items() if k!=key}))
        record=dict(frame="UNIQUE",card=True,archive=False,selected=True,panel=False,script=True,
                    slots=[["HIDDEN","TEXT","READ"],["WRITE_NEAR"],[]])
        self.assertIn("portal_frame=UNIQUE card=1 archive=0 selected=1 panel=0 script=1 slot7=HIDDEN+TEXT+READ slot8=WRITE_NEAR slot9=NONE",
                      run({**proof,"sourceProof":record}))
        for change in (dict(frame="private"), dict(card=1),dict(slots=[["private"],[],[]]),
                       dict(slots=[[],[]]),dict(provider="private"),dict(slots=[["TEXT","TEXT"],[],[]])):
            self.assertNotIn("portal_frame=",run({**proof,"sourceProof":{**record,**change}}))
        self.assertNotIn("course_candidate=",run(extended))
        for invalid in [{"teacherTemplate":"EXACT"},{"courseKey":"CAMEL"},
                        {"teacherTemplate":"EXACT","courseKey":"courseId"},
                        {"teacherTemplate":"EXACT","courseKey":["CAMEL"]},
                        {"teacherTemplate":False,"courseKey":"LOWER"},
                        {"teacherTemplate":"EXACT","courseKey":"CAMEL private"},
                        {"teacherTemplate":"https://private.invalid/","courseKey":"CAMEL"}]:
            self.assertNotIn("fields=",run({**extended,**invalid}))
        for change in [{"segments":[["private",7]]},{"segments":[["course",7]]},{"segments":[["camel","private"]]},
                       {"unknownKeys":[[1,"private",10]]},{"unknownKeys":[[2,"word",3]]},{"sameCourseAt":[0]},
                       {"sameCourseAt":[True]},{"sameCourseAt":["private"]},{"sameCourseAt":[1,1]},
                       {"moreSegments":"private"},{"moreSegments":True},{"segments":[["other",1]]*7}]:
            self.assertNotIn("fields=",run({**extended,**change}))

    def test_session_checkpoint_is_private_bound_and_logout_revokes_recovery(self):
        generation = self.browser.account_generation()
        store = module._sessions.SessionStore(self.data, generation)
        payload = {"cookies":[{"name":"_uid","value":"synthetic-private-cookie"}],"tabs":[]}
        store.save(payload)
        self.assertEqual(store.load(),payload)
        if os.name == "nt":
            self.assertNotIn(b"synthetic-private-cookie",store.path.read_bytes())
        else:
            self.assertEqual(store.path.stat().st_mode & 0o077,0)
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")):
            self.browser.account_action("student","logout","revoke-session-request")
        self.assertEqual(store.load(),{"cookies":[],"tabs":[]})
        self.assertIsNone(module._sessions.SessionStore(self.data,self.browser.account_generation()).load())
        store.path.write_bytes(b"corrupt-private-file")
        with self.assertRaisesRegex(ValueError,"SESSION_STORAGE_UNAVAILABLE"):
            store.load()

    def simulate(self):
        generation = self.browser.account_generation()
        self.browser.accounts.profile().mkdir(parents=True)
        state = self.browser._mode_state()
        state["generations"][generation] = {"mode":"visible","ready":True,"pending":None}
        self.browser._save_modes(state)
        self.running = True
        self.actual_mode = "visible"
        wait = patch.object(self.browser,"_process_exited",return_value=True)
        wait.start()
        self.addCleanup(wait.stop)
        def endpoint(_):
            if not self.running: raise ValueError("closed")
            return module.BrowserEndpoint("http://127.0.0.1:1",self.actual_mode)
        def bridge(request):
            if request["operation"] == "browser_process": return {"pid":1234}
            if request["operation"] == "suspend_shared_browser": self.running = False
            return {"cookies":[],"tabs":[]}
        def opened(generation,mode):
            self.running = True
            self.actual_mode = mode
            state = self.browser._mode_state()
            state["generations"][generation].update(mode=mode,ready=True)
            self.browser._save_modes(state)
            return {"opened":True,"account_generation":generation,"browser_mode":mode}
        return endpoint,bridge,opened

    def test_mode_switch_and_response_loss_are_idempotent_across_roles_and_restart(self):
        endpoint,bridge,opened = self.simulate()
        original = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(self.browser,"_open",side_effect=opened) as launches:
            first = self.browser.set_browser_mode("teacher","background","background-request-one")
            repeat = self.browser.set_browser_mode("student","background","background-request-one")
        self.assertTrue(repeat["replayed"])
        self.assertEqual(first["account_generation"],original)
        self.assertEqual(launches.call_count,1)
        self.assertEqual([call.args[0]["operation"] for call in commands.call_args_list],
                         ["browser_process","capture_session","suspend_shared_browser"])
        restored = module.Browser(self.data)
        with patch.object(restored,"_open",side_effect=AssertionError("No repeated launch")):
            self.assertTrue(restored.set_browser_mode("student","background","background-request-one")["replayed"])
        with patch.object(restored,"_endpoint",side_effect=ValueError("closed")):
            restored.account_action("student","logout","different-account-request")
        with self.assertRaisesRegex(ValueError,"another account session"):
            restored.set_browser_mode("student","background","background-request-one")

    def test_failed_checkpoint_does_not_close_browser_and_pending_can_resume(self):
        endpoint,bridge,opened = self.simulate()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(module._sessions.SessionStore,"save",side_effect=ValueError("unavailable")):
            with self.assertRaisesRegex(ValueError,"unavailable"):
                self.browser.set_browser_mode("student","background","retry-storage-request")
        self.assertTrue(self.running)
        self.assertEqual([c.args[0]["operation"] for c in commands.call_args_list],["browser_process","capture_session"])
        with self.assertRaisesRegex(ValueError,"BROWSER_MODE_PENDING"):
            self.browser.endpoint("teacher")
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge),patch.object(self.browser,"_open",side_effect=opened):
            self.browser.set_browser_mode("teacher","background","retry-storage-request")

    def test_lost_close_response_resumes_without_recapturing_or_switching_account(self):
        endpoint,bridge,opened = self.simulate()
        def lost(request):
            value = bridge(request)
            if request["operation"] == "suspend_shared_browser": raise ValueError("response lost")
            return value
        generation = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint),patch.object(self.browser,"_bridge",side_effect=lost):
            with self.assertRaisesRegex(ValueError,"response lost"):
                self.browser.set_browser_mode("student","background","lost-browser-response")
        restored = module.Browser(self.data)
        with patch.object(restored,"_endpoint",side_effect=endpoint),patch.object(restored,"_open",side_effect=opened), \
                patch.object(restored,"_process_exited",return_value=True), \
                patch.object(restored,"_bridge",side_effect=AssertionError("Already closed; no second capture/close")):
            restored.set_browser_mode("teacher","background","lost-browser-response")
        self.assertEqual(restored.account_generation(),generation)

    def test_first_use_needs_login_and_closed_profile_recovers_in_background(self):
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")),patch.object(self.browser,"_open") as opened:
            with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                self.browser.endpoint("student")
            opened.assert_not_called()
        self.browser.accounts.profile().mkdir(parents=True)
        with patch.object(self.browser,"_endpoint",side_effect=[ValueError("closed"),"http://127.0.0.1:1"]), \
                patch.object(self.browser,"_open") as opened:
            self.browser.endpoint("teacher")
        opened.assert_called_once_with(self.browser.account_generation(),"background")

    def test_automatic_background_respects_manual_purpose_and_inflight_lock(self):
        generation = self.browser.account_generation()
        self.browser._save_modes({"schema":1,"generations":{
            generation:{"mode":"visible","purpose":"manual","pending":None}},"requests":{}})
        with patch.object(self.browser,"_endpoint",side_effect=AssertionError("Manual UI must remain visible")):
            self.assertFalse(self.browser.maintain_background()["changed"])
        locked = threading.Lock()
        locked.acquire()
        with patch.object(self.browser,"maintain_background") as tick:
            service.background_tick(SimpleNamespace(lock=locked,browser=self.browser))
            tick.assert_not_called()
        locked.release()

    def test_authenticated_session_rejects_unnecessary_authentication_window(self):
        endpoint,_,_ = self.simulate()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",return_value={"login_state":"session_present","human_input_required":False,
                    "authenticated_page_ready":True}), \
                patch.object(self.browser,"_open",side_effect=AssertionError("Do not open a login UI")):
            with self.assertRaisesRegex(ValueError,"AUTHENTICATION_NOT_REQUIRED"):
                self.browser.set_browser_mode("teacher","visible","unnecessary-window-request")

    def test_automatic_transition_reuses_pending_request_after_failure(self):
        generation = self.browser.account_generation()
        pending = "auto-background-pending-request"
        self.browser._save_modes({"schema":1,"generations":{
            generation:{"mode":"visible","purpose":"authentication","pending":pending}},
            "requests":{pending:{"generation":generation,"mode":"background","phase":"closing","result":None}}})
        with patch.object(self.browser,"set_browser_mode",return_value={"recovered":True}) as change:
            self.assertTrue(self.browser.maintain_background()["recovered"])
        change.assert_called_once_with("student","background",pending)

    def test_login_repairs_stale_visible_mode_and_prepares_authentication_page(self):
        endpoint,_,opened = self.simulate()
        generation = self.browser.account_generation()
        self.actual_mode = "background"
        def bridge(request):
            operation = request["operation"]
            if operation == "account_status":
                return {"login_state":"login_required", "human_input_required":True}
            if operation == "browser_process":
                return {"pid":1234}
            if operation == "suspend_shared_browser":
                self.running = False
            if operation == "ensure_authentication_page":
                return {"authentication_page_ready":True,"login_state":"login_required"}
            return {"cookies":[],"tabs":[]}
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(self.browser,"_open",side_effect=opened) as launches:
            result = self.browser.login("student")
        operations = [c.args[0]["operation"] for c in commands.call_args_list]
        self.assertIn("suspend_shared_browser",operations)
        self.assertLess(operations.index("capture_session"),operations.index("suspend_shared_browser"))
        self.assertIn("ensure_authentication_page",operations)
        launches.assert_called_once_with(generation,"visible")
        self.assertTrue(result["authentication_page_ready"])
        self.assertEqual(self.browser.account_generation(),generation)

    def test_automatic_background_does_not_close_unverified_authentication_window(self):
        endpoint,_,_ = self.simulate()
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",return_value={"login_state":"session_present",
                    "human_input_required":False,"page_recovery_required":True}), \
                patch.object(self.browser,"set_browser_mode") as change:
            self.assertFalse(self.browser.maintain_background()["changed"])
        change.assert_not_called()

    def test_background_login_requires_business_page_verification(self):
        endpoint,_,_ = self.simulate()
        self.actual_mode = "background"
        def bridge(request):
            if request["operation"] == "account_status":
                return {"login_state":"session_present","page_recovery_required":True,"authenticated_page_ready":False}
            if request["operation"] == "verify_authentication":
                return {"login_state":"session_present","authenticated_page_ready":True}
            raise AssertionError(request["operation"])
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge) as commands, \
                patch.object(self.browser,"set_browser_mode") as change:
            result = self.browser.login("student")
        self.assertTrue(result["authenticated_page_ready"])
        self.assertEqual([c.args[0]["operation"] for c in commands.call_args_list],
                         ["account_status","verify_authentication"])
        change.assert_not_called()

    def test_unverified_background_authentication_does_not_open_window(self):
        endpoint,_,_ = self.simulate()
        self.actual_mode = "background"
        def bridge(request):
            if request["operation"] == "verify_authentication":
                raise ValueError("AUTHENTICATION_UNVERIFIED")
            return {"login_state":"session_present","authenticated_page_ready":False}
        with patch.object(self.browser,"_endpoint",side_effect=endpoint), \
                patch.object(self.browser,"_bridge",side_effect=bridge), \
                patch.object(self.browser,"set_browser_mode") as change:
            with self.assertRaisesRegex(ValueError,"AUTHENTICATION_UNVERIFIED"):
                self.browser.login("student")
        change.assert_not_called()

    def test_unknown_inactive_window_retries_original_marker_after_restart(self):
        generation = self.browser.account_generation()
        endpoint = module.BrowserEndpoint("http://127.0.0.1:1","visible")
        calls = []
        def bridge(request):
            calls.append(request["args"])
            raise ValueError("INACTIVE_BROWSER_WINDOW_PENDING: unknown target")
        with patch.object(self.browser,"_browser_pid",return_value=1234),patch.object(self.browser,"_bridge",side_effect=bridge):
            with self.assertRaisesRegex(ValueError,"PENDING"):
                self.browser._window_bridge(generation,"student","restore_session",endpoint,{})
        restored = module.Browser(self.data)
        with patch.object(restored,"_browser_pid",return_value=1234),patch.object(restored,"_bridge",return_value={"restored":True}) as retry:
            restored._window_bridge(generation,"student","restore_session",endpoint,{})
        retry_args = retry.call_args.args[0]["args"]
        self.assertFalse(calls[0]["window_retry"])
        self.assertTrue(retry_args["window_retry"])
        self.assertEqual(calls[0]["window_key"],retry_args["window_key"])
        self.assertFalse(restored._mode_state()["generations"][generation]["inactive_windows"])

    def test_mode_switch_waits_for_browser_process_after_cdp_stops_listening(self):
        generation = self.browser.account_generation()
        with patch.object(self.browser,"_endpoint",side_effect=ValueError("closed")), \
                patch.object(self.browser,"_process_exited",side_effect=[False,True]) as exited, \
                patch.object(module.time,"sleep"):
            self.browser._wait_closed(generation,1234)
        self.assertEqual([call.args for call in exited.call_args_list],[(1234,),(1234,)])

    def test_real_headless_mode_repair_preserves_profile_and_prepares_official_page(self):
        try:
            node,exe = self.browser.node(),self.browser.browser_path()
        except ValueError as error:
            self.skipTest(str(error))
        controller = subprocess.Popen([node,str(ROOT / "tests/fixtures/chaoxing-background.cjs"),
            str(self.browser.package()),exe,str(self.data / "unrelated-profile")],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        responses = queue.Queue()
        def reader():
            for line in controller.stdout: responses.put(line)
        threading.Thread(target=reader,daemon=True).start()
        def request(**args):
            controller.stdin.write(json.dumps(args) + "\n");controller.stdin.flush()
            response = json.loads(responses.get(timeout=30))
            self.assertTrue(response["ok"],response)
            return response["result"]
        real_bridge = self.browser._bridge
        def routed_bridge(value):
            if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
            return real_bridge(value)
        generation = self.browser.account_generation()
        try:
            with patch.object(self.browser,"_bridge",side_effect=routed_bridge):
                known = request(op="failed_inactive_window_creation",unknown=False)
                self.assertEqual(known["first"],"INACTIVE_BROWSER_WINDOW_UNAVAILABLE")
                self.assertEqual(known["closed"],["owned-fixture"])
                self.assertEqual(known["remaining"],["unrelated-fixture"])
                unknown = request(op="failed_inactive_window_creation",unknown=True)
                self.assertEqual(unknown["first"],"INACTIVE_BROWSER_WINDOW_PENDING")
                self.assertEqual(unknown["retry"],"INACTIVE_BROWSER_WINDOW_PENDING")
                self.assertEqual(unknown["created"],1)
                self.browser._open(generation,"background")
                request(op="seed")
                self.assertTrue(request(op="evidence")["headless"])
                for cross_origin in (False,True):
                    request(op="embedded_challenge",crossOrigin=cross_origin)
                    status = self.browser.account_status()
                    self.assertTrue(status["human_input_required"],status)
                    self.assertFalse(status["authenticated_page_ready"],status)
                    request(op="hide_embedded_challenge")
                    self.assertTrue(self.browser.account_status()["authenticated_page_ready"])
                    request(op="remove_embedded_challenge")
                request(op="empty_owned_pages")
                self.assertTrue(self.browser.account_status()["page_recovery_required"])
                self.assertTrue(self.browser.login("student")["authenticated_page_ready"])
                request(op="resolve_challenge_inactive")
                profile = self.browser.accounts.profile(generation)
                marker = profile / "synthetic-profile-marker"
                marker.write_text("preserve profile",encoding="utf-8")
                state = self.browser._mode_state()
                state["generations"][generation].update(mode="visible",purpose="authentication")
                self.browser._save_modes(state)
                self.assertEqual(self.browser.account_status()["browser_mode"],"background")
                endpoint = self.browser._endpoint(generation)
                process = self.browser._bridge({"role":"student","operation":"browser_process","args":{},"endpoint":endpoint})
                self.assertFalse(self.browser._process_exited(process["pid"]))
                # A visible launch may activate Windows. Stop after actual CDP
                # close/process exit, retaining the real pending request.
                with patch.object(self.browser,"_open",side_effect=ValueError("visible startup intentionally withheld")):
                    with self.assertRaisesRegex(ValueError,"intentionally withheld"):
                        self.browser.set_browser_mode("student","visible","headless-mode-proof",purpose="manual")
                self.assertTrue(self.browser._process_exited(process["pid"]))
                state = self.browser._mode_state()
                self.assertEqual(state["requests"]["headless-mode-proof"]["phase"],"opening")
                self.assertEqual(self.browser.account_generation(),generation)
                self.assertEqual(marker.read_text(encoding="utf-8"),"preserve profile")
                self.assertFalse(self.browser.account_status()["browser_running"])
                # Independently exercise the same restore and authentication
                # bridge in headless mode with the fixture's intercepted URLs.
                self.browser._open(generation,"background")
                evidence = request(op="evidence")
                self.assertTrue(evidence["headless"])
                self.assertTrue(evidence["session_storage_restored"])
                endpoint = self.browser._endpoint(generation)
                result = self.browser._bridge({"role":"student","operation":"ensure_authentication_page","args":{},"endpoint":endpoint})
                self.assertEqual(result,{"authentication_page_ready":True,"login_state":"login_required"})
                self.assertTrue(self.browser.account_status()["human_input_required"])
                self.assertTrue(request(op="unrelated")["preserved"])
        finally:
            try: request(op="finish")
            finally:
                controller.stdin.close()
                controller.wait(timeout=15)
                controller.stdout.close()
                for child in self.browser.children.values():
                    child.wait(timeout=15)

    @unittest.skipUnless(os.name == "nt" and os.environ.get("CHAOXING_INACTIVE_BROWSER_TEST") == "1",
                         "Inactive visible Chrome acceptance needs a Windows desktop; enable explicitly")
    def test_real_inactive_authentication_window_and_automatic_background(self):
        import ctypes
        from ctypes import wintypes
        try:
            node,exe = self.browser.node(),self.browser.browser_path()
        except ValueError as error:
            self.skipTest(str(error))
        user = ctypes.WinDLL("user32",use_last_error=True)
        user.GetForegroundWindow.restype = wintypes.HWND
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        foreground_pids = []
        stop = threading.Event()
        def watch_foreground():
            while not stop.wait(.01):
                pid = wintypes.DWORD()
                user.GetWindowThreadProcessId(user.GetForegroundWindow(),ctypes.byref(pid))
                foreground_pids.append(pid.value)
        watcher = threading.Thread(target=watch_foreground,daemon=True)
        watcher.start()
        controller = subprocess.Popen([node,str(ROOT / "tests/fixtures/chaoxing-background.cjs"),
            str(self.browser.package()),exe,str(self.data / "unrelated-profile")],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW)
        responses = queue.Queue()
        def reader():
            for line in controller.stdout: responses.put(line)
        threading.Thread(target=reader,daemon=True).start()
        def request(**args):
            controller.stdin.write(json.dumps(args) + "\n");controller.stdin.flush()
            response = json.loads(responses.get(timeout=30))
            self.assertTrue(response["ok"],response)
            return response["result"]
        real_bridge = self.browser._bridge
        def routed_bridge(value):
            if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
            return real_bridge(value)
        generation = self.browser.account_generation()
        try:
            with patch.object(self.browser,"_bridge",side_effect=routed_bridge):
                self.browser._open(generation,"background")
                request(op="seed")
                request(op="expire")
                request(op="empty_owned_pages")  # Stale UID alone must not bypass the provider challenge.
                self.assertTrue(self.browser.account_status()["page_recovery_required"])
                state = self.browser._mode_state()
                state["generations"][generation].update(mode="visible",purpose="authentication")
                self.browser._save_modes(state)
                result = self.browser.login("student")
                self.assertTrue(result["opened"],result)
                self.assertTrue(result["window_verified"],result)
                self.assertTrue(result["authentication_page_ready"],result)
                self.assertEqual(result["browser_mode"],"visible")
                pid = self.browser._browser_pid(self.browser._endpoint(generation))
                self.assertNotIn(pid,foreground_pids)
                self.assertTrue(self.browser.account_status()["human_input_required"])
                self.assertFalse(self.browser.maintain_background()["changed"])
                request(op="resolve_challenge_inactive")  # No window activation.
                self.assertTrue(self.browser.account_status()["authenticated_page_ready"])
                service.background_tick(SimpleNamespace(lock=threading.RLock(),browser=self.browser))
                self.assertTrue(self.browser._process_exited(pid))
                self.assertEqual(self.browser.account_status()["browser_mode"],"background")
                self.assertEqual(self.browser.account_generation(),generation)
                self.assertTrue(request(op="evidence")["session_storage_restored"])
                self.assertTrue(request(op="unrelated")["preserved"])
                self.assertNotIn(pid,foreground_pids)
        finally:
            try: request(op="finish")
            finally:
                stop.set();watcher.join(1)
                controller.stdin.close()
                controller.wait(timeout=15)
                controller.stdout.close()
                for child in self.browser.children.values():
                    child.wait(timeout=15)

    @unittest.skipUnless(os.environ.get("CHAOXING_VISIBLE_BROWSER_TEST") == "1",
                         "Visible Chromium test needs explicitly authorized display or a supported non-activating GUI path; set CHAOXING_VISIBLE_BROWSER_TEST=1 there")
    def test_real_visible_login_headless_shared_reads_restart_expiry_and_logout(self):
        if os.name != "nt" and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            self.skipTest("Temporary visible-login acceptance requires a display")
        try:
            node,exe = self.browser.node(),self.browser.browser_path()
        except ValueError as error:
            self.skipTest(str(error))
        controller = subprocess.Popen([node,str(ROOT / "tests/fixtures/chaoxing-background.cjs"),
            str(self.browser.package()),exe,str(self.data / "unrelated-profile")],
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        responses = queue.Queue()
        def reader():
            for line in controller.stdout: responses.put(line)
        threading.Thread(target=reader,daemon=True).start()
        def request(**args):
            controller.stdin.write(json.dumps(args) + "\n");controller.stdin.flush()
            response = json.loads(responses.get(timeout=30))
            self.assertTrue(response["ok"],response)
            return response["result"]
        real_bridge = self.browser._bridge
        def routed_bridge(value):
            if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
            return real_bridge(value)
        try:
            with patch.object(self.browser,"_bridge",side_effect=routed_bridge):
                self.browser.login("student")
                request(op="seed")
                self.assertFalse(request(op="evidence")["headless"])
                request(op="challenge")
                verification = self.browser.account_status()
                self.assertTrue(verification["human_input_required"])
                self.assertEqual(verification["login_state"],"login_required")
                self.browser.maintain_background()
                self.assertFalse(request(op="evidence")["headless"])
                request(op="resolve_challenge")
                resolved = self.browser.account_status()
                self.assertEqual(resolved["login_state"],"session_present",resolved)
                original = self.browser.account_generation()
                # Invoke the exact service monitor tick: no model/user mode tool.
                service.background_tick(SimpleNamespace(lock=threading.RLock(),browser=self.browser))
                evidence = request(op="evidence")
                self.assertTrue(evidence["headless"])
                self.assertTrue(evidence["session_storage_restored"])
                self.assertTrue(evidence["unrelated_preserved"])
                self.assertEqual(self.browser.login("teacher")["browser_mode"],"background")
                self.assertTrue(request(op="evidence")["headless"])
                request(op="update_storage")
                teacher = self.browser.call("teacher","browse",{"url":"https://i.chaoxing.com/base?t=course","view":"courses"})
                self.assertTrue(request(op="evidence")["session_storage_updated"])
                student = self.browser.call("student","browse",{"view":"courses"})
                self.assertEqual(teacher["session"],student["session"])
                assignment = self.browser.call("student","browse",{
                    "url":"https://mooc1.chaoxing.com/mycourse/studentcourse","view":"assignments"})
                self.assertIn("Fixture assignment",assignment["frames"][0]["text"])
                request(op="close")
                self.browser._wait_closed(original)
                # Simulate service restart too: children/process state is not required.
                restored = module.Browser(self.data)
                real_restored_bridge = restored._bridge
                def restored_bridge(value):
                    if value["operation"] == "restore_session": request(op="attach",endpoint=value["endpoint"])
                    return real_restored_bridge(value)
                with patch.object(restored,"_bridge",side_effect=restored_bridge):
                    recovered = restored.call("teacher","inspect",{})
                    self.assertEqual(recovered["session"],student["session"])
                    self.assertTrue(request(op="evidence")["headless"])
                    request(op="expire")
                    with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                        restored.call("student","browse",{"view":"courses"})
                    self.assertEqual(restored.account_status()["login_state"],"login_required")
                    restored.account_action("student","logout","real-background-logout")
                    self.assertNotEqual(restored.account_generation(),original)
                    with self.assertRaisesRegex(ValueError,"LOGIN_REQUIRED"):
                        restored.endpoint("teacher")
                final = request(op="unrelated")
                self.assertTrue(final["preserved"])
                self.assertEqual(final["writes"],0)
        finally:
            try: request(op="finish")
            finally:
                controller.stdin.close()
                controller.wait(timeout=15)
                controller.stdout.close()
                for child in self.browser.children.values():
                    child.wait(timeout=15)
