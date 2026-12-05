"""Role routing with existing FRIDAY credentials; no keys reach the workspace."""
from __future__ import annotations
import json
import threading
import time
from contextlib import nullcontext
ROLES={'general':'Genel asistan','coding':'Kodlama','research':'Araştırma','fast':'Hızlı işler','vision':'Görsel analiz','review':'Hakem ve kalite'}
_lock=threading.Lock()
_active={}
_recent=[]


def workload(role):
    if role in ROLES: return role
    groups={'coding':('kod','gelistirme','mimari','performans','guvenlik','veri'),
            'research':('web','haber','trend','rakip','hukuk','finans','youtube'),
            'vision':('gorsel','fotograf','masaustu','pc','video'),
            'review':('kalite','hakem'),'fast':('ceviri','altyazi','baslik','yardim')}
    return next((key for key,items in groups.items() if role in items),'general')


def providers():
    from memory.config_manager import get_providers,get_provider_config,load_api_keys
    from providers import registry
    config=load_api_keys();out=[]
    if not config.get('local_only') and config.get('gemini_api_key'):
        out.append({'id':'gemini','name':'Gemini','model':'FRIDAY model sırası','tools':True,'vision':True,'local':False})
    for pid in (get_providers().get('creds') or {}):
        decl=registry.get_declaration(pid)
        if not decl or decl.get('kind')!='llm': continue
        cfg=get_provider_config(pid);entry=registry.catalog_entry(pid);local=entry.get('local') is True
        if (config.get('local_only') and not local) or registry.missing_fields(pid,cfg): continue
        model=str(cfg.get('model') or entry.get('model') or '').strip()
        if not model or (not local and not cfg.get('api_key')): continue
        out.append({'id':pid,'name':entry.get('label') or pid,'model':model,'tools':cfg.get('tools',True) is not False,
                    'vision':str(cfg.get('vision','')).lower() in ('true','1'),'local':local})
    return out


def snapshot():
    from memory.config_manager import get_workspace_routing
    with _lock: active,recent=dict(_active),list(_recent)
    return {'roles':ROLES,'routing':get_workspace_routing(),'providers':providers(),'active':active,'recent':recent[-30:]}


def candidates(role,explicit='',vision=False,tools=False):
    from memory.config_manager import get_workspace_routing,get_coding_provider,get_sidecar_provider,get_pipeline
    wanted=explicit or get_workspace_routing().get(role,'')
    rows=[p for p in providers() if (not wanted or p['id']==wanted) and (not vision or p['vision']) and (not tools or p['tools'])]
    preferred=get_coding_provider() if role=='coding' else get_sidecar_provider() if role in ('research','review') else get_pipeline().get('llm')
    with _lock: loads=dict(_active)
    rows.sort(key=lambda p:(loads.get(p['id'],0),p['id']!=preferred))
    return [p['id'] for p in rows]


def turns_from_messages(messages):
    system=[];turns=[];names={}
    for m in messages:
        role=m.get('role')
        if role=='system': system.append(str(m.get('content') or ''))
        elif role=='user': turns.append({'role':'user','text':m.get('content') if isinstance(m.get('content'),str) else '', 'content':m.get('content') or ''})
        elif role=='assistant':
            calls=[]
            for call in m.get('tool_calls') or []:
                fn=call['function'];args=fn.get('arguments') or '{}';args=json.loads(args) if isinstance(args,str) else args
                if not isinstance(args,dict): raise ValueError('Araç argümanları nesne olmalı')
                names[call['id']]=fn['name'];calls.append({'id':call['id'],'name':fn['name'],'args':args,'sig':call.get('friday_signature','')})
            turns.append({'role':'model','text':m.get('content') or '', 'calls':calls})
        elif role=='tool':
            tid=m.get('tool_call_id');name=names.get(tid)
            if not name: raise ValueError('Araç sonucu çağrısıyla eşleşmiyor')
            row={'id':tid,'name':name,'result':m.get('content') or ''}
            if turns and turns[-1]['role']=='tool': turns[-1]['results'].append(row)
            else: turns.append({'role':'tool','results':[row]})
    return '\n\n'.join(system),turns


def clean_messages(messages):
    out=[]
    for m in messages:
        row={k:m[k] for k in ('role','content','tool_call_id') if k in m}
        if m.get('tool_calls'):
            row['tool_calls']=[dict(id=c['id'],type=c.get('type','function'),function=c['function']) for c in m['tool_calls']]
        out.append(row)
    return out


def message(messages,tools=None,role='general',provider=''):
    from core import gemini
    from core.tasks import brain
    from memory.config_manager import get_provider_config
    from providers import registry
    role=workload(role);system,turns=turns_from_messages(messages)
    decls=[t['function'] for t in tools or []]
    vision=any(isinstance(m.get('content'),list) and any(p.get('type')=='image_url' for p in m['content']) for m in messages)
    routes=candidates(role,provider,vision,bool(tools))
    local_ids={p['id'] for p in providers() if p.get('local')}
    if not routes: raise ValueError('Bu görev için uygun model yapılandırılmamış. FRIDAY Motor ve Sağlayıcılar ayarlarını kontrol et.')
    for pid in routes:
        started=time.monotonic();status='error'
        with _lock: _active[pid]=_active.get(pid,0)+1
        try:
            from core.workspace_resources import check_cancelled
            check_cancelled()
            if pid=='gemini':
                tier=gemini.FAST if role=='fast' else gemini.SMART;reply=None
                for model in gemini.usable_rungs([m for m in gemini._LADDERS[tier] if m!=gemini.LIVE and not m.startswith('prov:')]):
                    try: reply=brain._ask_gemini(model,system,turns,decls);break
                    except Exception as exc:
                        if gemini.is_quota_error(str(exc)): gemini._cool(model)
                        if gemini.is_key_error(str(exc)): break
                if reply is None: raise ValueError('Gemini yanıt vermedi')
            else:
                cfg=dict(get_provider_config(pid),aether_role='coding' if role=='coding' else 'research' if role in ('research','review') else 'fast')
                llm=registry.build(pid,cfg);caps=getattr(llm,'caps',{})
                if tools and (not caps.get('tools') or (type(caps.get('max_tools')) is int and len(tools)>caps['max_tools'])): raise ValueError('Araç kapasitesi yetersiz')
                from core.workspace_resources import gpu_slot
                with (gpu_slot(timeout=120) if pid in local_ids else nullcontext()):
                    text,calls=llm.complete(clean_messages(messages),tools=tools or None,timeout=120)
                reply={'text':text or '', 'calls':[{'id':c.id,'name':c.name,'args':c.args or {},'sig':''} for c in calls or []]}
            if not reply.get('text') and not reply.get('calls'): raise ValueError('Boş model yanıtı')
            result={'role':'assistant','content':reply.get('text') or '', 'friday_route':pid}
            if reply.get('calls'):
                result['tool_calls']=[{'id':c['id'],'type':'function','friday_signature':c.get('sig',''), 'function':{'name':c['name'],'arguments':json.dumps(c.get('args') or {},ensure_ascii=False)}} for c in reply['calls']]
            status='success';return result
        except Exception:
            from core.workspace_resources import check_cancelled
            check_cancelled()
            continue
        finally:
            with _lock:
                _active[pid]-=1
                _recent.append({'provider':pid,'role':role,'status':status,'elapsed_ms':round((time.monotonic()-started)*1000),'at':time.time()});del _recent[:-100]
    raise ValueError('Yapılandırılmış modeller yanıt vermedi. Anahtar, kota ve model yeteneklerini kontrol et.')
