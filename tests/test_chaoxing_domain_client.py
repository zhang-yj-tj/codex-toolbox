"""The client must not silently send Xuexitong reads to a legacy companion."""
from pathlib import Path
import importlib.util
import io
import json
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('cx_domain_client',ROOT/'plugins/chaoxing-toolbox/main.py')
client=importlib.util.module_from_spec(spec);spec.loader.exec_module(client)


class OfficialSiteClientTests(unittest.TestCase):
    def test_legacy_or_unexpected_site_support_never_dispatches_business(self):
        for families in (None, [], ['chaoxing.com'], ['xuexitong.com'], ['chaoxing.com','other.invalid']):
            with self.subTest(families=families), tempfile.TemporaryDirectory() as folder:
                home=Path(folder);runtime=home/'run/chaoxing-browser/runtime.json'
                runtime.parent.mkdir(parents=True)
                runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
                health={'service':'chaoxing-browser','instance':'fixture','account_scope':'shared',
                    'background_browser':True,'automatic_background':True,'page_resources':True,
                    'source_images':True,'native_teacher_review':True,'quiet_browser':True,'empty_page_recovery':True}
                if families is not None:health['official_site_families']=families
                with patch.object(client.urllib.request,'build_opener') as build:
                    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
                    with self.assertRaisesRegex(ValueError,'both official Chaoxing/Xuexitong site families'):
                        client.dispatch(home,'student','list_courses',{})
                    build.return_value.open.assert_called_once()

    def test_teacher_roster_only_never_falls_back_to_implicit_preview(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder)
            receipt=home/'run/chaoxing-browser/runtime.json'
            receipt.parent.mkdir(parents=True)
            receipt.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
            health=dict(service='chaoxing-browser',instance='fixture',account_scope='shared',
                background_browser=True,automatic_background=True,page_resources=True,source_images=True,
                native_teacher_review=True,quiet_browser=True,empty_page_recovery=True,
                official_site_families=['chaoxing.com','xuexitong.com'],native_review_roster_readonly=True)
            request={'view':'review_roster_readonly','roster_page':2,'roster_only':True}
            for role,change in [('teacher',{}),('teacher',{'roster_only':False}),('teacher',{'roster_only':1}),
                                ('teacher',{'read_only_row':'a'*64}),('teacher',{'view':'review_native_grade'}),('student',{})]:
                with self.subTest(role=role,change=change),patch.object(client.urllib.request,'build_opener') as build:
                    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
                    with self.assertRaises(ValueError):
                        client.dispatch(home,role,'browse',{**request,**change})
                    self.assertLessEqual(build.return_value.open.call_count,1)
                health['native_review_roster_only']=True
            with patch.object(client.urllib.request,'build_opener') as build:
                build.return_value.open.side_effect=[io.BytesIO(json.dumps(health).encode()),io.BytesIO(b'{"result":{"ok":true}}')]
                self.assertEqual(client.dispatch(home,'teacher','browse',request),{'ok':True})
                self.assertEqual(json.loads(build.return_value.open.call_args.args[0].data)['arguments'],request)
                self.assertEqual(build.return_value.open.call_count,2)

    def test_supported_companion_receives_unmodified_read_url(self):
        with tempfile.TemporaryDirectory() as folder:
            home=Path(folder);runtime=home/'run/chaoxing-browser/runtime.json'
            runtime.parent.mkdir(parents=True)
            runtime.write_text(json.dumps({'service':'chaoxing-browser','port':1234,'instance':'fixture','token':'synthetic'}))
            health={'service':'chaoxing-browser','instance':'fixture','account_scope':'shared',
                'background_browser':True,'automatic_background':True,'page_resources':True,
                'source_images':True,'native_teacher_review':True,'quiet_browser':True,'empty_page_recovery':True,
                'official_site_families':['chaoxing.com','xuexitong.com']}
            for action in ('list_courses','inspect_page','browse'):
                with self.subTest(action=action), patch.object(client.urllib.request,'build_opener') as build:
                    build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
                    with self.assertRaisesRegex(ValueError,'student portal'):
                        client.dispatch(home,'student',action,{})
                    build.return_value.open.assert_called_once()
            with patch.object(client.urllib.request,'build_opener') as build:
                build.return_value.open.return_value=io.BytesIO(json.dumps(health).encode())
                self.assertEqual(client.dispatch(home,'student','health',{}),health)
            for role,action in [('student','account_status'),('teacher','list_courses')]:
                with self.subTest(role=role,action=action), patch.object(client.urllib.request,'build_opener') as build:
                    build.return_value.open.side_effect=[io.BytesIO(json.dumps(health).encode()),io.BytesIO(b'{"result":{"read":true}}')]
                    self.assertEqual(client.dispatch(home,role,action,{}),{'read':True})
            health['student_list_navigation']=True
            with patch.object(client.urllib.request,'build_opener') as build:
                build.return_value.open.side_effect=[io.BytesIO(json.dumps(health).encode()),io.BytesIO(b'{"result":{"read":true}}')]
                self.assertEqual(client.dispatch(home,'student','browse',{'url':'https://i.xuexitong.com/base?t=course'}),{'read':True})
                body=json.loads(build.return_value.open.call_args_list[-1].args[0].data)
                self.assertEqual(body,{'role':'student','operation':'browse','arguments':{'url':'https://i.xuexitong.com/base?t=course'}})
