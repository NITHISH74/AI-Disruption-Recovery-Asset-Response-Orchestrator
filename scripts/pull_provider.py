"""Run once per scheduled provider poll. Expects a JSON array of normalized observations."""
import argparse
import os
from pathlib import Path
import sys
from dotenv import load_dotenv
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.integrations import request
from app.telemetry import ServiceTelemetry, EquipmentTelemetry


def poll(feed):
    prefix='SYNCRIA_'+feed.upper()
    batch=request('GET',os.environ[prefix+'_URL'],os.environ[prefix+'_API_TOKEN'])
    model=EquipmentTelemetry if feed=='equipment' else ServiceTelemetry
    events=[model.model_validate(row) for row in batch]
    for event in sorted(events,key=lambda e:e.observed_at,reverse=True):
        request('POST',os.environ['SYNCRIA_INTAKE_URL'].rstrip('/')+'/api/telemetry/'+feed,
                os.environ[prefix+'_FEED_TOKEN'],json=event.model_dump(mode='json'))


if __name__=='__main__':
    load_dotenv()
    parser=argparse.ArgumentParser()
    parser.add_argument('feed',choices=['flight','train','equipment'])
    poll(parser.parse_args().feed)
