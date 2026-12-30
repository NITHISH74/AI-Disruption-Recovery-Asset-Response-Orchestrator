"""Server-controlled rules, snapshotted for review and execution."""
import os
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveInt


class Policy(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    approved_by: str = Field(min_length=2, pattern=r'\S')
    revision: str = Field(min_length=1)
    cost_per_passenger_hour: NonNegativeFloat
    repair_window_minutes: PositiveInt
    clearance_minutes: PositiveInt
    crew_duty_limit_hours: float = Field(gt=0,le=24)
    transfer_minutes: int = Field(ge=1,le=720)
    mode_change_minutes: int = Field(ge=1,le=720)
    alternate_assets: list[str]
    rebooking_fee: NonNegativeFloat
    compensation_fraction: float = Field(ge=0,le=1)
    transfer_fee: NonNegativeFloat
    missed_connection_fee: NonNegativeFloat
    flight_hour: NonNegativeFloat
    surface_hour: NonNegativeFloat
    flight_reroute: NonNegativeFloat
    surface_reroute: NonNegativeFloat
    exposure_eur: tuple[NonNegativeFloat,NonNegativeFloat,NonNegativeFloat]
    exposure_delay_hours: NonNegativeFloat
    manual_baseline_per_passenger: NonNegativeFloat


def load_policy():
    path=os.getenv('SYNCRIA_RULES_FILE')
    if not path and os.getenv('APP_ENV')!='production':
        return None
    try:
        data=yaml.safe_load(Path(path or 'operator_rules.yaml').read_text(encoding='utf8'))
    except yaml.YAMLError as exc:
        raise ValueError('Invalid operator policy') from exc
    return Policy.model_validate(data).model_dump(mode='json')


def configure(event):
    event.pop('policy',None)
    policy=load_policy()
    if not policy:
        return
    event['policy']=policy
    rules=event['constraints']
    rules.update(protect_connections=True,strict_crew=True,
                 min_connection_min=max(rules['min_connection_min'],policy['transfer_minutes']),
                 mode_change_min=max(rules['mode_change_min'],policy['mode_change_minutes']),
                 alternate_available=rules['alternate_available'] and event['asset_id'] in policy['alternate_assets'])
    if not event.get('service_status') and event['type'] in ('engine','signal'):
        event['duration_h']=(policy['repair_window_minutes']+policy['clearance_minutes'])/60
