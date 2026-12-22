"""Firestore persistence for the existing intelligence API."""
import hashlib
import time
from threading import Event
from fastapi import HTTPException
from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

wake = Event()


def hashed(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Store:
    def __init__(self, app):
        db = self.db = firestore.client(app=app)
        self.head = db.document('cg_meta/version')
        self.devices = db.collection('cg_devices')
        self.events = db.collection('cg_events')
        self.records = db.collection('cg_indicators')
        self.jobs = db.collection('cg_outbox')

    def latest(self, tx=None):
        return (self.head.get(transaction=tx).to_dict() or {}).get('version', 0)

    def change(self, key, body, actor, fingerprint, now, prepare):
        op = self.db.document('cg_operations/' + hashed(body.operation_id))
        ref = self.records.document(hashed(key))

        @firestore.transactional
        def commit(tx):
            old = op.get(transaction=tx).to_dict()
            if old:
                if old['hash'] != fingerprint:
                    raise HTTPException(409, 'Operation already used')
                return old['payload']
            current = ref.get(transaction=tx).to_dict()
            record, action = prepare(body, current, now)
            unique = self.db.document('cg_identifiers/' + hashed(record['type'] + ':' + record['value']))
            owner = unique.get(transaction=tx).to_dict()
            if owner and owner['id'] != key:
                raise HTTPException(409, 'Duplicate identifier')
            version = self.latest(tx) + 1
            record['version'] = version
            tx.set(self.head, dict(version=version))
            tx.set(unique, dict(id=key))
            tx.set(ref, record)
            tx.create(op, dict(hash=fingerprint, payload=record))
            tx.create(self.events.document(str(version)), dict(version=version, actor=actor,
                      action=action, created=now.isoformat(), indicator_id=key,
                      operation=body.operation_id, payload=record))
            tx.create(self.jobs.document(str(version)), dict(version=version, cursor='', due=0, attempts=0))
            return record

        result = commit(self.db.transaction())
        wake.set()
        return {'data': result}

    def register(self, token, secret):
        ref = self.devices.document(hashed(token))
        ref.set(dict(token=token, secret=secret, device_id=ref.id), merge=True)
        return ref.id

    def device(self, secret):
        matches = self.devices.where(filter=FieldFilter('secret', '==', secret)).limit(1).get()
        if not matches:
            raise HTTPException(401, 'Device authentication required')
        return matches[0].id

    def ack(self, who, version):
        ref = self.devices.document(who)

        @firestore.transactional
        def save(tx):
            if version > self.latest(tx):
                raise HTTPException(409, 'Unknown version')
            row = ref.get(transaction=tx).to_dict()
            if not row:
                raise HTTPException(401, 'Device authentication required')
            value = max(row.get('ack', 0), version)
            tx.update(ref, dict(ack=value))
            return value

        return save(self.db.transaction())

    def updates(self, since, limit):
        version = self.latest()
        if since > version:
            raise HTTPException(409, 'Cursor ahead of server')
        query = self.events.where(filter=FieldFilter('version', '>', since)).where(
            filter=FieldFilter('version', '<=', version)).order_by('version').limit(limit)
        data = [row.get('payload') for row in query.stream()]
        cursor = data[-1]['version'] if data else since
        return dict(data=data, next_version=cursor, version=version, has_more=cursor < version)

    def deliver(self, push):
        jobs = self.jobs.where(filter=FieldFilter('due', '<=', time.time())).order_by('due').limit(1).get()
        if not jobs:
            return False
        job = jobs[0]
        devices = self.devices.where(filter=FieldFilter('device_id', '>', job.get('cursor'))).order_by('device_id').limit(25).get()
        for device in devices:
            try:
                valid = push(device.get('token'), job.get('version'))
            except Exception:
                attempts = job.get('attempts') + 1
                job.reference.update(dict(attempts=attempts, due=time.time()+min(3600, 5*2**min(attempts, 10))))
                return True
            if not valid:
                device.reference.delete()
            job.reference.update(dict(cursor=device.id, attempts=0))
        if len(devices) < 25:
            job.reference.delete()
        return True
