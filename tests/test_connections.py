"""Offline contract tests for consent, CLI isolation, login UI and revocation."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest.mock import Mock, patch

import antigravity as ag
import config
import connections as link
import lecturer
import model_provider
import server
import store
import studio
import subscription as sub
from test_classroom import serve

AG = 'gemini-4-carbon-medium'
AG_ROWS = [{'id':AG,'name':'Gemini Carbon (Medium)'}]
OK = {'installed':True,'logged_in':True,'note':'OK'}
WAIT = {'installed':True,'logged_in':False,'note':'Not signed in'}


def changed(stage):
    deadline = time.monotonic()+4
    while time.monotonic() < deadline:
        current=link.read()
        if current['stage']==stage:
            return current
        time.sleep(.025)
    raise AssertionError(f'Expected {stage}, observed {link.read()["stage"]}')


class LocalConnection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        for module,k,v in [(config,'CONFIG_PATH',str(self.directory/'settings.json')),
                           (config,'_session_origin',''), (config,'_session_key',''),
                           (store,'DB_PATH',str(self.directory/'lesson.db')), (studio,'_JOBS',{})]:
            self.enterContext(patch.object(module,k,v))
        self.enterContext(patch.dict(os.environ,OPEN_TUTOR_PROVIDER=''))
        store.init()
        studio.init()
        link.clear()
        self.addCleanup(link.clear)

    def mock_ag(self,logged=OK):
        self.enterContext(patch.object(ag,'locate',return_value='mock-agy.exe'))
        self.enterContext(patch.object(ag,'models',return_value=AG_ROWS))
        return self.enterContext(patch.object(ag,'status',return_value=logged))

    def check_ag(self):
        link.change('check',{'provider':'antigravity'})
        t=changed('ready')
        return {'provider':'antigravity','model':AG,'consent':True,'id':t['id']}

    def test_no_probes_or_overrides_before_consent(self):
        with patch.dict(os.environ,OPEN_TUTOR_PROVIDER='codex'), \
             patch.object(sub,'configured_model') as model, patch.object(sub,'status') as codex, \
             patch.object(ag,'status') as antigravity, patch.object(ag,'models') as models:
            for data in ({},{'provider':'codex'},{'provider':'antigravity','subscription_consent':'codex'}):
                Path(config.CONFIG_PATH).write_text(json.dumps(data))
                self.assertEqual(studio.catalogue()['config']['provider'],'offline')
                self.assertFalse(studio.handle_get('/limits',{})['logged_in'])
                for provider in config.SUBSCRIPTIONS:
                    with self.assertRaises(ValueError):
                        studio.change_settings({'provider':provider,'subscription_consent':provider,'authorized':True})
                    with self.assertRaises(sub.ModelError):
                        studio.handle_post('/start',{'topic':'test','provider':provider})
            for fn in (model,codex,antigravity,models):
                fn.assert_not_called()

    def test_ag_consent_is_explicit_single_use_and_model_bound(self):
        self.mock_ag()
        auth=self.check_ag()
        self.assertEqual(config.public_config()['provider'],'offline')
        for bad in ({'model':'--version'},{'model':'unlisted'},{'consent':False},{'id':'expired'},
                    {'provider':'codex'},{'consent':'true'}):
            with self.assertRaises(ValueError):
                link.change('authorize',{**auth,**bad})
        data=link.change('authorize',auth)
        self.assertEqual(data['antigravity_model'],AG)
        self.assertEqual(config.get_config()['provider'],'antigravity')
        self.assertNotIn(auth['id'],Path(config.CONFIG_PATH).read_text())
        self.assertNotIn('api_key',data)
        with self.assertRaises(ValueError):
            link.change('authorize',auth)
        with self.assertRaises(sub.ModelError):
            lecturer.select_model({'provider':'antigravity','revision':'invalid'})
        provider=model_provider.create_provider(config.get_config())
        studio.handle_post('/connect',{'action':'disconnect'})
        self.assertEqual(config.get_config()['provider'],'offline')
        with patch.object(ag,'status') as status:
            with self.assertRaises(sub.ModelError):
                provider.chat([])
            status.assert_not_called()

    def test_not_installed_does_not_start_login(self):
        with patch.object(ag,'locate',return_value=None),patch.object(link,'_browser_login') as login:
            link.change('check',{'provider':'antigravity'})
            d=changed('missing')
            self.assertNotIn('model',d)
            with self.assertRaises(ValueError):
                link.change('login',d)
            login.assert_not_called()

    def test_sign_in_uses_fixed_login_command_and_rechecks_status(self):
        for kind,module in [('antigravity',ag),('codex',sub)]:
            proc=Mock(returncode=0)
            proc.poll.return_value=0
            cli_name='mock-'+kind+'.exe'
            with patch.object(module,'locate',return_value=cli_name), \
                 patch.object(module,'status',side_effect=[WAIT,WAIT,OK]), \
                 patch.object(ag,'models',return_value=AG_ROWS), \
                 patch.object(sub,'configured_model',return_value="mock"), \
                 patch.object(link.subprocess,'Popen',return_value=proc) as popen:
                link.change('check',{'provider':kind})
                task=changed('login_required')
                popen.assert_not_called()
                link.change('login',{**task,'url':'https://example.invalid','extra':'logout'})
                ready=changed('ready')
                self.assertEqual(popen.call_args.args[0],[cli_name,'login'])
                for k in ('stdin','stdout','stderr'):
                    self.assertEqual(popen.call_args.kwargs[k],subprocess.DEVNULL)
                self.assertEqual(config.get_config()['provider'],'offline')
                link.change('cancel',ready)

    def test_no_reconnect_after_cancel_or_expiry(self):
        gate=threading.Event()
        entered=threading.Event()
        def blocked():
            entered.set()
            gate.wait(2)
            return OK
        st=self.mock_ag()
        st.side_effect=blocked
        task=link.change('check',{'provider':'antigravity'})
        self.assertTrue(entered.wait(2))
        link.change('cancel',task)
        gate.set()
        self.assertEqual(link.read(),{'stage':'idle'})
        st.side_effect=None
        auth=self.check_ag()
        with patch.object(link.time,'monotonic',return_value=time.monotonic()+300):
            with self.assertRaises(ValueError):
                link.change('authorize',auth)
            self.assertEqual(link.read()['stage'],'expired')
        self.assertEqual(config.get_config()['provider'],'offline')

    def test_cli_transport_has_no_material_on_command_line_or_secrets(self):
        self.mock_ag()
        proc=Mock(returncode=0)
        proc.communicate.return_value=(b'{"event":"result","result":{"status":"SUCCESS","response":"OK"}}',b'')
        proc.poll.return_value=0
        with patch.dict(os.environ,GEMINI_API_KEY='SYNTHETIC',OPENAI_API_KEY='SYNTHETIC'), \
             patch.object(ag.sp,'Popen',return_value=proc) as start:
            ag.AntigravityProvider(AG).chat([{'role':'user','content':'SAMPLE_NOT_AN_ARGUMENT'}],
                                            schema={'type':'object'})
        cmd=start.call_args.args[0]
        env=start.call_args.kwargs['env']
        self.assertEqual(cmd[0],'mock-agy.exe')
        self.assertNotIn('SAMPLE_NOT_AN_ARGUMENT',' '.join(cmd))
        self.assertIn(b'SAMPLE_NOT_AN_ARGUMENT',proc.communicate.call_args.args[0])
        self.assertNotIn('GEMINI_API_KEY',env)
        self.assertNotIn('OPENAI_API_KEY',env)
        self.assertIn('--disable-slash-commands',cmd)
        self.assertIn('--no-server',cmd)
        self.assertIn('--sandbox',cmd)
        self.assertNotIn('--dangerously-skip-permissions',cmd)
        self.assertEqual(json.loads(cmd[cmd.index('--settings')+1])['toolPermission'],'strict')
        self.assertFalse(Path(start.call_args.kwargs['cwd']).exists())

    def test_session_header_and_origin_are_required(self):
        with serve(server.Handler) as url:
            c=urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with c.open(url+'/') as res:
                nonce=re.search(rb'name="ot-session" content="([^"]+)"',res.read())[1].decode('ascii')
            self.assertNotEqual(nonce,'__OT_SESSION__')
            def post(headers):
                request=urllib.request.Request(url+'/api/studio/connect',b'{"action":"disconnect"}',
                           {'Content-Type':'application/json',**headers})
                with c.open(request,timeout=4) as response:
                    return json.loads(response.read())
            for headers in ({},{'X-OpenTutor-Session':'wrong'},
                            {'X-OpenTutor-Session':nonce,'Origin':'https://example.invalid'}):
                with self.assertRaises(urllib.error.HTTPError) as error:
                    post(headers)
                self.assertEqual(error.exception.code,403)
            self.assertEqual(post({'X-OpenTutor-Session':nonce})['provider'],'offline')

    def test_model_failure_does_not_expose_diagnostics_or_retry(self):
        self.mock_ag()
        private='FAKE_SENSITIVE_TEXT'
        with patch.object(ag,'_run',side_effect=OSError(private)) as invoke, \
             patch.object(sub,'_run_cli') as fallback:
            with self.assertRaises(sub.ModelError) as result:
                ag.AntigravityProvider(AG).chat([])
            self.assertNotIn(private,str(result.exception))
            self.assertEqual(invoke.call_count,1)
            fallback.assert_not_called()

    def test_non_hyphenated_model_names_and_repeated_cancellation(self):
        obj={"command":{"data":{"groups":[
             {"name":"Gemini Models","buckets":[{"window":"5h","remaining_fraction":.40}]},
             {"name":"Claude and GPT models","buckets":[{"window":"weekly","remaining_fraction":.13}]}]}}}
        self.assertEqual(ag.parse_limits(obj,'gemini_4')[0]['left'],40)
        self.assertEqual(ag.parse_limits(obj,'gpt4o')[0]['left'],13)
        self.mock_ag()
        auth=self.check_ag()
        self.assertEqual(link.change('cancel',auth),{'stage':'idle'})
        self.assertEqual(link.change('cancel',auth),{'stage':'idle'})
        self.assertEqual(config.get_config()['provider'],'offline')
