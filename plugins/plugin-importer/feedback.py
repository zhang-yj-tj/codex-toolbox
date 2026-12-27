"""Automatic, detailed problem-report Issues with durable drafts and verified closure."""
from contextlib import contextmanager
from html.parser import HTMLParser
import ast
import base64
import hashlib
import http.cookiejar
import json
import os
import platform
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ORIGIN = "https://git.home.zhangyjfile.top:8088"
REPO = "/zhang-yj/codex-toolbox"
SOURCE = ORIGIN + REPO + ".git"
USERNAME = "zhang-yj"


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def submission_digest(record):
    return digest({k:record[k] for k in ["id","source","plugin_id","plugin_version","title","body"]})


def closure_digest(record):
    return digest({"report":record["id"],"issue":{k:record["issue"][k] for k in ["number","url"]},"body":record["close_body"]})


def scrub(text):
    """Conservative automatic redaction; the human still reviews the full public preview."""
    text = str(text)
    text = re.sub(r"(?im)^.*(?:authorization|set-cookie|cookie|password|passwd|api[_-]?key|access[_-]?token|secret)\s*[:=].*$","[REDACTED SECRET LINE]",text)
    text = re.sub(r"(?i)\b(?:Bearer\s+\S+|(?:sk-|ghp_|github_pat_)[A-Za-z0-9_-]+)","[REDACTED TOKEN]",text)
    text = re.sub(r"(?i)\bhttps?://[^\s<>]+",lambda m:clean_url(m.group()),text)
    text = re.sub(r"(?i)\b[A-Z]:[\\/][^\s<>\"']+","[LOCAL_PATH]",text)
    text = re.sub(r"/(?:home|Users)/[^/\s]+","[USER_HOME]",text)
    text = re.sub(r"-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?-----END [^-]*PRIVATE KEY-----","[REDACTED PRIVATE KEY]",text)
    return text


def clean_url(value):
    try:
        u = urllib.parse.urlsplit(value)
        host = u.hostname or ""
        if u.port:
            host += ":" + str(u.port)
        return urllib.parse.urlunsplit((u.scheme,host,u.path,"",""))
    except ValueError:
        return "[REDACTED URL]"


def sanitize(value):
    if isinstance(value,str):
        return scrub(value)
    if isinstance(value,list):
        return [sanitize(x) for x in value]
    if isinstance(value,dict):
        return {scrub(k):("[REDACTED]" if re.search(r"(?i)password|secret|token|cookie|authorization|api.?key",k) else sanitize(v)) for k,v in value.items()}
    return value


def _credential_lookup(line):
    """Accept only a single credential lookup, without a default, comment or other statement."""
    if len(line) > 512 or not re.fullmatch(r'[A-Za-z_]\w*\s*=\s*[^#;\\]+', line, re.ASCII):
        return False
    try:
        statement, = ast.parse(line).body
    except (SyntaxError, ValueError, RecursionError):
        return False
    if not isinstance(statement, ast.Assign) or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
        return False
    value = statement.value
    if isinstance(value, ast.Call) and not value.keywords:
        method = ast.get_source_segment(line, value.func)
        if method in {'load_saved_credential', 'load_saved_password', 'load_saved_token'}:
            return not value.args
        if method not in {'os.environ.get', 'os.getenv'} or len(value.args) != 1:
            return False
        key = value.args[0]
    elif isinstance(value, ast.Subscript) and ast.get_source_segment(line, value.value) == 'os.environ':
        key = value.slice
    else:
        return False
    return (isinstance(key, ast.Constant) and isinstance(key.value, str)
            and re.fullmatch(r'[A-Z_][A-Z0-9_]{0,127}', key.value) is not None
            and re.fullmatch(r"""os\.(?:getenv\(|environ(?:\.get\(|\[))\s*["'][A-Z_][A-Z0-9_]{0,127}["']\s*[)\]]""",
                             ast.get_source_segment(line, value) or '') is not None)


