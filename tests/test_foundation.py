"""Safety and parity tests for Phase 1."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from app import access, main
from app.engine import generate_options, compute_cascade, seed


def test_local_session_expires_and_logout_invalidates(monkeypatch):
    clock = [1]
    monkeypatch.setattr(access, 'time', SimpleNamespace(monotonic=lambda:clock[0]))
    sessions = access.SessionTokens()
    sessions.add('first')
    assert 'first' in sessions
    clock[0] += 3600
    assert 'first' not in sessions
    sessions.add('second')
    sessions.discard('second')
    assert 'second' not in sessions


def test_passenger_requires_admin_link_and_matching_booking(monkeypatch):
    store = MagicMock()
    store.name = 'supabase'
    monkeypatch.setattr(main,'store',store)
    request = SimpleNamespace(headers={'authorization':'Bearer test'})
    user = SimpleNamespace(email_confirmed_at=True,email='passenger@example.invalid',
                           app_metadata={},user_metadata={'syncria_passenger_id':'p'})
    monkeypatch.setattr(main,'verified_user',lambda *_:user)
    with pytest.raises(HTTPException) as exc:
        main.booking_access(request,'incident','p','b')
    assert exc.value.status_code == 403
    user.app_metadata={'syncria_passenger_id':'p'}
    query = store.client.table.return_value.select.return_value
    result = query.eq.return_value.eq.return_value.limit.return_value.execute.return_value
    result.data=[]
    with pytest.raises(HTTPException):
        main.booking_access(request,'incident','p','b')
    result.data=[{'id':'b'}]
    main.booking_access(request,'incident','p','b')
    query.eq.assert_called_with('id','b')
    query.eq.return_value.eq.assert_called_with('passenger_id','p')
    with pytest.raises(HTTPException):
        main.booking_access(request,'incident','other','b')


def test_route_allocation_excludes_cancelled_full_and_same_departure():
    vehicles,bookings,crew=seed()
    event={'type':'storm','duration_h':2}
    impact=compute_cascade(vehicles,bookings,crew,event)
    original=vehicles[0]
    extras=[dict(original,id='blocked',status='canceled',departure=vehicles[8]['departure']),
            dict(original,id='same'),
            dict(original,id='full',available_seats=0,departure=vehicles[8]['departure']),
            dict(original,id='rail',mode='train',available_seats=50,departure=vehicles[7]['departure']),
            dict(original,id='air',available_seats=1,departure=vehicles[8]['departure'])]
    options=generate_options(impact,event,vehicles[:6]+extras,original['id'])
    assert options[1]['actions'][1:]==['Rebook 1 travelers on air','Rebook 24 travelers on rail']
    assert extras[-1]['available_seats']==1


@pytest.mark.parametrize("role,method,path,allowed",[
    ("observer","GET","/api/metrics",True),
    ("observer","POST","/api/watches",False),
    ("observer","GET","/api/incidents",False),
    ("maintenance","PATCH","/api/work_orders/WO1",True),
    ("maintenance","POST","/api/incidents/one/decision",False),
    ("maintenance","GET","/api/schedule",False),
    ("controller","GET","/api/incidents",False),
])
def test_staff_scope_uses_only_confirmed_administrator_roles(role,method,path,allowed):
    user=SimpleNamespace(email="user@example.invalid",email_confirmed_at=True,
                         app_metadata={},user_metadata={"syncria_role":role})
    assert not access.staff_permitted(user,method,path)
    user.app_metadata={"syncria_role":role}
    assert access.staff_permitted(user,method,path) is allowed
    user.email_confirmed_at=None
    assert not access.staff_permitted(user,method,path)


def test_passenger_link_rejects_duplicates_reassignment_and_unverified_contact():
    store=MagicMock()
    user=SimpleNamespace(email="user@example.invalid",email_confirmed_at=True,app_metadata={})
    result=store.client.table.return_value.select.return_value.eq.return_value.limit.return_value.execute.return_value
    result.data=[{"id":"p"},{"id":"q"}]
    with pytest.raises(HTTPException):
        access.passenger_link(store,user,"p")
    result.data=[{"id":"p"}]
    assert access.passenger_link(store,user,"p")=="p"
    user.app_metadata={"syncria_passenger_id":"q"}
    with pytest.raises(HTTPException):
        access.passenger_link(store,user,"p")
    user.app_metadata={}
    user.email_confirmed_at=None
    with pytest.raises(HTTPException):
        access.passenger_link(store,user,"p")


def test_metrics_exclude_identifiers_and_require_login(monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("REQUIRE_CONTROLLER_LOGIN","1")
    client=TestClient(main.app)
    response=client.get("/api/incidents/private-booking-123")
    assert response.status_code==401 and response.headers["X-Request-ID"]
    assert client.get("/api/metrics").status_code==401
    assert "private-booking-123" not in str(main.monitoring.snapshot())
