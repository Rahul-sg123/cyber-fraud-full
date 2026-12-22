"""Parse supported investigator filters without running model-generated queries."""
import operator
import re
from decimal import Decimal

TYPES = {
    'atm': ('ATM withdrawal',), 'withdrawal': ('ATM withdrawal',),
    'restaurant': ('Restaurant payment',), 'shop': ('Shop payment',),
    'merchant': ('Merchant','Merchant payment'), 'wallet': ('Wallet top-up',),
    'utility': ('Utility bill',), 'upi': ('UPI',), 'imps': ('IMPS',), 'neft': ('NEFT',),
    'onward': ('Onward','UPI','IMPS','NEFT'),
}


def select_records(question,nodes,edges,risk):
    text = question.lower().replace(',','')
    labels = []
    categories = set()
    for word,values in TYPES.items():
        if re.search(r'\b'+word+r's?\b',text):
            categories.update(values)
    if categories:
        exclude = bool(re.search(r'\b(exclude|excluding|without|except)\b',text))
        edges = [e for e in edges if (e['category'] in categories)!=exclude]
        labels.append(('Except ' if exclude else '')+', '.join(sorted(categories)))
    for match in re.finditer(r'\b(?:(from|to|account|involving)\s+)?([a-z][a-z0-9-]*\d[a-z0-9-]*)\b',text):
        direction,key = match.groups()
        key = key.upper()
        if key not in nodes and not direction and not key.startswith(('ACC','LINK','END','DEMO','ALT','ATM','H1-','H2-')):
            continue
        if key.startswith('INR'):
            continue
        edges = [e for e in edges if key in ([e['src']] if direction=='from' else
                                              [e['dst']] if direction=='to' else [e['src'],e['dst']])]
        if risk:
            nodes = {k:v for k,v in nodes.items() if k==key}
        labels.append((direction or 'involving')+' '+key)
    date = re.search(r'\b\d{4}-\d\d-\d\d\b',text)
    if date:
        edges = [e for e in edges if e['stamp'][:10]==date[0]]
        labels.append(date[0])
    times = re.findall(r'\b(?:[01]?\d|2[0-3]):[0-5]\d\b',text)
    if times:
        lo,hi = times[0].zfill(5),times[-1].zfill(5)
        if len(times)==1:
            if 'before' in text or 'until' in text:
                lo='00:00'
            elif 'after' in text or 'from' in text:
                hi='23:59'
        edges = [e for e in edges if lo<=e['stamp'][11:16]<=hi]
        labels.append(f'{lo}–{hi} IST')
    if risk and (categories or date or times):
        ids = {e[k] for e in edges for k in ('src','dst')}
        nodes = {k:v for k,v in nodes.items() if k in ids}
    ops = {'above':operator.gt,'over':operator.gt,'more than':operator.gt,'greater than':operator.gt,
           'below':operator.lt,'under':operator.lt,'less than':operator.lt,'at least':operator.ge,
           'at most':operator.le,'>=':operator.ge,'<=':operator.le,'>':operator.gt,'<':operator.lt,'=':operator.eq}
    def restrict(test):
        nonlocal nodes,edges
        if risk:
            nodes = {k:v for k,v in nodes.items() if test(v['risk'])}
        else:
            edges = [e for e in edges if test(Decimal(e['amount'])/100)]
    number = r'\s*(?:₹|inr|rs\.?)?\s*(\d+(?:\.\d+)?)(?![\d:.-])'
    for m in re.finditer('('+'|'.join(ops)+')'+number,text):
        op,value = m.groups()
        restrict(lambda x: ops[op](x,Decimal(value)))
        labels.append(m[0])
    between = re.search('between'+number+r'\s+and'+number,text)
    if between:
        low,high = map(Decimal,between.groups())
        restrict(lambda x: low<=x<=high)
        labels.append(between[0])
    top = re.search(r'\btop\s+(\d+)\b',text)
    if top:
        n=int(top[1])
        if risk:
            nodes=dict(sorted(nodes.items(),key=lambda pair:-pair[1]['risk'])[:n])
        else:
            edges=sorted(edges,key=lambda e:-e['amount'])[:n]
        labels.append(top[0])
    return nodes,edges,labels
