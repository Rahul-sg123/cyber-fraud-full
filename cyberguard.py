import asyncio
from io import BytesIO
from flask import send_file
import os
import re
import secrets
from datetime import datetime, timedelta
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash
from ledger import ROOT, connect, initialize

from flow_map import layout
import broadcast
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.register_blueprint(broadcast.bp)
app.jinja_env.globals["flow_layout"] = layout
app.config.update(SECRET_KEY=os.getenv('CG_SECRET') or secrets.token_hex(32),
                  DATABASE=ROOT/'cyberguard.db', MAX_CONTENT_LENGTH=51*1024*1024,
                  SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=timedelta(hours=4))


def sql(query,*args):
    return g.db.execute(query,args)


def one(query,*args):
    return sql(query,*args).fetchone()


@app.template_filter()
def money(paise):
    return f"₹{paise/100:,.2f}"


@app.before_request
def setup():
    if request.endpoint=='static':
        return
    g.db = connect(app.config['DATABASE'])
    g.user = one('select email,name,role from users where email=?',session.get('email'))
    g.staff = g.user and g.user['role']=='investigator'
    session.setdefault('csrf',secrets.token_urlsafe())
    if request.method=='POST' and request.form.get('csrf')!=session['csrf']:
        abort(403)
    if not g.user and request.endpoint not in ('login','register'):
        return redirect('/login')


@app.teardown_request
def close(error):
    if 'db' in g:
        g.db.close()


@app.after_request
def headers(response):
    response.headers['Cache-Control']='no-store'
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['Content-Security-Policy']="default-src 'self'; img-src 'self' blob:; media-src 'self' blob:; frame-src 'self' blob:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    if request.endpoint=='attachment' and response.mimetype=='application/pdf':
        response.headers['Content-Security-Policy']="default-src 'none'; frame-ancestors 'self'; object-src 'self'"
    return response


def value(key,limit=100):
    v = request.form.get(key,'').strip()
    if not v or len(v)>limit:
        abort(400)
    return v


@app.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        u = one('select * from users where email=? and role=?',value('email').lower(),value('role'))
        if u and check_password_hash(u['password'],value('password',200)):
            session.clear()
            session.permanent=True
            session['email']=u['email']
            return redirect('/')
        flash('Check your portal, email and password.')
    return render_template('login.html')


@app.post('/register')
def register():
    email,password=value('email').lower(),value('password',200)
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.\w+',email) or len(password)<10:
        abort(400)
    with g.db:
        saved=sql("insert or ignore into users values(?,?,'victim',?)",email,value('name'),generate_password_hash(password))
    flash('Account created. Sign in with your email.' if saved.rowcount else 'Email already registered.')
    return redirect('/login')


@app.post('/logout')
def logout():
    session.clear()
    return redirect('/login')


@app.get('/')
def home():
    cases=sql("""select cases.*,name from cases join users on owner=email
                 where ? or owner=? order by cases.rowid desc""",bool(g.staff),g.user['email']).fetchall()
    return render_template('home.html',cases=cases)


@app.route('/new',methods=['GET','POST'])
def new():
    if g.staff:
        abort(403)
    if request.method=='GET':
        return render_template('new.html')
    src,dst=value('src').upper(),value('dst').upper()
    amount=value('amount')
    try:
        stamp=datetime.fromisoformat(value('stamp')).isoformat()
    except ValueError:
        abort(400)
    if src==dst or not all(re.fullmatch('[A-Z0-9-]{4,32}',a) for a in (src,dst)) or not re.fullmatch(r'\d{1,10}(\.\d{1,2})?',amount) or float(amount)<=0:
        flash('Check the amount and enter two different account IDs.')
        return render_template('new.html')
    uploads=[f for f in request.files.getlist('evidence') if f.filename]
    if len(uploads)>8:
        abort(413)
    cid='CG'+secrets.token_hex(4).upper()
    with g.db:
        sql('insert into cases(id,owner,phone,title,src,dst,amount,stamp,description) values(?,?,?,?,?,?,?,?,?)',
            cid,g.user['email'],value('phone',25),value('title'),src,dst,round(float(amount)*100),stamp,value('description',2000))
        log(cid,'Complaint submitted','Pending')
        total=0
        for upload in uploads:
            name=re.split(r'[/\\]',upload.filename)[-1].strip()
            data=upload.read(20*1024*1024+1)
            total+=len(data)
            if len(data)>20*1024*1024 or total>50*1024*1024:
                abort(413)
            if not data or not name or len(name)>255 or not name.isprintable():
                abort(400,'Choose a non-empty file with a valid filename.')
            sql('insert into evidence(cid,name,mime,content) values(?,?,?,?)',
                cid,name,preview_type(name,data),data)
        if uploads:
            log(cid,f'Evidence attached · {len(uploads)} files','Pending')
    return redirect('/case/'+cid)


