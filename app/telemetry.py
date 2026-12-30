"""Normalized push contracts for operational feeds."""
from datetime import datetime
from typing import Annotated, Literal
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from .health_events import HealthEvent

Identifier = Annotated[str, Field(pattern=r'^[A-Za-z0-9_.-]{1,80}$')]


class InventorySnapshot(BaseModel):
    departure: AwareDatetime
    arrival: AwareDatetime
    capacity: int = Field(ge=0)
    available_seats: int = Field(ge=0)


class ServiceTelemetry(BaseModel):
    model_config = ConfigDict(extra='forbid')
    event_id: Identifier
    service_id: Identifier
    inventory: InventorySnapshot | None = None
    observed_at: AwareDatetime
    status: Literal['delayed', 'canceled']
    delay_minutes: int | None = Field(default=None, ge=1, le=1440)


class EquipmentTelemetry(HealthEvent):
    observed_at: AwareDatetime


def service_disruption(report, mode, vehicles):
    service = next((v for v in vehicles if v['id']==report.service_id and v['mode']==mode
                    and v['status']=='scheduled'), None)
    if service is None:
        raise ValueError('Feed service must match scheduled inventory and mode')
    if (report.status=='delayed') != (report.delay_minutes is not None):
        raise ValueError('Only a delay report requires delay_minutes')
    departure = datetime.fromisoformat(service['departure'].replace('Z', '+00:00'))
    return dict(type='engine', asset_id=report.service_id, source='service_telemetry',
                service_status=report.status, window_start=departure.isoformat(),
                duration_h=(report.delay_minutes or 60)/60)
