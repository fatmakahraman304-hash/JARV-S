"""Integration acceptance uses temporary state and controlled model replies."""
import base64
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock,patch
from urllib.request import Request,urlopen
from core import workspace_models as models
from core.tasks.engine import TaskEngine
from core.tasks import workspaces
from core.workspace_service import Controller

ROOT=Path(__file__).resolve().parents[1]


def wait_for(fn,seconds=4):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        value=fn()
        if value:return value
        time.sleep(.02)
    raise AssertionError('condition did not finish')


class ModelRouting(unittest.TestCase):
    def setUp(self):
        models._active.clear();models._recent.clear()
        self.rows=[{'id':p,'name':p,'model':'model','tools':True,'vision':p=='vision','local':False} for p in ('code','text','vision')]
        self.enterContext(patch.object(models,'providers',return_value=self.rows))
        for name,value in [('get_workspace_routing',{}),('get_coding_provider','code'),('get_sidecar_provider','text'),('get_pipeline',{})]:
            self.enterContext(patch('memory.config_manager.'+name,return_value=value))

    def test_role_preferences_and_busy_distribution(self):
        self.assertEqual(models.candidates('coding')[0],'code')
        models._active['code']=1
        self.assertNotEqual(models.candidates('coding')[0],'code')
        self.assertEqual(models.candidates('research')[0],'text')

    def test_explicit_route_does_not_change_provider_or_ignore_vision(self):
        self.assertEqual(models.candidates('coding','code'),['code'])
        self.assertEqual(models.candidates('vision','code',vision=True),[])
        self.assertEqual(models.candidates('vision',vision=True),['vision'])

    def test_tool_history_and_signature_survive(self):
        messages=[{'role':'user','content':'Read'},{'role':'assistant','content':'','tool_calls':[{'id':'one','friday_signature':'sig','function':{'name':'read_file','arguments':'{"path":"x"}'}}]}, {'role':'tool','tool_call_id':'one','content':'result'}]
        _,turns=models.turns_from_messages(messages)
        self.assertEqual(turns[1]['calls'][0]['sig'],'sig')
        self.assertEqual(turns[2]['results'][0]['name'],'read_file')
        self.assertNotIn('friday_signature',str(models.clean_messages(messages)))

    def test_model_fallback_and_sanitized_history(self):
        bad=Mock();bad.complete.side_effect=RuntimeError('private-key-sentinel')
        good=Mock();good.complete.return_value=('Done',[])
        with patch('memory.config_manager.get_provider_config',return_value={'api_key':'secret'}),patch('providers.registry.build',side_effect=[bad,good]):
            answer=models.message([{'role':'user','content':'request'}],role='coding')
        self.assertEqual(answer['content'],'Done');self.assertEqual(len(models._recent),2)
        self.assertNotIn('sentinel',str(models.snapshot()))
        self.assertTrue(all(v==0 for v in models._active.values()))

    def test_failed_explicit_route_never_calls_another_provider(self):
        bad=Mock();bad.complete.side_effect=RuntimeError('private')
        with patch('memory.config_manager.get_provider_config',return_value={}),patch('providers.registry.build',return_value=bad) as build:
            with self.assertRaises(ValueError):models.message([{'role':'user','content':'x'}],provider='code')
        self.assertEqual(build.call_count,1)

    def test_workload_categories(self):
        self.assertEqual(models.workload('kod'),'coding');self.assertEqual(models.workload('web'),'research');self.assertEqual(models.workload('kalite'),'review')

    def test_inline_vision_preserved_for_gemini(self):
        from core.tasks.brain import to_gemini
        _,turns=models.turns_from_messages([{'role':'user','content':[{'type':'text','text':'Describe'},{'type':'image_url','image_url':{'url':'data:image/png;base64,'+base64.b64encode(b'image').decode()}}]}])
        parts=to_gemini(turns)[0].parts
        self.assertEqual(parts[0].text,'Describe');self.assertEqual(parts[1].inline_data.data,b'image')


    def test_embedded_agent_keeps_explicit_provider_and_coding_workload(self):
        from integrations.workspace.engine.features import model_for
        from integrations.workspace.engine.services import model_message
        config=model_for(None,'kod',{'model':'provider:code'})
        with patch('core.gemini.agent_message',return_value={'content':'Done'}) as call:
            model_message(config,[{'role':'user','content':'Write code'}])
        self.assertEqual(call.call_args.kwargs['provider'],'code')
        self.assertEqual(call.call_args.kwargs['role'],'coding')


