"""FRIDAY's own command center is available from the voice tool registry."""
PLUGIN={'name':'friday_workspace','description':'Open FRIDAY command center, list all agents and enabled tools, start a persistent code/research/media task, inspect its result, or cancel it. Tasks share the laptop and phone command center.',
 'parameters':{'type':'OBJECT','properties':{'action':{'type':'STRING','enum':['open','status','catalog','health','start','job','cancel']},
 'task':{'type':'STRING'},'role':{'type':'STRING'},'project_id':{'type':'STRING'},'job_id':{'type':'STRING'}},'required':['action']}}


def run(parameters,player=None,session_memory=None):
    try:
        import json,uuid
        action=parameters.get('action')
        if action=='open':
            show=getattr(player,'show_second_brain',None)
            if callable(show):show();return 'FRIDAY komuta merkezi açılıyor.'
            return 'FRIDAY komuta merkezini masaüstü veya telefon arayüzünden açabilirsin.'
        from core.workspace_commands import dispatch
        if action=='start':
            task=str(parameters.get('task') or '').strip()
            if not task:return 'Yapılacak görevi belirt.'
            payload={'prompt':task}
            for key in ('role','project_id'):
                if parameters.get(key):payload[key]=parameters[key]
            command={'op':'submit','data':{'kind':'agent','payload':payload,'source':'voice'},'request_id':uuid.uuid4().hex}
        elif action in ('status','catalog','health'):command={'op':action}
        elif action in ('job','cancel'):
            command={'op':action,'data':{'id':parameters.get('job_id','')},'request_id':uuid.uuid4().hex}
        else:return 'Desteklenmeyen FRIDAY işlemi.'
        result=dispatch(command,player=player)
        if action=='catalog':
            data=result['data'];return json.dumps({'agents':data['agents'],'tools':[{'name':t['name'],'description':t['description']} for t in data['tools']]},ensure_ascii=False)[:12000]
        return json.dumps(result,ensure_ascii=False)[:12000]
    except Exception as exc:return 'FRIDAY işlemi yürütülemedi · '+type(exc).__name__
