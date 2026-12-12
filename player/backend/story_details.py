"""Reader-facing introductions, curated separately from immutable drawing scripts.

Add a title here when publishing another story. Never expose raw guide/character
instructions: those contain appearance notes, branch state and ending spoilers.
"""
from copy import deepcopy
from catalog_additions import ADDITIONS

GROUPS = [
    {'id':'being-seen','title':'Husband Stories','description':'Marriage, unequal expectations and speaking up at home.','hint':'Marriage & daily life','tone':'gold'},
    {'id':'moving-on','title':'Ex-Boyfriend Stories','description':'Breakups, betrayal and taking your life back.','hint':'Breakups & betrayal','tone':'rose'},
    {'id':'trust','title':'Best Friend Stories','description':'Friendship, broken trust and boundaries that matter.','hint':'Friendship & boundaries','tone':'lavender'},
]

# This is the public publication allowlist, not an index of the private library.
STORIES = {
    'cheap-ex': {
        'title': 'My Cheap Ex Is About to Pay',
        'category': 'Supernatural payback',
        'subtitle': 'He lived on her sacrifices. Now she can claim them back.',
        'cover': '/static/assets/cheap-ex-cover.png',
    },
    'cheating-fiance': {
        'title': 'My Cheating Fiancé Scripted My Forgiveness',
        'category': 'Cheating exposed',
        'subtitle': 'His apology is staged. Her evidence is real.',
        'cover': '/static/assets/cheating-fiance-cover.png',
    },
    'controlling-husband': {
        'title': 'My Controlling Husband Charged His Family for My Free Labor',
        'category': 'Financial control',
        'subtitle': 'He called her work worthless. His family was paying him for it.',
        'cover': '/static/assets/controlling-husband-cover.png',
    },
    'eighteen-days': {
        'title': 'My Ex Ignored Me for 18 Days. I Canceled Our Wedding.',
        'category': 'Silent treatment · Clean break',
        'subtitle': 'He finally shows up. She has already called off the wedding.',
        'cover': '/static/assets/eighteen-days-cover.png',
    },
}

for slug in ('cheap-ex','cheating-fiance','eighteen-days'):
    STORIES[slug]['group']='moving-on'
STORIES['controlling-husband']['group']='moving-on'
STORIES['cheating-fiance']['displayTitle']='He Scripted My Forgiveness'
STORIES['eighteen-days']['displayTitle']='18 Days of Silence. No Wedding.'
STORIES['controlling-husband']['displayTitle']='He Charged for My Free Labor'

INTRODUCTIONS = {
    'My Cheap Ex Is About to Pay': {
        'teaser': 'A photographer discovers that her ex’s lavish life was funded by everything she gave up. Now she can claim it back.',
        'genre': 'Supernatural revenge',
        'paragraphs': [
            'Maya Reed is a commercial photographer who turned down a job offer in Paris to stay with Evan Cole. For three years, her work and sacrifices helped build his success, but she never received the credit.',
            'Now her ex wants her back, and even his proposal comes with a request to split the cost of her ring. Then a mysterious ledger appears on her phone: her lost opportunities funded his luxury, and she can finally claim them back.',
        ],
        'characters': [
            {'name': 'Maya Reed', 'role': 'Your lead · A commercial photographer'},
            {'name': 'Evan Cole', 'role': 'Her ex · Enjoying the success she helped build'},
        ],
    },
    'My Cheating Fiancé Scripted My Forgiveness': {
        'teaser': 'A livestreamed apology. A cheating fiancé. And the footage he never expected her to keep.',
        'genre': 'Wedding betrayal · Public reckoning',
        'paragraphs': [
            'Ava Brooks is a creator and video editor whose account existed long before her relationship with Miles Grant. After four years together and a year of engagement, they are about to marry at a waterfront hotel in Miami.',
            'The night before the wedding, Ava found uncut footage of Miles kissing her best friend and maid of honor, Jade—and a honeymoon booking in their names. Now Miles has scripted a livestreamed apology, complete with a cue card telling Ava to forgive him. She has the original files. You choose what she reveals first.',
        ],
        'characters': [
            {'name': 'Ava Brooks', 'role': 'Your lead · A creator with the original footage'},
            {'name': 'Miles Grant', 'role': 'Her fiancé · Directing his own public apology'},
        ],
    },
    'My Controlling Husband Charged His Family for My Free Labor': {
        'teaser': 'She has spent years caring for his home and mother. At a family dinner, she discovers who has been getting paid.',
        'genre': 'Financial control · Taking back independence',
        'paragraphs': [
            'Ella Morgan has been married to Frank for seven years and spent six of them running their home and caring for his mother, Rosa, without pay. Frank controls the money and insists that Ella contributes nothing.',
            'At a Saturday family dinner, Frank humiliates her over a six-dollar coffee. Then his sister Nina asks about the $1,800 she sends every month for their mother’s care. Frank claimed he was paying Ella. Ella has never received it. She pulls up a chair and starts asking questions. You choose where she begins.',
        ],
        'characters': [
            {'name': 'Ella Morgan', 'role': 'Your lead · Years of unpaid care work'},
            {'name': 'Frank Morgan', 'role': 'Her husband · Controlling the family money'},
        ],
    },
    'My Ex Ignored Me for 18 Days. I Canceled Our Wedding.': {
        'teaser': 'After eighteen days of silence, her ex arrives dressed for their wedding. She has already made other plans.',
        'genre': 'Silent treatment · A clean break',
        'paragraphs': [
            'Mia Hart and Noah Bennett were together for three years and engaged for eight months. Noah uses silence to make Mia give in. This time, he has ignored her for eighteen days.',
            'On Tuesday, Mia canceled their Saturday wedding and sent a clear breakup message. Noah left it unanswered. Now he arrives at the restaurant in a tuxedo, expecting the ceremony to go ahead. Mia has booked dinner with twelve friends and family instead. The breakup is decided; you choose how she faces him.',
        ],
        'characters': [
            {'name': 'Mia Hart', 'role': 'Your lead · Moving forward on her own terms'},
            {'name': 'Noah Bennett', 'role': 'Her ex-fiancé · Expecting her to wait'},
        ],
    },
}


for entry in ADDITIONS:
    STORIES[entry['id']]={key:entry[key] for key in ('title','displayTitle','group','category','subtitle')}
    STORIES[entry['id']]['cover']=f"/static/assets/{entry['id']}-cover.webp"
    INTRODUCTIONS[entry['title']]={
        'teaser':entry['subtitle'],'genre':entry['category'],
        'paragraphs':[entry['background'],entry['premise']],
        'characters':[{'name':entry['lead'],'role':'Your lead · '+entry['leadRole']},
                      {'name':entry['other'],'role':entry['otherRole']}],
    }

# Each story has its own action-based cover; versioned URLs avoid stale artwork.
for slug,details in STORIES.items():
    details['cover']=f'/static/assets/{slug}-scene-cover-v2.webp'


def introduction(title):
    return deepcopy(INTRODUCTIONS.get(title))
