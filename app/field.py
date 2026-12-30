"""Controller-submitted paired observations. Persist counts only."""
import json
import time
import unicodedata
import uuid
from typing import Literal
from pydantic import BaseModel, Field
from .integrations import records


class CrowdPair(BaseModel):
    zone: str = Field(pattern=r'^[\w.-]{1,64}$')
    manual: int = Field(ge=0,le=100000)
    detected: int = Field(ge=0,le=100000)
    capacity: int = Field(gt=0,le=100000)


class VoicePair(BaseModel):
    language: Literal['en','hi','ta','es']
    accent: str = Field(pattern=r'^[\w.-]{1,48}$')
    noise_db: int = Field(ge=0,le=150)
    reference: str = Field(pattern=r'\S',max_length=512)
    transcript: str = Field(max_length=512)


def words(text):
    return ''.join(' ' if unicodedata.category(c).startswith('P') else c
                   for c in unicodedata.normalize('NFC',text.casefold())).split()


def record(store,pair):
    if isinstance(pair,VoicePair):
        expected,heard=words(pair.reference),words(pair.transcript)
        if not expected:
            raise ValueError('Reference words required')
        row=list(range(len(heard)+1))
        for i,a in enumerate(expected,1):
            new=[i]
            for j,b in enumerate(heard,1):
                new.append(min(new[-1]+1,row[j]+1,row[j-1]+(a!=b)))
            row=new
        errors,units=row[-1],len(expected)
        kind,cohort='voice',f'{pair.language}/{pair.accent}/{pair.noise_db//10*10}dB'
    else:
        errors,units=abs(pair.manual-pair.detected),1
        kind,cohort='crowd',pair.zone
    details=pair.model_dump(exclude={'reference','transcript'})
    with records(store) as q:
        q('INSERT INTO field_samples VALUES (?,?,?,?,?,?,?)',uuid.uuid4().hex,kind,cohort,
          int(time.time()),errors,units,json.dumps(details))
        count,total,size=q('SELECT count(*),sum(errors),sum(units) FROM field_samples WHERE kind=? AND cohort=?',
                           kind,cohort).fetchone()
    return dict(cohort=cohort,samples=count,metric='word_error_rate' if kind=='voice' else 'mean_absolute_error',
                value=float(total/size))


class Zone(BaseModel):
    name: str = Field(pattern=r'^[\w.-]{1,40}$')
    left: float = Field(ge=0,lt=1)
    right: float = Field(gt=0,le=1)
    top: float = Field(ge=0,lt=1)
    bottom: float = Field(gt=0,le=1)
    capacity: int = Field(ge=1,le=1000)


def zones():
    import os
    from pathlib import Path
    path=os.getenv('SYNCRIA_ZONES_FILE')
    if not path:
        return []
    rows=[Zone.model_validate(r) for r in json.loads(Path(path).read_text(encoding='utf8'))]
    if len({z.name for z in rows})!=len(rows) or any(z.left>=z.right or z.top>=z.bottom for z in rows):
        raise ValueError('Invalid camera zones')
    return rows
