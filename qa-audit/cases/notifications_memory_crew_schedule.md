# QA Audit Cases — Notifications, Memory, Crew, Schedule (F11, F12, F13, F14, F15, F16, F17)

Status: PASS, FAIL, BLOCKED, NOT TESTED, N/A

## NOT-01 | Notifications after execution
Steps:
1. After plan executed, GET /api/incidents/{id}
2. Verify notification_summary populated with counts per language (en, hi, ta, es)
Expected: Multilingual notices prepared, delivery scheduled
Actual: |
Evidence: evidence/NOT-01_notifications_api.json
Status: NOT TESTED

## NOT-02 | Language coverage
Steps:
1. Check notification templates include en, hi, ta, es
Expected: All four languages present
Actual: |
Evidence: evidence/NOT-02_languages_api.json
Status: NOT TESTED

## NOT-03 | Delivery tracking
Steps:
1. Check delivery statuses distinguish submission, delivery, bounce, retry, opt-out
Expected: Delivery tracking fields present
Actual: |
Evidence: evidence/NOT-03_delivery_tracking_api.json
Status: NOT TESTED

## MEM-01 | Memory recall before planning
Steps:
1. Check state.memory after planning step
Expected: memory.source recorded, outcomes count, graphify flag
Actual: |
Evidence: evidence/MEM-01_memory_recall_api.json
Status: NOT TESTED

## MEM-02 | Memory write after execution
Steps:
1. After execution, check state.memory.write
Expected: graphify write result recorded
Actual: |
Evidence: evidence/MEM-02_memory_write_api.json
Status: NOT TESTED

## CREW-01 | Crew legality roster
Steps:
1. GET /api/crew
Expected: 200, crew list with duty alerts, basis disclaimer
Actual: 200, crew list with duty alerts (60 crew members, all with "Duty limit reached" alert), basis disclaimer present
Evidence: evidence/CREW-01_crew.json
Status: PASS

## CREW-02 | Crew pagination
Steps:
1. GET /api/crew?offset=0&limit=10
Expected: Paginated results, total count
Actual: |
Evidence: evidence/CREW-02_crew_pagination_api.json
Status: NOT TESTED

## SCH-01 | Schedule listing
Steps:
1. GET /api/schedule
Expected: 200, vehicles, passengers count, crew
Actual: 200, vehicles list with 40+ flights/trains, passenger count, crew roster
Evidence: evidence/SCH-01_schedule.json
Status: PASS

## SCH-02 | Schedule pagination
Steps:
1. GET /api/schedule?offset=0&limit=25
Expected: Paginated vehicles, total count
Actual: |
Evidence: evidence/SCH-02_schedule_pagination_api.json
Status: NOT TESTED

## ROI-01 | ROI endpoint
Steps:
1. GET /api/roi
Expected: 200, month, total_savings_usd, incident_count, basis disclaimer
Actual: 200, month=2026-12, total_savings_usd=0, incident_count=0, basis disclaimer present
Evidence: evidence/ROI-01_roi.json
Status: PASS

## WATCH-01 | List watches
Steps:
1. GET /api/watches
Expected: 200, list of forecast watches
Actual: 200, simulated thunderstorm watch at BLR (45 km/h, 8h)
Evidence: evidence/WATCH-01_watches.json
Status: PASS

## WATCH-02 | Simulate watch
Steps:
1. POST /api/watches
Expected: 200, simulated watch created
Actual: 200, simulated thunderstorm watch at BLR (45 km/h, 8h)
Evidence: evidence/WATCH-02_simulate.json
Status: PASS

## HAND-01 | Handover snapshot
Steps:
1. POST /api/handover
Expected: 200, text template with incidents, orders, crew, decisions
Actual: 200, handover text with 3 active incidents (all awaiting_approval, storm), 3 pending approvals, 60 crew warnings, 0 open work orders
Evidence: evidence/HAND-01_handover.json
Status: PASS

## Coverage
- Notifications: NOT-01 to NOT-03
- Memory: MEM-01, MEM-02
- Crew: CREW-01, CREW-02
- Schedule: SCH-01, SCH-02
- ROI: ROI-01
- Watches: WATCH-01, WATCH-02
- Handover: HAND-01
