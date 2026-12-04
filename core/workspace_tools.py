"""Connect workspace agents to FRIDAY's enabled action/plugin registries."""
BLOCKED={'friday_workspace','second_brain'}


def catalog(player,query=''):
    function=getattr(player,'tool_catalog',None)
    if not callable(function):return []
    needle=str(query).casefold()
    return [{'name':d['name'],'description':d.get('description',''),'parameters':d.get('parameters',{})}
            for d in function() if d.get('name') not in BLOCKED and
            (not needle or needle in (d.get('name','')+' '+d.get('description','')).casefold())]


def run(runtime,job,name,arguments):
    player=getattr(runtime,'player',None)
    if name not in {d['name'] for d in catalog(player)}:raise ValueError('FRIDAY aracı etkin değil veya kullanılamıyor')
    if not isinstance(arguments,dict):raise ValueError('Araç parametreleri nesne olmalı')
    if not runtime.permission(job['id'],'friday_tool:'+name,arguments):raise ValueError('Araç işlemi reddedildi')
    runtime.check(job['id'])
    return {'answer':str(player.run_tool(name,arguments))}
