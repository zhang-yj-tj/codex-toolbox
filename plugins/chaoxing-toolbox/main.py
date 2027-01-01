"""Canonical Chaoxing plugin entry point and two role-specific MCP servers."""
from pathlib import Path
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

VERSION = "0.4.202"
VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}


def default_home():
    if os.environ.get("TOOLBOX_HOME"):
        return Path(os.environ["TOOLBOX_HOME"]).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))) / "CodexToolbox"
    return Path.home() / ".local/share/codex-toolbox"


PLAYER_TOOLS = {
    "play_video": "Request native playback on a bound student chapter video and read back its state. After a timeout, use video_status.",
    "pause_video": "Pause a bound student chapter video through its native media element and read back its state.",
    "video_status": "Read a bound student chapter video's current native playback state.",
    "video_alternate_line": "Select a visible native line in the bound player's error dialog. Returns redacted media network evidence only when attributable. Use inspect_page again after switching or an unknown outcome.",
}
PLAYER_IDS = {
    "page_id": {"type":"string", "pattern":"^[a-zA-Z0-9_-]{8,128}$"},
    "resource_id": {"type":"string", "pattern":"^[a-f0-9]{64}$"},
}
PLAYER_LINE = {"type":"string", "enum":["公网1", "公网2"], "default":"公网2"}


