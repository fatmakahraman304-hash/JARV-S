"""Embedded operations share the TaskEngine worker capacity."""
def register(engine,name,handler):
    with engine._lock:
        engine._workspace_handlers[name]=handler
        engine._wake.set()


def enqueue(engine,name,reference,title,resource_group=None):
    with engine._lock:
        for task in engine.store.all():
            spec=task.get('workspace') or {}
            names={'workspace','umay'} if name=='workspace' else {name}
            if spec.get('name') in names and spec.get('reference')==reference:
                if resource_group and not spec.get('resource_group') and task['status'] in ('queued','scheduled','waiting_quota'):
                    engine.store.update(task['id'],workspace=dict(spec,resource_group=resource_group))
                    return engine.store.get(task['id'])
                return task
        spec={'name':name,'reference':reference}
        if resource_group:spec['resource_group']=resource_group
        return engine.start(title,deliver='silent',origin='workspace',extra={'workspace':spec})


def resource_busy(engine,task):
    group=(task.get('workspace') or {}).get('resource_group')
    if not group:return False
    return any(worker.is_alive() and ((engine.store.get(identifier) or {}).get('workspace') or {}).get('resource_group')==group
               for identifier,worker in engine._workers.items())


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
