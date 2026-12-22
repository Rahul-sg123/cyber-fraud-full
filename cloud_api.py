"""Single-instance cloud service. Run behind a TLS proxy with persistent storage."""
import asyncio
import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import asynccontextmanager, closing
from datetime import datetime, timezone
from threading import Lock

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Depends, Header, Query
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from intel_schema import Publish, Revoke, Registration, Ack

load_dotenv()
ROOT='/api/v1'
INTEL=ROOT+'/intelligence'
MOBILE=ROOT+'/mobile'
firebase_lock=Lock()


def project_id():
    return os.getenv('FIREBASE_PROJECT_ID') or 'cyberguard-intelligence'


def delivery_enabled():
    number=os.getenv('FIREBASE_PROJECT_NUMBER') or '484439069672'
    app_id=os.getenv('FIREBASE_ANDROID_APP_ID','')
    prefix=f'1:{number}:android:'
    return (os.getenv('FCM_DELIVERY_ENABLED','').lower()=='true'
            and app_id.startswith(prefix) and len(app_id)>len(prefix))


def cloud():
    return os.getenv('INTELLIGENCE_STORAGE')=='firestore'


def store():
    from firestore_store import Store
    try:
        return Store(firebase())
    except Exception:
        raise HTTPException(503,'Storage unavailable') from None


def db():
    conn=sqlite3.connect(os.getenv('INTELLIGENCE_DB') or 'intelligence.db',timeout=15)
    conn.row_factory=sqlite3.Row
    return conn


def migrate():
    with closing(db()) as conn:
        conn.executescript("""
        pragma journal_mode=WAL;
        create table if not exists indicators(id text primary key,kind text,value text,
            version integer,status text,payload text,unique(kind,value));
        create table if not exists events(version integer primary key autoincrement,
            operation text unique,request_hash text,actor text,action text,created text,payload text);
        create trigger if not exists no_update before update on events begin select raise(abort,'immutable'); end;
        create trigger if not exists no_delete before delete on events begin select raise(abort,'immutable'); end;
        create table if not exists devices(id text primary key,token text unique,secret text,ack integer default 0);
        create table if not exists outbox(version integer,device text,attempts integer default 0,
            due real default 0,primary key(version,device));
        create index if not exists ready on outbox(due);
        """)


def firebase():
    import firebase_admin as fb
    with firebase_lock:
        try:
            return fb.get_app()
        except ValueError:
            path=os.getenv('FIREBASE_SERVICE_ACCOUNT_PATH')
            credential=fb.credentials.Certificate(path) if path else None
            if credential and credential.project_id!=project_id():
                raise ValueError('Firebase credential belongs to a different project')
            return fb.initialize_app(credential,{'projectId':project_id(),'httpTimeout':10})


def push(token,version):
    from firebase_admin import messaging
    message=messaging.Message(token=token,data={'type':'THREAT_INTEL_UPDATED','version':str(version)})
    try:
        messaging.send(message,app=firebase())
    except messaging.UnregisteredError:
        return False
    return True


def verify_messaging():
    """Validate FCM authorization without delivering a message."""
    from firebase_admin import messaging
    probe=messaging.Message(topic='cyberguard-config-check',data={'type':'CONFIG_CHECK'})
    messaging.send(probe,dry_run=True,app=firebase())


def deliver():
    with closing(db()) as conn:
        job=conn.execute("""select o.*,d.token from outbox o join devices d on o.device=d.id
                            where due<=? order by version limit 1""",(time.time(),)).fetchone()
        if not job:
            return False
        key=(job['version'],job['device'])
        with conn:
            try:
                valid=push(job['token'],job['version'])
            except Exception:
                conn.execute('update outbox set attempts=attempts+1,due=? where version=? and device=?',
                             (time.time()+min(3600,5*2**min(job['attempts'],10)),*key))
            else:
                if not valid:
                    conn.execute('delete from devices where id=?',(job['device'],))
                    conn.execute('delete from outbox where device=?',(job['device'],))
                else:
                    conn.execute('delete from outbox where version=? and device=?',key)
        return True


async def worker():
    if cloud():
        from firestore_store import wake
        while delivery_enabled():
            wake.clear()
            try:
                while await asyncio.to_thread(store().deliver,push):
                    pass
            except Exception:
                await asyncio.sleep(5)
            for _ in range(120):
                if wake.is_set():
                    break
                await asyncio.sleep(1)
        return
    while True:
        try:
            if delivery_enabled() and await asyncio.to_thread(deliver):
                continue
        except sqlite3.Error:
            pass
        await asyncio.sleep(2)


@asynccontextmanager
async def lifespan(app):
    if os.getenv('RENDER')=='true':
        if len(os.getenv('CLOUD_INTELLIGENCE_API_KEY',''))<32:
            raise RuntimeError('Missing server authentication configuration')
        if not cloud() and (not os.path.ismount('/data') or not os.path.realpath(os.getenv('INTELLIGENCE_DB','')).startswith('/data/')):
            raise RuntimeError('Persistent /data mount required')
    if not cloud():
        migrate()
    if delivery_enabled():
        try:
            await asyncio.to_thread(verify_messaging)
        except Exception:
            raise RuntimeError('FCM validation failed. Check the mounted credential and permissions.') from None
    task=asyncio.create_task(worker())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)


