import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
import cloud_api as api
import test_cyberguard as portal
from ledger import connect


class Integration(unittest.TestCase):
    setUp=portal.PortalTest.setUp
    post=portal.PortalTest.post
    login=portal.PortalTest.login

    def test_media(self):
        self.login('victim')
        url=self.post('/new',title='Report',phone='9000000000',src='ABCD',dst='EFGH',
                      stamp='2026-01-01T10:00',amount='1234',description='Test',
                      evidence=(io.BytesIO(b'Invoice KX773 total INR 1234'),'invoice.txt')).request.path
        self.login('investigator')
        response=self.post(url,action='ask',question='What is the total in the attached invoice?')
        self.assertIn(b'KX773',response.data)
        self.assertNotIn(b'KX773',self.post('/case/CASE0005',action='ask',media='1',question='Invoice').data)

    def test_before_android_setup(self):
        env={'INTELLIGENCE_DB':str(self.path.parent/'preflight.db'),
             'FIREBASE_PROJECT_ID':'cyberguard-intelligence','FIREBASE_ANDROID_APP_ID':'',
             'FCM_DELIVERY_ENABLED':'true','CLOUD_INTELLIGENCE_API_KEY':'b'*40}
        with patch.dict(os.environ,env), TestClient(api.app) as client:
            self.assertEqual(client.get('/healthz').status_code,200)
            path=api.INTEL+'/connection-status'
            self.assertEqual(client.get(path).status_code,403)
            headers={'Authorization':'Bearer '+'b'*40,'X-Investigator':'a'*64}
            state=client.get(path,headers=headers).json()['data']
            self.assertEqual(state['project_id'],'cyberguard-intelligence')
            self.assertFalse(state['delivery_enabled'])
            self.assertEqual(state['devices'],0)
            self.assertEqual(client.post(api.MOBILE+'/devices/register',
                                         json={'fcm_token':'x'*64}).status_code,403)

    def test_messaging_preflight(self):
        env={'INTELLIGENCE_DB':str(self.path.parent/'firebase.db'),
             'FIREBASE_ANDROID_APP_ID':'1:484439069672:android:e367c2c96f1010da1a4a5d',
             'FCM_DELIVERY_ENABLED':'true'}
        with patch.dict(os.environ,env), patch('cloud_api.firebase',return_value=None), patch('firebase_admin.messaging.send') as send:
            with TestClient(api.app) as client:
                self.assertEqual(client.get('/healthz').status_code,200)
                send.assert_called_once()
                self.assertTrue(send.call_args.kwargs['dry_run'])
            send.side_effect=ValueError('invalid credentials')
            with self.assertRaisesRegex(RuntimeError,'FCM validation failed'):
                with TestClient(api.app):
                    pass

    def test_broadcast(self):
        env={'CLOUD_INTELLIGENCE_API_KEY':'a'*40,'CLOUD_INTELLIGENCE_API_URL':'https://local.test',
             'INTELLIGENCE_PUBLISHING_ENABLED':'true','INTELLIGENCE_DB':str(self.path.parent/'cloud.db')}
        with patch.dict(os.environ,env):
            api.migrate()
            client=TestClient(api.app)
            self.addCleanup(client.close)
            mobile=api.MOBILE
            self.assertNotEqual(client.get(api.INTEL).status_code,200)
            self.assertEqual(client.get(mobile+'/intelligence/manifest').status_code,401)
            registration=mobile+'/devices/register'
            token={'fcm_token':'x'*64}
            with patch('cloud_api.firebase',side_effect=ValueError()):
                self.assertEqual(client.post(registration,json=token).status_code,403)
            api.app.dependency_overrides[api.attest]=lambda: True
            self.addCleanup(api.app.dependency_overrides.clear)
            auth={'Authorization':'Bearer '+client.post(registration,json=token).json()['data']['device_token']}
            self.login('victim')
            url='/case/CASE0005/intelligence'
            self.assertEqual(self.post(url,intent='verify').status_code,403)
            self.login('investigator')
            verify=dict(intent='verify',reviewed='yes',kind='UPI_ID',value='Test@Example',
                        category='PAYMENT_SCAM',severity='HIGH',method='Payment diversion',
                        confidence=95,days=60)
            self.assertIn(b'test@example',self.post(url,**verify).data)
            self.assertIn(b'already registered',self.post(url,**verify).data)
            db=connect(self.path)
            self.addCleanup(db.close)
            def action(**fields):
                r=db.execute('select * from intelligence').fetchone()
                return self.post(url,id=r['id'],operation=r['operation'],approved='yes',**fields)
            self.assertEqual(action(intent='publish').status_code,403)
            with db:
                db.execute("insert into publishers values('investigator@cyberguard.demo')")
            requests=[]
            def send(method,path,headers,json,**kwargs):
                requests.append((path,headers,json))
                return client.request(method,path,headers=headers,json=json)
            with patch('broadcast.httpx.request',side_effect=send):
                self.assertIn(b'Cloud confirmed',action(intent='publish').data)
                path,h,body=requests[0]
                self.assertEqual(client.post(path,headers=h,json=body).json()['data']['version'],1)
                self.assertEqual(action(intent='publish').status_code,409)
                verify['severity']='CRITICAL'
                action(**verify)
                self.assertIn(b'Cloud confirmed',action(intent='publish').data)
                self.assertIn(b'Cloud confirmed',action(intent='revoke').data)
            self.assertIn(b'REVOKED',self.client.get('/intelligence').data)
            self.assertEqual(client.get(mobile+'/intelligence/manifest',headers=auth).json()['data']['version'],3)
            for version,status in enumerate(['PUBLISHED','PUBLISHED','REVOKED']):
                result=client.get(mobile+'/intelligence/updates',headers=auth,
                                  params={'since_version':version,'limit':1}).json()
                self.assertEqual(result['next_version'],version+1)
                self.assertEqual(result['data'][0]['status'],status)
                self.assertNotIn('CASE0005',str(result))
                self.assertNotIn('Asha',str(result))
            self.assertEqual(client.post(mobile+'/devices/sync-ack',headers=auth,json={'version':3}).status_code,200)
            with patch('cloud_api.push',side_effect=RuntimeError()):
                self.assertTrue(api.deliver())
            with patch('cloud_api.push',return_value=True):
                self.assertTrue(api.deliver())
            self.assertEqual(client.get(api.INTEL+'/broadcast-history',headers=h).json()['pending_notifications'],2)
