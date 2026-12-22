"""Investigator verification, public payload review and server-to-server delivery."""
import hashlib
import json
import os
import secrets
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit

import httpx
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for
from pydantic import ValidationError
from intel_schema import Indicator, TYPES, METHODS, CATEGORIES, SEVERITIES, ORGS, normalize

bp=Blueprint('intel',__name__)


def migrate(db):
    db.executescript("""
    create table if not exists intelligence(
        id text primary key, cid text references cases, kind text, value text, payload text,
        status text, version integer, operation text, verifier text, published_at text,
        unique(kind,value));
    create table if not exists broadcasts(
        seq integer primary key, indicator text, action text, actor text, stamp text,
        version integer, snapshot text);
    create trigger if not exists broadcast_updates before update on broadcasts begin select raise(abort,'immutable'); end;
    create trigger if not exists broadcast_deletes before delete on broadcasts begin select raise(abort,'immutable'); end;
    create table if not exists publishers(email text primary key references users);
    create table if not exists extractions(file_id integer primary key references evidence, text text);
    """)


def permitted():
    return (os.getenv('INTELLIGENCE_PUBLISHING_ENABLED','').lower()=='true'
            and bool(g.db.execute('select 1 from publishers where email=?',(g.user['email'],)).fetchone()))


def cloud(path,body=None):
    base=os.getenv('CLOUD_INTELLIGENCE_API_URL','').rstrip('/')
    key=os.getenv('CLOUD_INTELLIGENCE_API_KEY','')
    address=urlsplit(base)
    status_only=path=='/connection-status' and body is None and g.staff
    if not (status_only or permitted()) or len(key)<32 or not (address.scheme=='https' or
            (address.scheme=='http' and address.hostname in ('127.0.0.1','localhost'))):
        raise ValueError('Publishing unavailable')
    headers={'Authorization':'Bearer '+key,
             'X-Investigator':hashlib.sha256(g.user['email'].encode()).hexdigest()}
    response=httpx.request('POST' if body else 'GET',base+'/api/v1/intelligence'+path,
                           json=body,headers=headers,timeout=2 if status_only else 10,trust_env=False)
    response.raise_for_status()
    return response.json()['data']


def context(cid=None):
    rows=g.db.execute('select * from intelligence where cid=? or ? is null order by rowid desc',
                      (cid,cid)).fetchall()
    return dict(indicators=[dict(r,info=json.loads(r['payload'])) for r in rows],
                enabled=permitted(),kinds=TYPES,methods=METHODS,categories=CATEGORIES,
                severities=SEVERITIES,orgs=ORGS)


@bp.get('/intelligence')
def dashboard():
    if not g.staff:
        abort(403)
    history=g.db.execute("""select b.*,i.cid,u.name from broadcasts b join intelligence i
        on i.id=b.indicator join users u on u.email=b.actor order by seq desc""").fetchall()
    published=[r for r in history if r['action']=='PUBLISHED']
    try:
        connection=cloud('/connection-status')
    except (ValueError,TypeError,KeyError,httpx.HTTPError):
        connection=None
    local=urlsplit(os.getenv('CLOUD_INTELLIGENCE_API_URL','')).hostname in ('localhost','127.0.0.1')
    return render_template('intelligence.html',**context(),history=history,published=published,
                           connection=connection,local=local)


def record(key,c,action,version,payload):
    email=g.user['email']
    now=datetime.now(timezone.utc).isoformat()
    g.db.execute('insert into broadcasts(indicator,action,actor,stamp,version,snapshot) values(?,?,?,?,?,?)',
                 (key,action,email,now,version,payload))
    g.db.execute('insert into logs(cid,actor,event,status) values(?,?,?,?)',
                 (c['id'],email,f'Intelligence {action} · {key} · v{version}',c['status']))


