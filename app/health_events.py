"""Controller-supplied equipment alarms. Time estimates are planning inputs."""
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class HealthEvent(BaseModel):
    model_config=ConfigDict(extra='forbid')
    event_id: str = Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')
    asset_id: str = Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')
    alarm: Literal['engine_vibration','engine_temperature','signal_loss','track_circuit']
    severity: Literal['warning','critical']


# Type, warning and critical planning hours, and the reported symptom.
ALARMS={
    'engine_vibration': ('engine',2,4,'Abnormal vibration'),
    'engine_temperature': ('engine',3,5,'Temperature alarm'),
    'signal_loss': ('signal',1,3,'Signal communication loss'),
    'track_circuit': ('signal',2,4,'Track circuit alarm'),
}


def disruption(report,vehicles):
    kind,warning,critical,_=ALARMS[report.alarm]
    matches=[v['departure'] for v in vehicles if v['status']=='scheduled' and
               (v['mode']=='flight' and v['id']==report.asset_id if kind=='engine'
                else v['mode']=='train' and v['asset_id']==report.asset_id)]
    if not matches:
        raise ValueError('No scheduled service matches the asset and alarm type')
    start=min(datetime.fromisoformat(t.replace("Z","+00:00")) for t in matches)
    return dict(window_start=start.isoformat(),type=kind,asset_id=report.asset_id,source='asset_health',
                duration_h=critical if report.severity=='critical' else warning,
                health=report.model_dump())
