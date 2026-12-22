"""Shared, allow-listed public fields. No complaint text or reporter fields."""
import re
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, AwareDatetime, model_validator

TYPES = ('PHONE_NUMBER','UPI_ID','BANK_ACCOUNT','IFSC','URL','DOMAIN','SMS_SENDER_ID',
         'EMAIL','MESSAGE_PATTERN','OTHER')
CATEGORIES = ('PAYMENT_SCAM','IMPERSONATION','PHISHING','INVESTMENT_SCAM','OTHER')
METHODS = ('Fake customer support','Payment diversion','Credential request','Fake investment','Other verified scam')
SEVERITIES = ('LOW','MEDIUM','HIGH','CRITICAL')
ORGS = ('Bank','Government agency','Courier','Online marketplace','Telecom provider')
PATTERNS = {
    'PHONE_NUMBER': r'\+?[0-9]{7,15}',
    'UPI_ID': r'[a-z0-9._-]{2,64}@[a-z0-9.-]{2,40}',
    'BANK_ACCOUNT': r'[A-Z0-9-]{4,34}',
    'IFSC': r'[A-Z]{4}0[A-Z0-9]{6}',
    'SMS_SENDER_ID': r'[A-Z0-9-]{3,16}',
    'EMAIL': r'[a-z0-9._+-]+@[a-z0-9.-]+\.[a-z]{2,}',
    'DOMAIN': r'(?:[a-z0-9-]+\.)+[a-z]{2,}',
    'OTHER': r'[A-Za-z0-9._-]{3,60}',
    'MESSAGE_PATTERN': r'[a-zA-Z *.-]{5,100}',
}


def normalize(kind,value):
    v=value.strip()
    if kind=='PHONE_NUMBER':
        v=re.sub(r'[\s()-]','',v)
    if kind in ('BANK_ACCOUNT','IFSC','SMS_SENDER_ID'):
        v=v.upper()
    if kind in ('EMAIL','UPI_ID','DOMAIN','MESSAGE_PATTERN','OTHER'):
        v=v.lower()
    if kind=='URL':
        u=urlsplit(v)
        if (u.scheme not in ('http','https') or not u.hostname or u.username is not None
            or u.query or u.fragment or u.port or u.path not in ('','/')
            or not re.fullmatch(PATTERNS['DOMAIN'],u.hostname)):
            raise ValueError('Use a public URL origin only')
        return f'{u.scheme}://{u.hostname}'
    if kind not in PATTERNS or not re.fullmatch(PATTERNS[kind],v):
        raise ValueError('Invalid identifier')
    return v


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False)


class Indicator(Strict):
    id: str=Field(pattern='^[a-f0-9]{32}$')
    type: Literal[*TYPES]
    value: str=Field(max_length=180)
    category: Literal[*CATEGORIES]
    severity: Literal[*SEVERITIES]
    description: Literal['Investigator-verified fraud identifier']='Investigator-verified fraud identifier'
    scam_method: Literal[*METHODS]
    organization: Literal[*ORGS] | None=None
    confidence: float=Field(ge=0,le=1)
    evidence_summary: Literal['Supporting evidence reviewed by an investigator']='Supporting evidence reviewed by an investigator'
    case_reference: str=Field(pattern='^[a-f0-9]{32}$')
    verified_at: AwareDatetime
    expires_at: AwareDatetime
    verification_status: Literal['VERIFIED']
    source: Literal['CyberGuard']='CyberGuard'

    @model_validator(mode='after')
    def check(self):
        self.value=normalize(self.type,self.value)
        if self.verified_at>datetime.now(timezone.utc) or self.expires_at<=self.verified_at:
            raise ValueError('Invalid verification or expiry time')
        return self


class Publish(Strict):
    indicator: Indicator
    expected_version: int=Field(ge=0)
    operation_id: str=Field(pattern='^[a-f0-9]{32}$')


class Revoke(Strict):
    expected_version: int=Field(gt=0)
    operation_id: str=Field(pattern='^[a-f0-9]{32}$')


class Registration(Strict):
    fcm_token: str=Field(min_length=20,max_length=4096,pattern=r'^\S+$')


class Ack(Strict):
    version: int=Field(ge=0)
