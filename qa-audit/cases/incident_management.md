# QA Audit Cases — Incident Management (F04, F05, F06)

Status: PASS, FAIL, BLOCKED, NOT TESTED, N/A

## INC-01 | Create storm incident — happy path
Steps:
1. Login as controller, capture token
2. POST /api/incidents with {event: {type: 'storm', source: 'chaos_console'}}
3. Verify 202, incident_id returned, status active
Expected: Incident created, detector logs start/complete
Actual: 202, incident_id=INC-97EEFA5509E7494B, status progressed to awaiting_approval
Evidence: evidence/INC-01_create_storm.json
Status: PASS

## INC-02 | Create engine incident
Steps:
1. POST /api/incidents with {event: {type: 'engine', source: 'chaos_console'}}
Expected: 202, incident created
Actual: |
Evidence: evidence/INC-02_create_engine_api.json
Status: NOT TESTED

## INC-03 | Create signal incident
Steps:
1. POST /api/incidents with {event: {type: 'signal', source: 'chaos_console'}}
Expected: 202, incident created
Actual: |
Evidence: evidence/INC-03_create_signal_api.json
Status: NOT TESTED

## INC-04 | Create crew_noshow incident
Steps:
1. POST /api/incidents with {event: {type: 'crew_noshow', source: 'chaos_console'}}
Expected: 202, incident created, severity medium
Actual: |
Evidence: evidence/INC-04_create_crew_noshow_api.json
Status: NOT TESTED

## INC-05 | Invalid event type
Steps:
1. POST /api/incidents with {event: {type: 'invalid_type', source: 'chaos_console'}}
Expected: 400 Unknown event type
Actual: 400 Unknown event type
Evidence: evidence/INC-05_invalid_type.json
Status: PASS

## INC-06 | Missing source field (production validation)
Steps:
1. POST /api/incidents with {event: {type: 'storm'}} (no source)
Expected: 422 (if production) or accepted (if development)
Actual: |
Evidence: evidence/INC-06_missing_source_api.json
Status: NOT TESTED

## INC-07 | Extra unsupported fields (production validation)
Steps:
1. POST /api/incidents with {event: {type: 'storm', source: 'chaos_console', bogus_field: 'x'}}
Expected: 422 Unsupported operational event fields (if production)
Actual: |
Evidence: evidence/INC-07_extra_fields_api.json
Status: NOT TESTED

## INC-08 | Invalid asset ID
Steps:
1. POST /api/incidents with {event: {type: 'storm', asset_id: ''}}
Expected: 422 Invalid asset ID
Actual: |
Evidence: evidence/INC-08_invalid_asset_id_api.json
Status: NOT TESTED

## INC-09 | Invalid duration (zero)
Steps:
1. POST /api/incidents with {event: {type: 'storm', duration_h: 0}}
Expected: 400 Invalid duration
Actual: 400 Invalid duration
Evidence: evidence/INC-09_zero_duration.json
Status: PASS

## INC-10 | Invalid duration (negative)
Steps:
1. POST /api/incidents with {event: {type: 'storm', duration_h: -5}}
Expected: 400 Invalid duration
Actual: |
Evidence: evidence/INC-10_negative_duration_api.json
Status: NOT TESTED

## INC-11 | Get incident by ID
Steps:
1. Create incident (INC-01), capture incident_id
2. GET /api/incidents/{id}
Expected: 200, full incident state with event, impact, options, status
Actual: 200, full state returned with detector/impact/planner/memory logs; 13 services · 330 bookings · 76 connections · 2 crew at risk
Evidence: evidence/INC-11_get_incident.json
Status: PASS

## INC-12 | Get nonexistent incident
Steps:
1. GET /api/incidents/INC-NONEXISTENT
Expected: 404 Incident not found
Actual: |
Evidence: evidence/INC-12_nonexistent_incident_api.json
Status: NOT TESTED

## INC-13 | List incidents
Steps:
1. GET /api/incidents
Expected: 200, list of incidents with id, status, created_at, event_type
Actual: |
Evidence: evidence/INC-13_list_incidents_api.json
Status: NOT TESTED

## INC-14 | Latest incident
Steps:
1. GET /api/incidents/latest
Expected: 200, most recent active incident or null
Actual: |
Evidence: evidence/INC-14_latest_incident_api.json
Status: NOT TESTED

## INC-15 | Asset-health alarm — happy path
Steps:
1. POST /api/asset-health with valid HealthEvent (auth required)
Expected: 202, incident created from alarm
Actual: |
Evidence: evidence/INC-15_asset_health_api.json
Status: NOT TESTED

## INC-16 | Asset-health alarm — duplicate event ID
Steps:
1. Submit same alarm event_id twice
Expected: 409 Alarm ID already used for different readings (or duplicate=True)
Actual: |
Evidence: evidence/INC-16_duplicate_alarm_api.json
Status: NOT TESTED

## INC-17 | Telemetry feed — flight
Steps:
1. POST /api/telemetry/flight with valid ServiceTelemetry + feed token auth
Expected: 202 or ignored (stale observation)
Actual: |
Evidence: evidence/INC-17_flight_telemetry_api.json
Status: NOT TESTED

## INC-18 | Telemetry feed — invalid auth
Steps:
1. POST /api/telemetry/flight with wrong feed token
Expected: 401 Invalid feed credential
Actual: |
Evidence: evidence/INC-18_telemetry_bad_auth_api.json
Status: NOT TESTED

## INC-19 | Telemetry feed — stale timestamp
Steps:
1. POST /api/telemetry/flight with observed_at outside [-60, 900] seconds
Expected: 422 Observation timestamp outside accepted window
Actual: |
Evidence: evidence/INC-19_stale_telemetry_api.json
Status: NOT TESTED

## INC-20 | Concurrent incident creation
Steps:
1. Create two incidents simultaneously
Expected: Both created with unique IDs, no conflict
Actual: |
Evidence: evidence/INC-20_concurrent_incidents_api.json
Status: NOT TESTED

## Coverage
- Happy path: INC-01 to INC-04
- Invalid input: INC-05 to INC-10
- Read operations: INC-11 to INC-14
- Asset health / telemetry: INC-15 to INC-19
- Concurrency: INC-20