def _patch_scan_copy(diff):
    """Exclude only recognized assignment delimiters in Python hunks from the secret scan."""
    lines = diff.split('\n')
    python_file = in_hunk = False
    for index, line in enumerate(lines):
        if line.startswith(('--- ', 'diff --git ')):
            python_file = in_hunk = False
        if line.startswith('+++ ') and index and lines[index-1].startswith('--- '):
            paths = (lines[index-1][4:], line[4:])
            python_file = all(path.endswith('.py') or path == '/dev/null' for path in paths)
        elif line.startswith('@@ '):
            in_hunk = True
        elif python_file and in_hunk and line.startswith((' ', '+', '-')) and '=' in line:
            code = line[1:].strip(' \t')
            if _credential_lookup(code):
                lines[index] = line.replace('=', ' ', 1)
    return '\n'.join(lines)


def patch_markdown(patch):
    """Keep a reviewed patch byte-for-byte usable. Redaction would break its hunks."""
    required = {'candidate_version', 'base_commit', 'validation', 'diff'}
    if (not isinstance(patch, dict) or set(patch) != required or
            not all(isinstance(v, str) and v.strip() for v in patch.values()) or
            not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', patch['candidate_version']) or
            not re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', patch['base_commit'])):
        raise ValueError('Supply candidate_version, base_commit, validation and a unified diff')
    diff = patch['diff']
    scan = _patch_scan_copy(diff)
    if (scrub(scan) != scan or '\x00' in diff or 'GIT binary patch' in diff or
            re.search(r'(?i)(?:\bBearer\s+|\b(?:gh[pousr]_|github_pat_)|\b(?:cookie|authorization|api[_-]?key|token|secret|password)\b[\x22\x27]?\s*[:=])', scan) or
            re.search(r'(?i)(?:[\w.-]+@[\w.-]+\.[a-z]{2,}|BEGIN [^\n]*PRIVATE KEY|(?:[a-z0-9]+_)?(?:password|passwd|token|secret|cookie)[\x22\x27]?\s*[:=])', scan)):
        raise ValueError('Sensitive or binary patch rejected. Prepare a safe source-only patch locally.')
    files = re.findall(r'(?m)^--- (\S+)\n\+\+\+ (\S+)\n@@ -\d+(?:,\d+)? \+\d+(?:,\d+)? @@', diff)
    if (not files or len(files) != len(re.findall(r'(?m)^--- .*\n\+\+\+ .*$', diff)) or
            not re.search(r'(?m)^[+-](?![+-]{2} ).+', diff)):
        raise ValueError('Include unified diff file headers, hunk ranges and the actual changed code')
    for old, new in files:
        for path, prefix in ((old, 'a/'), (new, 'b/')):
            if path == '/dev/null':
                continue
            if (not path.startswith(prefix) or '\\' in path or ':' in path or
                    any(part in ('', '.', '..', '.git', '.env') for part in path.split('/'))):
                raise ValueError('Use safe, repository-relative patch paths')
    fence = '`' * max(3, 1 + max((len(m[0]) for m in re.finditer(r'`+', diff)), default=0))
    return ('## 修复代码（仓库同步待核实）\n\n基线提交 ' + patch['base_commit'] +
            '\n\n候选版本 ' + patch['candidate_version'] + '\n\n验证记录 ' + scrub(patch['validation']) +
            '\n\n' + fence + 'diff\n' + diff.rstrip('\n') + '\n' + fence)


def atomic(path,value):
    fd,name = tempfile.mkstemp(prefix=".feedback-",dir=path.parent)
    try:
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as stream:
            stream.write(encode(value) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name,path)
    finally:
        if Path(name).exists():
            Path(name).unlink()


class FeedbackBusy(ValueError):
    result = {"state": "waiting", "retry_after_ms": 1000, "resource": "feedback", "readback_required": True}


@contextmanager
def lock(home, report_id):
    if not isinstance(report_id, str) or not re.fullmatch(r"[0-9a-f]{32}", report_id):
        raise ValueError("Invalid report ID")
    home.mkdir(parents=True,exist_ok=True)
    with (home / (report_id + ".lock")).open("a+b",buffering=0) as stream:
        deadline = time.monotonic() + 10
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream,fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                import errno
                if error.errno not in (errno.EAGAIN, errno.EACCES):
                    raise
                if time.monotonic() >= deadline:
                    raise FeedbackBusy("Another feedback operation is running") from None
                time.sleep(.1)
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(stream,fcntl.LOCK_UN)


class Page(HTMLParser):
    def __init__(self,text):
        super().__init__(convert_charrefs=True)
        self.csrf = None
        self.links = []
        self.status = None
        self.raw = []
        self._raw_depth = 0
        self._raw_text = []
        self.feed(text)

    def handle_starttag(self,tag,attributes):
        attrs = dict(attributes)
        if tag == "input" and attrs.get("name") == "_csrf":
            self.csrf = attrs.get("value")
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if attrs.get("id") == "status-button":
            self.status = {"close":"open","reopen":"closed"}.get(attrs.get("data-status-val"))
        if tag == "div":
            if self._raw_depth:
                self._raw_depth += 1
            elif "raw-content" in attrs.get("class","").split():
                self._raw_depth = 1
                self._raw_text = []

    def handle_endtag(self,tag):
        if tag == "div" and self._raw_depth:
            self._raw_depth -= 1
            if not self._raw_depth:
                self.raw.append("".join(self._raw_text))

    def handle_data(self,data):
        if self._raw_depth:
            self._raw_text.append(data)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*unused):
        return None


