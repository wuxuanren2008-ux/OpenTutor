"""Integration checks, using only synthetic content and a local HTTP server."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import config
import antigravity
import connections
import os
import store
import studio
import subscription
import server
from test_classroom import serve

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Install Playwright and Chromium for the UI suite")
class ProductUITests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ,OPEN_TUTOR_PROVIDER=''))
        connections.clear()
        self.addCleanup(connections.clear)
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for target,key,value in [
            (store,'DB_PATH',str(self.root/'qa.db')),
            (config,'CONFIG_PATH',str(self.root/'settings.json')),
            (subscription,'limits',lambda *a,**kw:{'logged_in':False,'windows':[],'note':'test'}),
        ]:
            self.enterContext(patch.object(target,key,value))
        store.init()
        studio.init()
        self.base=self.enterContext(serve(server.Handler))
        pw=self.enterContext(sync_playwright())
        self.browser=pw.chromium.launch(headless=True)
        self.addCleanup(self.browser.close)
        self.page=self.browser.new_context(viewport={'width':1340,'height':850},locale='zh-CN').new_page()
        self.page.set_default_timeout(7500)
        self.errors=[]
        self.page.on('pageerror',lambda e:self.errors.append(str(e)[:140]))
        self.page.on('console',lambda m:self.errors.append(m.text[:160]) if m.type=='error' else None)

    def test_experiment_catalogue_and_every_control_panel(self):
        page=self.page
        page.goto(self.base+'/#labs',wait_until='networkidle')
        self.assertEqual(page.locator('.lab-tile').count(),81)
        results=page.evaluate("""async()=>{
            let root=document.createElement('div')
            root.style.width='934px'
            document.getElementById('app').replaceChildren(root)
            const step=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
            const rows=[]
            for(const lab of Grind.labs){
                const dispose=Grind.mountLab(root,lab.name,false)
                await step()
                const range=root.querySelector('input[type=range]')
                if(range){
                    const {set}=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')
                    set.call(range,range.value===range.max?range.min:range.max)
                    range.dispatchEvent(new Event('input',{bubbles:true}))
                    await step()
                }
                rows.push([lab.name,lab.group,root.innerText.length,root.querySelectorAll('button,input,select').length,root.clientHeight])
                dispose()
            }
            return rows
        }""")
        self.assertEqual(len(set(r[0] for r in results)),81)
        self.assertEqual(len(set(r[1] for r in results)),13)
        self.assertEqual([r[0] for r in results if r[2]<10 or not r[3] or r[4]<100],[])
        self.assertEqual(self.errors,[])

    def test_offline_export_has_interaction_and_no_private_data(self):
        page=self.page
        doc=studio.demo('bubble')
        doc['title']='Sort </script><div id="no-inject">untrusted content</div>'
        doc.update({'sources':[{'id':'hidden-source-id','name':'hidden-filename.pdf','page':1,'unit':'页'}],
                    'notes':['hidden-note'], 'provider':'sample'})
        key=studio.save(doc)
        page.goto(self.base+'/#lesson/'+key,wait_until='networkidle')
        page.click('#ask')
        page.fill('#ask-input','hidden-draft')
        page.click('#close-side')
        page.click('#share')
        page.wait_for_selector('#share-go:enabled')
        page.select_option('#share-voice','')
        with page.expect_download(timeout=12000) as dl:
            page.click('#share-go')
        dest=self.root/'课堂.html'
        dl.value.save_as(dest)
        raw=dest.read_text(encoding='utf8')
        for value in ['hidden-source-id','hidden-filename.pdf','hidden-draft','hidden-note',key]:
            self.assertNotIn(value,raw)
        requests=[]
        page.goto('about:blank')
        page.context.set_offline(True)
        page.on('request',lambda r:requests.append(r.url[:45]) if r.url.startswith('http') else None)
        page.goto(dest.as_uri())
        page.wait_for_selector('#play')
        self.assertEqual(page.locator('#no-inject').count(),0)
        self.assertTrue(page.locator('#ask').is_hidden())
        page.click('#show-lab')
        page.wait_for_selector('#experiment .dt2-lab')
        page.click('#check')
        page.click('[data-answer="1"]')
        page.wait_for_selector('.feedback.correct')
        page.click('#after-quiz')
        self.assertEqual(page.locator('.chapter.current').get_attribute('data-section'),'1')
        self.assertEqual(requests,[])
        self.assertEqual(self.errors,[])


    def test_first_run_login_cancel_and_authorize(self):
        page=self.page
        clicks=[]
        errors=[]
        page.on('response',lambda r:errors.append(r.status) if r.status>=400 else None)
        model='gemini-4-carbon-medium'
        windows={'windows':[{'left':75,'minutes':300,'reset':0}],'note':'OK',
                 'logged_in':True,'checked':4102444800, 'model':model}
        logged={'logged_in':False}
        def browser(exe,task):
            self.assertEqual(exe,'mock-agy')
            clicks.append(True)
            logged['logged_in']=True
            return True
        with patch.object(antigravity,'locate',return_value='mock-agy') as locate, \
             patch.object(antigravity,'status',side_effect=lambda:dict(logged)), \
             patch.object(antigravity,'models',return_value=[{'id':model,'name':'Gemini Carbon (Medium)'}]), \
             patch.object(antigravity,'limits',return_value=windows) as limits, \
             patch.object(connections,'_browser_login',side_effect=browser), \
             patch.object(subscription,'status') as codex:
            page.goto(self.base,wait_until='networkidle')
            self.assertIn('连接 AI',page.inner_text('#generate'))
            page.fill('#topic','An example about arithmetic means')
            page.set_input_files('#choose',{'name':'example.txt','mimeType':'text/plain','buffer':b'One simple example.'})
            page.fill('[data-range="0"]','1')
            page.click('#generate')
            page.click('#select-antigravity')
            page.wait_for_selector('#check-login')
            locate.assert_not_called()
            codex.assert_not_called()
            limits.assert_not_called()
            page.click('#check-login')
            page.wait_for_selector('#login')
            self.assertEqual(clicks,[])
            page.click('#login')
            page.wait_for_selector('#authorize')
            self.assertEqual(clicks,[True])
            self.assertEqual(config.get_config()['provider'],'offline')
            page.click('#cancel-login')
            page.wait_for_selector('#check-login')
            limits.assert_not_called()
            page.click('#check-login')
            page.wait_for_selector('#ag-model')
            self.assertEqual(page.input_value('#ag-model'),model)
            page.reload(wait_until='networkidle')
            page.wait_for_selector('#authorize')
            self.assertEqual(page.input_value('#ag-model'),model)
            self.assertEqual(page.get_attribute('#select-antigravity','aria-pressed'),'true')
            page.click('#authorize')
            page.wait_for_selector('#rail-quota .limit')
            self.assertEqual(page.input_value('#topic'),'An example about arithmetic means')
            self.assertEqual(page.input_value('[data-range="0"]'),'1')
            self.assertNotIn(b'An example about arithmetic means',Path(store.DB_PATH).read_bytes())
            self.assertNotIn('arithmetic means',page.evaluate('JSON.stringify(sessionStorage)'))
            self.assertEqual(config.get_config()['provider'],'antigravity')
            other=page.context.new_page()
            other.set_default_timeout(6500)
            other.goto(self.base,wait_until='networkidle')
            other.fill('#topic','Synthetic cross-tab example')
            self.assertIn('生成课堂',other.inner_text('#generate'))
            page.click('#engine')
            page.click('#disconnect')
            page.click('#affirm')
            page.wait_for_selector('#generate')
            self.assertEqual(config.get_config()['provider'],'offline')
            limits.reset_mock()
            with patch.object(antigravity,'_run') as invoke:
                other.click('#generate')
                other.wait_for_selector('#alerts .alert')
                self.assertIn('模型设置已变更',other.inner_text('#alerts .alert'))
                invoke.assert_not_called()
            other.close()
            page.reload(wait_until='networkidle')
            limits.assert_not_called()
            codex.assert_not_called()
            self.assertEqual(errors,[])
            self.assertEqual(self.errors,[])