app=FastAPI(title='CyberGuard Intelligence',version='1',lifespan=lifespan)
limits={}


@app.middleware('http')
async def guard(request:Request,call_next):
    render_tls=(os.getenv('RENDER')=='true' and request.url.hostname==os.getenv('RENDER_EXTERNAL_HOSTNAME')
                and request.headers.get('x-forwarded-proto','').split(',')[-1].strip()=='https')
    if request.url.path not in ('/healthz','/livez') and not render_tls and request.url.scheme!='https' and request.client.host not in ('127.0.0.1','::1','testclient'):
        return JSONResponse({'error':'HTTPS required'},400)
    minute=int(time.time()/60)
    if minute not in limits:
        limits.clear()
        limits[minute]={}
    bucket=limits[minute]
    key=(request.client.host,request.url.path.endswith('/register'))
    bucket[key]=bucket.get(key,0)+1
    if bucket[key]>(30 if key[1] else 300):
        return JSONResponse({'error':'Rate limit exceeded'},429)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request,error):
    return JSONResponse({'error':'Invalid request fields'},422)


@app.exception_handler(HTTPException)
async def denied(request,error):
    return JSONResponse({'error':error.detail},error.status_code)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def staff(authorization:str=Header(''),x_investigator:str=Header('')):
    import re
    secret=os.getenv('CLOUD_INTELLIGENCE_API_KEY','')
    if len(secret)<32 or not secrets.compare_digest(authorization.encode(),('Bearer '+secret).encode()) or not re.fullmatch('[a-f0-9]{32,64}',x_investigator):
        raise HTTPException(403,'Publisher credentials required')
    return x_investigator


@app.get('/livez')
def live():
    return {'status':'running'}


@app.get('/healthz')
def health():
    if cloud():
        try:
            store().head.get(timeout=5,retry=None)
        except Exception:
            raise HTTPException(503,'Storage unavailable') from None
        return {'status':'ok'}
    with closing(db()) as conn:
        latest(conn)
    return {'status':'ok'}


@app.get(INTEL+'/connection-status')
def connection_status(actor=Depends(staff)):
    if cloud():
        fs=store()
        return {'data':dict(project_id=project_id(),version=fs.latest(),delivery_enabled=delivery_enabled(),
                            devices=fs.devices.count().get()[0][0].value,pending=fs.jobs.count().get()[0][0].value)}
    with closing(db()) as conn:
        return {'data':dict(project_id=project_id(),version=latest(conn),
                            delivery_enabled=delivery_enabled(),
                            devices=conn.execute('select count(*) from devices').fetchone()[0],
                            pending=conn.execute('select count(*) from outbox').fetchone()[0])}


def device(authorization:str=Header('')):
    if cloud():
        if not authorization.startswith('Bearer '):
            raise HTTPException(401,'Device authentication required')
        return store().device(digest(authorization))
    with closing(db()) as conn:
        row=conn.execute('select id from devices where secret=?',(digest(authorization),)).fetchone()
        if not row:
            raise HTTPException(401,'Device authentication required')
        return row[0]


def latest(conn):
    return conn.execute('select coalesce(max(version),0) from events').fetchone()[0]


def prepare(body,current,now):
    if body.expected_version!=(current['version'] if current else 0):
        raise HTTPException(409,'Version conflict')
    if isinstance(body,Publish):
        if body.indicator.expires_at<=now:
            raise HTTPException(422,'Review date has passed')
        record=body.indicator.model_dump(mode='json')
        if current:
            previous=current.copy()
            if any(record[k]!=previous[k] for k in ('type','value','case_reference')):
                raise HTTPException(409,'Revoke and verify a new identifier')
            if current['status']=='PUBLISHED' and all(previous[k]==v for k,v in record.items()):
                raise HTTPException(409,'Already published')
        action='CORRECT' if current else 'PUBLISH'
        record.update(status='PUBLISHED',published_at=now.isoformat(),revoked_at=None)
    else:
        if not current or current['status']!='PUBLISHED':
            raise HTTPException(409,'No live indicator')
        action='REVOKE'
        record=current.copy()
        record.update(status='REVOKED',revoked_at=now.isoformat())
    return record,action