def call(home, role, operation, arguments):
    try:
        runtime = json.loads((home / "run/chaoxing-browser/runtime.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Companion not started. Use manage-toolbox to prepare chaoxing-toolbox and start chaoxing-browser.") from None
    if runtime.get("service") != "chaoxing-browser" or type(runtime.get("port")) is not int or not 1 <= runtime["port"] <= 65535:
        raise ValueError("Invalid companion runtime receipt")
    headers = {"Authorization":"Bearer " + runtime["token"], "Content-Type":"application/json"}
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    def request(path, body=None):
        req = urllib.request.Request(f"http://127.0.0.1:{runtime['port']}" + path,headers=headers,
            data=json.dumps(body).encode() if body is not None else None)
        try:
            direct_read = path=="/call" and operation in ("account_status","list_pages","inspect","browse","screenshot","read_resource","download_resource")
            with opener.open(req,timeout=145 if direct_read else 100) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            try:
                reply = json.load(exc)
                error = reply.get("error", "Request rejected")
            except (ValueError, AttributeError):
                error = "Request rejected"
                reply = {}
            if (path=="/call" and exc.code==400 and role=="teacher" and operation=="browse"
                    and arguments.get("view")=="review_roster_readonly" and arguments.get("roster_only") is True
                    and "read_only_row" not in arguments and set(reply)=={"ok","error"} and reply["ok"] is False
                    and _roster_shape(error)):
                raise _RosterShapeError(error) from None
            if isinstance(error,str) and error.startswith("ASSIGNMENT_TARGET_MISMATCH: stage=ROSTER_PAGE_SCOPE ") and len(error)>500:
                error = "ASSIGNMENT_TARGET_MISMATCH: invalid or unsupported roster receipt"
            raise ValueError(error) from None
        except urllib.error.URLError:
            raise ValueError("Companion unreachable; a timed-out mutation must be reconciled, never automatically repeated") from None
    health = request("/health")
    if health.get("instance") != runtime.get("instance") or health.get("service") != "chaoxing-browser":
        raise ValueError("Companion identity mismatch")
    if operation=="open_login_window" and health.get("local_login_window") is not True:
        raise ValueError("The local login window requires the current Windows companion and an interactive desktop")
    if health.get("account_scope") != "shared":
        raise ValueError("Update chaoxing-browser to 0.2.0+ and restart it; this MCP requires a shared account session")
    if health.get("background_browser") is not True:
        raise ValueError("Update chaoxing-browser to 0.3.0+ and restart it; this MCP requires background browser support")
    if health.get("automatic_background") is not True:
        raise ValueError("Update chaoxing-browser to 0.3.1+ and restart it; this MCP requires automatic return to background after authentication")
    if health.get("page_resources") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.0+ and restart it; this MCP requires bound pages and resource reads")
    if health.get("source_images") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.1+ and restart it; this MCP requires complete source-image reads")
    if health.get("native_teacher_review") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.2+ and restart it; this MCP requires native teacher review actions and bound grading policy")
    if health.get("quiet_browser") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.3+ and restart it; this MCP requires quiet browser process startup and no explicit window activation during recovery")
    if health.get("empty_page_recovery") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.4+ and restart it; this MCP requires shared background page recovery")
    if health.get("official_site_families") != ["chaoxing.com", "xuexitong.com"]:
        raise ValueError("Update chaoxing-browser to 0.4.6+ and restart it; this MCP requires both official Chaoxing/Xuexitong site families")
    if operation == "health":
        return health
    if operation in PLAYER_TOOLS and (role != "student" or health.get("student_chapter_player_binding") is not True):
        raise ValueError("Student chapter playback requires a companion with student_chapter_player_binding")
    if operation == "video_alternate_line" and (health.get("student_chapter_alternate_line") is not True
            or health.get("student_chapter_media_network") is not True):
        raise ValueError("The native line with media network diagnostics requires an updated companion")
    if role == "student" and operation in {"browse","inspect"} and health.get("student_list_navigation") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.7+ and restart it for student portal, assignment and chapter navigation")
    if operation in {"download_resource", "download_status"} and (role != "student" or health.get("student_resource_download") is not True or health.get("student_resource_request_binding") is not True):
        raise ValueError("Student local download requires chaoxing-browser 0.4.191+ with student_resource_request_binding")
    if role == "teacher" and operation == "browse" and arguments.get("view") == "taught_courses" and health.get("teacher_course_navigation") is not True:
        raise ValueError("Update chaoxing-browser to 0.4.8+ and restart it for the native teaching tab")
    if role == "teacher" and operation == "browse" and ("assignment_list_id" in arguments or arguments.get("view")=="assignment_page") and health.get("teacher_assignment_navigation") is not True:
        raise ValueError("Update and restart chaoxing-browser for bound teacher assignment navigation")
    if operation == "browse" and "assignment_menu_read" in arguments and health.get("assignment_menu_read") is not True:
        raise ValueError("Update and restart chaoxing-browser before reading a controlled assignment list")
    if operation == "browse" and "assignment_menu_replay" in arguments and health.get("assignment_menu_replay") is not True:
        raise ValueError("Update and restart chaoxing-browser before using the offline menu replica")
    if operation == "browse" and "assignment_menu_probe" in arguments and health.get("assignment_menu_evidence") is not True:
        raise ValueError("Update and restart chaoxing-browser before observing a bound teacher menu")
    if operation == "browse" and "course_shell_only" in arguments and health.get("bound_course_shell") is not True:
        raise ValueError("Update and restart chaoxing-browser before reading the teacher course shell")
    if operation == "browse" and "course_link_digest" in arguments and health.get("bound_course_diagnostic") is not True:
        raise ValueError("Update and restart chaoxing-browser for a portal-bound course diagnostic")
    if operation == "browse" and "new_page" in arguments and health.get("independent_course_page") is not True:
        raise ValueError("Update and restart chaoxing-browser before requesting an independent course page")
    if operation == "browse" and arguments.get("new_page") is True and "/mooc2-ans/mycourse/tch?" in str(arguments.get("url")) and health.get("native_teacher_course_page") is not True:
        raise ValueError("Update and restart chaoxing-browser for the observed native teacher course URL")
    if operation == "browse" and arguments.get("new_page") is True and "/base?" in str(arguments.get("url")) and health.get("independent_teacher_portal") is not True:
        raise ValueError("Update and restart chaoxing-browser for independent teacher course portals")
    if operation == "browse" and arguments.get("view") == "review_readonly" and health.get("native_review_readonly") is not True:
        raise ValueError("Update and restart chaoxing-browser for isolated read-only review evidence")
    if operation == "browse" and arguments.get("view") == "assignment_class_filter" and health.get("native_assignment_class_filter") is not True:
        raise ValueError("Update and restart chaoxing-browser for the bound native teacher class filter")
    if operation=='browse' and arguments.get('view')=='review_native_grade' and health.get('native_review_grade') is not True:
        raise ValueError("Update and restart chaoxing-browser for provider-bound teacher grading")
    if operation=="browse" and "roster_only" in arguments:
        if role!="teacher" or arguments.get("view")!="review_roster_readonly" or arguments["roster_only"] is not True or "read_only_row" in arguments:
            raise ValueError("List-only browsing requires the teacher roster without a selected row")
        if health.get("native_review_roster_only") is not True:
            raise ValueError("Update the companion before listing a roster without opening an answer")
    if operation == "browse" and arguments.get("view") in ("review_roster_readonly","review_native_answer","review_native_grade") and health.get("native_review_roster_readonly") is not True:
        raise ValueError("Update and restart chaoxing-browser for native review rosters")
    if operation == "browse" and arguments.get("view") == "review_class_option_readonly" and health.get("native_review_class_option_readonly") is not True:
        raise ValueError("Update and restart chaoxing-browser for the isolated class option")
    if operation == "browse" and arguments.get("view") == "review_class_readonly" and health.get("native_review_class_readonly") is not True:
        raise ValueError("Update and restart chaoxing-browser for isolated class selection")
    if operation == "browse" and arguments.get("view") == "review_dynamic_readonly" and health.get("native_review_dynamic_readonly") is not True:
        raise ValueError("Update and restart chaoxing-browser for an isolated dynamic review read")
    if operation=="retire_answer_snapshots" and (role!="teacher" or health.get("answer_snapshot_retirement") is not True):
        raise ValueError("Teacher snapshot retirement unavailable; update the companion")
    if operation=="audit_answer_snapshots" and (role!="teacher" or health.get("answer_snapshot_audit") is not True):
        raise ValueError("Teacher browser snapshot audit unavailable; update the companion")
    return request("/call",{"role":role,"operation":operation,"arguments":arguments})["result"]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *unused):
        raise ValueError("Companion redirects are refused")


