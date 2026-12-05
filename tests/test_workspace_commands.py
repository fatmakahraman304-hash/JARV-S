"""One real queue across native API, authenticated phone API and sync transport."""
import asyncio
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock,patch
import httpx
from core.workspace_commands import dispatch
from core.workspace_service import Controller
from core.tasks.engine import TaskEngine
from dashboard.server import DashboardServer,_DEPS_OK

ROOT=Path(__file__).resolve().parents[1]


class CommandCenter(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.engine=TaskEngine(self.root/'tasks',self.root/'reports',[ROOT/'agents'],autostart=False)
        self.controller=Controller(root=self.root/'workspace',engine=self.engine)
        self.controller.start();self.addCleanup(self.engine.close);self.addCleanup(self.controller.stop)

    def call(self,op,data=None,rid='test-request-001'):
        return dispatch({'op':op,'data':data or {},'request_id':rid},controller=self.controller)

    def test_concurrent_retries_create_one_job(self):
        def submit(_):return self.call('submit',{'kind':'agent','payload':{'prompt':'Bir plan yaz'}})
        with ThreadPoolExecutor(max_workers=5) as pool:results=list(pool.map(submit,range(5)))
        self.assertEqual(len({r['data']['id'] for r in results}),1)
        self.assertEqual(len(self.call('status')['data']['jobs']),1)

    def test_reused_id_rejects_different_command(self):
        self.call('project',{'name':'one'})
        with self.assertRaises(ValueError):self.call('project',{'name':'two'})

    def test_pending_receipt_recovers_existing_submitted_job(self):
        result=self.call('submit',{'kind':'agent','payload':{'prompt':'Bir plan yaz'}})
        self.controller.server.store.execute('UPDATE command_receipts SET result=NULL')
        recovered=self.call('submit',{'kind':'agent','payload':{'prompt':'Bir plan yaz'}})
        self.assertEqual(result['data']['id'],recovered['data']['id'])
        self.assertEqual(len(self.call('status')['data']['jobs']),1)

    def test_unknown_non_job_outcome_is_not_replayed(self):
        self.call('project',{'name':'one'});self.controller.server.store.execute('UPDATE command_receipts SET result=NULL')
        self.assertEqual(self.call('project',{'name':'one'})['error'],'outcome_unknown')
        self.assertEqual(len(self.call('status')['data']['projects']),1)

    def test_receipt_recovery_serializes_with_background_database_writes(self):
        data={'kind':'agent','payload':{'prompt':'Concurrent recovery'}}
        original=self.call('submit',data)['data']['id']
        store=self.controller.server.store
        store.execute('UPDATE command_receipts SET result=NULL')
        decode=json.loads;started=threading.Event();finished=threading.Event()
        def write():
            started.set()
            try:store.set_setting('concurrent-fixture',True)
            finally:finished.set()
        with ThreadPoolExecutor(max_workers=1) as pool:
            futures=[]
            def parse(value,*args,**kwargs):
                result=decode(value,*args,**kwargs)
                if isinstance(result,dict) and result.get('_request_id') and not futures:
                    futures.append(pool.submit(write))
                    self.assertTrue(started.wait(1));finished.wait(.1)
                return result
            with patch('core.workspace_commands.json.loads',side_effect=parse):
                recovered=self.call('submit',data)
            self.assertEqual(recovered['data']['id'],original)
            futures[0].result(timeout=2)
        self.assertTrue(store.setting('concurrent-fixture'))

    def test_receipt_recovery_finds_original_beyond_recent_history_and_restart(self):
        data={'kind':'agent','payload':{'prompt':'Original task'}}
        original=self.call('submit',data)['data']['id']
        store=self.controller.server.store
        store.update_job(original,'failed',error='fixture')
        retry=self.call('restart',{'id':original},rid='test-restart-001')['data']['id']
        self.assertNotIn('_request_id',store.job(retry)['payload'])
        with store.connect() as db:
            db.executemany('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?)',[
                (f'fixture-{i}','agent','completed','{}',None,None,time.time()+i,time.time()+i)
                for i in range(1001)])
            db.execute('UPDATE command_receipts SET result=NULL WHERE id=?',('test-request-001',))
        recovered=self.call('submit',data)
        self.assertEqual(recovered['data']['id'],original)
        self.assertEqual(recovered['data']['status'],'failed')

    def test_code_job_gets_its_own_project(self):
        result=self.call('submit',{'kind':'agent','payload':{'prompt':'Bir program yaz','role':'kod'}})
        self.assertTrue(self.controller.server.store.job(result['data']['id'])['payload']['project_id'])

    def test_empty_task_and_remote_authority_are_rejected(self):
        self.assertFalse(self.call('submit',{'kind':'agent','payload':{'prompt':''}})['ok'])
        with self.assertRaises(ValueError):self.call('authority',{'enabled':True})

    def test_output_preview_is_confined_to_outputs(self):
        output=self.controller.server.store.root/'outputs';output.mkdir(exist_ok=True);(output/'result.md').write_text('Report')
        self.assertEqual(self.call('read_artifact',{'name':'result.md'})['data']['text'],'Report')
        with self.assertRaises(ValueError):self.call('read_artifact',{'name':'../workspace.sqlite3'})

    def test_friday_catalog_has_no_old_brand_or_keys(self):
        with patch('core.workspace_models.providers',return_value=[]):result=self.call('catalog')
        self.assertEqual(result['data']['name'],'FRIDAY');self.assertEqual(len(result['data']['agents']),68)
        self.assertNotIn('UMAY',json.dumps(result,ensure_ascii=False))


    def test_old_queued_task_is_reused_by_unified_workspace(self):
        from core.tasks.workspaces import enqueue
        old=self.engine.start('Legacy queue',deliver='silent',extra={'workspace':{'name':'umay','reference':'legacy-reference'}})
        self.assertEqual(enqueue(self.engine,'workspace','legacy-reference','New label')['id'],old['id'])

    def test_two_workers_cannot_execute_same_job(self):
        runtime=self.controller.server.runtime
        identifier=self.controller.server.store.create_job('agent',{'prompt':'one'})
        entered=threading.Event();release=threading.Event();self.addCleanup(release.set)
        def execute(*args):entered.set();release.wait(2);return {'answer':'done'}
        with patch('integrations.workspace.engine.jobs.execute_job',side_effect=execute) as work,patch.object(runtime,'publish_result'):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first=pool.submit(runtime.execute,identifier,{'cancel':False})
                self.assertTrue(entered.wait(2))
                second=pool.submit(runtime.execute,identifier,{'cancel':False})
                self.assertEqual(second.result(timeout=2)[0],'needs_review')
                release.set();self.assertEqual(first.result(timeout=2)[0],'done')
            self.assertEqual(work.call_count,1)


    def test_delivery_failure_cannot_fail_completed_job(self):
        runtime=self.controller.server.runtime
        identifier=self.controller.server.store.create_job('agent',{'prompt':'one'})
        original=runtime.store.event
        def event(job_id,message):
            if message.startswith('Cihaz bildirimi'):raise OSError('fixture log failure')
            return original(job_id,message)
        with patch('integrations.workspace.engine.jobs.execute_job',return_value={'answer':'done'}),patch('core.sync_hub.settings',return_value={'gist_id':'configured'}),patch('core.sync_hub.deliver_to_voice',side_effect=OSError('fixture delivery failure')),patch.object(runtime.store,'event',side_effect=event):
            self.assertEqual(runtime.execute(identifier,{'cancel':False})[0],'done')
        self.assertEqual(runtime.store.job(identifier)['status'],'completed')


    def test_database_scopes_close_and_roll_back_failed_transactions(self):
        import sqlite3
        store=self.controller.server.store
        connection=store.connect()
        with connection as db:db.execute('SELECT 1')
        with self.assertRaises(sqlite3.ProgrammingError):connection.execute('SELECT 1')
        with self.assertRaises(RuntimeError):
            with store.connect() as db:
                db.execute("INSERT INTO settings VALUES('rollback-fixture','true')")
                raise RuntimeError('fixture failure')
        self.assertIsNone(store.setting('rollback-fixture'))

    def test_activity_log_failure_preserves_completed_result_and_engine_outcome(self):
        runtime=self.controller.server.runtime
        identifier=runtime.store.create_job('agent',{'prompt':'one'})
        with patch('integrations.workspace.engine.jobs.execute_job',return_value={'answer':'Saved answer'}),patch.object(runtime.store,'event',side_effect=OSError('fixture log failure')),patch.object(runtime,'publish_result'),self.assertLogs('core.workspace_service',level='ERROR'):
            self.assertEqual(runtime.execute(identifier,{'cancel':False}),('done','Saved answer'))
        job=runtime.store.job(identifier)
        self.assertEqual(job['status'],'completed')
        self.assertEqual(job['result']['answer'],'Saved answer')


class WorkspaceProcessOutput(unittest.TestCase):
    def setUp(self):
        from integrations.workspace.engine.runtime import Runtime
        from integrations.workspace.engine.store import Store
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store=Store(self.root);self.runtime=Runtime(self.store)
        self.job=self.store.create_job('agent',{})

    def test_python_output_overrides_turkish_windows_codepage(self):
        import os,sys
        with patch.dict(os.environ,{'PYTHONIOENCODING':'cp1254','PYTHONUTF8':'0'}):
            result=self.runtime.run_process(self.job,[sys.executable,'-c','print("FRIDAY hazır")'],self.root)
            self.assertEqual(os.environ['PYTHONIOENCODING'],'cp1254')
            self.assertEqual(os.environ['PYTHONUTF8'],'0')
        self.assertEqual(result['returncode'],0)
        self.assertEqual(result['output'].strip(),'FRIDAY hazır')
        self.assertNotIn('\ufffd',result['output'])

    def test_python_stdin_and_stderr_use_the_same_utf8_encoding(self):
        import os,sys
        with patch.dict(os.environ,{'PYTHONIOENCODING':'cp1254','PYTHONUTF8':'0'}):
            result=self.runtime.run_process(self.job,[sys.executable,'-c','import sys; print(input(),file=sys.stderr)'],self.root,stdin='ışık, öğün, İĞÜŞ\n')
        self.assertEqual(result['returncode'],0)
        self.assertEqual(result['output'].strip(),'ışık, öğün, İĞÜŞ')

    def test_failed_python_command_keeps_its_real_exit_code(self):
        import os,sys
        with patch.dict(os.environ,{'PYTHONIOENCODING':'cp1254'}):
            result=self.runtime.run_process(self.job,[sys.executable,'-c','import sys; print("çalıştırma hatası",file=sys.stderr); sys.exit(2)'],self.root)
        self.assertEqual(result['returncode'],2)
        self.assertIn('çalıştırma hatası',result['output'])

    def test_bounded_utf8_tail_does_not_create_a_replacement_character(self):
        import os,sys
        with patch.dict(os.environ,{'PYTHONIOENCODING':'utf-8'}):
            result=self.runtime.run_process(self.job,[sys.executable,'-c','print(chr(0x20ac)*9000)'],self.root)
        self.assertEqual(result['returncode'],0)
        self.assertNotIn('\ufffd',result['output'])
        self.assertLessEqual(len(result['output'].encode('utf-8')),24000)
        self.assertTrue(result['output'].strip().endswith('€'))

    def test_command_alias_uses_sibling_console_python_without_changing_request(self):
        from integrations.workspace.engine.tools import run_tool
        import sys
        gui=self.root/'pythonw.exe';gui.touch()
        console=self.root/'python.exe';console.touch()
        runtime=Mock();runtime.store.project.return_value=self.root;runtime.permission.return_value=True
        args={'argv':['python','hello.py']}
        with patch.object(sys,'executable',str(gui)),patch.object(sys,'frozen',False,create=True):
            run_tool(runtime,{'id':'fixture','payload':{'project_id':'project'}},'run_command',args)
        self.assertEqual(runtime.run_process.call_args.args[1],[str(console),'hello.py'])
        self.assertEqual(args['argv'],['python','hello.py'])

    def test_pythonw_is_preserved_if_console_sibling_is_absent(self):
        from integrations.workspace.engine.tools import run_tool
        import sys
        gui=self.root/'pythonw.exe';gui.touch()
        runtime=Mock();runtime.store.project.return_value=self.root;runtime.permission.return_value=True
        with patch.object(sys,'executable',str(gui)),patch.object(sys,'frozen',False,create=True):
            run_tool(runtime,{'id':'fixture','payload':{'project_id':'project'}},'run_command',{'argv':['python','hello.py']})
        self.assertEqual(runtime.run_process.call_args.args[1][0],str(gui))

    def test_command_requires_an_argument_array_before_starting_a_process(self):
        from integrations.workspace.engine.tools import run_tool
        runtime=Mock();runtime.permission.return_value=True
        for value in ('python hello.py',{'program':'python'},None,[],['python',3]):
            with self.subTest(value=value),self.assertRaises(ValueError):
                run_tool(runtime,{'id':'fixture','payload':{'project_id':'project'}},'run_command',{'argv':value})
        runtime.run_process.assert_not_called()

    @unittest.skipUnless(__import__('os').name=='nt','requires native Windows Python installation')
    def test_native_windows_gui_launch_alias_runs_turkish_script(self):
        import os,sys
        from integrations.workspace.engine.tools import run_tool
        gui=Path(sys.executable).with_name('pythonw.exe')
        if not gui.is_file():self.skipTest('Windows installation has no pythonw sibling')
        project=self.store.create_project('UTF8 acceptance')
        self.store.resolve(project,'hello.py').write_text('print("FRIDAY hazır")\n',encoding='utf-8')
        args={'argv':['python','hello.py']}
        with patch.object(sys,'executable',str(gui)),patch.object(sys,'frozen',False,create=True),patch.object(self.runtime,'permission',return_value=True),patch.dict(os.environ,{'PYTHONIOENCODING':'cp1254','PYTHONUTF8':'0'}):
            result=run_tool(self.runtime,{'id':self.job,'payload':{'project_id':project}},'run_command',args)
        self.assertEqual(result['returncode'],0)
        self.assertEqual(result['output'].strip(),'FRIDAY hazır')
        self.assertEqual(args['argv'],['python','hello.py'])


class NativeToolBridge(unittest.TestCase):
    def test_enabled_tool_requires_permission_and_uses_same_registry(self):
        from core.workspace_tools import run
        runtime=Mock();runtime.player.tool_catalog.return_value=[{'name':'calendar','parameters':{}}]
        runtime.player.run_tool.return_value='done';runtime.permission.return_value=False
        with self.assertRaises(ValueError):run(runtime,{'id':'job'},'calendar',{'action':'create'})
        runtime.player.run_tool.assert_not_called();runtime.permission.return_value=True
        self.assertEqual(run(runtime,{'id':'job'},'calendar',{'action':'create'}),{'answer':'done'})
        runtime.player.run_tool.assert_called_once_with('calendar',{'action':'create'})

    def test_disabled_or_recursive_tool_never_executes(self):
        from core.workspace_tools import run
        runtime=Mock();runtime.player.tool_catalog.return_value=[{'name':'friday_workspace'}]
        for name in ('missing','friday_workspace'):
            with self.assertRaises(ValueError):run(runtime,{'id':'job'},name,{})
        runtime.permission.assert_not_called();runtime.player.run_tool.assert_not_called()

    def test_sync_packet_returns_structured_reply_without_voice_injection(self):
        from core import sync_hub
        done=threading.Event();answers=[]
        def reply(cid,text):answers.append((cid,json.loads(text)));done.set()
        with patch('core.workspace_commands.dispatch',return_value={'ok':True,'data':{'id':'same-job'}}),patch.object(sync_hub,'_reply',side_effect=reply):
            sync_hub._run_workspace_command('request',{'op':'status'})
            self.assertTrue(done.wait(2))
        self.assertEqual(answers[0],('request',{'ok':True,'data':{'id':'same-job'}}))


@unittest.skipUnless(_DEPS_OK,'requires optional FastAPI and uvicorn; the workspace CI installs them')
class PairedPhoneAPI(unittest.IsolatedAsyncioTestCase):
    async def test_only_live_https_controller_can_reach_shared_queue(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],autostart=False)
            controller=Controller(root=root/'workspace',engine=engine);controller.start()
            try:
                server=DashboardServer();server._tokens['paired-phone']=time.time()
                transport=httpx.ASGITransport(app=server.app)
                with patch('core.workspace_service.ensure',return_value=controller):
                    async with httpx.AsyncClient(transport=transport,base_url='https://test') as client:
                        body={'op':'submit','data':{'kind':'agent','payload':{'prompt':'Telefon görevi'}},'request_id':'phone-submit-01'}
                        self.assertEqual((await client.post('/api/workspace',json=body)).status_code,403)
                        self.assertEqual((await client.post('http://test/api/workspace',headers={'Authorization':'Bearer paired-phone'},json=body)).status_code,403)
                        self.assertEqual((await client.post('/api/workspace',headers={'Authorization':'paired-phone'},json=body)).status_code,403)
                        headers={'Authorization':'Bearer paired-phone'}
                        first=await client.post('/api/workspace',headers=headers,json=body)
                        second=await client.post('/api/workspace',headers=headers,json=body)
                        self.assertEqual(first.status_code,200);self.assertEqual(first.json()['data']['id'],second.json()['data']['id'])
                        self.assertEqual(first.headers['Cache-Control'],'no-store')
                        native=dispatch({'op':'status'},controller=controller)['data']['jobs']
                        self.assertEqual(native[0]['id'],first.json()['data']['id'])
                        server._tokens.clear();self.assertEqual((await client.post('/api/workspace',headers=headers,json={'op':'status'})).status_code,403)
            finally:controller.stop();engine.close()
