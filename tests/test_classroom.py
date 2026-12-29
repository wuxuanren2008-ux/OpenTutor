"""Core regression tests use generated examples and loopback services only."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import date,timedelta
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import io
import json
from pathlib import Path
import re
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error
import zipfile

import config
import gateway
import lecturer
import materials
import model_provider
import server
import store
import studio
import subscription


class DemoAccuracyTests(unittest.TestCase):
    def test_bubble_walkthrough_and_early_stop(self):
        doc = studio.demo("bubble")
        a,b,c = lecturer.normalize(doc, 0, 3)["sections"]

        def trace(seq, key=lambda x:x):
            seq = list(seq)
            before = list(seq)
            passes = []
            for end in range(len(seq)-1,0,-1):
                comparisons = []
                for i in range(end):
                    x,y=seq[i:i+2]
                    swap=key(x)>key(y)
                    if swap:
                        seq[i],seq[i+1]=y,x
                    comparisons.append(((x,y),swap,list(seq)))
                passes.append(comparisons)
                if not any(row[1] for row in comparisons):
                    break
            self.assertEqual(seq,sorted(before,key=key))
            return passes

        first=[5,2,4,3,1]
        passes=trace(first)
        self.assertEqual([len(rows) for rows in passes],[4,3,2,1])
        self.assertEqual([sum(x[1] for x in rows) for rows in passes],[4,2,1,1])
        self.assertEqual([rows[-1][-1].index(1)+1 for rows in passes],[4,3,2,1])
        self.assertEqual(passes[1][-1][0],(4,1))
        for i,sec in enumerate([a,b]):
            shown=[json.loads(re.search(r'\[.*?\]',x)[0]) for x in sec['visual']['items']]
            start=first if not i else passes[i-1][-1][-1]
            self.assertEqual(shown,[start]+[x[-1] for x in passes[i]])
        def right(section):
            q=section["quiz"]
            return q["options"][q["answer"]]
        self.assertEqual(right(a),'第 4 格')
        self.assertIn('第四格',a['beats'][2]['say'])
        self.assertIn('1 只左移一格',a['beats'][2]['board'])
        self.assertEqual(right(b),'4与1，交换')
        test=trace(['2甲','1','2乙','3','4'],key=lambda x:int(x[0]))
        self.assertEqual(len(test),2)
        self.assertEqual([sum(x[1] for x in rows) for rows in test],[1,0])
        self.assertEqual(sum(map(len,test)),7)
        self.assertIn("零交换",right(c))
        self.assertIn('10 次',doc['recap'][1])
        self.assertIn('8 次',doc['recap'][1])
        self.assertNotIn('短板书',json.dumps(doc, ensure_ascii=False))

    def test_binary_closed_interval_and_answers(self):
        obj=lecturer.normalize(studio.demo('binary'),0,3)
        numbers=[3,6,9,12,15,18,23,27,31]
        def lookup(value):
            lo,hi=0,len(numbers)-1
            steps=[]
            while lo<=hi:
                mid=(lo+hi)//2
                steps.append(numbers[mid])
                if value==numbers[mid]:
                    return mid,steps
                if value<numbers[mid]:
                    hi=mid-1
                else:
                    lo=mid+1
            return -1,steps
        self.assertEqual(lookup(23),(6,[15,23]))
        for x in range(34):
            self.assertEqual(lookup(x)[0],numbers.index(x) if x in numbers else -1)
        a,b,c=[s["quiz"] for s in obj["sections"]]
        self.assertEqual(a["options"][a["answer"]],"、".join(map(str,numbers[4:])))
        self.assertEqual(json.loads(b["options"][b["answer"]]),[2,(2+7)//2-1])
        self.assertIn("继续比较下标6",c["options"][c["answer"]])


@contextmanager
def serve(handler):
    srv=ThreadingHTTPServer(('127.0.0.1',0),handler)
    thread=threading.Thread(target=srv.serve_forever,kwargs={'poll_interval':.03},daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%d" % srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(1)


class Isolated(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for target,k,v in (
            (store,'DB_PATH',str(self.root/'test.db')),(config,'CONFIG_PATH',str(self.root/'cfg.json')),
            (config,'_session_key',''),(config,'_session_origin',''),(materials,'_OPEN',{}),
            (store,'_MESSAGES',{}),(store,'_DOCUMENTS',{}),(store,'_REPLACED',set()),
            (studio,'_JOBS',{}),
        ):
            context=patch.object(target,k,v)
            context.start();self.addCleanup(context.stop)
        env=patch.dict(config.os.environ,OPEN_TUTOR_PROVIDER='',OPEN_TUTOR_API_BASE='',OPEN_TUTOR_API_KEY='')
        env.start();self.addCleanup(env.stop)
        self.addCleanup(studio.stop_all,4)
        store.init();studio.init()

    def test_legacy_additive_schema_and_volatile_import(self):
        base="private synthetic text"
        with store._conn() as c:
            c.execute("INSERT INTO messages(session_id,role,content,created_at) VALUES ('old','user','historic','x')")
            c.execute("INSERT INTO documents(course_id,filename,content,size,created_at) VALUES ('course','old.txt','historic',8,'x')")
        store.init();studio.init()
        store.add_message('old','user',base)
        self.assertEqual([x['content'] for x in store.get_messages('old')],['historic',base])
        current=store.add_document('course','example.txt',base)
        self.assertEqual(store.get_document(current)['content'],base)
        self.assertIn(base,store.get_course_raw_text('course'))
        self.assertEqual(len(store.list_documents('course')),2)
        store.replace_documents('course','new.txt',base)
        self.assertEqual(store.get_course_raw_text('course'),base)
        with store._conn() as c:
            self.assertEqual(c.execute('SELECT count(*) FROM messages').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT content FROM documents').fetchone()[0],'historic')
        self.assertNotIn(base.encode(),Path(store.DB_PATH).read_bytes())

    def test_lesson_has_only_generated_data_and_refs(self):
        config.save_config({"provider":"ollama"})  # Model calls below are mocked.
        text='RAW_NOT_IN_THE_COURSE_88395'
        info=materials.load('test.txt',text.encode())
        sample=studio.demo('bubble')
        for sec in sample['sections']:sec['refs']=[1]
        with patch.object(lecturer,'invoke',return_value=json.dumps(sample,ensure_ascii=False)) as invoke:
            d=lecturer.generate(dict(sources=[{'id':info['id']}],size='quick'),threading.Event(),lambda *_:None)
        self.assertIn(text,str(invoke.call_args))
        key=studio.save(d)
        self.assertEqual(studio.lesson(key)['sources'][0]['page'],1)
        self.assertNotIn(text,studio.dump(studio.lesson(key)))
        self.assertNotIn(text.encode(),Path(store.DB_PATH).read_bytes())

    def test_subscriptions_are_explicit_and_do_not_retry(self):
        cfg=config.save_config({'provider':'openai','base_url':'http://127.0.0.1:9876/v1','api_key':'fake-for-test'})
        self.assertEqual(cfg['api_key'],'fake-for-test')
        self.assertNotIn('fake-for-test',Path(config.CONFIG_PATH).read_text())
        self.assertNotIn('api_key',config.public_config())
        cfg=config.save_config({'base_url':'http://localhost:9877/v1'})
        self.assertFalse(cfg['api_key'])
        config.save_config({'provider':'offline'})
        with self.assertRaises(subscription.ModelError):
            lecturer.select_model({'provider':'openai'})
        with self.assertRaises(subscription.ModelError):
            lecturer.select_model({})
        with self.assertRaises(subscription.ModelError):
            lecturer.select_model({"provider":"codex"})
        for url in ('http://example.org/','https://u:p@example.org','https://example.org/?token=x'):
            with self.assertRaises(ValueError):
                config.save_config({'base_url':url})
        with patch.object(subscription,'_run_cli',side_effect=subscription.ModelError('订阅暂不可用')) as sub, \
                patch.object(model_provider,'_post_json') as other:
            with self.assertRaises(subscription.ModelError):
                lecturer.invoke({'provider':'codex'},[],threading.Event())
            self.assertEqual(sub.call_count,1)
            other.assert_not_called()

    def test_pptx_order_and_pdf_ranges(self):
        xml=lambda t:'<s xmlns:a="urn:a"><a:p><a:r><a:t>'+t+'</a:t></a:r></a:p></s>'
        z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as f:
            f.writestr('ppt/presentation.xml','<presentation xmlns:r="urn:r"><sldIdLst><sldId r:id="b"/><sldId r:id="a"/></sldIdLst></presentation>')
            f.writestr('ppt/_rels/presentation.xml.rels','<Relationships><Relationship Id="a" Target="slides/slide1.xml"/><Relationship Id="b" Target="slides/slide2.xml"/></Relationships>')
            for n in [1,2]:
                f.writestr('ppt/slides/slide%d.xml'%n,xml('slide%d'%n).replace('urn:a','http://schemas.openxmlformats.org/drawingml/2006/main'))
        self.assertEqual(materials.slides(z.getvalue()),['slide2','slide1'])
        self.assertEqual(materials.page_numbers('1-3，2、5至7',8),[1,2,3,5,6,7])
        for value in ['3-2','2,4,','0','1-4,11','a']:
            with self.assertRaises(materials.MaterialError):
                materials.page_numbers(value,9)

    def test_page_alignment_and_empty_sources(self):
        config.save_config({"provider":"ollama"})  # Model calls below are mocked.
        d=studio.demo('binary')
        for i,part in enumerate(d['sections'],1):
            part['refs']=[i]
        self.assertEqual(len(lecturer.normalize(d,3,3,True)['sections']),3)
        d['sections'][1]['refs']=[3]
        with self.assertRaises(subscription.ModelError):
            lecturer.normalize(d,3,3,True)
        sources=[materials.load('one.txt',b'numeric example')]
        with patch.object(lecturer,'invoke') as invoke:
            for body in [{'topic':'x','size':'pages'}, {'sources':sources*9,'size':'pages'}]:
                with self.assertRaises((ValueError,materials.MaterialError)):
                    lecturer.generate(body,threading.Event(),lambda *_:None)
            invoke.assert_not_called()
        src=materials.get(sources[0]['id'])
        src.pages=['ok example','']
        with self.assertRaises(materials.MaterialError):
            lecturer.build_input(dict(sources=sources,size='pages'),threading.Event(),lambda *_:None)
        with self.assertRaises(materials.MaterialError):
            materials.load('test.pdf',b'not a pdf file')

    def test_schedule_and_delete(self):
        item=studio.lesson("bubble")
        today=date.today()
        r=studio.answer({'id':'bubble','section':0,'choice':0})
        self.assertEqual(r['due'],(today+timedelta(days=1)).isoformat())
        r2=studio.answer({'id':'bubble','section':0,'choice':1})
        self.assertEqual(r['due'],r2['due'])
        self.assertFalse(studio.reviews()['items'][0]['ready'])
        for step, delta in enumerate((3,7,14,30,None)):
            tomorrow=date.fromisoformat(r['due'])
            class Later(date):
                @classmethod
                def today(cls):return tomorrow
            with patch.object(studio,'date',Later):
                self.assertTrue(studio.reviews()['items'][0]['ready'])
                r=studio.answer({'id':item['id'],'section':0,'choice':1,'review':True})
                self.assertEqual(r['due'],(tomorrow+timedelta(days=delta)).isoformat() if delta else None)
        self.assertEqual(studio.reviews()['items'],[])
        with self.assertRaises(ValueError):
            studio.handle_post('/delete',{'id':'bubble'})
        studio.handle_post('/delete',{'id':'bubble','confirm':True})
        self.assertEqual(studio.catalogue()['lessons'],[])

    def test_http_guard_and_local_apis(self):
        with serve(server.Handler) as base:
            client=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            def fetch(path,headers):
                req=urllib.request.Request(base+path,headers=headers)
                with client.open(req,timeout=3) as r:return r.status,r.read()
            for headers in [{'Origin':'https://example.org'},{'Host':'example.org'},{'Sec-Fetch-Site':'cross-site'}]:
                with self.assertRaises(urllib.error.HTTPError) as ctx:fetch('/api/studio',headers)
                self.assertEqual(ctx.exception.code,403)
            for path in ('/','/classic','/static/player.js','/api/studio','/api/academy'):
                self.assertEqual(fetch(path,{})[0],200)
            with self.assertRaises(urllib.error.HTTPError) as ctx:fetch('/static/../store.py',{})
            self.assertEqual(ctx.exception.code,404)
            self.assertNotIn('api_key',json.loads(fetch('/api/studio',{})[1])['config'])


    def test_image_format_orientation_and_transparency(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Pillow is not installed')
        for fmt in ('PNG','WEBP','JPEG'):
            fixture=Image.new('RGBA',(108,54),(127,20,30,0))
            params={}
            if fmt=='JPEG':
                fixture=fixture.convert('RGB')
                exif=Image.Exif()
                exif[274]=6
                params['exif']=exif
            buf=io.BytesIO()
            fixture.save(buf,fmt,**params)
            png=materials._normal_image(buf.getvalue())
            with Image.open(io.BytesIO(png)) as opened:
                self.assertEqual(opened.size,(54,108) if fmt=='JPEG' else (108,54))
                if fmt!='JPEG':
                    self.assertEqual(opened.getpixel((0,0)),(255,255,255))
                self.assertEqual(len(opened.getexif()),0)

    def test_provider_protocol_and_no_secrets_in_catalogue(self):
        calls=[]
        sample=studio.demo('binary')
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):pass
            def send(self,data):
                raw=json.dumps(data,ensure_ascii=False).encode()
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            def do_GET(self):
                self.send({'data':[{'id':'sandbox/local','free':True},{'id':'skip\nx'}]})
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                calls.append((self.path,data['model'],bool(self.headers.get('Authorization'))))
                if self.path=='/api/chat':
                    self.send({'message':{'content':json.dumps(sample)}})
                else:
                    self.send({'choices':[{'message':{'content':json.dumps(sample)}}]})
        with serve(Handler) as base, patch.object(gateway,'BASE',base+'/v1'):
            for provider in ['openai','ollama','magpie']:
                cfg=config.save_config({'provider':provider,'base_url':base+'/v1','model':'compat',
                                        'api_key':'fake-test','ollama_base_url':base,'ollama_model':'on-device',
                                        'magpie_model':'sandbox/local'})
                self.assertEqual(cfg['provider'],provider)
                result=lecturer.generate({'topic':'binary','provider':provider,'size':'quick'},
                                         threading.Event(),lambda *_:None)
                self.assertEqual(result['title'],sample['title'])
                self.assertNotIn('fake-test',studio.dump(studio.catalogue()))
        self.assertEqual(calls,[('/v1/chat/completions','compat',True),('/api/chat','on-device',False),
                                ('/v1/chat/completions','sandbox/local',False)])

    def test_ready_means_committed_and_counted(self):
        import time
        with patch.object(lecturer,'generate',return_value=studio.demo('bubble')):
            job=studio.start(dict(topic='atomic-lesson',size='quick'))['job']
            deadline=time.monotonic()+4
            while studio.job_status(job)['status']=='running' and time.monotonic()<deadline:
                time.sleep(.01)
            self.assertEqual(studio.job_status(job)['status'],'ready')
            self.assertEqual(studio.catalogue()['stats']['calls'],1)
            same=studio.start(dict(topic='atomic-lesson',size='quick'))
            self.assertEqual(same['existing'],studio.job_status(job)['result']['id'])
            self.assertEqual(studio.catalogue()['stats']['calls'],1)
