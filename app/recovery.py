"""Deterministic, bounded search over the current direct-service inventory.

All times are compared as UTC instants. Costs are illustrative USD estimates.
A proposal reserves capacity in its own simulation only.
"""
import os
from collections import Counter, defaultdict
from .itineraries import fill_connections, protect_segments
from .native_seats import NativeSeats, SeatAllocator, measure_option

try:
    from _syncria_native import index_routes
except ImportError:
    index_routes = None

try:
    from _syncria_native import recovery_candidates
except ImportError:
    recovery_candidates = None
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from .intelligence import priority_order


class PlanConflict(ValueError):
    """The approved manifest can no longer be fulfilled."""


def verify_manifest(option, changes):
    if 'approvable' not in option:
        return  # Historical execution format
    expected = {bid:g['vehicle_id'] for g in option['groups'] for bid in g['booking_ids']}
    actual = {c['booking_id']:c['to_vehicle'] for c in changes}
    expected_paths = {bid:g['leg_ids'] for g in option['groups'] if g.get('leg_ids') for bid in g['booking_ids']}
    for g in option['groups']:
        if g.get('previous_legs'):
            i,old=g['segment_index'],g['previous_legs']
            expected_paths[g['booking_ids'][0]]=old[:i]+g.get('leg_ids',[g['vehicle_id']])+old[i+1:]
    if expected_paths != {c['booking_id']:c['leg_ids'] for c in changes if c.get('leg_ids')}:
        raise PlanConflict('Itinerary changed. Generate fresh options.')
    if not option['approvable'] or len(changes)!=len(expected) or actual!=expected:
        raise PlanConflict('Inventory changed. Generate fresh options.')


