"""Controlled queue soak with real HTTP/SQLite and fixture jobs, no accounts.

This never starts the user's installation. Duration is observed, not extrapolated
to a day-long or physical-device acceptance claim.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def run(seconds=60, max_jobs=128):
    from core.tasks.engine import TaskEngine
    from core.workspace_service import Controller, FridayRuntime
    seconds=float(seconds);max_jobs=int(max_jobs)
    if not 1 <= seconds <= 72*3600 or not 1 <= max_jobs <= 10000:
        raise ValueError('Duration must be 1..259200 seconds and max_jobs 1..10000')
    started=time.monotonic();executions={};guard=threading.Lock()
    def fixture(runtime,job):
        with guard:executions[job['id']]=executions.get(job['id'],0)+1
        runtime.phase(job['id'],'fixture')
        return {'answer':'Controlled fixture completed'}
    try:
        import psutil
        process=psutil.Process()
        initial_rss=peak_rss=process.memory_info().rss
    except ImportError:
        process=None;initial_rss=peak_rss=None
    with tempfile.TemporaryDirectory(prefix='friday-soak-') as directory, \
         patch('integrations.workspace.engine.jobs.execute_job',side_effect=fixture), \
         patch.object(FridayRuntime,'publish_result'):
        root=Path(directory)
        engine=TaskEngine(root/'tasks',root/'reports',[ROOT/'agents'],max_parallel=2,tick=.1)
        controller=Controller(root=root/'workspace',engine=engine)
        identifiers=[];samples=0;latency_max=0
        try:
            controller.start()
            workload_started=time.monotonic()
            def command(body):
                before=time.monotonic()
                request=Request(controller.url+'api/command',data=json.dumps(body).encode(),
                    headers={'Content-Type':'application/json','X-FRIDAY-Token':controller.server.token})
                with urlopen(request,timeout=10) as response:
                    result=json.load(response)
                nonlocal latency_max
                latency_max=max(latency_max,time.monotonic()-before)
                if not result.get('ok'):
                    raise RuntimeError('Controlled command failed')
                return result['data']
            while time.monotonic()-workload_started < seconds:
                if len(identifiers)<max_jobs:
                    body={'op':'submit','data':{'kind':'agent','payload':{'prompt':'Controlled fixture'}},
                          'request_id':f'soak-request-{len(identifiers):08d}'}
                    first=command(body);again=command(body)
                    if first['id']!=again['id']:
                        raise RuntimeError('A retried request created another job')
                    identifiers.append(first['id'])
                command({'op':'status'})
                health=controller.server.runtime.health()
                if health['state']=='degraded':
                    raise RuntimeError('Queue or clock became degraded')
                if process:
                    peak_rss=max(peak_rss,process.memory_info().rss)
                samples+=1
                time.sleep(.1)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                jobs=controller.server.store.rows('SELECT id,status FROM jobs')
                if all(j['status']=='completed' for j in jobs) and all(t['status']=='done' for t in engine.list(10000)):
                    break
                time.sleep(.05)
            jobs=controller.server.store.rows('SELECT id,status FROM jobs')
            completed=sum(j['status']=='completed' for j in jobs)
            with controller.server.store.connect() as db:
                integrity=db.execute('PRAGMA quick_check').fetchone()[0]
            if not identifiers or len(jobs)!=len(identifiers) or completed!=len(identifiers) or any(v!=1 for v in executions.values()) or len(executions)!=completed:
                raise RuntimeError('Missing, duplicate, or unfinished fixture jobs')
            if integrity!='ok' or controller.server.runtime.phases:
                raise RuntimeError('Database integrity or phase cleanup failed')
            result={'passed':True,'mode':'controlled_fixture','physical_device_verified':False,
                    'live_provider_verified':False,'requested_seconds':seconds,
                    'observed_seconds':round(time.monotonic()-started,3),
                    'workload_seconds':round(time.monotonic()-workload_started,3),'samples':samples,
                    'submitted':len(identifiers),'completed':completed,'duplicate_executions':0,
                    'database_check':integrity,'remaining_phases':0,
                    'max_http_latency_ms':round(latency_max*1000,2),'initial_rss_bytes':initial_rss,
                    'peak_rss_bytes':peak_rss,'runtime':controller.server.runtime.health()}
        finally:
            controller.stop();engine.close(wait=10)
        return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds',type=float,default=60)
    parser.add_argument('--max-jobs',type=int,default=128)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    if args.out.exists():
        parser.error('Choose a new report path; existing reports are not overwritten')
    try:report=run(args.seconds,args.max_jobs)
    except Exception as exc:
        report={'passed':False,'mode':'controlled_fixture','error':type(exc).__name__}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    with args.out.open('x',encoding='utf-8') as output:
        json.dump(report,output,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['passed'] else 1


if __name__=='__main__':
    raise SystemExit(main())
