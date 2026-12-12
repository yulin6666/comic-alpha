"""Independent PanelPlay routing contract: v1 two choices, v2 1–3 labels."""
import copy
import re


def validate_interaction(value, pages):
    if value is None:
        return None
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version'] not in {1,2}:
        raise ValueError('Invalid interactive story format.')
    ids=value.get('pageIds')
    nodes=value.get('nodes')
    if not isinstance(ids,list) or len(ids)!=len(pages) or not all(isinstance(i,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,80}',i) for i in ids) or len(set(ids))!=len(ids):
        raise ValueError('Story page IDs do not match the pages. Check the connections.')
    if not isinstance(nodes,dict) or set(nodes)!=set(ids) or value.get('startPageId') not in ids:
        raise ValueError('Set a valid starting page and page connections.')
    for index,identity in enumerate(ids):
        node=nodes[identity]
        if not isinstance(node,dict) or type(node.get('ending')) is not bool or not isinstance(node.get('choices'),list):
            raise ValueError(f'Invalid ending settings on page {index+1}.')
        choices=node['choices']
        if node['ending']:
            if choices:raise ValueError(f'Page {index+1} is an ending and cannot have next choices.')
            replay=node.get('replay',[])
            if not isinstance(replay,list) or len(replay)>3:raise ValueError(f'Invalid replay links on page {index+1}.')
            targets=[]
            for number,entry in enumerate(replay):
                if not isinstance(entry,dict) or entry.get('id')!='R'+str(number+1) or not isinstance(entry.get('text'),str) or not 1<=len(entry['text'].strip())<=120:
                    raise ValueError(f'Replay links on page {index+1} need text and a valid target.')
                if entry.get('action')=='previous':
                    if entry.get('targetPageId') is not None:raise ValueError('A previous-page replay link cannot also have a fixed target.')
                    targets.append('@previous');continue
                if entry.get('targetPageId') not in ids or entry['targetPageId']==identity:
                    raise ValueError(f'Replay links on page {index+1} need text and a valid target.')
                targets.append(entry['targetPageId'])
            if len(set(targets))!=len(targets):raise ValueError(f'Replay links on page {index+1} must be unique.')
            continue
        if (value['version']==1 and len(choices)!=2) or (value['version']==2 and not 1<=len(choices)<=3):
            raise ValueError(f'Page {index+1} requires '+('two choices.' if value['version']==1 else '1–3 choices.'))
        targets=[]
        for number,choice in enumerate(choices):
            if not isinstance(choice,dict) or choice.get('id')!=chr(65+number):
                raise ValueError(f'Invalid choice ID on page {index+1}.')
            text=choice.get('text')
            target=choice.get('targetPageId')
            if not isinstance(text,str) or not text.strip() or len(text)>120:
                raise ValueError(f'Choice {choice["id"]} on page {index+1} needs 1–120 characters.')
            if target not in ids or target==identity:
                raise ValueError(f'Choice {choice["id"]} on page {index+1} must lead to another page.')
            targets.append(target)
        if len(set(targets))!=len(targets):
            raise ValueError(f'Choices on page {index+1} must lead to different pages.')
    return copy.deepcopy(value)


def validate_guide(value):
    if value is None:return None
    if not isinstance(value,dict) or value.get('version')!=1:raise ValueError('Invalid story introduction format.')
    for key,limit in [('title',200),('description',3000),('buttonText',50)]:
        if not isinstance(value.get(key),str) or not 1<=len(value[key].strip())<=limit:
            raise ValueError('Complete the introduction title, description and start button.')
    instructions=value.get('instructions',[])
    characters=value.get('characters',[])
    if not isinstance(instructions,list) or len(instructions)>30 or not all(isinstance(i,str) and len(i)<=2000 for i in instructions):raise ValueError('Invalid story instructions.')
    if not isinstance(characters,list) or len(characters)>30 or not all(isinstance(c,dict) and isinstance(c.get('name'),str) and len(c['name'])<=200 and isinstance(c.get('description'),str) and len(c['description'])<=2000 for c in characters):raise ValueError('Invalid character introduction.')
    return copy.deepcopy(value)
