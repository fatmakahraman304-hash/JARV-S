"""One command surface for native UI, voice, paired phones and sync mailbox."""
from __future__ import annotations
import hashlib
import json
import re
import threading
import time
from pathlib import Path

KINDS={'agent','improve','comfy','render','pipeline','youtube_auth','youtube_upload','model_pull','model_profile','tts','transcribe','train','voice_clone','debate','exchange_order','auto','arena','media_tool','subtitle','channel_analysis','backup','file_action','youtube_metadata','import_media','budget_order','voice_conversation','learn','quality_report','friday_tool'}
MUTATIONS={'submit','project','cancel','restart','approve','routing','remember'}
_lock=threading.RLock()


def _status(controller):
    store=controller.server.store
    jobs=store.rows('SELECT id,kind,status,created,updated,error,result,payload FROM jobs ORDER BY created DESC LIMIT 50')
    for row in jobs:
        payload=json.loads(row.pop('payload'));result=json.loads(row.pop('result') or 'null')
        row['title']=str(payload.get('prompt') or payload.get('topic') or payload.get('title') or row['kind'])[:140]
        row['answer']=str((result or {}).get('answer') or '')[:4000] if isinstance(result,dict) else ''
    approvals=store.rows("SELECT id,job_id,action FROM approvals WHERE status='pending'")
    for row in approvals:row['action']=json.loads(row['action'])
    from core.tasks import desktop
    engine=controller.server.runtime.engine
    native=[{'id':t['id'],'title':t.get('title',''),'status':t['status']} for t in engine.list(50)]
    return {'jobs':jobs,'approvals':approvals,'projects':store.rows('SELECT id,name FROM projects ORDER BY created DESC'),
            'native_tasks':native,'updated':time.time(),'artifacts':[{'name':p.name,'size':p.stat().st_size} for p in (store.root/'outputs').glob('*') if p.is_file()][:100]}


def capabilities(controller):
    from integrations.workspace.engine.features import SPECIALISTS
    from core.workspace_models import snapshot
    from core.workspace_tools import catalog
    store=controller.server.store;engines=store.setting('engines',{})
    return {'name':'FRIDAY','protocol':1,'agents':[{'id':key,'name':name,'instructions':text} for key,name,text in SPECIALISTS],
            'operations':sorted(KINDS),'models':snapshot(),'tools':catalog(controller.player),
            'engines':{key:bool(engines.get(key)) for key in ('video_workflow','music_workflow','piper_model','whisper_model')},
            'limits':{'computer_required':True,'media_requires_configured_engines':True,'physical_device_verified':False}}


def _perform(controller,op,data,request_id):
    runtime=controller.server.runtime;store=controller.server.store
    if op=='memory':
        from core.workspace_memory import context
        return {'text':context(str(data.get('query') or ''))}
    if op=='remember':
        from core.workspace_memory import remember
        remember(data.get('text',''));return {'saved':True}
    if op=='status':return _status(controller)
    if op=='health':
        from core.workspace_health import snapshot
        return snapshot(controller)
    if op=='catalog':return capabilities(controller)
    if op=='job':
        job=store.job(data['id'])
        return {'job':{k:v for k,v in job.items() if k!='payload'},'events':store.rows('SELECT * FROM events WHERE job_id=? ORDER BY seq DESC LIMIT 80',(data['id'],))}
    if op=='read_artifact':
        import base64
        from integrations.workspace.engine.media import output_path
        path=output_path(store,data['name'])
        if not path.is_file() or path.stat().st_size>256000:raise ValueError('Bu çıktı için laptopun HTTPS panelinden indirme kullan')
        raw=path.read_bytes()
        if path.suffix.lower() in ('.md','.txt','.json','.csv','.py','.js','.html','.css','.log','.srt','.vtt'):
            return {'name':path.name,'text':raw.decode('utf-8','replace')}
        return {'name':path.name,'base64':base64.b64encode(raw).decode()}
    if op=='submit':
        kind=data.get('kind','auto');payload=data.get('payload',{})
        if kind not in KINDS or not isinstance(payload,dict):raise ValueError('Geçerli görev türü ve parametre nesnesi gerekli')
        payload=dict(payload,_request_id=request_id,source=data.get('source','friday'))
        if kind in ('agent','auto','improve') and not str(payload.get('prompt') or '').strip():raise ValueError('Yapılacak görevi yaz')
        if kind=='agent' and payload.get('role')=='kod' and not payload.get('project_id'):
            payload['project_id']=store.create_project(str(payload.get('prompt') or 'Telefon projesi')[:60])
        return {'id':runtime.submit(kind,payload),'status':'queued'}
    if op=='project':return {'id':store.create_project(str(data.get('name') or 'Yeni proje'))}
    if op=='cancel':runtime.cancel(data['id']);return {'id':data['id'],'status':store.job(data['id'])['status']}
    if op=='restart':return {'id':runtime.restart(data['id'],data.get('acknowledged') is True)}
    if op=='approve':
        if type(data.get('allowed')) is not bool:raise ValueError('Açık bir onay veya ret gerekli')
        runtime.approve(data['id'],data['allowed'],False);return {'saved':True}
    if op=='routing':
        from memory.config_manager import save_workspace_routing
        save_workspace_routing(data.get('routing'));return {'saved':True}
    raise ValueError('Desteklenmeyen FRIDAY işlemi')


