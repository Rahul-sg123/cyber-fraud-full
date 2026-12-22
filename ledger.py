"""Independent synthetic bank fixtures. Amounts are integer paise, timestamps IST."""
import csv
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from random import Random
from werkzeug.security import generate_password_hash

ROOT = Path(__file__).parent


def rows(name):
    with (ROOT / f"synthetic_{name}.csv").open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("pragma foreign_keys=on")
    return db


def initialize(path):
    db = connect(path)
    db.executescript("""
    create table if not exists users(email text primary key, name text, role text, password text);
    create table if not exists accounts(id text primary key, bank text, kind text, risk integer check(risk between 0 and 100));
    create table if not exists transfers(id text primary key, trail text, src text references accounts,
        dst text references accounts, amount integer, stamp text, category text);
    create table if not exists cases(id text primary key, owner text references users, phone text,
        title text, src text, dst text, amount integer, stamp text, description text,
        status text default 'Pending', verified text references transfers, message text default '',
        version integer default 0);
    create table if not exists logs(seq integer primary key, cid text references cases, actor text references users,
        event text, status text, created text default (strftime('%Y-%m-%d %H:%M:%f','now','+330 minutes')));
    create trigger if not exists immutable_update before update on logs begin select raise(abort,'Immutable log'); end;
    create trigger if not exists immutable_delete before delete on logs begin select raise(abort,'Immutable log'); end;
    create index if not exists ledger_search on transfers(src,stamp);
    create index if not exists ledger_trail on transfers(trail);
    create table if not exists evidence(
        id integer primary key, cid text not null references cases(id),
        name text not null, mime text not null, content blob not null);
    create index if not exists evidence_case on evidence(cid);
    """)
    with db:
        db.execute("begin immediate")
        if not db.execute("select 1 from users").fetchone():
            seed(db)
        if not db.execute("select 1 from sqlite_master where name='trail_expansion_v1'").fetchone():
            expand_trails(db)
            db.execute("create table trail_expansion_v1 (trail text primary key)")
            db.execute("insert into trail_expansion_v1 select distinct trail from transfers")
    from broadcast import migrate
    migrate(db)
    db.close()


def expand_trails(db):
    """Extend seeded paths using residual balances, preserving original evidence."""
    outlets = [('ATM','ATM withdrawal'), ('Shop','Shop payment'),
               ('Restaurant','Restaurant payment'), ('Merchant','Merchant payment'),
               ('Utility','Utility bill'), ('Wallet','Wallet top-up')]
    for root in db.execute("select * from transfers where category='Reported transfer'").fetchall():
        trail = root['trail']
        rng = Random(trail)
        old = {r['id']:r for r in db.execute('select * from transfers where trail=?',(trail,))}
        if not {'A'+trail,'B'+trail,'C'+trail}.issubset(old):
            continue
        recipient = root['dst']
        mid, end = old['A'+trail]['dst'], old['B'+trail]['dst']
        balance = {}
        for t in old.values():
            for key,sign in [('src',-1),('dst',1)]:
                balance[t[key]] = balance.get(t[key],0)+sign*t['amount']
        clock = datetime.fromisoformat(max(t['stamp'] for t in old.values()))
        seq = 0

        def send(src,dst,kind,category):
            nonlocal clock, seq
            seq += 1
            clock += timedelta(minutes=rng.randint(2,39),seconds=rng.randrange(60))
            value = balance[src]*rng.randint(21,79)//100
            if category=='ATM withdrawal' and value>=10000:
                value = value//10000*10000
            if value<=0:
                return
            balance[src]-=value
            balance[dst]=balance.get(dst,0)+value
            db.execute('insert or ignore into accounts values(?,?,?,?)',
                       (dst,f'BANK{rng.randint(1,8):02}',kind,
                        rng.randint(40,76) if kind=='Linked' else rng.randint(1,9)))
            db.execute('insert into transfers values(?,?,?,?,?,?,?)',
                       (f'X{trail}-{seq}',trail,src,dst,value,clock.isoformat(),category))

        number = int(trail[-4:]) if trail.startswith('CASE') else 0
        if number%3:
            branch = f'ALT{number%29:03}'
            send(recipient,branch,'Linked',rng.choice(['IMPS','NEFT','UPI']))
            if number%3==2:
                send(branch,end,'Linked','IMPS')
        else:
            branch = mid
        tail = end
        for hop in range(number%3):
            next_id = f'H{hop+1}-{number%37:03}'
            send(tail,next_id,'Linked',rng.choice(['NEFT','UPI','IMPS']))
            tail = next_id
        for i,(kind,category) in enumerate(rng.sample(outlets,2+number%3)):
            src = [tail,branch,mid,end][i]
            send(src,f'{kind[:3].upper()}{rng.randrange(100):03}',kind,category)