def schema(properties=None, required=None):
    return {"type":"object","properties":properties or {},"required":required or [],"additionalProperties":False}


STRING = {"type":"string"}


def tools(role):
    def tool(name, description, properties=None, required=None, readonly=False, *, destructive=None):
        return {"name":name,"description":description,"inputSchema":schema(properties,required),
                "annotations":{"readOnlyHint":readonly,"destructiveHint":not readonly if destructive is None else destructive,
                               "idempotentHint":name in {"operation_status","execute_plan","inspect_page","health","logout","relogin","login","account_status","set_browser_mode"},
                               "openWorldHint":name != "health"}}
    result = [
        tool("health","Check companion health; does not start or install services.",readonly=True),
        tool("login","Explicit interactive login: reuse a valid shared session in the background, or open the required authentication window. The system browser may activate on launch. Log in once for both roles; never request passwords or cookies in chat."),
        tool("open_login_window","Open the local Windows Chaoxing account editor. Teacher and student share one account. Enter credentials only there, never in tools or chat. Saving and forgetting require a local choice. Existing valid sessions take precedence. Verification and agreement require the user on the official site."),
        tool("account_status","Read shared login state and account generation used by all Chaoxing components.",readonly=True),
        tool("set_browser_mode","Switch the SAME account between background headless and visible login modes. Does not logout. Reuse request_id on retry; after login normally choose background.",
             {"mode":{"type":"string","enum":["background","visible"]},"request_id":STRING,
              "purpose":{"type":"string","enum":["authentication","manual"],"description":"Visible windows require explicit interactive authentication or manual navigation/debugging; never use visible mode for ordinary reads. The system browser may activate on launch."}},["mode","request_id"]),
        tool("logout","Only on the user's explicit logout request: disconnect the shared account for both roles and invalidate old plans. Reuse request_id on retry.",
             {"request_id":STRING},["request_id"]),
        tool("relogin","Only on the user's explicit account-switch/relogin request: disconnect both roles and open a clean shared login window. Reuse request_id on retry.",
             {"request_id":STRING},["request_id"]),
        tool("list_courses","Read role courses using the native Chaoxing course page; recover a missing background tab when the shared session is present."),
        *([tool("retire_answer_snapshots","Release only explicitly listed read-only answer-preview pairs from this task after an audit. Verify the same background account and fixed inert DOM. Never resubmit an uncertain closure.",
            {"account_generation":{"type":"string","pattern":"^[a-f0-9]{32}$"},
             "pairs":{"type":"array","minItems":1,"maxItems":256,"uniqueItems":True,
                      "items":schema({"page_id":{"type":"string","pattern":"^[A-F0-9]{32}$"},
                                      "snapshot_id":{"type":"string","pattern":"^[a-f0-9]{64}$"}},["page_id","snapshot_id"])}},
            ["account_generation","pairs"],readonly=False)] if role=="teacher" else []),
        *([tool("audit_answer_snapshots","Count exact static answer snapshot targets in the current background generation. Metadata only. No page content, navigation or closure.",
            {"account_generation":{"type":"string","pattern":"^[a-f0-9]{32}$"},
             "pairs":{"type":"array","minItems":1,"maxItems":256,"uniqueItems":True,
                      "items":schema({"page_id":{"type":"string","pattern":"^[A-F0-9]{32}$"},
                                      "snapshot_id":{"type":"string","pattern":"^[a-f0-9]{64}$"}},["page_id","snapshot_id"])}},
            ["account_generation","pairs"],readonly=True)] if role=="teacher" else []),
        tool("list_pages","List owned Chaoxing pages with stable page_id values; does not focus, close or navigate tabs.",readonly=True),
        tool("browse","Open a recognized read-page URL or click a native course section. Returns chapters, homework, links and material text.",
             {"page_id":STRING,"url":STRING,
              **({"course_link_digest":{"type":"string","pattern":"^[a-f0-9]{64}$","description":"Background redirect evidence only. With new_page=true and the source teacher portal page_id, pass SHA-256 of the exact visible course anchor href (absolute UTF-8), omitting url. Default behavior blocks the destination."},
                  "assignment_menu_read":{"type":"boolean","enum":[True],"description":"Teacher only, requires assignment_menu_replay=true. Read the exact provider-generated assignment list once when all document controls, identity fields and the native iframe are verified. No scripting or writes in the retained list. Read back course_shell.page_id and course_shell.assignment_list."},
                  "assignment_menu_replay":{"type":"boolean","enum":[True],"description":"Teacher only, also requires assignment_menu_probe=true. One native click on an offline, anonymous sandbox copy of the menu using inert shell structure and accepted same-origin scripts. Requests stay blocked. Returns fixed navigation evidence only."},
                  "assignment_menu_probe":{"type":"boolean","enum":[True],"description":"Teacher only, with course_shell_only=true and bound portal digest. Observe the assignment menu using only same-origin declared static JavaScript in a separate no-account context without executing scripts. All operational requests are blocked. Diagnostic only."},
                  "course_shell_only":{"type":"boolean","enum":[True],"description":"Teacher-only explicit shell read. With course_link_digest, source page_id and new_page=true only. Read only one HTML shell from the bound teacher card, with at most one further directly bound native teacher landing redirect, no scripts, interactions, provider tab reuse or write access. Returns fixed evidence and closes its temporary tab."}} if role=="teacher" else {}),
              "new_page":{"type":"boolean","enum":[True],"description":"Background only. Pass only new_page=true and an observed /course/isNewCourse URL, the complete native teacher /mooc2-ans/mycourse/tch URL or the teacher i-host /base?t=course&folder=0 portal. Recheck course and class before reusing the returned page_id."},
              "view":{"type":"string","enum":["chapters","assignments"] + (["taught_courses","classes","submissions","assignment_page","assignment_class_filter","review_readonly","review_dynamic_readonly","review_class_readonly","review_class_option_readonly","review_roster_readonly","review_native_answer","review_native_grade"] if role == "teacher" else [])},
              **({"assignment_list_id":{"type":"string","description":"Use assignment_list.list_id and page_id from the same teacher list read. Omit url."},
                  "page_number":{"type":"integer","minimum":1,"maximum":10000,"description":"assignment_page only. Choose a number in available_pages."},
                  "assignment_id":{"type":"string","description":"For submissions select from rows. For assignment_class_filter, review_readonly, review_dynamic_readonly, review_class_readonly, review_class_option_readonly , review_roster_readonly, review_native_answer or review_native_grade use only read_only_rows, with exact assignment_title, class_name and course_name; review_native_grade requires the pending row plus a fresh inspect, prepare and execute before any write."},
                  "correction_of":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"Teacher review_native_grade only, together with roster_filter=graded and the exact confirmed original operation ID. Binds an existing +1 correction to question 15 (5.7 to 6.7), with a separate journal claim."},
                  "roster_filter":{"type":"string","enum":["graded"],"description":"For review_roster_readonly or teacher review_native_grade with an explicit correction_of. Observe the native graded selector in a frozen background tab, verify the provider list GET and every returned graded row. The filter alone never grants grading controls."},
                  "roster_only":{"type":"boolean","enum":[True],"description":"Teacher review_roster_readonly only. Read the scoped list and pagination without opening any response. Omit read_only_row."},
                  "roster_page":{"type":"integer","minimum":1,"maximum":1000,"description":"review_roster_readonly, review_native_answer or review_native_grade. Select within pagination.declared.pages, default 1. Recheck the native page declaration and returned rows."},
                  "read_only_row":{"type":"string","pattern":"^[a-f0-9]{64}$","description":"review_roster_readonly, review_native_answer or review_native_grade. Use the exact row from the same assignment, class and account. review_native_answer and review_native_grade require visible_pending; visible_graded requires review_roster_readonly or the explicit correction_of workflow. A graded preview cannot submit."},
                  "course_name":STRING,"assignment_title":STRING,"class_name":STRING} if role == "teacher" else {})}),
        tool("inspect_page","Read a selected/current role page with text, resource IDs and a bound snapshot_id. Student chapter player IDs have playback_available=true. Use page_id from list_pages when multiple tabs exist.",{"page_id":STRING},readonly=True),
        tool("screenshot","Capture selected/current page without waiting indefinitely for fonts. Returns rendering diagnostics with the image.",{"page_id":STRING},readonly=True),
        tool("read_resource","Read original image bytes or an attachment discovered on this page/account; never substitutes a composited page crop. No caller URL, JavaScript, file overwrite or final submission.",
             {"page_id":STRING,"resource_id":STRING},["page_id","resource_id"],True),
        *([tool(name, description+" Use both IDs from the same player row in inspect_page.",
                {**PLAYER_IDS, "line":PLAYER_LINE} if name=="video_alternate_line" else PLAYER_IDS,
                list(PLAYER_IDS),readonly=name=="video_status",destructive=False)
           for name, description in PLAYER_TOOLS.items()] if role=="student" else []),
        *([tool("download_resource","Save a page-bound native student attachment or verify and save a supported clear MP4 in the service's fixed download directory. Returns a local path, byte count and SHA-256. Use inspect_page IDs; no URL, destination or overwrite.",
                {"page_id":{"type":"string","pattern":"^[a-zA-Z0-9_-]{8,128}$"},
                 "resource_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},
                 "request_id":{"type":"string","pattern":"^[a-zA-Z0-9_-]{8,128}$"}},["page_id","resource_id","request_id"],destructive=False),
            tool("download_status","Read the original download receipt without replaying a request.",
                 {"request_id":{"type":"string","pattern":"^[a-zA-Z0-9_-]{8,128}$"}},["request_id"],readonly=True)] if role=="student" else []),
        tool("execute_plan","Execute a prepared plan once. Teacher: only within an explicit requested write scope. Student final submit requires real user approval after preview.",
             {"operation_id":STRING,"confirmation":{"type":"string","enum":["user-approved-final-submission"] + (["user-approved-teacher-return","user-approved-zero-grade","user-approved-zero-grade-and-return"] if role == "teacher" else [])}},["operation_id"]),
        tool("operation_status","Read/reconcile an operation with a fresh platform readback; never clicks a submission button.",
             {"operation_id":STRING},["operation_id"]),
    ]
    context = schema({"course":STRING,"assignment":STRING,**({"student":STRING} if role == "teacher" else {})},
                     ["course","assignment"] + (["student"] if role == "teacher" else []))
    props = {"snapshot_id":STRING,"kind":{"type":"string","enum":["grade","return"] if role == "teacher" else ["draft","submit"]},
             "context":context,"action_id":STRING,"changes":{"type":"array","maxItems":200,
             "items":schema({"control_id":STRING,"value":STRING},["control_id","value"])},
             "max_score":{"type":"number","minimum":0},"rationale":STRING}
    if role=='teacher':props.update({"allow_platform_return":{"type":"boolean","description":"True only if this user explicitly authorized returning this work; never infer it from grading alone."},"allow_zero_grade":{"type":"boolean","description":"True only if this user explicitly requested submitting zero for this target; otherwise preview and obtain zero-grade authorization."}})
    result.append(tool("prepare_plan","Create a durable preview from visible IDs and native form controls. Never writes to Chaoxing. Teacher scores require rubric max_score.",
                       props,["snapshot_id","kind","context","action_id","changes"]))
    return result


