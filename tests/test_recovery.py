import pytest
from app.recovery import generate_options, verify_manifest, PlanConflict
from app.intelligence import apply_learning


def service(key, dep, arr, seats=1, mode='flight', origin='X', destination='Y'):
    return dict(id=key, origin=origin, destination=destination, mode=mode,
                departure=f'2026-11-27T{dep}:00Z', arrival=f'2026-11-27T{arr}:00Z',
                status='scheduled', available_seats=seats)


def plans(**rules):
    vs=[service('A','08:00','09:00'),service('air','09:00','11:45'),
        service('rail','08:35','10:00',mode='train'),
        service('next','10:30','12:00',origin='Y',destination='Z')]
    bookings=[dict(booking_id='1',vehicle_id='A',tier='regular',fare=100),
              dict(booking_id='2',vehicle_id='A',tier='medic',fare=200,connecting_vehicle_id='next')]
    impact=dict(affected_vehicles=['A'],pax_count=2,_bookings=bookings,
                duty_margin_seconds={'A':0,'air':100,'rail':100},binding_duty_ids=['A'])
    return generate_options(impact,dict(type='engine',duration_h=3,constraints=rules),vs)


def test_multimodal_cost_duty_and_comparison():
    baseline,mix,third=plans(protect_connections=True)
    assert baseline['binding_duty_violation'] and not baseline['approvable']
    assert mix['approvable'] and mix['priority_seated']==1 and mix['mode_changes']==1
    assert {g['vehicle_id']:g['booking_ids'] for g in mix['groups']}=={'air':['1'],'rail':['2']}
    assert mix['cost_usd']==sum(mix['cost_breakdown'].values())==30+50+20+56
    assert mix['trade_offs']['cost_vs_a_usd']==156-baseline['cost_usd']
    assert sorted(o['rank'] for o in [baseline,mix,third])==[1,2,3]
    assert mix['missed_connections']==0
    assert not plans(protect_connections=True,min_connection_min=31)[1]['approvable']


@pytest.mark.parametrize('rules',[dict(allow_cross_mode=False),dict(mode_change_min=36),dict(max_wait_hours=.5)])
def test_scarce_inventory(rules):
    mix=plans(**rules)[1]
    assert not mix['approvable'] and mix['unassigned']>=1
    if mix['groups']:
        assert mix['groups'][0]['booking_ids']==['2']


def test_budget_history_and_manifest():
    assert not plans(budget_usd=155)[1]['approvable']
    mix=plans(budget_usd=156)[1]
    assert mix['approvable']
    before=mix['confidence']
    apply_learning([mix],[dict(chosen_option='B',success=False)]*3)
    assert mix['learning']['applied']==-5 and mix['confidence']==before-5
    changes=[dict(booking_id='2',to_vehicle='rail'),dict(booking_id='1',to_vehicle='air')]
    verify_manifest(mix,changes)
    changes[0]['to_vehicle']='air'
    with pytest.raises(PlanConflict):
        verify_manifest(mix,changes)


def test_dynamic_cancellations_and_strict_roster():
    vs=[service('A','08:00','09:00'),service('B','08:20','09:10'),service('C','09:00','10:00')]
    impact=dict(affected_vehicles=['A','B'],pax_count=2,duty_margin_seconds={'A':10000,'B':0},
                binding_duty_ids=['B'],_bookings=[dict(booking_id=k,vehicle_id=k,tier='regular') for k in 'AB'])
    event=dict(type='storm',duration_h=1)
    mix=generate_options(impact,event,vs)[1]
    assert mix['cancel_ids']==['B'] and mix['unknown_crew']==['C']
    event['constraints']=dict(strict_crew=True,alternate_available=False)
    assert not any(o['approvable'] for o in generate_options(impact,event,vs))


def test_native_shared_pool_keeps_bookings_with_different_time_windows():
    native=pytest.importorskip('_syncria_native')
    services=[(0,100,0,0,1,0,False,False),(100,200,0,0,1,0,False,False),
              (150,250,1,0,1,0,False,False)]
    allocator=native.SeatAllocator(services,[[2]])
    assert allocator.allocate([(0,None),(1,None)], [[(0,0,False)],[(0,0,False)],[]],
                              [True,True,False],[0,0,0],1,80,0,0,False)==[(1,2)]


