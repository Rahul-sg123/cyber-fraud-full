import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from threading import Semaphore
from assistant_case import answer

slots=Semaphore(2)
MEDIA=re.compile(r'\b(media|attachments?|attached|uploaded|screenshots?|evidence|images?|videos?|audio|recordings?|documents?|pdf|files?|photos?|transcript|receipt|invoice)\b',re.I)


def read(db,item):
    cached=db.execute('select text from extractions where file_id=?',(item['id'],)).fetchone()
    if cached:
        return cached[0]
    data=db.execute('select content from evidence where id=? and cid=?',(item['id'],item['cid'])).fetchone()[0]
    suffix=Path(item['name']).suffix.lower()
    with slots:
        try:
            env={k:v for k,v in os.environ.items() if k.upper() in {
                'PATH','TEMP','TMP','SYSTEMROOT','WINDIR','USERPROFILE','HOME','LOCALAPPDATA','WHISPER_MODEL'}}
            env['HF_HUB_OFFLINE']='1'
            raw=subprocess.run([sys.executable,str(Path(__file__).with_name('media_reader.py')),item['mime'],suffix],
                input=data,capture_output=True,timeout=90,check=True,env=env).stdout.decode('utf8')
        except (subprocess.SubprocessError,OSError):
            return 'Extraction failed or timed out. Check the original file.'
    if not raw:
        return 'No readable text or speech detected.'
    if 'Speech unavailable' not in raw:
        with db:
            db.execute('insert or ignore into extractions values(?,?)',(item['id'],raw))
    return raw


def media_answer(db,cid,q,email,selected):
    files=db.execute('select id,cid,name,mime from evidence where cid=? order by id',(cid,)).fetchall()
    if selected.isdigit():
        files=[f for f in files if str(f['id'])==selected]
    named=[f for f in files if f['name'].lower() in q.lower()]
    files=named or files
    if not files:
        return 'No matching attachment on this case.'
    chunks=[]
    for item in files:
        content=read(db,item)
        for i in range(0,len(content),700):
            chunks.append(f"[{item['name']} · excerpt {i//700+1}] "+content[i:i+740])
    terms=set(re.findall(r'[\w@.-]+',MEDIA.sub(' ',q.lower()))) - set(
        'what which how are does say show me tell read in of for a an on from the is this all details get please extract victim attached about it find'.split())
    aliases={'amount':'₹ inr rs paid payment total','phone':'mobile contact call','number':'no ref id',
             'transaction':'utr reference txn','date':'time dated','upi':'@ vpa'}
    words=terms|set(' '.join(aliases.get(t,'') for t in terms).split())
    if not terms:
        return '\n\n'.join(chunks)[:4000]
    ranked=sorted(chunks,key=lambda text:sum(w in text.lower() for w in words),reverse=True)
    hits=[s for s in ranked if any(w in s.lower() for w in words)]
    if hits:
        response=asyncio.run(answer(' '.join(sorted(words)),hits[:16],email))
        if not response.startswith('No matching evidence'):
            return response
        return '\n\n'.join(hits[:3])
    return 'No exact match. Check the original or review these extracts:\n\n'+'\n\n'.join(chunks[:3])