def verify(c,existing):
    f=request.form
    kind=f['kind']
    value=normalize(kind,f['value'])
    for row in g.db.execute("""select phone,src,name,owner from cases join users on owner=email"""):
        protected=[row['phone'],row['src'],row['name'],row['owner']]
        def compact(s):
            return ''.join(ch for ch in s.lower() if ch.isalnum())
        if any(compact(v) in compact(value) for v in protected if len(compact(v))>=4):
            raise ValueError()
    if existing and (kind!=existing['kind'] or value!=existing['value']):
        raise ValueError()
    if not existing and g.db.execute('select id from intelligence where kind=? and value=?',(kind,value)).fetchone():
        flash('Identifier already registered. Review its existing entry in Threat Intelligence.')
        return
    now=datetime.now(timezone.utc)
    key=existing['id'] if existing else secrets.token_hex(16)
    days=int(f['days'])
    if not 1<=days<=365:
        raise ValueError()
    data=Indicator(id=key,type=kind,value=value,category=f['category'],severity=f['severity'],
        scam_method=f['method'],organization=f.get('organization') or None,confidence=float(f['confidence'])/100,
        case_reference=json.loads(existing['payload'])['case_reference'] if existing else secrets.token_hex(16),
        verified_at=now,expires_at=now+timedelta(days=days),verification_status='VERIFIED')
    payload=data.model_dump_json()
    version=existing['version'] if existing else 0
    state='CORRECTION' if existing and existing['status'] in ('PUBLISHED','CORRECTION') else 'PENDING'
    g.db.execute("""insert into intelligence values(?,?,?,?,?,?,?,?,?,?)
        on conflict(id) do update set payload=excluded.payload,operation=excluded.operation,
        verifier=excluded.verifier,status=excluded.status""",
        (key,c['id'],kind,value,payload,state,version,secrets.token_hex(16),g.user['email'],None))
    record(key,c,'VERIFIED',version,payload)
    flash('Verified locally. Review the public fields before broadcasting.')


@bp.post('/case/<cid>/intelligence')
def update(cid):
    if not g.staff:
        abort(403)
    f=request.form
    back=redirect(url_for('detail',cid=cid,tab='intelligence'))
    with g.db:
        g.db.execute('begin immediate')
        c=g.db.execute('select * from cases where id=?',(cid,)).fetchone()
        if not c:
            abort(404)
        row=g.db.execute('select * from intelligence where cid=? and id=?',(cid,f.get('id'))).fetchone()
        if f.get('id') and (not row or row['operation']!=f.get('operation')):
            abort(409)
        if f.get('intent')=='verify':
            if not c['verified'] or f.get('reviewed')!='yes':
                abort(403)
            try:
                verify(c,row)
            except (ValueError,ValidationError):
                flash('Check identifier format, confidence and expiry. Victim details are blocked.')
            return back
        if not permitted() or not row or f.get('approved')!='yes' or not c['verified']:
            abort(403)
        intent=f.get('intent')
        body={'expected_version':row['version'],'operation_id':row['operation']}
        if intent=='publish' and row['status'] in ('PENDING','CORRECTION'):
            path='/publish'
            body['indicator']=json.loads(row['payload'])
            state='PUBLISHED'
        elif intent=='revoke' and row['status'] in ('PUBLISHED','CORRECTION'):
            path='/'+row['id']+'/revoke'
            state='REVOKED'
            body['operation_id']=hashlib.sha256(('revoke'+row['operation']).encode()).hexdigest()[:32]
        else:
            abort(409)
        try:
            result=cloud(path,body)
            if result['id']!=row['id'] or result['status']!=state or result['version']<=row['version']:
                raise ValueError()
        except (httpx.HTTPError,ValueError,KeyError,TypeError):
            record(row['id'],c,'FAILED '+intent,row['version'],row['payload'])
            flash('Cloud confirmation failed. Check connectivity, duplicates, expiry and credentials. Retry the same action.')
            return back
        g.db.execute('update intelligence set status=?,version=?,operation=?,published_at=? where id=?',
                     (state,result['version'],secrets.token_hex(16),result['published_at'],row['id']))
        record(row['id'],c,state,result['version'],json.dumps(result))
        flash(f"Cloud confirmed {state} · version {result['version']}. Device sync queued.")
    return back