def preview_type(name,data):
    # Never use the multipart Content-Type as the browser's rendering instruction.
    for prefix,mime in [(b'\x89PNG\r\n\x1a\n','image/png'),(b'\xff\xd8\xff','image/jpeg'),
                        (b'GIF89a','image/gif'),(b'GIF87a','image/gif'),(b'%PDF-','application/pdf'),
                        (b'ID3','audio/mpeg'),(b'OggS','audio/ogg'),(b'\x1aE\xdf\xa3','video/webm')]:
        if data.startswith(prefix):
            return mime
    if data.startswith(b'RIFF'):
        return {b'WEBP':'image/webp',b'WAVE':'audio/wav'}.get(data[8:12],'application/octet-stream')
    if data[4:8]==b'ftyp':
        return 'audio/mp4' if name.lower().endswith('.m4a') else 'video/mp4'
    if len(data)>1 and data[0]==255 and data[1]&224==224:
        return 'audio/mpeg'
    if name.lower().endswith(('.txt','.csv','.log','.json','.md')):
        return 'text/plain'
    return 'application/octet-stream'


@app.get('/case/<cid>/evidence/<int:file_id>')
def attachment(cid,file_id):
    item=one("""select e.* from evidence e join cases c on e.cid=c.id
                where e.id=? and e.cid=? and (? or c.owner=?)""",file_id,cid,bool(g.staff),g.user['email'])
    if not item:
        abort(404)
    download='download' in request.args or item['mime']=='application/octet-stream'
    return send_file(BytesIO(item['content']),mimetype=item['mime'],download_name=item['name'],
                     as_attachment=download,conditional=True)


def log(cid,event,status):
    sql('insert into logs(cid,actor,event,status) values(?,?,?,?)',cid,g.user['email'],event,status)


def matches(c,t):
    return (t and t['category']=='Reported transfer' and all(c[k]==t[k] for k in ('src','dst','amount'))
            and abs(datetime.fromisoformat(t['stamp'])-datetime.fromisoformat(c['stamp']))<=timedelta(minutes=30))


def graph(c):
    edges=sql("""select * from transfers where trail=(select trail from transfers where id=?)
                 and category!='Purchase' order by stamp""",c['verified']).fetchall()
    nodes={}
    for edge in edges:
        for key in (edge['src'],edge['dst']):
            nodes[key]=one('select * from accounts where id=?',key)
    return nodes,edges


def facts(c):
    nodes,edges=graph(c)
    result=[f"Victim details and contact — {c['name']}, email {c['owner']}, phone {c['phone']}, account {c['src']}.",
            f"Reported transfer amount and date — {money(c['amount'])} from {c['src']} to recipient {c['dst']} at {c['stamp']} IST.",
            f"Complaint description — {c['title']}: {c['description']}",
            f"Investigation status — {c['status']}. Verified transaction: {c['verified'] or 'none'}. Message: {c['message']}"]
    for key in {c['dst'],*nodes}:
        if key in nodes:
            a=nodes[key]
            result.append(f"{key} bank {a['bank']}, {a['kind']} risk score {a['risk']}/100.")
        if key==c['dst'] or (key in nodes and nodes[key]['kind']=='Linked'):
            refs=sql("""select distinct c.id from cases c left join transfers t on t.id=c.verified
                        left join transfers f on f.trail=t.trail where c.id!=? and (c.dst=? or f.dst=?) order by c.id""",c['id'],key,key).fetchall()
            role='Recipient' if key==c['dst'] else 'Linked account'
            result.append(f"{role} {key} appears in {len(refs)} other cases: "+(', '.join(r[0] for r in refs) or 'none')+'. A match alone does not prove fraud.')
    for t in edges:
        result.append(f"Money flow transaction {t['id']} — {t['src']} to {t['dst']}, {money(t['amount'])} at {t['stamp']} IST.")
    return result


