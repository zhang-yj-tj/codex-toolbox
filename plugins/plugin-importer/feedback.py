"""Human-confirmed problem-report Issues, with durable local drafts and reconciliation."""
from contextlib import contextmanager
from html.parser import HTMLParser
import base64
import hashlib
import http.cookiejar
import json
import os
from pathlib import Path
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ORIGIN = "https://git.home.zhangyjfile.top:8088"
REPO = "/toolbox/codex-toolbox"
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


@contextmanager
def lock(home):
    home.mkdir(parents=True,exist_ok=True)
    with (home / ".feedback.lock").open("a+b",buffering=0) as stream:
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
            except OSError:
                if time.monotonic() >= deadline:
                    raise ValueError("Another feedback operation is running") from None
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

    def draft(self,data,catalog):
        if catalog.get("marketplace_source") != SOURCE or catalog.get("marketplace") != "codex-toolbox":
            raise ValueError("Use the configured self-hosted marketplace catalog")
        if not isinstance(data,dict) or len(encode(data)) > 128*1024:
            raise ValueError("Invalid or oversized problem report")
        required = {"plugin_id","plugin_version","signature","summary","steps","expected","actual"}
        if set(data) - (required | {"environment","error","occurrence"}) or required - set(data):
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
        data = sanitize(data)
        identity = {k:data.get(k,"1") for k in ["plugin_id","plugin_version","signature","occurrence"]}
        report_id = digest(identity)[:32]
        title = "[plugin-feedback:" + report_id + "] " + data["plugin_id"] + ": " + data["summary"].replace("\n"," ")[:100]
        body = "PLUGIN-FEEDBACK-ID: " + report_id + "\n\n# 插件问题报告\n\n" + "\n\n".join(
            "## " + name + "\n\n" + ("\n".join("- " + x for x in value) if isinstance(value,list) else encode(value) if isinstance(value,dict) else str(value)) for name,value in data.items())
        record = {"id":report_id,"source":SOURCE,"plugin_id":data["plugin_id"],"plugin_version":data["plugin_version"],
                  "title":title,"body":body,"state":"draft"}
        record["submit_digest"] = submission_digest(record)
        with lock(self.home):
            if self.path(report_id).exists():
                previous = self.load(report_id)
                if previous["state"] == "draft" and previous["submit_digest"] != record["submit_digest"]:
                    self.save(record)
                    return {"revised":True,**record}
                return {"duplicate":True,**previous}
            self.save(record)
        return record

    def list(self):
        with lock(self.home):
            return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.home.glob("*.json"))]

    def check(self,catalog):
        if catalog.get("marketplace_source") != SOURCE:
            raise ValueError("Check against the fixed Gogs catalog")
        versions = {p["id"]:p["version"] for p in catalog["plugins"]}
        return [{"id":r["id"],"plugin_id":r["plugin_id"],"reported_version":r["plugin_version"],
                 "current_version":versions.get(r["plugin_id"]),"state":r["state"],"issue":r.get("issue"),
                 "version_changed":versions.get(r["plugin_id"]) not in {None,r["plugin_version"]},
                 "needs_actual_validation":True,"close_requires_human_confirmation":True}
                for r in self.list() if r["state"] != "closed"]

    def reconcile_record(self,record):
        issue = self.remote.status(record["issue"]["number"],record["id"]) if record.get("issue") else self.remote.find(record["id"])
        if issue:
            record["issue"] = {k:issue[k] for k in ["number","url","state"]}
            record["state"] = "closed" if issue["state"] == "closed" else "close_prepared" if record["state"] == "close_prepared" else "open"
            self.save(record)
        return record

    def sync(self,report_id):
        with lock(self.home):
            return self.reconcile_record(self.load(report_id))

    def submit(self,report_id,confirmation):
        with lock(self.home):
            record = self.load(report_id)
            if confirmation != record["submit_digest"] or confirmation != submission_digest(record):
                raise ValueError("Show the complete report and obtain user approval for its submit_digest")
            if record["state"] != "draft":
                return self.reconcile_record(record)
            existing = self.remote.find(report_id)
            if existing:
                return self.reconcile_record(record)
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
        if not isinstance(evidence,dict) or set(evidence) - {"resolution","validation","fix_commit","fixed_version"} or not all(isinstance(evidence.get(k),str) and evidence[k].strip() for k in ["resolution","validation"]):
            raise ValueError("Closing requires a resolution and actual validation evidence")
        evidence = sanitize(evidence)
        with lock(self.home):
            record = self.load(report_id)
            if not record.get("issue") or record["state"] not in {"open","close_prepared"}:
                raise ValueError("Reconcile to an open recorded Issue before preparing closure")
            record["close_body"] = "# 修复验证\n\n" + "\n\n".join("## " + k + "\n\n" + str(v) for k,v in evidence.items())
            record["close_digest"] = closure_digest(record)
            record["state"] = "close_prepared"
            self.save(record)
            return record

    def close(self,report_id,confirmation):
        with lock(self.home):
            record = self.load(report_id)
            if confirmation != record.get("close_digest") or not confirmation or confirmation != closure_digest(record):
                raise ValueError("Show the fix/validation and obtain user approval for close_digest")
            if record["state"] != "close_prepared":
                return self.reconcile_record(record)
            status = self.remote.status(record["issue"]["number"],report_id)
            if status["state"] == "closed":
                return self.reconcile_record(record)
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