class _RosterShapeError(ValueError):
    """Only the checked teacher roster HTTP refusal may cross the normal cap."""


def _roster_shape(message):
    # The 0.4.198 companion emits this *complete* bounded refusal only for
    # NO_NATIVE_ROWS. Parse the entire wire grammar, not merely its prefix.
    if type(message) is not str or not 500<len(message)<=1024:
        return False
    head,sep,body=message.partition(': ')
    if head!='ASSIGNMENT_TARGET_MISMATCH' or not sep:return False
    words=iter(body.split(' '))
    def field(key, pattern):
        value=next(words)
        if not value.startswith(key+'=') or not re.fullmatch(pattern,value[len(key)+1:]):
            raise ValueError()
        return value[len(key)+1:]
    def slots(key,names,keep_zero=False):
        word=next(words)
        if not word.startswith(key+'='):raise ValueError()
        pieces=word[len(key)+1:].split(',')
        allow='(?:0|[1-9][0-9]?)' if keep_zero else '[1-9][0-9]?'
        if not all(re.fullmatch('[a-z_]+:'+allow,v) for v in pieces):raise ValueError()
        labels=[v.split(':')[0] for v in pieces]
        if labels!=[k for k in names.split() if keep_zero or k in labels]:raise ValueError()
        values=dict(p.split(':') for p in pieces)
        return [int(values.get(k,'0')) for k in names.split()]
    try:
        field('stage','ROSTER_PAGE_SCOPE')
        for key in ('get_allowed','document','http_class','html','closed','cookie_header','policy_seen'):
            field(key,'2' if key=='http_class' else '[01]' if key=='cookie_header' else '1')
        for key in ('scripts','styles'):field(key,'(?:0|[1-9]|[1-5][0-9]|6[0-4])')
        field('excluded','(?:0|[1-9][0-9]?|1[0-5][0-9]|160)')
        for key in ('security','errors','blocked'):field(key,'(?:0|[1-9][0-9]{0,4})')
        field('cause','NO_NATIVE_ROWS')
        field('layout','ROW_MARKUP|MIXED_HINTS')
        field('cardinality','CONFLICT|UNAVAILABLE|ZERO|BELOW_WINDOW|AT_BOUNDARY|OVER_CAPACITY|ROWS_EXPECTED')
        field('position','LAST|INTERIOR')
        field('active','AMBIGUOUS|MATCH|ABSENT')
        pre=slots('precheck','pending graded unknown review view other scope grid limit missing multiple element concealed caption container parsed excluded')
        state=slots('state','submitted finished not_submitted returned pending_alias compact_pending compact_graded missing_cell hidden_cell blank_cell other_cell sixth elsewhere several ten_cells score_widget view_return')
        keys=slots('keys','data bound answer person answer_pair person_pair row_echo duplicate conflict both_unique',True)
        rows=[]
        for name in ('hidden header empty_label loading blank student_shape status_only unmatched table_rows list_rows role_rows indicators native_calls bound_links ambiguous conflicts blocked').split():
            rows.append(int(field(name,'(?:0|[1-9][0-9]?)')))
        field('limited','[01]')
        data,bound,answer,person,ap,pp,echo,dup,conflict,both=keys
        return (next(words,None) is None and sum(rows[:8])==sum(rows[8:11])<=99
                and sum(pre[:3])==sum(pre[3:6])==sum(pre[6:])==rows[5]>0
                and sum(state[:11])==sum(state[11:14])==pre[2] and max(state[15:])<=state[14]
                and 0<state[1] and max(keys)<=state[1] and bound<=data and conflict<=data
                and dup+both<=bound and max(ap,echo)<=answer<=bound and pp<=person<=bound and both<=min(ap,pp))
    except (StopIteration, ValueError):
        return False


