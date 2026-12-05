"""One local GPU job, useful CPU concurrency, cancellation and nested calls."""
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from core.tasks.engine import TaskEngine
from core.tasks import workspaces
from core.workspace_resources import gpu_slot, group
from integrations.workspace.engine.runtime import Runtime, Cancelled

ROOT=Path(__file__).resolve().parents[1]


def wait_for(check):
    deadline=time.monotonic()+3
    while time.monotonic()<deadline:
        if check():return
        time.sleep(.01)
    raise AssertionError('condition did not finish')


class ResourcePolicy(unittest.TestCase):
    def test_gpu_jobs_are_serialized_while_cpu_job_gets_a_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],max_parallel=2,tick=.02,autostart=False)
            entered=threading.Event();release=threading.Event();cpu_done=threading.Event();second=threading.Event()
            def work(reference, flags):
                if reference=='first':entered.set();release.wait(3)
                elif reference=='second':second.set()
                else:cpu_done.set()
                return 'done','fixture'
            try:
                workspaces.register(engine,'workspace',work)
                first=workspaces.enqueue(engine,'workspace','first','GPU one',resource_group='local_gpu')
                later=workspaces.enqueue(engine,'workspace','second','GPU two',resource_group='local_gpu')
                cpu=workspaces.enqueue(engine,'workspace','cpu','CPU job')
                engine.start_scheduler()
                self.assertTrue(entered.wait(2));self.assertTrue(cpu_done.wait(2))
                self.assertFalse(second.is_set());self.assertEqual(engine.get(later['id'])['status'],'queued')
                release.set();wait_for(lambda:engine.get(later['id'])['status']=='done')
                self.assertEqual(engine.get(first['id'])['status'],'done')
            finally:release.set();engine.close()

    def test_legacy_queued_workspace_task_gets_its_resource_tag(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],autostart=False)
            try:
                old=engine.start('Old task',extra={'workspace':{'name':'umay','reference':'one'}})
                reused=workspaces.enqueue(engine,'workspace','one','new',resource_group='local_gpu')
                self.assertEqual(old['id'],reused['id'])
                self.assertEqual(reused['workspace']['resource_group'],'local_gpu')
            finally:engine.close()

    def test_waiting_slot_can_cancel_and_does_not_leak_the_lock(self):
        cancelled=threading.Event();waiting=threading.Event()
        def check():
            waiting.set()
            if cancelled.is_set():raise Cancelled()
        def wait():
            with gpu_slot(check):raise AssertionError('cancelled work must not start')
        with ThreadPoolExecutor(max_workers=1) as pool:
            with gpu_slot():
                future=pool.submit(wait);self.assertTrue(waiting.wait(1));cancelled.set()
                with self.assertRaises(Cancelled):future.result(timeout=1)
        with gpu_slot(timeout=.2):
            with gpu_slot(timeout=.2):pass

    def test_job_wrapper_serializes_real_job_entry_and_releases_after_failure(self):
        from integrations.workspace.engine.jobs import execute_job
        first=Runtime(Mock());other=Runtime(Mock());entered=threading.Event();release=threading.Event();second=threading.Event()
        def body(runtime, job):
            if job['id']=='one':entered.set();release.wait(3);raise ValueError('fixture')
            second.set();return {'answer':'ok'}
        with patch('integrations.workspace.engine.jobs._execute_job',side_effect=body),ThreadPoolExecutor(max_workers=2) as pool:
            try:
                a=pool.submit(execute_job,first,{'id':'one','kind':'comfy'})
                self.assertTrue(entered.wait(1))
                b=pool.submit(execute_job,other,{'id':'two','kind':'voice_clone'})
                self.assertFalse(second.wait(.15));release.set()
                with self.assertRaises(ValueError):a.result(timeout=1)
                self.assertEqual(b.result(timeout=1),{'answer':'ok'})
            finally:release.set()

    def test_routed_local_model_waits_but_cloud_request_does_not(self):
        from core import workspace_models as models
        provider_rows=[{'id':'local','local':True,'vision':True,'tools':True},
                       {'id':'cloud','local':False,'vision':True,'tools':True}]
        local_called=threading.Event();cloud_called=threading.Event()
        def build(pid,cfg):
            llm=Mock()
            def complete(*args,**kwargs):
                (local_called if pid=='local' else cloud_called).set()
                return 'ok',[]
            llm.complete.side_effect=complete
            return llm
        with patch.object(models,'providers',return_value=provider_rows),patch('memory.config_manager.get_provider_config',return_value={}),patch('providers.registry.build',side_effect=build),ThreadPoolExecutor(max_workers=2) as pool:
            with gpu_slot():
                local=pool.submit(models.message,[{'role':'user','content':'fixture'}],provider='local')
                self.assertFalse(local_called.wait(.15))
                cloud=pool.submit(models.message,[{'role':'user','content':'fixture'}],provider='cloud')
                self.assertEqual(cloud.result(timeout=2)['content'],'ok')
            self.assertEqual(local.result(timeout=2)['content'],'ok')
        self.assertTrue(local_called.is_set());self.assertTrue(cloud_called.is_set())

    def test_only_known_accelerator_jobs_are_tagged(self):
        for kind in ('comfy','pipeline','train','voice_clone'):self.assertEqual(group(kind),'local_gpu')
        for kind in ('agent','render','youtube_upload','exchange_order'):self.assertIsNone(group(kind))

    def test_pipeline_planning_and_training_approval_do_not_hold_gpu_slot(self):
        from core.workspace_resources import job_scope
        runtime=Runtime(Mock())
        for kind in ('pipeline','train'):
            with self.subTest(kind=kind), ThreadPoolExecutor(max_workers=1) as pool:
                def other_thread():
                    with gpu_slot(timeout=.2):return True
                with job_scope(runtime,{'id':'fixture','kind':kind}):
                    self.assertTrue(pool.submit(other_thread).result(timeout=1))

    def test_pipeline_comfy_step_uses_the_same_gpu_slot(self):
        from integrations.workspace.engine.media import comfy
        runtime=Runtime(Mock());entered=threading.Event()
        def body(*args):entered.set();return ['fixture.mp4']
        with patch('integrations.workspace.engine.media._comfy',side_effect=body),ThreadPoolExecutor(max_workers=1) as pool:
            with gpu_slot():
                future=pool.submit(comfy,runtime,{'id':'fixture'}, {}, 'fixture')
                self.assertFalse(entered.wait(.15))
            self.assertEqual(future.result(timeout=1),['fixture.mp4'])

    def test_job_cancellation_reaches_a_waiting_local_model_without_fallback(self):
        from core import workspace_models as models
        from core.workspace_resources import job_scope
        runtime=Runtime(Mock());cancel=threading.Event();runtime.cancel_events['fixture']=cancel
        waiting=threading.Event()
        llm=Mock();llm.complete.return_value=('unexpected',[])
        def body():
            with job_scope(runtime,{'id':'fixture','kind':'agent'}):
                waiting.set()
                return models.message([{'role':'user','content':'fixture'}],provider='local')
        def independent():
            with gpu_slot(timeout=.2):return True
        rows=[{'id':'local','local':True,'tools':True,'vision':True}]
        with patch.object(models,'providers',return_value=rows),patch('memory.config_manager.get_provider_config',return_value={}),patch('providers.registry.build',return_value=llm),ThreadPoolExecutor(max_workers=1) as pool:
            with gpu_slot():
                future=pool.submit(body);self.assertTrue(waiting.wait(1));cancel.set()
                with self.assertRaises(Cancelled):future.result(timeout=1)
            self.assertTrue(pool.submit(independent).result(timeout=1))
        llm.complete.assert_not_called()
        self.assertEqual(models._active.get('local',0),0)
