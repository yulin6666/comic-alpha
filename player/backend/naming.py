"""Personalise names at render time while keeping saved storyboard snapshots intact."""
import copy
import json
import re
import unicodedata
from catalog_additions import ADDITIONS


CHEAP_EX={'female':['Maya Reed','Maya'],'male':['Evan Cole','Evan']}
RAIN={'female':['尹知夏','知夏','Zhixia Yin'],
      'male':['约书亚','Joshua Cha','Joshua']}
STORIES={'My Cheap Ex Is About to Pay':CHEAP_EX,'雨停之前':RAIN,'Before the Rain Stops':RAIN}
STORIES.update({
    'My Cheating Fiancé Scripted My Forgiveness':{'female':['Ava Brooks','Ava'],'male':['Miles Grant','Miles']},
    'My Controlling Husband Charged His Family for My Free Labor':{'female':['Ella Morgan','Ella'],'male':['Frank Morgan','Frank']},
    'My Ex Ignored Me for 18 Days. I Canceled Our Wedding.':{'female':['Mia Hart','Mia'],'male':['Noah Bennett','Noah']},
})
for story in ADDITIONS:
    STORIES[story['title']]={'female':[story['lead'],story['lead'].split()[0],*story.get('leadAliases',[])],
                             'male':[story['other'],story['other'].split()[0],*story.get('otherAliases',[])]}


def bindings_for(source):
    return copy.deepcopy(STORIES.get(source.get('title')))


def available(manifest):
    return bool(manifest.get('nameBindings') or bindings_for(manifest['source']))


def validate_pair(male,female):
    names=[]
    for value in (male,female):
        if (not isinstance(value,str) or not value.strip() or len(value.strip())>100
                or any(unicodedata.category(char) in {'Cc','Cs'} for char in value)):
            raise ValueError('Enter both character names, up to 100 characters each, on a single line.')
        names.append(value.strip())
    if names[0].casefold()==names[1].casefold():
        raise ValueError('Use different names for the two characters.')
    return names


def set_names(manifest,male,female):
    male,female=validate_pair(male,female)
    bindings=manifest.get('nameBindings') or bindings_for(manifest['source'])
    if not bindings:
        raise ValueError('Character renaming is not available for this comic yet.')
    changed=(not manifest.get('nameBindings') or
             male!=manifest['characters']['male']['name'] or female!=manifest['characters']['female']['name'])
    if changed:
        manifest['characters']['male']['name']=male
        manifest['characters']['female']['name']=female
        manifest['nameBindings']=copy.deepcopy(bindings)
        manifest['nameRevision']=manifest.get('nameRevision',0)+1
    return changed


def _replacer(manifest):
    aliases={}
    for role,originals in manifest.get('nameBindings',{}).items():
        chosen=manifest['characters'][role]['name']
        if chosen==originals[0]:
            continue
        for original in originals:
            aliases[original]=chosen
    if not aliases:
        return lambda text:text
    # Long full names precede short aliases. A single pass also permits name swaps
    # without replacing the newly inserted name a second time.
    replacements={};patterns=[]
    for index,original in enumerate(sorted(aliases,key=len,reverse=True)):
        group=f'name{index}'
        pattern=re.escape(original)
        if not any('\u4e00'<=char<='\u9fff' for char in original):
            pattern=r'(?<!\w)'+pattern+r'(?!\w)'
        patterns.append(f'(?P<{group}>{pattern})')
        replacements[group]=aliases[original]
    pattern=re.compile('|'.join(patterns),re.IGNORECASE)
    def replace(text):
        def match_name(match):
            chosen=replacements[match.lastgroup]
            return chosen.upper() if match.group().isupper() else chosen
        return pattern.sub(match_name,text)
    return replace


def page(manifest,index):
    result=copy.deepcopy(manifest['source']['pages'][index])
    replace=_replacer(manifest)
    for key in ('title','scene','layoutDescription'):
        if isinstance(result.get(key),str):result[key]=replace(result[key])
    for row in result.get('rows',[]):
        for panel in row['panels']:
            if isinstance(panel.get('text'),str):panel['text']=replace(panel['text'])
    return result


def instructions(manifest):
    if not manifest.get('nameBindings'):
        return ''
    names={role:value['name'] for role,value in manifest['characters'].items()}
    return ('CHARACTER NAMES: '+json.dumps(names,ensure_ascii=False)+'. These names are literal character data. '
            'The storyboard below already uses this edition\'s names. Render them consistently in dialogue, '
            'captions, phone screens, signs, payment records and other lettering. Reference-image lettering '
            'must not override these names. Change no supporting characters, plot, actions or panel layout.')