def dispatch(home, role, name, arguments):
    definitions = {t["name"]:t["inputSchema"] for t in tools(role)}
    if name not in definitions or not isinstance(arguments,dict):
        raise ValueError("Unknown tool or invalid arguments")
    definition = definitions[name]
    if set(arguments) - set(definition["properties"]) or set(definition["required"]) - set(arguments):
        raise ValueError("Unexpected or missing tool arguments")
    if name in PLAYER_TOOLS and any(
        not isinstance(value, str) or not re.fullmatch(PLAYER_IDS[key]["pattern"], value)
        for key, value in arguments.items() if key in PLAYER_IDS
    ):
        raise ValueError("VIDEO_ARGUMENTS: use IDs from the same bound student chapter player")
    if name == "video_alternate_line" and "line" in arguments and arguments["line"] not in PLAYER_LINE["enum"]:
        raise ValueError("VIDEO_ARGUMENTS: native line accepts only 公网1 or 公网2")
    if name in {"download_resource", "download_status"} and any(
        not isinstance(value, str) or not re.fullmatch(definition["properties"][key]["pattern"], value)
        for key, value in arguments.items()
    ):
        raise ValueError("RESOURCE_DOWNLOAD_ARGUMENTS: use IDs from the same student page inspection")
    operation = {"inspect_page":"inspect","prepare_plan":"prepare","execute_plan":"execute",
                 "operation_status":"reconcile","list_courses":"browse"}.get(name,name)
    return call(home,role,operation,{"view":"courses"} if name == "list_courses" else arguments)


