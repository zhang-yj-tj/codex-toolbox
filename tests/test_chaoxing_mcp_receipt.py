"""Real MCP stdio + isolated loopback companion; no live account or platform."""
from http.server import BaseHTTPRequestHandler,HTTPServer
from pathlib import Path
from threading import Thread
import json,subprocess,sys,tempfile,unittest

from test_chaoxing_background import module,service

CLI=Path(__file__).resolve().parents[1]/"plugins/chaoxing-toolbox/main.py"


def wire_receipt(size=20):
    def counted(keys, names):
        return {**dict.fromkeys(keys.split(),0), **dict.fromkeys(names.split(),size)}
    page=dict(layout='ROW_MARKUP',cardinality='UNAVAILABLE',position='LAST',active='ABSENT',
        row_signals=counted('hidden header empty_label loading blank student_shape status_only unmatched '
                            'table_rows list_rows role_rows indicators native_calls bound_links ambiguous conflicts blocked limited',
                            'student_shape list_rows native_calls indicators'),
        precheck=counted('pending graded unknown review view other scope grid limit missing multiple element concealed caption container parsed excluded',
                         'unknown view caption'),
        unresolved_state=counted('submitted finished not_submitted returned pending_alias compact_pending compact_graded '
             'missing_cell hidden_cell blank_cell other_cell sixth elsewhere several ten_cells score_widget view_return',
             'finished sixth ten_cells score_widget view_return'),
        row_keys=counted('data bound answer person answer_pair person_pair row_echo duplicate conflict both_unique',
                         'data bound answer row_echo'))
    probe=dict(stage='ROSTER_PAGE_SCOPE',roster_cause='NO_NATIVE_ROWS',page_shape=page,
        get_allowed=1,document=1,http_class=2,html=1,closed=1,cookie_header=1,policy_seen=1,
        scripts=16,styles=8,excluded=1,security=0,errors=0,blocked=2,internal='private')
    return service.client_error(module.RosterPageRefusal(probe))


class McpRosterReceipt(unittest.TestCase):
    def test_stdio_rejection_preserves_only_the_closed_service_report(self):
        wire=wire_receipt()
        self.assertGreater(len(wire),500)
        self.assertTrue(wire.endswith('blocked=0 limited=0'))
        normal='z'*900
        roster=dict(view='review_roster_readonly',roster_only=True,roster_page=5,
                    page_id='synthetic',assignment_list_id='a'*64,assignment_id='b'*64,
                    assignment_title='unit',course_name='course',class_name='class')
        errors=[wire,wire_receipt(11),normal,wire+' hidden=x',wire.replace('duplicate:0','duplicate:100'),
                wire.replace('answer:20','answer:99'),wire.replace('data:20','data:20,data:1'),
                wire.replace('blocked=0','blocked=0 unknown=0'),wire.replace('cookie_header=1','cookie_header=secret'),
                wire.replace('active=ABSENT','active=ABSENT\nprivate'),wire.replace('view:20','view:1'),
                wire[:500],wire,wire,wire]
        calls=[]
        class Fixture(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def respond(self,status,body):
                data=json.dumps(body).encode('utf8')
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            def do_GET(self):
                self.respond(200,dict(service='chaoxing-browser',instance='fixture',account_scope='shared',background_browser=True,
                     automatic_background=True,page_resources=True,source_images=True,native_teacher_review=True,
                     quiet_browser=True,empty_page_recovery=True,official_site_families=['chaoxing.com','xuexitong.com'],
                     native_review_roster_only=True,native_review_roster_readonly=True,teacher_assignment_navigation=True))
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                i=len(calls)
                calls.append((data['role'],data['operation']))
                obj={'ok':False,'error':errors[i]}
                if i==len(errors)-2:obj['ok']=True
                self.respond(403 if i==len(errors)-1 else 400,obj)
        with tempfile.TemporaryDirectory() as folder,HTTPServer(('127.0.0.1',0),Fixture) as peer:
            home=Path(folder);runtime=home/'run/chaoxing-browser/runtime.json';runtime.parent.mkdir(parents=True)
            runtime.write_text(json.dumps(dict(service='chaoxing-browser',instance='fixture',token='fixture-only',port=peer.server_port)))
            server=Thread(target=peer.serve_forever,daemon=True)
            server.start()
            try:
                lines=[dict(jsonrpc='2.0',id=1,method='initialize',params={'protocolVersion':'2025-11-25'})]
                for i in range(len(errors)):
                    params={'name':'browse','arguments':roster}
                    if i==len(errors)-3:params={'name':'inspect_page','arguments':{'page_id':'dummy'}}
                    lines.append(dict(jsonrpc='2.0',id=i+2,method='tools/call',params=params))
                out=subprocess.run([sys.executable,'-B',str(CLI),'--home',str(home),'--role','teacher','--stdio'],
                    input=''.join(json.dumps(r)+'\n' for r in lines),capture_output=True,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),encoding='utf8',timeout=16)
            finally:
                peer.shutdown();server.join(2)
        self.assertEqual(out.returncode,0)
        self.assertNotIn('fixture-only',out.stdout+out.stderr)
        answers=[json.loads(v) for v in out.stdout.splitlines()]
        self.assertEqual([x['id'] for x in answers],list(range(1,len(lines)+1)))
        notes=[v['result']['content'][0]['text'] for v in answers[1:]]
        self.assertTrue(all(v['result']['isError'] for v in answers[1:]))
        self.assertEqual(notes[0],wire)
        self.assertEqual(notes[1],wire_receipt(11))
        self.assertIn('finished:11',notes[1])
        self.assertGreater(len(notes[1]),500)
        self.assertTrue(notes[1].endswith('blocked=0 limited=0'))
        self.assertEqual(notes[2],normal[:500])
        for message in notes[3:]:
            self.assertLessEqual(len(message),500)
            self.assertNotIn('private',message)
            self.assertNotIn('secret',message)
        self.assertEqual(len(calls),len(errors))
        self.assertEqual(calls[0],('teacher','browse'))
        self.assertEqual(calls[-3],('teacher','inspect'))


if __name__=='__main__':unittest.main()
