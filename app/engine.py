"""Pure deterministic simulation calculations; no network, clock or LLM calls."""
import os
from collections import Counter

try:
    from _syncria_native import scan_cascade
except ImportError:
    scan_cascade = None
from heapq import nsmallest
from datetime import datetime, timedelta, timezone
import random
from . import text_templates as text
from .recovery import cost_options, duty_margins, generate_options, instant, score_options


def seed():
    rng = random.Random(74)
    today = datetime.now(timezone.utc).replace(hour=6, minute=0, second=0, microsecond=0)
    vehicles = []
    for i in range(60):
        flight = i < 40
        n = i if flight else i - 40
        origin, destination = [('BLR', 'DEL'), ('BLR', 'BOM'), ('DEL', 'BLR'), ('BOM', 'BLR')][n % 4]
        if not flight and n < 6:
            origin, destination = ('BLR','DEL') if n % 2 == 0 else ('DEL','BLR')
        dep = today + timedelta(minutes=n * 24)
        vehicles.append({'id': f'AK-{201+n}' if flight else f'TR-{1201+n}', 'mode': 'flight' if flight else 'train', 'origin': origin, 'destination': destination, 'departure': dep.isoformat(), 'arrival': (dep+timedelta(hours=2)).isoformat(), 'capacity': 180 if flight else 240, 'available_seats': 35 if flight else 60, 'status': 'scheduled', 'asset_id': ('RW-17R' if n < 6 else 'RW-35L') if flight else ('S-12' if n < 6 else 'TS-09')})
    names = ['Aarav Sharma', 'Priya Patel', 'Ananya Rao', 'Rohan Mehta', 'Kavya Nair', 'Arjun Singh', 'Meera Iyer', 'Ishaan Gupta', 'Sofia Torres', 'Neha Kapoor', 'Dev Kumar', 'Sara Khan']
    people = []
    for i in range(1100):
        people.append({'id': f'P{i+1:04}', 'name': names[i % len(names)], 'language': rng.choices(['en', 'hi', 'ta', 'es'], [70, 15, 10, 5])[0], 'tier': rng.choices(['regular', 'silver', 'gold', 'medic'], [90, 6, 3, 1])[0]})
    bookings = []
    for i in range(1500):
        person = people[i % 1100].copy()
        v = vehicles[i % 60]
        connecting = vehicles[(i+12)%60]['id'] if i % 7 == 0 else None
        person.update({'booking_id': f'BK{i+1:05}', 'vehicle_id': v['id'], 'pnr': f'SY{i+100000}', 'connection': bool(connecting), 'connecting_vehicle_id': connecting, 'fare': 200 + i % 250, 'rebooked_to': None})
        bookings.append(person)
    crew = [{'name': f'Capt. {name}', 'vehicle_id': f'AK-{201+i}', 'remaining_hours': 1 if i < 2 else 8} for i, name in enumerate(['Rao', 'Sharma', 'Singh', 'Iyer', 'Patel', 'Khan'])]
    for i in range(6,30):
        crew.append({'name': f'Crew {i+1}', 'vehicle_id': vehicles[i]['id'], 'remaining_hours': 8})
    return vehicles, bookings, crew


def compute_cascade(vehicles, passengers, crew, event):
    kind = event['type']
    if kind in ('storm', 'signal'):
        asset = event.get('asset_id', 'RW-17R' if kind == 'storm' else 'S-12')
        ids = [v['id'] for v in vehicles if v['asset_id'] == asset and v['mode'] == ('flight' if kind == 'storm' else 'train')]
        # Simulated feed can specify a window explicitly; without one retain the
        # reproducible demo cohort (the seeded services on the monitored asset).
        if event.get('window_start') and event.get('expected_end'):
            start, end = map(instant, (event['window_start'], event['expected_end']))
            candidates=set(ids)
            ids = [v['id'] for v in vehicles if v['id'] in candidates and start <= instant(v['departure']) <= end]
    else: ids = [event.get('asset_id') or ('AK-201' if kind=='engine' else 'AK-207')]
    # Previously canceled services/bookings are no longer part of the active
    # transport network, whether this is a re-plan or a later incident.
    active={v['id'] for v in vehicles if v.get('status') != 'canceled'}
    ids=[id for id in ids if id in active]
    if not event.get('replanning') and event.get('recovered_early'):
        ids=ids[:max(1,len(ids)//2)]
    affected_ids=set(ids)
    affected=[]
    by_id = {v['id']:v for v in vehicles}
    margins = duty_margins(by_id,crew)
    binding = sorted({c['vehicle_id'] for c in crew if c.get('duty_end') or c.get('duty_start')})
    end = instant(event['expected_end']) if event.get('expected_end') else None
    delay = {k:max(0,end-instant(by_id[k]['departure'])) if end is not None
             else event['duration_h']*3600 for k in ids}
    transfer = event.get('constraints',{}).get('min_connection_min',30)*60
    if scan_cascade is not None and isinstance(passengers, list) and os.getenv('SYNCRIA_NATIVE_IMPACT') == '1':
        affected, inbound, missed = scan_cascade(passengers, affected_ids, by_id, delay, transfer, instant)
    else:
        inbound = []
        missed = 0
        for p in passengers:
            if p.get('status')=='canceled': continue
            source=p['vehicle_id']
            if source in affected_ids: affected.append(p)
            conn = p.get('connecting_vehicle_id')
            if not conn or (source not in affected_ids and conn not in affected_ids): continue
            if source not in affected_ids and source in by_id:
                inbound.append((source,conn))
            origin, onward = by_id.get(source),by_id.get(conn)
            if not origin or not onward or not origin.get('arrival') or onward.get('status')=='canceled':
                missed+=1
                continue
            arrival=instant(origin['arrival'])+delay.get(source,0)
            if origin['destination']!=onward['origin'] or arrival+transfer>instant(onward['departure'])+delay.get(conn,0):
                missed+=1
    risks = []
    for c in crew:
        key=c['vehicle_id']
        if key not in affected_ids: continue
        margin=duty_margins(by_id,[c])[key]
        over=delay[key]-margin
        if over>0:
            risks.append({**c,'crew':c['name'],'vehicle':key,'remaining_hours':margin/3600,'overage_h':round(over/3600,2)})
    breakdown = Counter(p['tier'] for p in affected)
    priority = [p for p in affected if p['tier'] in ('gold','medic')]
    summary = text.IMPACT.format(services=len(ids),passengers=len(affected),connections=missed,crew=len(risks))
    return {'inbound_links':inbound,'duty_margin_seconds':margins,'binding_duty_ids':binding,'affected_vehicles': ids, 'pax_count': len(affected), 'pax_breakdown': {k:breakdown[k] for k in ('regular','silver','gold','medic')}, 'missed_connections':missed, 'connections':missed, 'crew_risks':risks, 'priority_pax':priority, 'passengers_top': nsmallest(10,affected, key=lambda p:(p['tier'] not in ('medic','gold'), p['tier'] != 'medic',p['name'],p['id'])), 'passenger_ids':[p['id'] for p in affected], 'summary_md':summary, '_bookings':affected}