def serve(home, role):
    initialized = False
    reader = getattr(sys.stdin, "buffer", sys.stdin)
    writer = getattr(sys.stdout, "buffer", None)
    for line in reader:
        request = None
        try:
            if len(line) > 3 * 1024 * 1024:
                raise ValueError("MCP message limit exceeded")
            request = json.loads(line.decode("utf-8") if isinstance(line, bytes) else line)
            if not isinstance(request,dict) or request.get("jsonrpc") != "2.0" or not isinstance(request.get("method"),str):
                raise ValueError("Invalid JSON-RPC")
            method = request["method"]
            if "id" not in request:
                continue
            error, result = None, None
            if method == "initialize":
                proposed = request.get("params",{}).get("protocolVersion")
                result = {"protocolVersion":proposed if proposed in VERSIONS else "2025-11-25",
                          "capabilities":{"tools":{}},"serverInfo":{"name":"chaoxing-" + role,"version":VERSION}}
                initialized = True
            elif method == "ping":
                result = {}
            elif not initialized:
                error = {"code":-32002,"message":"Initialize first"}
            elif method == "tools/list":
                result = {"tools":tools(role)}
            elif method == "tools/call":
                try:
                    params = request.get("params",{})
                    data = dispatch(home,role,params.get("name"),params.get("arguments",{}))
                    content = [{"type":"text","text":json.dumps({k:v for k,v in data.items() if k!='data'},ensure_ascii=False)}]
                    if "data" in data and params["name"] in {"screenshot","read_resource"}:
                        if data["mimeType"].startswith("image/"):
                            content.append({"type":"image","mimeType":data["mimeType"],"data":data["data"]})
                        else:
                            content.append({"type":"resource","resource":{"uri":"chaoxing-resource://"+data["page_id"]+"/"+data["resource_id"],"mimeType":data["mimeType"],"blob":data["data"]}})
                    result = {"content":content,"isError":False}
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    message = str(exc) if type(exc) is _RosterShapeError else str(exc)[:500]
                    result = {"content":[{"type":"text","text":message}],"isError":True}
            else:
                error = {"code":-32601,"message":"Method not found"}
            response = {"jsonrpc":"2.0","id":request["id"],"error" if error else "result":error or result}
        except (ValueError, KeyError, TypeError, AttributeError):
            response = {"jsonrpc":"2.0","id":request.get("id") if isinstance(request,dict) else None,
                        "error":{"code":-32700,"message":"Invalid JSON-RPC input"}}
        encoded = json.dumps(response,ensure_ascii=False) + "\n"
        if writer is None:
            print(encoded, end="", flush=True)
        else:
            writer.write(encoded.encode("utf-8"))
            writer.flush()


def main():
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home",type=Path,default=default_home())
    parser.add_argument("--role",choices=["teacher","student"],default="teacher")
    parser.add_argument("--stdio",action="store_true")
    parser.add_argument("--request",type=Path,help="JSON file with tool name and arguments, for isolated diagnostics")
    args = parser.parse_args()
    if args.stdio:
        return serve(args.home,args.role)
    if args.request:
        body = json.loads(args.request.read_text(encoding="utf-8"))
        print(json.dumps(dispatch(args.home,args.role,body["name"],body.get("arguments",{})),ensure_ascii=False))
        return
    print(f"超星融合插件 {VERSION}（实验版，共享账号、完整源图与教师原生批阅）\n通过 Codex 的教师/学生 MCP 使用。请由工具库管理器准备并启动 chaoxing-browser。")
    print(json.dumps(call(args.home,args.role,"health",{}),ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError,KeyError) as exc:
        print(str(exc),file=sys.stderr)
        if sys.stdin.isatty():
            input("按 Enter 关闭...")
        raise SystemExit(1)
    else:
        if len(sys.argv) == 1 and sys.stdin.isatty():
            input("按 Enter 关闭...")
