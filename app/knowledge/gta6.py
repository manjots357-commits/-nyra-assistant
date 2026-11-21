"""
GTA 6 clipping plan knowledge (Manjot's Content Rewards plan).
Full module spec: docs/NYRA_GTA6_MODULE.md (campaign snapshot Nov 2026).

Spoken Punjabi answers for questions about the GTA 6 clipping plan:
campaigns, streamers, rules, posting time, editing and the game itself.
The same plan is also saved in personal memory (project
"gta6_clipping_earning"); this module answers instantly, offline.
"""
from __future__ import annotations

import re

GAME = (
    "GTA 6 Rockstar Games di game aa. Kahani Leonida state vich, Vice City vich hai, "
    "do main kirdaar Lucia te Jason ne. PS5 te Xbox Series X|S te aundi aa, "
    "Rockstar ne release date 19 November 2026 rakhi si."
)

CAMPAIGNS = (
    "Content Rewards te tuhade GTA 6 campaigns: LACY GTA VI Marathon, 12,500 dollar pool, "
    "open te joined. SypherPK, 2 dollar per 1000 views, 7,500 budget, open te joined. "
    "ClipUp Logo campaign open aa, bas logo laauna. Lauren Hamden 1.50 dollar per 1000, "
    "hale join nahi kita. RUCKUS, Bobby Van Riper, Lucky Latvian te BICHOU di clip limit "
    "poori ho gayi. Campaigns badalde rehnde ne, ik vaari site te check kar lo."
)

STREAMERS = (
    "Clip karan layi streamers: LACY, SypherPK, Lucky Latvian te Bichouu, sab Twitch te. "
    "Kaho 'NYRA lacy di stream record kar', main 3 minute awaaz samet record kar dangi."
)

RULES = (
    "Submit rules: post karan ton 30 minute de andar submit karo, sirf public link. "
    "Ik post sirf ik campaign vich. Views da intezaar na karo, turant submit karo. "
    "YouTube te Made for kids hamesha No, Public, custom thumbnail. "
    "Thumbnail vich koi ganda frame nahi, te koi fake views nahi."
)

TIMING = (
    "Post karan da time: India vich raat 9 vaje ton 2 vaje tak, "
    "us vele America vich log jaage hunde ne. Te post ton baad 30 minute de andar submit karo."
)

WORKFLOW = (
    "Kamm da tareeka: streamer live check karo, main 3 minute stream record karangi, "
    "fer best 60 second labh ke 1080 by 1920 Short banaangi, upar peeli hook line naal, "
    "te 1280 by 720 thumbnail. Sab kuch Desktop de GTA 6 folder vich. "
    "Upload te submit tusi aap karna."
)

HOOKS = (
    "Hook ideas: 'streamer da naam, kamm, IN GTA 6'. 'IS INSANE' ja 'IS BROKEN'. "
    "'GTA 6 kujh IS TOO REAL'. 'AFTER X HOURS NO SLEEP'. 'PASSES OUT LIVE'. "
    "Title: GTA 6, hook, hashtag streamer, hashtag GTA6, hashtag shorts."
)

DONE = (
    "Hun tak bane Shorts: LACY GTA6, LACY GYM, LACY MORNING te LACY FIGHT GYM upload ho gaye. "
    "BICHOU upload hoya par campaign limit poori. LACY SLEEP Short da upload baaki aa."
)

CHANNEL = (
    "Tuhada channel Cyber Singh GTA 6 aa, te Content Rewards username manjots5f. "
    "Kamai views de hisaab naal, per 1000 views."
)

PLAN = (
    "Tuhada GTA 6 plan: Twitch streamers di stream record karo, best moment da Short te thumbnail banao, "
    "Cyber Singh GTA 6 channel te upload karo, te 30 minute de andar Content Rewards te submit karo. "
    "Puchho: campaigns, streamers, rules, hooks, ja kehde Shorts ban gaye."
)

_TOPICS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"campaign|kaimpen|whop|content\s*rewards?|clipup|ruckus|sypher|lauren|budget|limit|paise|earn|kamai|rate|per\s*1000|dollar"), CAMPAIGNS),
    (re.compile(r"streamer|lacy|latvian|bichou|caseoh|kai\s*cenat|xqc|kis\s+de|kihde|twitch"), STREAMERS),
    (re.compile(r"rule|niyam|submit|logo|made\s+for\s+kids|public"), RULES),
    (re.compile(r"\btime\b|samaa|kitne\s+vaje|vele|post\s+kad[oa]n?|kad[oa]n?\s+post"), TIMING),
    (re.compile(r"hook|title|heading"), HOOKS),
    (re.compile(r"ban\s*gaye|bane|done|ho\s+gaye|uploaded|pending|baaki"), DONE),
    (re.compile(r"channel|username|account"), CHANNEL),
    (re.compile(r"edit|capcut|short\s+kive|thumbnail|kive|kiven|tareeka|process|workflow"), WORKFLOW),
    (re.compile(r"release|game\s+ki|story|kahani|lucia|jason|leonida|vice\s*city|ps5|xbox"), GAME),
]


def answer_gta6_query(text: str) -> str:
    t = (text or "").lower()
    parts = [ans for pat, ans in _TOPICS if pat.search(t)]
    if not parts:
        return PLAN
    # one topic only: shorter reply = faster speech
    seen: list[str] = []
    for p in parts:
        if p not in seen:
            seen.append(p)
    return seen[0]