class CredentialInventory(unittest.TestCase):
    def test_existing_keys_are_detected_but_never_returned(self):
        block={'creds':{'openai_compat@nvidia':{'base_url':'https://integrate.api.nvidia.com/v1','model':'existing-model','api_key':'secret-sentinel'},
                        'openai_compat@ollama':{'base_url':'http://127.0.0.1:11434/v1','model':'local-model'}}}
        with patch('memory.config_manager.load_api_keys',return_value={'gemini_api_key':'another-secret'}),patch('memory.config_manager.get_providers',return_value=block):
            rows=models.providers()
        self.assertEqual({r['id'] for r in rows},{'gemini','openai_compat@nvidia','openai_compat@ollama'})
        self.assertNotIn('secret',str(rows))
        self.assertTrue(next(r for r in rows if r['id'].endswith('@ollama'))['local'])

    def test_local_preference_excludes_cloud_even_with_existing_keys(self):
        block={'creds':{'openai_compat@nvidia':{'base_url':'https://integrate.api.nvidia.com/v1','model':'existing-model','api_key':'secret'},
                        'openai_compat@ollama':{'base_url':'http://127.0.0.1:11434/v1','model':'local-model'}}}
        with patch('memory.config_manager.load_api_keys',return_value={'local_only':True,'gemini_api_key':'secret'}),patch('memory.config_manager.get_providers',return_value=block):
            self.assertEqual([r['id'] for r in models.providers()],['openai_compat@ollama'])

    def test_role_assignment_writes_only_provider_ids_through_config_manager(self):
        from memory.config_manager import save_workspace_routing
        with patch.object(models,'providers',return_value=[{'id':'existing'}]),patch('memory.config_manager._patch_config') as save:
            save_workspace_routing({'coding':'existing','review':''})
            save.assert_called_once_with(workspace_routing={'coding':'existing','review':''})
            with self.assertRaises(ValueError):save_workspace_routing({'coding':'unknown'})


class SharedEngine(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine=TaskEngine(self.root/'tasks',self.root/'reports',[ROOT/'agents'],autostart=False)
        self.addCleanup(self.engine.close)

    def test_workspace_jobs_share_capacity_and_enqueue_is_idempotent(self):
        entered=threading.Event();release=threading.Event();self.addCleanup(release.set)
        def handler(reference,flags):entered.set();release.wait(3);return 'done','result'
        self.engine.max_parallel=1;workspaces.register(self.engine,'test',handler)
        first=workspaces.enqueue(self.engine,'test','one','First')
        self.assertEqual(workspaces.enqueue(self.engine,'test','one','Again')['id'],first['id'])
        second=workspaces.enqueue(self.engine,'test','two','Second')
        self.engine._dispatch();self.assertTrue(entered.wait(2))
        self.assertEqual(len(self.engine._workers),1);self.assertEqual(self.engine.get(second['id'])['status'],'queued')
        release.set();wait_for(lambda:self.engine.get(first['id'])['status']=='done')

    def test_interrupted_workspace_is_never_replayed_automatically(self):
        task=workspaces.enqueue(self.engine,'test','one','First');self.engine.store.update(task['id'],status='running')
        self.engine._recover();self.assertEqual(self.engine.get(task['id'])['status'],'needs_review')

    def test_unregistered_workspace_waits_for_its_host(self):
        task=workspaces.enqueue(self.engine,'missing','one','First');self.engine._dispatch()
        self.assertEqual(self.engine.get(task['id'])['status'],'queued');self.assertFalse(self.engine._workers)


class WorkspaceHTTP(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine=TaskEngine(self.root/'tasks',self.root/'reports',[ROOT/'agents'],tick=.05)
        self.controller=Controller(root=self.root/'workspace',engine=self.engine)
        self.url=self.controller.start();self.addCleanup(self.engine.close);self.addCleanup(self.controller.stop)
        self.token=self.request('api/bootstrap')['token']

    def request(self,path,payload=None,token=True):
        headers={'Content-Type':'application/json'}
        if token and hasattr(self,'token'):headers['X-FRIDAY-Token']=self.token
        req=Request(self.url+path,data=json.dumps(payload).encode() if payload is not None else None,headers=headers)
        with urlopen(req,timeout=4) as response:return json.load(response)

    def test_http_workspace_is_live_and_keeps_model_config_shared(self):
        self.request('api/config',{'model':{'endpoint':'https://other.invalid','model':'other'},'key':'secret'})
        state=self.request('api/state')
        self.assertEqual(state['model']['provider'],'friday');self.assertEqual(self.controller.server.runtime.keys,{})
        with patch.object(models,'providers',return_value=[]):self.assertEqual(self.request('api/friday')['providers'],[])
        self.request('api/friday-settings',{});self.assertTrue(self.controller.settings_requested.is_set())

    def test_agent_job_runs_on_friday_engine(self):
        with patch('core.gemini.agent_message',return_value={'role':'assistant','content':'Gerçek kontrollü test yanıtı','friday_route':'test'}):
            identifier=self.request('api/job',{'kind':'agent','payload':{'prompt':'Bir plan hazırla'}})['id']
            job=wait_for(lambda:(j if (j:=self.controller.server.store.job(identifier))['status'] in ('completed','failed') else None))
        self.assertEqual(job['status'],'completed',job.get('error'))
        native=[t for t in self.engine.list() if t.get('origin')=='workspace']
        self.assertEqual(len(native),1);wait_for(lambda:self.engine.get(native[0]['id'])['status']=='done')
        self.assertIn('test',str(self.request('api/job?id='+identifier)['events']))

    def test_routing_uses_config_manager_without_returning_secrets(self):
        with patch('memory.config_manager.save_workspace_routing') as save:
            self.request('api/friday-routing',{'routing':{'coding':'test'}})
            save.assert_called_once_with({'coding':'test'})

    def test_single_controller_start_is_idempotent(self):
        self.assertEqual(self.controller.start(),self.url)
        runtime=self.controller.server.runtime
        self.controller.stop()
        self.assertFalse(runtime.worker.is_alive())
        self.assertFalse(runtime.clock.is_alive())

    def test_embedded_assets_are_served(self):
        for file in ('index.html','friday.js','friday.css','agents.json'):
            with urlopen(self.url+file,timeout=2) as r:self.assertEqual(r.status,200)