def seed(db):
    for role, names in [('victim', ['Asha Rao','Ravi Shah']), ('investigator',['Mira Sen','Arun Das'])]:
        for i, name in enumerate(names):
            db.execute("insert into users values(?,?,?,?)",
                       (role + ('2' if i else '') + '@cyberguard.demo', name, role,
                        generate_password_hash(role+'123')))
    cases = rows('cases')
    victims = {c['victim_account_id'] for c in cases}
    suspects = {c['initial_recipient_account_id'] for c in cases}
    for a in rows('accounts'):
        key = a['account_id']
        kind = 'Victim' if key in victims else 'Recipient' if key in suspects else 'Linked'
        db.execute("insert into accounts values(?,?,?,?)",
                   (key,a['bank_id'],kind,{'Victim':2,'Recipient':78,'Linked':47}[kind]))
    for key,kind,risk in [('SHOP01','Merchant',4),('DEMO100','Victim',1),('DEMO200','Recipient',81)]:
        db.execute("insert into accounts values(?,?,?,?)",(key,'BANK01',kind,risk))
    initial = {t['case_id']:t for t in rows('transactions') if t['transaction_type']=='reported_initial_transfer'}
    # Build controlled paths with downstream amounts bounded by incoming funds.
    for i,c in enumerate(cases+[None]):
        cid = c['case_id'] if c else 'SAMPLE'
        t = initial.get(cid)
        src,dst = (c['victim_account_id'],c['initial_recipient_account_id']) if c else ('DEMO100','DEMO200')
        stamp = t['timestamp'] if t else '2026-09-15T10:30:00'
        amount = round(float(t['amount_inr'])*100) if t else 2500000
        first = t['transaction_id'] if t else 'TX-DEMO'
        a,b = f'LINK{i%40:03}', f'END{i%23:03}'
        for key in (a,b):
            db.execute("insert or ignore into accounts values(?,?,?,?)",(key,f'BANK{i%8+1:02}','Linked',58))
        for ref,x,y,value,minutes,category in [
            (first,src,dst,amount,0,'Reported transfer'),
            ('A'+cid,dst,a,amount*60//100,9,'Onward'),
            ('B'+cid,a,b,amount*34//100,23,'Onward'),
            ('C'+cid,dst,'SHOP01',amount//20,12,'Merchant'),
            ('D'+cid,src,'SHOP01',14900,-5,'Purchase')]:
            at = datetime.fromisoformat(stamp)+timedelta(minutes=minutes)
            db.execute("insert into transfers values(?,?,?,?,?,?,?)",(ref,cid,x,y,value,at.isoformat(),category))
        if not c:
            continue
        owner = ('victim2' if i%2 else 'victim')+'@cyberguard.demo'
        db.execute("insert into cases(id,owner,phone,title,src,dst,amount,stamp,description) values(?,?,?,?,?,?,?,?,?)",
                   (cid,owner,f'900000{i:04}',c['fraud_category'],src,dst,amount,stamp,
                    f"I dispute the transfer to {dst}. My total reported loss was INR {c['reported_loss_inr']}."))
        db.execute("insert into logs(cid,actor,event,status) values(?,?,?,?)",(cid,owner,'Complaint imported','Pending'))
        if i%5==4:
            note = 'Transfer verified. Onward transfers reviewed and referred for follow-up.'
            db.execute("update cases set verified=?,status='Completed',message=? where id=?",(first,note,cid))
            db.execute("insert into logs(cid,actor,event,status) values(?,?,?,?)",(cid,'investigator@cyberguard.demo',note,'Completed'))