def change(key,body,actor):
    now=datetime.now(timezone.utc)
    fingerprint=digest(key+actor+body.model_dump_json())
    if cloud():
        return store().change(key,body,actor,fingerprint,now,prepare)
    with closing(db()) as conn,conn:
        conn.execute('begin immediate')
        old=conn.execute('select * from events where operation=?',(body.operation_id,)).fetchone()
        if old:
            if old['request_hash']!=fingerprint:
                raise HTTPException(409,'Operation already used')
            return {'data':json.loads(old['payload'])}
        current=conn.execute('select * from indicators where id=?',(key,)).fetchone()
        record,action=prepare(body,json.loads(current['payload']) if current else None,now)
        version=latest(conn)+1
        record['version']=version
        payload=json.dumps(record)
        try:
            conn.execute("""insert into indicators values(?,?,?,?,?,?) on conflict(id) do update set
                version=excluded.version,status=excluded.status,payload=excluded.payload""",
                (key,record['type'],record['value'],version,record['status'],payload))
        except sqlite3.IntegrityError:
            raise HTTPException(409,'Duplicate identifier')
        conn.execute('insert into events values(?,?,?,?,?,?,?)',
                     (version,body.operation_id,fingerprint,actor,action,now.isoformat(),payload))
        conn.execute('insert into outbox(version,device) select ?,id from devices',(version,))
    return {'data':record}


@app.post(INTEL+'/publish')
def publish(body:Publish,actor=Depends(staff)):
    return change(body.indicator.id,body,actor)


@app.post(INTEL+'/{indicator_id}/revoke')
def revoke(indicator_id:str,body:Revoke,actor=Depends(staff)):
    return change(indicator_id,body,actor)


@app.get(INTEL)
def listing(actor=Depends(staff)):
    if cloud():
        return {'data':[r.to_dict() for r in store().records.order_by('version',direction='DESCENDING').stream()]}
    with closing(db()) as conn:
        return {'data':[json.loads(r[0]) for r in conn.execute('select payload from indicators order by version desc')]}


@app.get(INTEL+'/broadcast-history')
def history(actor=Depends(staff)):
    if cloud():
        fs=store()
        rows=fs.events.order_by('version',direction='DESCENDING').stream()
        return {'data':[{k:v for k,v in r.to_dict().items() if k!='payload'} for r in rows],
                'pending_notifications':fs.jobs.count().get()[0][0].value}
    with closing(db()) as conn:
        return {'data':[dict(r) for r in conn.execute("""select version,actor,action,created,
                    json_extract(payload,'$.id') indicator_id,operation from events order by version desc""")],
                'pending_notifications':conn.execute('select count(*) from outbox').fetchone()[0]}


@app.get(INTEL+'/{indicator_id}')
def detail(indicator_id:str,actor=Depends(staff)):
    if cloud():
        row=store().records.document(digest(indicator_id)).get()
        if not row.exists:
            raise HTTPException(404,'Unknown indicator')
        return {'data':row.to_dict()}
    with closing(db()) as conn:
        row=conn.execute('select payload from indicators where id=?',(indicator_id,)).fetchone()
        if not row:
            raise HTTPException(404,'Unknown indicator')
        return {'data':json.loads(row[0])}


def attest(x_firebase_appcheck:str=Header('')):
    from firebase_admin import app_check
    if not os.getenv('FIREBASE_ANDROID_APP_ID'):
        raise HTTPException(403,'Android registration pending')
    try:
        claims=app_check.verify_token(x_firebase_appcheck,app=firebase())
        if claims['app_id']!=os.environ['FIREBASE_ANDROID_APP_ID']:
            raise ValueError()
    except Exception:
        raise HTTPException(403,'Android App Check required')


@app.post(MOBILE+'/devices/register')
def register(body:Registration,verified=Depends(attest)):
    token=secrets.token_urlsafe(40)
    if cloud():
        who=store().register(body.fcm_token,digest('Bearer '+token))
        return {'data':{'device_id':who,'device_token':token}}
    with closing(db()) as conn,conn:
        row=conn.execute("""insert into devices(id,token,secret) values(?,?,?)
            on conflict(token) do update set secret=excluded.secret returning id""",
            (secrets.token_hex(16),body.fcm_token,digest('Bearer '+token))).fetchone()
        return {'data':{'device_id':row[0],'device_token':token}}


@app.get(MOBILE+'/intelligence/manifest')
def manifest(who=Depends(device)):
    if cloud():
        return {'data':{'version':store().latest()}}
    with closing(db()) as conn:
        return {'data':{'version':latest(conn)}}


@app.get(MOBILE+'/intelligence/updates')
def updates(since_version:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500),who=Depends(device)):
    if cloud():
        return store().updates(since_version,limit)
    with closing(db()) as conn:
        conn.execute('begin')
        version=latest(conn)
        if since_version>version:
            raise HTTPException(409,'Cursor ahead of server')
        rows=conn.execute('select payload from events where version>? order by version limit ?',
                          (since_version,limit)).fetchall()
        data=[json.loads(r[0]) for r in rows]
        cursor=data[-1]['version'] if data else since_version
        return {'data':data,'next_version':cursor,'version':version,'has_more':cursor<version}


@app.post(MOBILE+'/devices/sync-ack')
def ack(body:Ack,who=Depends(device)):
    if cloud():
        return {'data':{'version':store().ack(who,body.version)}}
    with closing(db()) as conn,conn:
        if body.version>latest(conn):
            raise HTTPException(409,'Unknown version')
        row=conn.execute('update devices set ack=max(ack,?) where id=? returning ack',
                         (body.version,who)).fetchone()
        return {'data':{'version':row[0]}}