class Gogs:
    """Use the actual Gogs 0.14.4 native Issue forms with Basic auth and CSRF."""
    def __init__(self,password):
        self.authorization = "Basic " + base64.b64encode((USERNAME + ":" + password).encode()).decode()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),NoRedirect())

    def request(self,path,fields=None):
        # Paths are constructed internally. Never follow a redirect carrying credentials.
        if not path.startswith(REPO + "/") or "\\" in path or ".." in path.split("/"):
            raise ValueError("Invalid fixed-repository web path")
        headers = {"Authorization":self.authorization,"Referer":ORIGIN + path.split("?")[0]}
        data = urllib.parse.urlencode(fields).encode() if fields is not None else None
        req = urllib.request.Request(ORIGIN + path,data=data,headers=headers)
        try:
            with self.opener.open(req,timeout=30) as response:
                body = response.read(8*1024*1024 + 1)
                if len(body) > 8*1024*1024:
                    raise ValueError("Gogs page exceeds size limit")
                return Page(body.decode("utf-8")),response.geturl()
        except urllib.error.HTTPError as exc:
            location = exc.headers.get("Location","")
            if exc.code in {301,302,303} and fields is not None:
                target = urllib.parse.urljoin(ORIGIN + path,location)
                if target.startswith(ORIGIN + REPO + "/issues/"):
                    return None,target
            raise ValueError("Gogs page/form rejected or authentication expired; no automatic retry") from None
        except OSError:
            raise ValueError("Gogs response unavailable; reconcile before retrying") from None

    def status(self,number,report_id):
        page,url = self.request(REPO + "/issues/" + str(int(number)))
        marker = "PLUGIN-FEEDBACK-ID: " + report_id
        if not page.raw or not page.raw[0].startswith(marker + "\n"):
            raise ValueError("Issue does not match this problem report")
        if page.status not in {"open","closed"}:
            raise ValueError("Issue status is not recognized; inspect it manually, never infer a close")
        return {"number":int(number),"url":url,"state":page.status,"comments":page.raw[1:]}

    def find(self,report_id):
        # Both states, paginated. Search by exact marker, not a guessed numeric Issue ID.
        visited = set()
        for state in ["open","closed"]:
            for index in range(1,101):
                page,_ = self.request(REPO + "/issues?" + urllib.parse.urlencode({"state":state,"page":index}))
                numbers = set()
                for href in page.links:
                    match = re.fullmatch(re.escape(REPO) + r"/issues/(\d+)",urllib.parse.urlsplit(href).path)
                    if match:
                        numbers.add(int(match[1]))
                fresh = numbers - visited
                if not fresh:
                    break
                for number in sorted(fresh):
                    visited.add(number)
                    detail,_ = self.request(REPO + "/issues/" + str(number))
                    if detail.raw and detail.raw[0].startswith("PLUGIN-FEEDBACK-ID: " + report_id + "\n"):
                        return self.status(number,report_id)
            else:
                raise ValueError("Issue listing exceeded scan limit; cannot establish absence safely")
        return None

    def create(self,record):
        path = REPO + "/issues/new"
        page,_ = self.request(path)
        if not page.csrf:
            raise ValueError("Gogs new-issue form is unavailable")
        self.request(path,{"_csrf":page.csrf,"title":record["title"],"content":record["body"]})

    def close(self,record):
        page,_ = self.request(REPO + "/issues/" + str(record["issue"]["number"]))
        if page.status != "open" or not page.csrf or not page.raw or not page.raw[0].startswith("PLUGIN-FEEDBACK-ID: " + record["id"] + "\n"):
            raise ValueError("Issue changed or close form is unavailable")
        marker = "PLUGIN-FEEDBACK-CLOSE: " + record["close_digest"]
        content = "" if any(marker in text for text in page.raw[1:]) else marker + "\n\n" + record["close_body"]
        self.request(REPO + "/issues/" + str(record["issue"]["number"]) + "/comments",
                     {"_csrf":page.csrf,"content":content,"status":"close"})


