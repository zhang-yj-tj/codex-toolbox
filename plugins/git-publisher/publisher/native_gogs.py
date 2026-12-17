"""Fixed Gogs native HTTP/CSRF transport; no browser or external plugin dependency."""
from html.parser import HTMLParser
import base64,http.cookiejar,re,urllib.request,urllib.parse,urllib.error
from .legacy import ORIGIN,USERNAME
REPO='/zhang-yj/codex-toolbox'

class Page(HTMLParser):
    def __init__(self,text):
        super().__init__(convert_charrefs=True)
        self.csrf = None
        self.links = []
        self.status = None
        self.raw = []
        self._raw_depth = 0
        self._raw_text = []
        self.title='';self._title_tag=None;self.edits={}
        self.feed(text)

    def handle_starttag(self,tag,attributes):
        attrs = dict(attributes)
        if attrs.get('id')=='issue-title':self._title_tag=tag
        if attrs.get('id')=='save-edit-title':self.edits['title']=attrs.get('data-update-url')
        if 'edit-content-zone' in attrs.get('class','').split() and 'content' not in self.edits:
            self.edits['content']=attrs.get('data-update-url')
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
        if tag==self._title_tag:self._title_tag=None
        if tag == "div" and self._raw_depth:
            self._raw_depth -= 1
            if not self._raw_depth:
                self.raw.append("".join(self._raw_text))

    def handle_data(self,data):
        if self._title_tag:self.title+=data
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

    def read_issue(self,number):
        page,url = self.request(REPO + "/issues/" + str(int(number)))
        if not page.raw or page.status not in {"open","closed"}:
            raise ValueError('Issue content/status unavailable; no login was cleared')
        return {"number":int(number),"url":url,"html_url":url,"state":page.status,"title":page.title.strip(),"body":page.raw[0],"comments":page.raw[1:]}

    def list_issues(self,state='open'):
        if state not in ('open','closed','all'):raise ValueError('Use Issue state open/closed/all')
        rows=[];visited=set()
        for selected in ('open','closed') if state=='all' else (state,):
            for index in range(1,101):
                page,_=self.request(REPO+'/issues?'+urllib.parse.urlencode({'state':selected,'page':index}))
                numbers={int(m[1]) for link in page.links if (m:=re.fullmatch(re.escape(REPO)+r'/issues/(\d+)',urllib.parse.urlsplit(link).path))}
                fresh=numbers-visited
                if not fresh:break
                for number in sorted(fresh):
                    visited.add(number);item=self.read_issue(number)
                    if state=='all' or item['state']==state:rows.append(item)
            else:raise ValueError('Issue pagination exceeded limit; inventory is incomplete')
        return rows

    def status(self,number,report_id):
        current=self.read_issue(number)
        marker = "PLUGIN-FEEDBACK-ID: " + report_id
        if not current['body'].startswith(marker + "\n"):
            raise ValueError("Issue does not match this problem report")
        return current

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

    def reopen(self,record):
        number=int(record['issue']['number']);path=REPO+'/issues/'+str(number)
        page,_=self.request(path)
        if not page.raw or not page.raw[0].startswith('PLUGIN-FEEDBACK-ID: '+record['id']+'\n'):
            raise ValueError('Issue identity changed')
        if page.status=='open':return self.status(number,record['id'])
        if page.status!='closed' or not page.csrf:raise ValueError('Gogs reopen form is unavailable')
        self.request(path+'/comments',{'_csrf':page.csrf,'content':'','status':'reopen'})
        current=self.status(number,record['id'])
        if current['state']!='open':raise ValueError('Issue reopen readback did not match')
        return current

    def close(self,record):
        page,_ = self.request(REPO + "/issues/" + str(record["issue"]["number"]))
        if page.status != "open" or not page.csrf or not page.raw or not page.raw[0].startswith("PLUGIN-FEEDBACK-ID: " + record["id"] + "\n"):
            raise ValueError("Issue changed or close form is unavailable")
        if page.raw[0].rstrip()!=record['body'].rstrip() or page.title.strip()!=record['title']:
            raise ValueError('ISSUE_CHANGED: retest the current report before closing')
        marker = "PLUGIN-FEEDBACK-CLOSE: " + record["close_digest"]
        content = "" if any(marker in text for text in page.raw[1:]) else marker + "\n\n" + record["close_body"]
        self.request(REPO + "/issues/" + str(record["issue"]["number"]) + "/comments",
                     {"_csrf":page.csrf,"content":content,"status":"close"})

    def update(self,record):
        number=int(record['issue']['number']);path=REPO+'/issues/'+str(number);page,_=self.request(path)
        if not page.csrf or not page.raw or not page.raw[0].startswith('PLUGIN-FEEDBACK-ID: '+record['id']+'\n'):raise ValueError('Issue identity changed')
        from .state import digest
        if page.raw[0]!=record['body'] and record.get('expected_body_hash')!=digest(page.raw[0]):raise ValueError('ISSUE_BODY_CHANGED: refresh the existing report before editing')
        if page.raw[0]!=record['body']:
            if page.edits.get('content')!=path+'/content':raise ValueError('Native content-edit route unavailable')
            self.request(path+'/content',{'_csrf':page.csrf,'content':record['body'],'context':REPO})
        if page.title.strip()!=record['title']:
            if page.edits.get('title')!=path+'/title':raise ValueError('Native title-edit route unavailable')
            self.request(path+'/title',{'_csrf':page.csrf,'title':record['title']})
        current=self.status(number,record['id'])
        if current['body']!=record['body'] or current['title']!=record['title']:raise ValueError('Issue edit readback did not match')
        return current

    def append(self,record):
        path=REPO+'/issues/'+str(int(record['issue']['number']));page,_=self.request(path)
        if not page.csrf or not page.raw or not page.raw[0].startswith('PLUGIN-FEEDBACK-ID: '+record['id']+'\n'):raise ValueError('Issue identity changed')
        marker='PLUGIN-FEEDBACK-UPDATE: '+record['update_digest']
        if not any(marker in value for value in page.raw[1:]):self.request(path+'/comments',{'_csrf':page.csrf,'content':marker+'\n\n'+record['update_body']})
        current=self.status(record['issue']['number'],record['id'])
        if not any(marker in value for value in current['comments']):raise ValueError('Issue supplement readback did not match')
        return current