def test_native_inbound_connections_use_delayed_arrival():
    native=pytest.importorskip('_syncria_native')
    services=[(0,60,3,0,1,0,False,False),(100,200,3,1,2,0,False,False)]
    assert native.measure_option(services,[],[],[False,False],[30,0],[(0,1)],20,20)[2]==1


def test_native_plans_match_python(monkeypatch):
    native = pytest.importorskip('_syncria_native')
    assert hasattr(native, 'scan_cascade') and hasattr(native, 'index_routes')
    from app.engine import seed, compute_cascade

    vehicles, bookings, crew = seed()
    for kind in ('storm', 'signal', 'engine', 'crew_noshow'):
        for constraints in ({}, {'allow_cross_mode': False}, {'protect_connections': True},
                            {'strict_crew': True, 'objective': 'speed'}):
            event = dict(type=kind, duration_h=2, constraints=constraints)
            for feature in ('IMPACT', 'ROUTES', 'SEATS', 'OPTIONS', 'PRIORITY'):
                monkeypatch.setenv('SYNCRIA_NATIVE_'+feature, '0')
            impact = compute_cascade(vehicles, bookings, crew, event)
            expected = generate_options(impact, event, vehicles)
            for feature in ('IMPACT', 'ROUTES', 'SEATS', 'OPTIONS', 'PRIORITY'):
                monkeypatch.setenv('SYNCRIA_NATIVE_'+feature, '1')
            native_impact = compute_cascade(vehicles, bookings, crew, event)
            assert native_impact == impact
            assert generate_options(native_impact, event, vehicles) == expected


def test_native_cascade_connection_edges(monkeypatch):
    pytest.importorskip('_syncria_native')
    from app.engine import compute_cascade

    vehicles = [
        dict(service('A', '08:00', '09:00'), asset_id='runway'),
        dict(service('B', '10:00', '12:00', origin='Y'), asset_id='other'),
        dict(service('IN', '07:00', '07:30', destination='X'), asset_id='other'),
        dict(service('CLOSED', '09:00', '11:00', origin='Y'),
             asset_id='other', status='canceled'),
    ]
    connections = [('A', 'B'), ('IN', 'A'), ('A', 'CLOSED'), ('A', 'missing'),
                   ('missing', 'A'), ('A', None), ('A', 'missing')]
    bookings = [dict(id=str(i), name='Traveler', vehicle_id=source, tier='regular',
                     connecting_vehicle_id=target, status='canceled' if i == 6 else 'confirmed')
                for i, (source, target) in enumerate(connections)]
    event = dict(type='storm', asset_id='runway', duration_h=0.5)
    monkeypatch.setenv('SYNCRIA_NATIVE_IMPACT', '0')
    expected = compute_cascade(vehicles, bookings, [], event)
    assert expected['missed_connections'] == 3
    assert expected['inbound_links'] == [('IN', 'A')]
    monkeypatch.setenv('SYNCRIA_NATIVE_IMPACT', '1')
    assert compute_cascade(vehicles, bookings, [], event) == expected


def test_native_priority_order_and_scores(monkeypatch):
    pytest.importorskip('_syncria_native')
    from app.intelligence import priority_order, priority_ranks

    vehicles = [service('A', '08:00', '09:00'), service('B', '10:00', '11:00'),
                service('C', '09:59', '10:30'), dict(service('D', '09:02', '10:00'), departure='invalid')]
    bookings = [
        dict(booking_id=key, vehicle_id='A', connecting_vehicle_id=onward, tier=tier, **extra)
        for key, onward, tier, extra in [
            ('z', 'B', 'gold', {}), ('a', 'C', 'gold', {}), ('m', 'D', 'medic', {'family': True}),
            ('b', 'missing', 'other', {'special': 'FAMILY seating'}), ('c', None, 'silver', {'elderly': True}),
            ('a', 'C', 'gold', {'tag': 'second'}),
        ]
    ]
    monkeypatch.setenv('SYNCRIA_NATIVE_PRIORITY', '0')
    expected = priority_order(bookings, vehicles)
    scores = priority_ranks(bookings, vehicles)
    assert expected[0]['booking_id'] == 'm'
    assert scores['z']['score'] == 80 and scores['a']['score'] == 100
    monkeypatch.setenv('SYNCRIA_NATIVE_PRIORITY', '1')
    assert priority_order(bookings, vehicles) == expected
    assert priority_ranks(bookings, vehicles) == scores