def dispatch(command,controller=None,player=None):
    if not isinstance(command,dict):raise ValueError('Komut nesne olmalı')
    op=command.get('op');data=command.get('data',{})
    if not isinstance(data,dict):raise ValueError('Parametreler nesne olmalı')
    if len(json.dumps(command,ensure_ascii=False))>60000:raise ValueError('Komut çok büyük')
    if not isinstance(op,str) or op not in MUTATIONS|{'status','catalog','job','read_artifact','memory','health'}:raise ValueError('Desteklenmeyen FRIDAY işlemi')
    if controller is None:
        from core.workspace_service import ensure
        controller=ensure(player)
    else:controller.start()
    if op not in MUTATIONS:return {'ok':True,'data':_perform(controller,op,data,'')}
    rid=command.get('request_id','')
    if not isinstance(rid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{8,100}',rid):raise ValueError('Geçerli benzersiz istek kimliği gerekli')
    digest=hashlib.sha256(json.dumps({'op':op,'data':data},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    store=controller.server.store
    with _lock:
        with store.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS command_receipts(id TEXT PRIMARY KEY,digest TEXT NOT NULL,result TEXT,created REAL NOT NULL)')
            # Claim the write transaction before scanning. A concurrent queue
            # write otherwise makes upgrading a WAL read snapshot fail busy.
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT digest,result FROM command_receipts WHERE id=?',(rid,)).fetchone()
            if row:
                if row['digest']!=digest:raise ValueError('İstek kimliği farklı bir komutta kullanılmış')
                if row['result']:return json.loads(row['result'])
                # Recover an acknowledged submission after a lost response.
                if op=='submit':
                    for job in db.execute('SELECT id,payload,status FROM jobs ORDER BY created ASC'):
                        if json.loads(job['payload']).get('_request_id')==rid:
                            result={'ok':True,'data':{'id':job['id'],'status':job['status']}}
                            db.execute('UPDATE command_receipts SET result=? WHERE id=?',(json.dumps(result),rid));return result
                return {'ok':False,'error':'outcome_unknown','message':'Önceki isteğin sonucu doğrulanamadı. İşlem otomatik tekrarlanmadı.'}
            db.execute('INSERT INTO command_receipts VALUES(?,?,NULL,?)',(rid,digest,time.time()))
        try:result={'ok':True,'data':_perform(controller,op,data,rid)}
        except (ValueError,KeyError,TypeError) as exc:
            result={'ok':False,'error':'invalid_request','message':str(exc)}
        with store.connect() as db:db.execute('UPDATE command_receipts SET result=? WHERE id=?',(json.dumps(result,ensure_ascii=False),rid))
        return result