def ledger_view(c):
    filters = {key: request.args.get(key, '').strip() for key in ('src','day','start','end','ref')}
    filters['src'] = filters['src'].upper()
    clauses, params = [], []
    if filters['src']:
        clauses.append('(t.src = ? or t.dst = ?)')
        params.extend([filters['src']]*2)
    if filters['ref']:
        clauses.append('instr(upper(t.id), ?) > 0')
        params.append(filters['ref'].upper())
    if filters['day']:
        clauses.append('date(t.stamp) = ?')
        params.append(filters['day'])
    start, end = filters['start'], filters['end']
    if start or end:
        # A window spanning midnight includes both ends of each selected day.
        joiner = 'or' if end and start > end else 'and'
        clauses.append(f'(substr(t.stamp,12,5) >= ? {joiner} substr(t.stamp,12,5) <= ?)')
        params.extend([start or '00:00', end or '23:59'])
    where = ' where ' + ' and '.join(clauses) if clauses else ''
    # Query the current case rows directly so edits never leave stale ledger copies.
    reports = sql("""select t.id,t.src,t.dst,t.amount,t.stamp,t.status,t.verified,t.version,
                     (select max(created) from logs where cid=t.id) updated from cases t"""
                  + where + ' order by t.id=? desc, updated desc, t.id', *params,c['id']).fetchall()
    records = sql("""select t.*, a.bank origin, b.bank target from transfers t
                     join accounts a on a.id=t.src join accounts b on b.id=t.dst"""
                  + where + ' order by t.stamp desc, t.id', *params).fetchall()
    # Reuse the same eligibility rules as the save endpoint.
    records.sort(key=lambda t: (t['id'] != c['verified'], not matches(c,t)))
    size = 50
    pages = max(1, (len(records)+size-1)//size)
    page = min(pages, max(1, request.args.get('page', 1, type=int)))
    offset = (page-1)*size
    return dict(**filters, reports=reports, revision=ledger_revision(),
                transfers=records[offset:offset+size], matches=matches,
                total=one('select count(*) from transfers')[0], found=len(records),
                has_match=bool(records and matches(c,records[0])), page=page, pages=pages,
                offset=offset, query={k:v for k,v in filters.items() if v})


def ledger_revision():
    return one('select coalesce(max(seq),0) from logs')[0]


@app.get('/ledger-revision')
def current_revision():
    if not g.staff:
        abort(403)
    return {'revision': ledger_revision()}


def case_logs(cid):
    entries = sql("""select logs.*,name,role from logs join users on actor=email
                     where cid=? order by seq desc""",cid)
    actions = {'Verified fraud transfer ':'Verification','Risk increased: ':'Risk increase',
               'Closed: ':'Closure','Update: ':'Update','Complaint submitted':'Submission',
               'Complaint imported':'Import'}
    rows = []
    for entry in entries:
        event = entry['event']
        action = next((label for prefix,label in actions.items() if event.startswith(prefix)), 'Case record')
        rows.append(dict(entry,action=action))
    return rows


@app.route('/case/<cid>',methods=['GET','POST'])
def detail(cid):
    if request.method=='POST' and not g.staff:
        abort(403)
    action=request.form.get('action')
    if request.method=='POST' and action!='ask':
        g.db.execute('begin immediate')
    elif request.method=='GET' and g.staff and request.args.get('tab','verify')=='verify':
        g.db.execute('begin')
    c=one('select cases.*,name from cases join users on owner=email where id=? and (? or owner=?)',cid,bool(g.staff),g.user['email'])
    if not c:
        abort(404)
    g.files=sql('select id,name,mime,length(content) size from evidence where cid=? order by id',cid).fetchall()
    if not g.staff:
        return render_template('case.html',c=c,tab='details')
    if request.method=='POST' and action!='ask':
        return save(c,action)
    tab=request.args.get('tab','verify')
    ctx={}
    if action=='ask':
        from assistant_case import answer
        tab='ai-assistant'
        q=value('question',400)
        from case_visuals import visual_answer
        from case_media import MEDIA, media_answer
        selected=request.form.get('media','')
        if selected or MEDIA.search(q) or any(f['name'].lower() in q.lower() for f in g.files):
            ctx.update(question=q,selected=selected,media_reply=True,
                       reply=media_answer(g.db,cid,q,g.user['email'],selected))
        else:
            visual = visual_answer(q,c,*graph(c),case_logs(cid))
            if visual:
                ctx.update(visual)
            else:
                ctx.update(question=q,reply=asyncio.run(answer(q,facts(c),g.user['email'])))
    if tab=='intelligence':
        ctx.update(broadcast.context(cid))
    if tab=='verify':
        ctx.update(ledger_view(c))
    elif tab=='flow' and c['verified']:
        nodes,edges=graph(c)
        ctx.update(nodes=nodes,edges=edges)
    elif tab=='logs':
        ctx['audit_rows']=case_logs(cid)
    return render_template('case.html',c=c,tab=tab,**ctx)


def save(c,action):
    cid=c['id']
    if c['status']=='Completed' or str(c['version'])!=value('version'):
        abort(409,'This case changed. Reopen it to see the latest record.')
    status='Pending'
    if action=='verify' and not c['verified']:
        ref=value('ref')
        if not matches(c,one('select * from transfers where id=?',ref)):
            abort(400)
        sql('update cases set verified=? where id=?',ref,cid)
        event='Verified fraud transfer '+ref
        tab='flow'
    elif action=='risk' and c['verified']:
        nodes,_=graph(c)
        selected=set(request.form.getlist('account'))
        if not selected or any(k not in nodes or nodes[k]['kind'] not in ('Recipient','Linked') or k==c['src'] for k in selected):
            abort(403)
        changes=[]
        for key in sorted(selected):
            old=nodes[key]['risk']
            new_score=min(100,old+5)
            if old==100:
                abort(409,'Account already at maximum risk.')
            sql('update accounts set risk=? where id=?',new_score,key)
            changes.append(f'{key} {old} → {new_score}')
        event='Risk increased: '+', '.join(changes)+'. '+value('reason',500)
        tab='flow'
    elif action in ('note','complete','unmatched'):
        if action!='note' and bool(c['verified'])!=(action=='complete'):
            abort(400)
        if action=='complete' and request.form.get('reviewed')!='yes':
            abort(400,'Review the money flow before closing.')
        if action=='unmatched' and any(matches(c,t) for t in sql(
                "select * from transfers where src=? and dst=? and amount=?",c['src'],c['dst'],c['amount'])):
            abort(409,'A matching transfer exists. Verify it or record an update instead.')
        msg=value('message',2000)
        if action!='note':
            status='Completed'
            if action=='unmatched':
                msg='No matching evidence. '+msg
        sql('update cases set message=?,status=? where id=?',msg,status,cid)
        event=('Closed: ' if status=='Completed' else 'Update: ')+msg
        tab='logs'
    else:
        abort(400)
    sql('update cases set version=version+1 where id=?',cid)
    log(cid,event,status)
    g.db.commit()
    flash('Saved to the case log.')
    return redirect(url_for('detail',cid=cid,tab=tab))


if __name__=='__main__':
    initialize(app.config['DATABASE'])
    app.run(host='127.0.0.1',port=5173)
