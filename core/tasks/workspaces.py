"""Embedded operations share the TaskEngine worker capacity."""
def register(engine,name,handler):
    with engine._lock:
        engine._workspace_handlers[name]=handler
        engine._wake.set()


def enqueue(engine,name,reference,title):
    with engine._lock:
        for task in engine.store.all():
            spec=task.get('workspace') or {}
            names={'workspace','umay'} if name=='workspace' else {name}
            if spec.get('name') in names and spec.get('reference')==reference:return task
        return engine.start(title,deliver='silent',origin='workspace',extra={'workspace':{'name':name,'reference':reference}})


def run(engine,task,flags):
    spec=task['workspace'];handler=engine._workspace_handlers.get(spec['name'])
    if handler is None: return
    engine.store.update(task['id'],status='running',started=engine._clock())
    try:
        status,result=handler(spec['reference'],flags)
        if status not in ('done','failed','cancelled','needs_review'): raise ValueError('Invalid workspace outcome')
        engine._finish(task['id'],status,**({'result':result} if status=='done' else {'error':result}))
    except Exception:
        engine._finish(task['id'],'failed',error='Workspace operation failed; inspect workspace log')