class Feedback:
    def __init__(self,home,remote=None):
        self.home = Path(home)
        self.remote = remote

    def path(self,report_id):
        if not re.fullmatch(r"[0-9a-f]{32}",report_id):
            raise ValueError("Invalid report ID")
        return self.home / (report_id + ".json")

    def load(self,report_id):
        return json.loads(self.path(report_id).read_text(encoding="utf-8"))

    def save(self,record):
        atomic(self.path(record["id"]),record)

    def invalidate_close(self,record):
        for key in ('close_body','close_digest','verification','close_comments_digest'):
            record.pop(key,None)

    def reopen_record(self,record):
        self.invalidate_close(record);self.save(record)
        try:self.remote.reopen(record)
        except Exception:
            record['state']='update_unknown';self.save(record)
        result=self.reconcile_record(record)
        if result.get('issue',{}).get('state')!='open':
            result['state']='update_unknown';self.save(result)
        return result

    def draft(self,data,catalog):
        if catalog.get("marketplace_source") != SOURCE or catalog.get("marketplace") != "codex-toolbox":
            raise ValueError("Use the configured self-hosted marketplace catalog")
        if not isinstance(data,dict) or len(encode(data)) > 128*1024:
            raise ValueError("Invalid or oversized problem report")
        required = {"plugin_id","plugin_version","signature","summary","steps","expected","actual"}
        if set(data) - (required | {"environment","error","occurrence","reproduction","impact","frequency","root_cause","fix_plan","workaround","verification","limitations","patch"}) or required - set(data):
            raise ValueError("Supply the documented report fields only")
        plugins = {p["id"] for p in catalog["plugins"]}
        if data["plugin_id"] not in plugins or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*",data["plugin_id"]):
            raise ValueError("Only plugins from this marketplace can be reported")
        if not re.fullmatch(r"\d+\.\d+\.\d+",data["plugin_version"]):
            raise ValueError("Supply the actual affected plugin version")
        if any(not isinstance(data[k],str) or not data[k].strip() for k in required - {"steps"}):
            raise ValueError("Report text fields must be non-empty strings")
        if not isinstance(data["steps"],list) or not data["steps"] or any(not isinstance(x,str) for x in data["steps"]):
            raise ValueError("Provide reproduction steps as a non-empty string list")
        patch = patch_markdown(data["patch"]) if "patch" in data else None
        data = sanitize({k:v for k,v in data.items() if k != "patch"})
        data.setdefault('environment',{'os':os.name,'python':platform.python_version(),'plugin_version':data['plugin_version']})
        data.setdefault('reproduction',{'reproduced':False,'status':'Not yet independently reproduced; steps above are observations until actually replayed'})
        data.setdefault('root_cause','Unconfirmed: distinguish hypotheses from causes established by actual tests')
        data.setdefault('fix_plan','Investigate the exact failing path, preserve existing behavior and replay the original reproduction before claiming a fix')
        data.setdefault('limitations','Do not attach credentials, original databases, cookies, personal records or unsanitized logs')
        identity = {k:data.get(k,"1") for k in ["plugin_id","plugin_version","signature","occurrence"]}
        report_id = digest(identity)[:32]
        title = "[plugin-feedback:" + report_id + "] " + data["plugin_id"] + ": " + data["summary"].replace("\n"," ")[:100]
        body = "PLUGIN-FEEDBACK-ID: " + report_id + "\n\n# 插件问题报告\n\n" + "\n\n".join(
            "## " + name + "\n\n" + ("\n".join("- " + x for x in value) if isinstance(value,list) else encode(value) if isinstance(value,dict) else str(value)) for name,value in data.items())
        if patch:
            body += "\n\n" + patch
        record = {"id":report_id,"source":SOURCE,"plugin_id":data["plugin_id"],"plugin_version":data["plugin_version"],
                  "title":title,"body":body,"state":"draft"}
        record["submit_digest"] = submission_digest(record)
        with lock(self.home, report_id):
            if self.path(report_id).exists():
                previous = self.load(report_id)
                if previous["state"] == "draft" and previous["submit_digest"] != record["submit_digest"]:
                    self.save(record)
                    return {"revised":True,**record}
                if patch and patch not in previous['body'] and patch != previous.get('update_body'):
                    previous['patch_draft'] = {'state': 'not_submitted', 'body': patch}
                    self.invalidate_close(previous)
                    self.save(previous)
                return {"duplicate":True,**previous}
            self.save(record)
        return record

    def list(self):
        # atomic() replaces each file as a complete receipt.
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.home.glob("*.json"))]

    def check(self,catalog):
        if catalog.get("marketplace_source") != SOURCE:
            raise ValueError("Check against the fixed Gogs catalog")
        versions = {p["id"]:p["version"] for p in catalog["plugins"]}
        return [{"id":r["id"],"plugin_id":r["plugin_id"],"reported_version":r["plugin_version"],
                 "current_version":versions.get(r["plugin_id"]),"state":r["state"],"issue":r.get("issue"),
                 "version_changed":versions.get(r["plugin_id"]) not in {None,r["plugin_version"]},
                 "needs_actual_validation":True,"close_requires_human_confirmation":False}
                for r in self.list() if r["state"] != "closed"]

    def reconcile_record(self,record):
        issue = self.remote.status(record["issue"]["number"],record["id"]) if record.get("issue") else self.remote.find(record["id"])
        if issue:
            record["issue"] = {k:issue[k] for k in ["number","url","state"]}
            record["state"] = "closed" if issue["state"] == "closed" else "close_prepared" if record["state"] == "close_prepared" else "open"
            pending=record.get('pending_update')
            if pending:
                if pending['kind'] == 'edit':
                    matched = issue.get('body') == pending['body'] and issue.get('title') == pending['title']
                else:
                    expected = record.get('patch_draft', {}).get('body')
                    matched = any(pending['marker'] in text and
                                  (expected != record.get('update_body') or expected is None or
                                   expected in text.replace('\r\n', '\n'))
                                  for text in issue.get('comments', []))
                if matched and issue['state']=='open':
                    if pending['kind']=='edit':record.update(body=pending['body'],title=pending['title'],submit_digest=pending['submit_digest'])
                    if pending['kind']=='append' and record.get('patch_draft',{}).get('body') == record.get('update_body'):
                        record.pop('patch_draft',None)
                    record.pop('pending_update',None)
                else:record['state']='update_unknown'
            self.save(record)
        return record

    def sync(self,report_id):
        with lock(self.home, report_id):
            return self.reconcile_record(self.load(report_id))

    def submit(self,report_id,confirmation=None):
        with lock(self.home, report_id):
            record = self.load(report_id)
            if record['submit_digest']!=submission_digest(record) or confirmation is not None and confirmation!=record['submit_digest']:
                raise ValueError('Report content digest changed; regenerate the sanitized report, do not bypass integrity')
            if record["state"] != "draft":
                current=self.reconcile_record(record)
                return self.reopen_record(current) if current.get('issue',{}).get('state')=='closed' else current
            existing = self.remote.find(report_id)
            if existing:
                current=self.reconcile_record(record)
                return self.reopen_record(current) if existing['state']=='closed' else current
            record["state"] = "submitting"
            self.save(record)
            try:
                self.remote.create(record)
            except Exception:
                record["state"] = "submit_unknown"
                self.save(record)
            try:
                result = self.reconcile_record(record)
            except Exception:
                record["state"] = "submit_unknown"
                self.save(record)
                return record
            if result["state"] == "submitting":
                result["state"] = "submit_unknown"
                self.save(result)
            return result

    def prepare_close(self,report_id,evidence):
        if not isinstance(evidence,dict) or set(evidence) - {"resolution","validation","fix_commit","fixed_version","root_cause","changes","regressions","limitations","verification"} or not all(isinstance(evidence.get(k),str) and evidence[k].strip() for k in ["resolution","validation"]):
            raise ValueError("Closing requires a resolution and actual validation evidence")
        verification=evidence.get('verification')
        if not isinstance(verification,dict) or verification.get('passed') is not True or any(not isinstance(verification.get(k),str) or not verification[k].strip() for k in ('original_reproduction','after_fix','method')):raise ValueError('FIX_NOT_VERIFIED: record original reproduction, actual post-fix observation and test method; supplement the open Issue instead of closing')
        evidence = sanitize(evidence)
        with lock(self.home, report_id):
            record = self.load(report_id)
            if record.get("patch_draft"):
                raise ValueError("PATCH_PENDING: reconcile the existing patch draft before closing")
            if not record.get("issue") or record["state"] not in {"open","close_prepared"}:
                raise ValueError("Reconcile to an open recorded Issue before preparing closure")
            record["close_body"] = "# 修复验证\n\n" + "\n\n".join("## " + k + "\n\n" + str(v) for k,v in evidence.items())
            record["close_digest"] = closure_digest(record)
            record['verification']=evidence['verification']
            record["state"] = "close_prepared"
            self.save(record)
            return record

    def close(self,report_id,confirmation=None):
        with lock(self.home, report_id):
            record = self.load(report_id)
            if record['state']=='closed':return self.reconcile_record(record)
            if not record.get('close_body'):raise ValueError('Prepare actual fix evidence before automatic closure')
            if record.get('close_digest')!=closure_digest(record) or confirmation is not None and confirmation!=record['close_digest']:raise ValueError('Fix-evidence digest changed; prepare verified closure again')
            verification=record.get('verification')
            if not isinstance(verification,dict) or verification.get('passed') is not True or any(not verification.get(k) for k in ('original_reproduction','after_fix','method')):raise ValueError('FIX_NOT_VERIFIED: keep the Issue open')
            if record["state"] != "close_prepared":
                return self.reconcile_record(record)
            status = self.remote.status(record["issue"]["number"],report_id)
            if status["state"] == "closed":
                return self.reconcile_record(record)
            if 'body' in status and status['body'].rstrip()!=record['body'].rstrip():raise ValueError('ISSUE_CHANGED: refresh and actually retest the current report before closing')
            record["state"] = "closing"
            self.save(record)
            try:
                self.remote.close(record)
            except Exception:
                record["state"] = "close_unknown"
                self.save(record)
            try:
                status = self.remote.status(record["issue"]["number"],report_id)
                if status["state"] == "closed":
                    return self.reconcile_record(record)
            except Exception:
                pass
            record["state"] = "close_unknown"
            self.save(record)
            return record

    def update(self,report_id,data):
        if not isinstance(data,dict) or set(data)-{'title','sections','append','patch'} or not data or len(encode(data))>128*1024:raise ValueError('Use title, detailed sections or append for a report update')
        patch = 'patch' in data
        if patch:
            if set(data) != {'patch'}:
                raise ValueError('Send the repair patch by itself')
            data = {'append': patch_markdown(data['patch'])}
        else:
            data = sanitize(data)
        with lock(self.home, report_id):
            record=self.load(report_id)
            self.invalidate_close(record)
            if patch:
                # Retain a complete sanitized patch even if authentication fails on the first read.
                if record.get('patch_draft', {}).get('body') != data['append']:
                    record['patch_draft'] = {'body': data['append'], 'state': 'not_submitted'}
                self.save(record)
            if record.get('pending_update'):
                self.save(record)
                if getattr(self.remote,'ensures_open',False):
                    pending=record['pending_update']
                    try:
                        if pending['kind']=='append':self.remote.append(record)
                        else:self.remote.update({**record,'body':pending['body'],'title':pending['title']})
                    except Exception:pass
                else:
                    try:self.remote.reopen(record)
                    except Exception:pass
                return self.reconcile_record(record)
            if not record.get('issue'):raise ValueError('Submit/reconcile the existing report before updating')
            remote=self.remote.status(record['issue']['number'],report_id)
            if data.get('append'):
                if set(data)!={'append'} or not isinstance(data['append'],str):raise ValueError('append must be one sanitized text field')
                record.update(update_body=data['append'],update_digest=digest({'report':report_id,'append':data['append']}))
                record['pending_update']={'kind':'append','marker':'PLUGIN-FEEDBACK-UPDATE: '+record['update_digest']}
                if patch:
                    record['patch_draft']['state'] = 'submission_unknown'
                action=self.remote.append
            else:
                body=remote.get('body',record['body']);record['expected_body_hash']=digest(body)
                sections=data.get('sections',{})
                if not isinstance(sections,dict) or any(not re.fullmatch('[a-z][a-z_]{0,40}',name) for name in sections):raise ValueError('Use named structured report sections')
                for name,value in sections.items():
                    replacement='## '+name+'\n\n'+(value if isinstance(value,str) else encode(value))+'\n\n'
                    pattern=r'(?ms)^## '+re.escape(name)+r'\n\n.*?(?=^## |\Z)'
                    body=re.sub(pattern,lambda unused:replacement,body) if re.search(pattern,body) else body.rstrip()+'\n\n'+replacement
                title=data.get('title',remote.get('title',record['title']))
                if not isinstance(title,str) or not title.strip():raise ValueError('Nonempty title required')
                pending={**record,'body':body.rstrip(),'title':title}
                record['pending_update']={'kind':'edit','body':pending['body'],'title':title,'submit_digest':submission_digest(pending)}
                action=lambda value:self.remote.update({**value,'body':pending['body'],'title':title})
            record['state']='updating';self.save(record)
            try:action(record)
            except Exception:record['state']='update_unknown';self.save(record)
            if not getattr(self.remote,'ensures_open',False):
                try:self.remote.reopen(record)
                except Exception:record['state']='update_unknown';self.save(record)
            try:return self.reconcile_record(record)
            except Exception:record['state']='update_unknown';self.save(record);return record
