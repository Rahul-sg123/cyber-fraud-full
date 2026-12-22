"""Per-question, isolated WebMind index and extractive response."""
from pathlib import Path
from tempfile import TemporaryDirectory
import secrets
import re

from webmind.sdk import WebMind
from webmind.core.config import config_from_dict


async def answer(question, facts, email):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        docs = root / 'facts'
        docs.mkdir()
        for i, fact in enumerate(facts):
            (docs / f'record{i}.txt').write_text(fact, encoding='utf8')
        cfg = config_from_dict({
            'app': {'name':'cyberguard','data_dir':str(root/'data')},
            'database': {'url':'sqlite:///'+(root/'index.db').as_posix(),'auto_migrate':True},
            'object_store': {'provider':'local','path':str(root/'objects')},
            'llm': {'provider':'none'}, 'embeddings': {'provider':'hashing'},
            'policy_model':2,
            'security': {'authentication':{'mode':'host_application','jwt':{'secret':secrets.token_hex(32)}},
                         'roles':{'public':{},'investigator':{'capabilities':['chat','search','documents:read']}}},
            'sources':[{'id':'evidence','type':'filesystem','path':str(docs),
                        'patterns':['**/*.txt'],'access':{'visibility':'restricted','roles':['investigator']}}]
        },base_dir=root)
        async with WebMind(cfg) as sdk:
            await sdk.sync()
            query = re.sub(r"(?i)fraudster|fraudestor|scammer|suspect","recipient",question)
            query = re.sub(r"(?i)\b(scores|transactions|victims)\b",lambda m:m[0][:-1],query)
            terms = set(re.findall(r'\w+',query.lower())) - set(
                'what when who where was the this is in do any of a for about tell me show are has have it to how did does case'.split())
            if terms:
                hits = await sdk.search(' '.join(sorted(terms)),user_id=email,roles=['investigator'],top_k=8)
                ranked = [(len(terms.intersection(re.findall(r'\w+',h.text.lower()))),h.text) for h in hits]
                best = max((n for n,_ in ranked),default=0)
                if best:
                    return '\n\n'.join(s for n,s in ranked if n==best)[:2400]
            return 'No matching evidence in this case. Try victim contact, transfer, risk or other cases.'
