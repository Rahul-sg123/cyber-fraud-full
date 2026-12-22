import sqlite3
import tempfile
import unittest
from pathlib import Path

from cyberguard import app
from ledger import initialize, connect


class PortalTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'demo.db'
        initialize(self.path)
        app.config.update(TESTING=True, DATABASE=self.path)
        self.client = app.test_client()
        self.client.get('/login')

    def post(self, url, **data):
        with self.client.session_transaction() as session:
            data['csrf'] = session['csrf']
        return self.client.post(url,data=data,follow_redirects=True)

    def login(self, role, suffix=''):
        self.post('/logout')
        r = self.post('/login',role=role,email=role+suffix+'@cyberguard.demo',password=role+'123')
        self.assertEqual(r.status_code,200)
        self.assertIn(b'Sign out',r.data)

    def test_workflow(self):
        self.login('victim')
        r=self.post('/new',title='Fake KYC',phone='9000000000',amount='25000',src='DEMO100',
                    dst='DEMO200',stamp='2026-09-15T10:30',description='Disputed transfer')
        url=r.request.path
        self.assertTrue(url.startswith('/case/'))
        self.assertNotIn(b'AI-assistant',r.data)
        self.assertEqual(self.post(url,action='ask',question='victim').status_code,403)
        self.login('victim','2')
        self.assertEqual(self.client.get(url).status_code,404)
        self.login('investigator')
        self.assertEqual(self.client.get('/new').status_code,403)
        self.assertNotIn(b'TX-DEMO',self.client.get(url+'?start=11:00').data)
        self.assertIn(b'TX-DEMO',self.client.get(url).data)
        self.assertEqual(self.post(url,action='verify',version=0,ref='DSAMPLE').status_code,400)
        self.assertEqual(self.post(url,action='risk',version=0,account='DEMO200',reason='test').status_code,400)
        self.assertIn(b'LINK030',self.post(url,action='verify',version=0,ref='TX-DEMO').data)
        for key in ('DEMO100','SHOP01','ACC00010'):
            self.assertEqual(self.post(url,action='risk',version=1,account=['DEMO200',key],reason='test').status_code,403)
        self.assertIn(b'Risk 86',self.post(url,action='risk',version=1,account=['DEMO200','LINK030'],reason='Confirmed').data)
        self.assertEqual(self.post(url,action='note',version=1,message='old').status_code,409)
        self.assertIn(b'Follow up',self.post(url,action='note',version=2,message='Follow up').data)
        self.login('investigator','2')
        closed=self.post(url,action='complete',version=3,reviewed='yes',message='Reviewed evidence')
        for text in [b'Arun Das',b'Mira Sen',b'Completed',b'Follow up']:
            self.assertIn(text,closed.data)
        self.assertEqual(self.post(url,action='note',version=4,message='late').status_code,409)
        self.login('victim')
        self.assertIn(b'Reviewed evidence',self.client.get(url).data)
        db=connect(self.path)
        for statement in ["delete from logs","update logs set event='broken'"]:
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(statement)
        db.close()

    def test_ledger(self):
        self.login('victim')
        url=self.post('/new',title='Unknown transfer',phone='9000000000',amount='1234',
                      src='UNLISTED1',dst='UNLISTED2',stamp='2026-01-01T12:00',
                      description='Test report').request.path
        self.assertNotIn(b'Bank transactions',self.client.get(url+'?tab=verify').data)
        self.login('investigator')
        def results(query=''):
            return self.client.get(url+'?'+query).get_data(as_text=True)
        full=results()
        import math
        db=connect(self.path)
        total=db.execute('select count(*) from transfers').fetchone()[0]
        db.close()
        pages=math.ceil(total/50)
        self.assertGreater(total,755)
        self.assertIn(f'{total} of {total} transactions',full)
        self.assertIn('No independent bank transfer in these results',full)
        self.assertIn(f'Page {pages} of {pages}',results(f'page={pages}'))
        self.assertIn(f'0 of {total} transactions',results('src=UNLISTED1'))
        filtered='src=UNLISTED1&day=2026-01-01&start=12:00&end=12:00'
        self.assertIn('Reported transactions (1)',results(filtered))
        self.assertIn('Unverified',results(filtered))
        self.assertIn('Reported transactions (0)',results(filtered+'&ref=UNKNOWN'))
        before=self.client.get('/ledger-revision').json
        self.post(url,action='note',version=0,message='Waiting for evidence')
        self.assertNotEqual(before,self.client.get('/ledger-revision').json)
        self.assertIn('Waiting for evidence',results(filtered))
        self.assertIn('Reported transactions (1)',results('src=UNLISTED2'))
        self.assertIn(f'2 of {total} transactions',results('src=demo100'))
        self.assertIn(f'3 of {total} transactions',results('src=DEMO200'))
        self.assertIn('TX-DEMO',results('day=2026-09-15'))
        self.assertIn(f'1 of {total} transactions',results('ref=tx-demo'))
        window=results('src=DEMO100&day=2026-09-15&start=10:30&end=10:30')
        self.assertIn('TX-DEMO',window)
        self.assertNotIn('DSAMPLE',window)
        self.assertNotIn('Confirm fraud',window)

    def test_assistant(self):
        self.login('investigator')
        def ask(q):
            return self.post('/case/CASE0001',action='ask',question=q).data
        self.assertIn(b'CASE0086',ask('Is this fraudster involved in other cases?'))
        self.assertIn(b'Victim details and contact',ask('Who is the victim?'))
        reply=ask('Who is Ravi Shah?').split(b'<aside class="copy">')[1].split(b'</aside>')[0]
        self.assertNotIn(b'Ravi Shah',reply)
        self.assertIn(b'No matching evidence',reply)

    def test_expanded_trails(self):
        from flow_map import layout
        from collections import Counter
        db=connect(self.path)
        self.addCleanup(db.close)
        count=db.execute('select count(*) from transfers').fetchone()[0]
        initialize(self.path)
        self.assertEqual(count,db.execute('select count(*) from transfers').fetchone()[0])
        accounts={a['id']:a for a in db.execute('select * from accounts')}
        depths=set()
        for trail, in db.execute('select distinct trail from transfers'):
            edges=db.execute("select * from transfers where trail=? and category!='Purchase' order by stamp",(trail,)).fetchall()
            balance=Counter()
            for e in edges:
                if e['category']!='Reported transfer':
                    self.assertGreaterEqual(balance[e['src']],e['amount'])
                balance[e['src']]-=e['amount']
                balance[e['dst']]+=e['amount']
            width,_,_,links=layout(accounts,edges)
            depths.add(width)
            for i,(_,_,x,y) in enumerate(links):
                self.assertFalse(any(x==u and abs(y-v)<44 for _,_,u,v in links[:i]))
        self.assertGreaterEqual(len(depths),3)

    def test_visual_answers(self):
        self.login('investigator')
        def ask(question,cid='CASE0005'):
            return self.post('/case/'+cid,action='ask',question=question).get_data(as_text=True)
        flow=ask('Generate a money flow graph')
        self.assertIn('data-node="ACC00494"',flow)
        self.assertNotIn('Save risk changes',flow)
        self.assertIn('Account risk',ask('Chart risk scores by account'))
        for kind in ['bar','line','area','scatter','histogram']:
            self.assertIn('class="plot"',ask(kind+' chart of transactions'))
        pie=ask('Generate a pie chart and a transaction table')
        self.assertIn('class="pie"',pie)
        self.assertIn('TXN000008',pie)
        self.assertIn('class="audit"',ask('Show logs in a table'))
        self.assertIn('No matching records',ask('Graph transfers above 9999999'))
        self.assertIn('ATM withdrawal',ask('Table of ATM withdrawals','CASE0010'))
        self.assertEqual(ask('Top 3 risk scores bar chart').count('<rect '),3)
        filtered=ask('Graph and table of transfers from ACC00494 above ₹1,000')
        self.assertEqual(filtered.count('data-transfer='),1)
        self.assertIn('TXN000008',filtered)
        pending=ask('Show a money flow graph','CASE0001')
        self.assertIn('unverified',pending)
        self.assertNotIn('data-node=',pending)
        self.assertIn('Reported INR',pending)

    def test_evidence(self):
        from io import BytesIO
        self.login('victim')
        data=dict(title='Sample',phone='9000000000',amount='1234',src='BANK101',dst='BANK102',
                  stamp='2026-12-22T10:30',description='Sample evidence')
        result=self.post('/new',**data,evidence=[(BytesIO(b'example'),'notes.txt'),
                         (BytesIO(b'<script>bad()</script>'),'fake.png','image/png')])
        path=result.request.path+'/evidence/'
        self.assertIn(b'notes.txt',result.data)
        self.assertEqual(self.client.get(path+'1').data,b'example')
        self.assertIn('attachment',self.client.get(path+'2').headers['Content-Disposition'])
        self.assertEqual(self.client.get('/case/CASE0001/evidence/1').status_code,404)
        self.assertEqual(self.post('/new',**data,evidence=[(BytesIO(b'x'),'ok.txt'),
                         (BytesIO(b''),'empty.txt')]).status_code,400)
        db=connect(self.path)
        self.assertEqual(db.execute('select count(*) from evidence').fetchone()[0],2)
        self.assertEqual(db.execute("select count(*) from cases where src='BANK101'").fetchone()[0],1)
        db.close()
        self.login('victim','2')
        self.assertEqual(self.client.get(path+'1').status_code,404)
        self.login('investigator')
        self.assertEqual(self.client.get(path+'1').data,b'example')
        self.assertIn('attachment',self.client.get(path+'1?download=1').headers['Content-Disposition'])

    def test_access(self):
        self.assertEqual(self.client.post('/register').status_code,403)
        r=self.post('/login',role='investigator',email='victim@cyberguard.demo',password='victim123')
        self.assertIn(b'Check your portal',r.data)
        self.assertEqual(self.client.get('/case/CASE0001').status_code,302)
        self.post('/register',name='Test',email='test@example.test',role='investigator',password='secure-test')
        self.post('/login',role='victim',email='test@example.test',password='secure-test')
        self.assertEqual(self.client.get('/case/CASE0001').status_code,404)


if __name__=='__main__':
    unittest.main()