class Rules(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    budget_usd: float | None = Field(default=None, ge=0)
    min_connection_min: int = Field(default=30, ge=0, le=720)
    mode_change_min: int = Field(default=30, ge=0, le=720)
    max_wait_hours: float = Field(default=24, gt=0, le=168)
    allow_cross_mode: bool = True
    protect_connections: bool = False
    strict_crew: bool = False
    alternate_available: bool = True
    objective: Literal['balanced','cost','speed'] = 'balanced'


def instant(value):
    stamp = datetime.fromisoformat(value.replace('Z','+00:00'))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.timestamp()


def duty_margins(vehicles, crew):
    """Seconds of schedulable delay before each assigned crew member runs out."""
    margins = {}
    for member in crew:
        service = member['vehicle_id']
        if service not in vehicles:
            continue
        vehicle = vehicles[service]
        if member.get('duty_end'):
            margin = instant(member['duty_end']) - instant(vehicle.get('arrival') or vehicle['departure'])
        elif member.get('duty_start') and member.get('duty_limit_hours') is not None:
            margin = (instant(member['duty_start']) + 3600*float(member['duty_limit_hours'])
                      - instant(vehicle.get('arrival') or vehicle['departure']))
        else:
            # Synthetic roster provides additional delay tolerance directly.
            margin = float(member.get('remaining_hours',0))*3600
        margins[service] = min(margins.get(service, margin), margin)
    return margins


class Inventory:
    def __init__(self, vehicles, impact, rules):
        self.rules = rules
        self.services = {v['id']: v for v in vehicles}
        self.dep = {v['id']:instant(v['departure']) for v in vehicles}
        self.arr = {v['id']:instant(v.get('arrival') or v['departure']) for v in vehicles}
        self.unknown_arrival = {v['id'] for v in vehicles if not v.get('arrival') or self.arr[v['id']]<=self.dep[v['id']]}
        for key in self.unknown_arrival:
            self.arr[key] = self.dep[key]+7200  # conservative demo duration, flagged below
        self.routes = defaultdict(list)
        self.margins = impact.get('duty_margin_seconds', {})
        self.affected = set(impact['affected_vehicles'])
        def eligible(v):
            key = v['id']
            return (key not in self.affected and v.get('status','scheduled') == 'scheduled'
                    and v['available_seats'] > 0 and not self.margins.get(key, 0) < 0
                    and (not rules.protect_connections or key not in self.unknown_arrival)
                    and (not rules.strict_crew or key in self.margins))

        if index_routes is not None and os.getenv('SYNCRIA_NATIVE_ROUTES') == '1':
            rows = []
            for v in vehicles:
                if eligible(v):
                    key = v['id']
                    rows.append((key, self.dep[key], self.arr[key], key in self.unknown_arrival,
                                 v['origin'], v['destination'], v['mode']))
            self.routes.update(index_routes(rows))
        else:
            for v in vehicles:
                if eligible(v):
                    self.routes[v['origin'],v['destination'],v['mode']].append(v['id'])
            for route in self.routes.values():
                route.sort(key=lambda k:(k in self.unknown_arrival,self.arr[k],self.dep[k],k))
        self.native_options = measure_option is not None and recovery_candidates is not None and os.getenv("SYNCRIA_NATIVE_OPTIONS") == "1"
        self.native_seats = SeatAllocator is not None and os.getenv("SYNCRIA_NATIVE_SEATS") == "1"
        self.native = NativeSeats(self) if self.native_seats or self.native_options else None

    def allocate(self, ordered, canceled, delays, fastest):
        """Priority-first assignment. Keep a cursor per source and mode as seats fill."""
        if self.native_seats and not any(v['mode']=='bus' for v in self.services.values()):
            return self.native.allocate(ordered,canceled,delays,fastest)
        seats = {}
        cursors = {}
        manifest = defaultdict(list)
        # Services sharing the same route and departure share the seat cursor.
        # A candidate passed for timing or depleted capacity cannot become usable.
        pools = {}
        for key in canceled:
            v = self.services[key]
            modes = [v['mode']]
            if self.rules.allow_cross_mode:
                modes.extend(m for m in ('flight','train','bus') if m!=v['mode'])
            pools[key] = []
            for mode in modes:
                route = (v['origin'],v['destination'],mode)
                cursor = (route,self.dep[key],v['mode'])
                pools[key].append((mode,self.routes.get(route,()),cursor))
        for b in ordered:
            source = b['vehicle_id']
            if source not in canceled:
                continue
            v = self.services[source]
            preferred = v['mode']
            candidates = []
            for mode,route,cursor in pools[source]:
                index = cursors.get(cursor,0)
                while index < len(route):
                    target = route[index]
                    wait = self.dep[target]-self.dep[source]
                    if (0 < wait <= self.rules.max_wait_hours*3600
                            and (mode==preferred or wait >= self.rules.mode_change_min*60)
                            and seats.get(target,self.services[target]['available_seats'])>0):
                        candidates.append(target)
                        break
                    index += 1
                cursors[cursor] = index
            if not candidates:
                continue
            connection = b.get('connecting_vehicle_id')
            target = candidates[0]
            for other in candidates[1:]:
                # Same mode wins ties. Prioritize protecting an onward connection.
                prefer_other = fastest and self.arr[other]<self.arr[target]
                if connection:
                    first = self.connects(target,self.arr[target],connection,canceled,delays)
                    second = self.connects(other,self.arr[other],connection,canceled,delays)
                    if first!=second:
                        prefer_other = second
                if prefer_other:
                    target = other
            seats[target] = seats.get(target,self.services[target]['available_seats'])-1
            manifest[target].append(b['booking_id'])
        return manifest

    def connects(self, target, arrival, connection, canceled, delays):
        if not connection:
            return True
        if not target or target in self.unknown_arrival or connection not in self.dep or connection in canceled:
            return False
        onward = self.services[connection]
        if (onward.get('status')=='canceled' or target==connection
                or self.services[target]['destination']!=onward['origin']):
            return False
        buffer = self.rules.min_connection_min
        if self.services[target]['mode'] != onward['mode']:
            buffer = max(buffer,self.rules.mode_change_min)
        return arrival + buffer*60 <= self.dep[connection]+delays.get(connection,0)


def cost_options(scored, fare_book=None):
    """Reconcile whole-dollar components. The simulation supplies booking-level totals."""
    result = []
    for option in scored:
        parts = dict(option.get('cost_breakdown',{}))
        if not parts and fare_book is not None:
            canceled = set(option.get('cancel_ids',[]))
            moved = [b for b in fare_book['bookings'] if b['vehicle_id'] in canceled]
            parts = dict(rebooking_ops=25*len(moved),
                         compensation=round(sum(float(b.get('fare',200))*.1 for b in moved)),
                         delay_exposure=round(option.get('passenger_hours',0)*15))
        if not parts:
            parts = {'estimate':option['cost_usd']}
        result.append({**option,'cost_breakdown':parts,'cost_usd':sum(parts.values())})
    return result


def score_options(raw, constraints=None):
    rules = Rules.model_validate(constraints or {})
    result = []
    for option in raw:
        o = dict(option)
        pax = max(1,o['pax_affected'])
        missed = o.get('missed_connections',0)
        remaining = o.get('unassigned',0)
        within = rules.budget_usd is None or o['cost_usd'] <= rules.budget_usd
        reasons = list(o.get('blockers',[]))
        if remaining: reasons.append(f'{remaining} bookings have no eligible seat')
        if not within: reasons.append('Exceeds recovery budget')
        if rules.protect_connections and missed: reasons.append('Onward connections at risk')
        if not o['crew_safe'] and (rules.strict_crew or o.get('binding_duty_violation')):
            reasons.append('Crew duty coverage insufficient')
        if not o['rules_compliant'] and not reasons: reasons.append('Transit constraints failed')
        o['blockers'] = reasons
        o['rules_compliant'] = not reasons
        o['approvable'] = not reasons
        penalties = {
            'crew': 0 if o['crew_safe'] else 25,
            'coverage_unknown': min(12,3*len(o.get('unknown_crew',[]))),
            'unseated': min(35,round(100*remaining/pax)),
            'connections': min(20,round(50*missed/pax)),
            'delay': min(15,round(3*o.get('passenger_hours',0)/pax)),
            'capacity': 6 if o.get('tight_inventory') else 0,
            'constraints': 15 if reasons else 0,
        }
        o['confidence'] = max(40,98-sum(penalties.values()))
        o['confidence_basis'] = {'base':98,'penalties':penalties,'before_history':o['confidence']}
        # Convert disruption into comparative planning points, distinct from USD.
        delay_weight = {'speed':60,'balanced':20,'cost':0}[rules.objective]
        o['objective_score'] = round(o['cost_usd'] + delay_weight*o.get('weighted_hours',0)
            + 150*missed + 500*remaining + 250*o.get('priority_unassigned',0))
        o['trade_offs'] = dict(within_budget=within,crew_risk=not o['crew_safe'],
            cancellations=len(o.get('cancel_ids',[])),unassigned=remaining,
            missed_connections=missed,mode_changes=o.get('mode_changes',0))
        result.append(o)
    return compare(result)


def preference(o):
    return (not o['approvable'], not o['crew_safe'], o['unassigned'] if 'unassigned' in o else 0,
            o['objective_score'], -o['confidence'], o['option_id'])


def compare(options):
    if not options: return []
    baseline = options[0]
    cheapest = min(o['cost_usd'] for o in options)
    for rank,o in enumerate(sorted(options,key=preference),1):
        o['rank'] = rank
        diff = o['cost_usd']-baseline['cost_usd']
        hours = round(o.get('passenger_hours',0)-baseline.get('passenger_hours',0),1)
        o['trade_offs'].update(additional_cost_usd=o['cost_usd']-cheapest,
                              cost_vs_a_usd=diff,passenger_hours_vs_a=hours)
        comparison = (f"Compared with A, {diff:+,} USD and {hours:+,.1f} passenger-hours."
                      if o is not baseline else "Baseline for cost and delay comparisons.")
        o['explanation'] = o['explanation_md'] = (
            f"{o.get('rationale',o.get('strategy',''))} {comparison} "
            f"{o.get('missed_connections',0)} connections at risk. "
            + (' '.join(o['blockers']) if o['blockers'] else ''))
    return options


def simulate(inv, impact, event, ordered, code, cancel_ids, fastest=False):
    ids = impact['affected_vehicles']
    canceled = set(cancel_ids)
    stage = code=='C' and not canceled
    end = instant(event['expected_end']) if event.get('expected_end') else None
    delays = {}
    for i,key in enumerate(ids):
        if key in canceled: continue
        if stage:
            delays[key] = 2700 if event['type']=='signal' else 3600*int(i >= (len(ids)+1)//2)
        else:
            delays[key] = max(0,end-inv.dep[key]) if end is not None else event['duration_h']*3600
    manifest = inv.allocate(ordered,canceled,delays,fastest) if canceled else {}
    paths = fill_connections(inv, ordered, canceled, delays, manifest, fastest) if canceled else {}
    assigned = {bid:key for key,members in manifest.items() for bid in members}
    groups = []
    for key,members in sorted(manifest.items()):
        v = inv.services[key]
        groups.append(dict(vehicle_id=key,booking_ids=members,size=len(members),
            destination=v['destination'],origin=v['origin'],mode=v['mode'],
            departure=v['departure'],arrival=v.get('arrival'),seats_left=v['available_seats']-len(members)))
    by_path = defaultdict(list)
    for bid,path in paths.items():
        by_path[tuple(path)].append(bid)
        assigned[bid] = path[-1]
    for path,members in sorted(by_path.items()):
        first,last = inv.services[path[0]],inv.services[path[-1]]
        groups.append(dict(vehicle_id=first['id'], leg_ids=list(path), booking_ids=members,
                           size=len(members), destination=last['destination'], origin=first['origin'],
                           mode=first['mode'], departure=first['departure'], arrival=last['arrival']))
    inbound = impact.get('inbound_links', [])
    rates=event.get('policy',{})
    metrics = inv.native.metrics(ordered, assigned, canceled, delays, inbound) if inv.native_options and not paths and not rates else None
    if metrics is not None:
        (counts, mode_changes, missed, priority_missed, priority_unassigned,
         priority_seated, hours, weighted, compensation) = metrics
    else:
        counts = Counter()
        mode_changes = missed = priority_missed = priority_unassigned = priority_seated = 0
        hours = weighted = compensation = 0.
        for b in ordered:
            source = b['vehicle_id']
            priority = b['tier'] in ('medic','gold')
            target = source
            if source in canceled:
                counts[source]+=1
                target = assigned.get(b['booking_id'])
                fare = float(b.get('fare',200))
                compensation += fare*(rates.get('compensation_fraction',.1) if target else 1)
                if target:
                    priority_seated += priority
                    leg_modes = [inv.services[key]['mode'] for key in [source,*paths.get(b['booking_id'],[target])]]
                    mode_changes += sum(a != b for a,b in zip(leg_modes,leg_modes[1:]))
                else:
                    priority_unassigned += priority
            arrival = inv.arr[target]+delays.get(target,0) if target else None
            if not inv.connects(target,arrival,b.get('connecting_vehicle_id'),canceled,delays):
                missed += 1
                priority_missed += priority
            if arrival is not None:
                delay = max(0,arrival-inv.arr[source])/3600
                hours += delay
                weighted += delay*({'medic':3,'gold':2,'silver':1.5}.get(b['tier'],1))
        for source,connection in inbound:
            if source not in inv.arr or not inv.connects(source,inv.arr[source]+delays.get(source,0),connection,canceled,delays):
                missed += 1
    unassigned = sum(counts.values())-len(assigned)
    violations = [k for k,d in delays.items() if k in inv.margins and d>inv.margins[k]]
    unknown = sorted((set(delays)|set(manifest)|{leg for path in paths.values() for leg in path})-inv.margins.keys())
    costs = dict(compensation=round(compensation),rebooking_ops=round(rates.get('rebooking_fee',25)*(len(assigned)+sum(len(p)-1 for p in paths.values()))),
        delay_exposure=round(hours*rates.get('cost_per_passenger_hour',15)),ground_transfer=round(mode_changes*rates.get('transfer_fee',20)),
        connection_support=round(missed*rates.get('missed_connection_fee',75)),service_operations=round(sum(
            (rates.get('flight_hour',180) if inv.services[k]['mode']=='flight' else rates.get('surface_hour',60))*d/3600 for k,d in delays.items())),
        rerouting=round(sum(rates.get('flight_reroute',350) if inv.services[k]['mode']=='flight' else rates.get('surface_reroute',150) for k in delays)) if stage else 0)
    actions = [f'Cancel {k} ({counts[k]} bookings)' for k in cancel_ids]
    actions += [f"Rebook {g['size']} travelers on {' then '.join(g.get('leg_ids',[g['vehicle_id']]))}" for g in groups]
    if unassigned: actions.append(f'{unassigned} travelers need an alternative')
    for k,d in delays.items():
        if canceled: continue  # retained services are listed in delay_minutes
        verb = ('Use alternate section' if event['type']=='signal' else 'Stage via RW-35L') if stage else 'Delay'
        actions.append(f'{verb} {k} (+{d/60:g} min)')
    if code=='A':
        name,subtitle,why = 'Delay services','KEEP BOOKINGS','Hold services until recovery without moving bookings.'
    elif stage:
        name,subtitle,why = 'Alternate routing','BYPASS DISRUPTION','Use the alternate corridor with staged departures.'
    else:
        name,subtitle = ('Fastest transfers','EARLIEST ARRIVAL') if fastest else ('Cancel + rebook mix','PROTECT CONNECTIONS')
        why = f"Cancel {len(canceled)} services and move {len(assigned)} bookings, including {priority_seated} priority travelers."
    blockers=[]
    groups=protect_segments(groups,ordered,inv,canceled,delays,blockers)
    if event.get('service_status')=='canceled' and set(ids)-canceled:
        blockers.append('Feed reports cancellation. All canceled services require replacement seats.')
    if not ids and not event.get("replanning"): blockers.append('No active services affected')
    if inv.unknown_arrival.intersection(set(manifest)|set(delays)):
        blockers.append('Arrival time missing or invalid. Verify timetable before execution.')
    if stage and not inv.rules.alternate_available: blockers.append('Alternate corridor unavailable')
    if stage and event.get('asset_id')=='RW-35L': blockers.append('Alternate runway is disrupted')
    option = dict(option_id=code,strategy=name,subtitle=subtitle,rationale=why,actions=actions,
        pax_affected=impact['pax_count'],groups=groups,cancel_ids=cancel_ids,
        passenger_hours=round(hours,2),weighted_hours=round(weighted,2),
        missed_connections=missed,priority_missed=priority_missed,priority_seated=priority_seated,
        priority_unassigned=priority_unassigned,mode_changes=mode_changes,unassigned=unassigned,
        delay_minutes={k:round(d/60,2) for k,d in delays.items()},
        crew_violations=violations,unknown_crew=unknown,
        binding_duty_violation=bool(set(violations).intersection(impact.get('binding_duty_ids',[]))),
        crew_safe=not violations and not (inv.rules.strict_crew and unknown),
        rules_compliant=True,blockers=blockers,cost_breakdown=costs,
        tight_inventory=any(g.get('seats_left')==0 for g in groups))
    return cost_options([option])[0]


def generate_options(impact, event, vehicles, feedback=''):
    rules = Rules.model_validate(event.get('constraints',{}))
    inv = Inventory(vehicles,impact,rules)
    ids = sorted(impact['affected_vehicles'],key=lambda k:(inv.dep[k],k))
    ordered = priority_order(impact.get('_bookings',[]),inv.services)
    delay = simulate(inv,impact,event,ordered,'A',[])
    forced = next((k for k in ids if k.casefold() in feedback.casefold().replace(',',' ').split()),None)
    # Limit search width independently of incident size. Evaluate crew-driven,
    # narrow, partial and whole-incident cancellations with fresh seat ledgers.
    crew_driven = delay['crew_violations'] + (delay['unknown_crew'] if rules.strict_crew else [])
    # Avoid optimizing arrival time against guessed durations.
    affected_routes = {(inv.services[k]['origin'],inv.services[k]['destination']) for k in ids}
    reliable = not any(k in inv.unknown_arrival for route,keys in inv.routes.items()
                       if route[:2] in affected_routes for k in keys)
    if inv.native_options:
        choices = recovery_candidates(ids, crew_driven, forced, reliable)
    else:
        sets = [[forced]] if forced else [crew_driven,ids[:1],ids[:max(1,len(ids)//2)],ids]
        unique = list(dict.fromkeys(tuple(group) for group in sets if group)) or [()]
        choices = [(list(group), fastest) for group in unique for fastest in (False, True)
                   if not fastest or reliable]
    candidates = [simulate(inv, impact, event, ordered, 'B', group, fastest)
                  for group, fastest in choices]
    evaluated = score_options(candidates,rules.model_dump())
    mix = candidates[min(range(len(candidates)),key=lambda i:preference(evaluated[i]))]
    mix['search_count'] = len(candidates)
    alternate = [] if event['type'] in ('storm','signal') and rules.alternate_available else ids
    third = simulate(inv,impact,event,ordered,'C',alternate,fastest=bool(alternate))
    if alternate and mix['cancel_ids']==alternate and mix['groups']==third['groups']:
        third = simulate(inv,impact,event,ordered,'C',alternate,fastest=False)
        if third['groups']==mix['groups']:
            third['rationale'] += ' Both transfer strategies produce the same allocation.'
    return score_options([delay,mix,third],rules.model_dump())
