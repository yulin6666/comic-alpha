"""A validated, durable route independent of the set of generated branch images."""
from storage import LOCK, load
from generation import save


def validate_route(source, route):
    graph=source.get('interaction')
    ids=graph['pageIds'] if graph else [str(i) for i in range(len(source['pages']))]
    start=graph['startPageId'] if graph else ids[0]
    if not isinstance(route,list) or not 1<=len(route)<=500 or route[0]!=start or any(not isinstance(i,str) or i not in ids for i in route):
        raise ValueError('Your reading path must start at the beginning of the story.')
    for previous,current in zip(route,route[1:]):
        allowed=[c['targetPageId'] for c in graph['nodes'][previous]['choices']] if graph else ([ids[ids.index(previous)+1]] if ids.index(previous)+1<len(ids) else [])
        if current not in allowed:
            raise ValueError('This reading path contains unconnected pages. Please choose again.')
    return [ids.index(i) for i in route]


def update(identity, body):
    route=body.get('route')
    with LOCK:
        work=load('productions',identity)
        validate_route(work['source'],route)
        work['reading']={'route':route}
        save(work)
    return work
