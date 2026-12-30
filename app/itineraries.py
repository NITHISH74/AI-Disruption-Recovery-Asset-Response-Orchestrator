"""Bounded multi-leg recovery paths using the same scheduled inventory as direct offers."""
from bisect import bisect_left, bisect_right
from collections import defaultdict


def fill_connections(inv, ordered, canceled, delays, manifest, fastest):
    paths = {}
    assigned = {booking for members in manifest.values() for booking in members}
    seats = {key: inv.services[key]['available_seats'] - len(manifest.get(key, ()))
             for ids in inv.routes.values() for key in ids}
    onward_routes = defaultdict(list)
    departures = defaultdict(list)
    for (origin, destination, _), ids in inv.routes.items():
        usable = [key for key in ids if key not in inv.unknown_arrival]
        onward_routes[origin,destination].extend(usable)
        departures[origin].extend(usable)
    for ids in onward_routes.values():
        ids.sort(key=inv.dep.__getitem__)
    cache = {}
    best_three = {}
    for booking in ordered:
        source = booking['vehicle_id']
        bid = booking['booking_id']
        if source not in canceled or bid in assigned:
            continue
        original = inv.services[source]
        onward = booking.get('connecting_vehicle_id')
        cache_key = (source, onward)
        if cache_key not in cache:
            candidates = []
            limit = inv.rules.max_wait_hours * 3600
            for first in departures[original['origin']]:
                a = inv.services[first]
                if a['destination'] in (original['origin'], original['destination']):
                    continue
                start_wait = inv.dep[first] - inv.dep[source]
                cross = a['mode'] != original['mode']
                if not 0 < start_wait <= limit or cross and (
                        not inv.rules.allow_cross_mode or start_wait < inv.rules.mode_change_min * 60):
                    continue
                route = onward_routes[a['destination'], original['destination']]
                start = bisect_left(route, inv.arr[first] + inv.rules.min_connection_min * 60,
                                    key=inv.dep.__getitem__)
                end = bisect_right(route, inv.arr[first] + limit, key=inv.dep.__getitem__)
                for index in range(start, end):
                    second = route[index]
                    b = inv.services[second]
                    switch = a['mode'] != b['mode']
                    if switch and not inv.rules.allow_cross_mode:
                        continue
                    buffer = max(inv.rules.min_connection_min, inv.rules.mode_change_min if switch else 0)
                    if not buffer * 60 <= inv.dep[second] - inv.arr[first] <= limit:
                        continue
                    missed = not inv.connects(second, inv.arr[second], onward, canceled, delays)
                    if inv.rules.protect_connections and missed:
                        continue
                    candidates.append(((missed, inv.arr[second] if fastest else int(cross)+int(switch),
                                        inv.arr[second], first, second), (first, second)))
            cache[cache_key] = [path for _, path in sorted(candidates)]
        for first, second in cache[cache_key]:
            if seats[first] and seats[second]:
                seats[first] -= 1
                seats[second] -= 1
                paths[bid] = [first, second]
                break
        else:
            # Only expand a second transfer after exhausting shorter offers.
            if len(departures) < 3:
                continue
            limit = inv.rules.max_wait_hours * 3600
            def extend(path, visited):
                prev = path[-1] if path else source
                origin = inv.services[prev]['destination'] if path else original['origin']
                final = len(path)==2
                choices = onward_routes[origin,original['destination']] if final else departures[origin]
                for key in choices:
                    v = inv.services[key]
                    if seats[key]<=0 or v['destination'] in visited:
                        continue
                    if final != (v['destination']==original['destination']):
                        continue
                    switch = v['mode'] != inv.services[prev]['mode']
                    wait = inv.dep[key] - (inv.arr[prev] if path else inv.dep[source])
                    minimum = max(inv.rules.min_connection_min if path else 0,
                                  inv.rules.mode_change_min if switch else 0)
                    if switch and not inv.rules.allow_cross_mode or not minimum*60<=wait<=limit or not path and wait==0:
                        continue
                    if final:
                        if not inv.rules.protect_connections or inv.connects(key,inv.arr[key],onward,canceled,delays):
                            yield path+[key]
                    else:
                        yield from extend(path+[key],visited|{v['destination']})
            # Capacity only decreases. A cached winner remains optimal until it fills.
            if cache_key not in best_three or any(seats[k]<=0 for k in best_three[cache_key]):
                best_three[cache_key]=min(extend([], {original['origin']}),
                    key=lambda p:(inv.arr[p[-1]],p),default=[])
            path=best_three[cache_key]
            if path:
                paths[bid]=path
                for key in path:
                    seats[key]-=1
    return paths


def project_segments(bookings, affected):
    for booking in bookings:
        legs = booking.get('leg_ids') or []
        hits = set(legs).intersection(affected)
        if hits and booking.get('status')!='canceled':
            index = legs.index(next(key for key in legs if key in hits))
            yield dict(booking,vehicle_id=legs[index],segment_index=index,
                       connecting_vehicle_id=legs[index+1] if index+1<len(legs) else booking.get('connecting_vehicle_id'))
        else:
            yield booking


def protect_segments(groups, ordered, inv, canceled, delays, blockers):
    by_id={b['booking_id']:b for b in ordered if 'segment_index' in b}
    if not by_id:
        return groups
    replacements={bid:g.get('leg_ids',[g['vehicle_id']]) for g in groups for bid in g['booking_ids']}
    for bid,b in by_id.items():
        old=b['leg_ids']
        i=b['segment_index']
        path=old[:i]+replacements.get(bid,[old[i]])+old[i+1:]
        if len(set(path))!=len(path) or any(k not in inv.services or k in canceled for k in path) or any(
            not inv.connects(a,inv.arr[a]+delays.get(a,0),z,canceled,delays)
            for a,z in zip(path,path[1:])):
            blockers.append('Existing itinerary connection cannot be protected')
            break
    result=[]
    for g in groups:
        plain=[]
        for bid in g['booking_ids']:
            b=by_id.get(bid)
            if b:
                result.append(dict(g,booking_ids=[bid],size=1,previous_legs=b['leg_ids'],
                                   segment_index=b['segment_index']))
            else:
                plain.append(bid)
        if plain:
            result.append(dict(g,booking_ids=plain,size=len(plain)))
    return result
