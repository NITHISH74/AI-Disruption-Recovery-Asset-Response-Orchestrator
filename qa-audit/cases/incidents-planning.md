# Test Cases: Incidents, Planning, Approval & Execution

Case ID | Feature ID | Steps | Expected | Actual | Status | Evidence
---|---|---|---|---|---|---
INC-01 | F04 | Create `storm` incident via Chaos console UI | HTTP 202, incident created, SSE streams steps, pauses at `awaiting_approval` with 3 options (A/B/C) | | NOT TESTED |
INC-02 | F04 | Create `signal`, `engine`, and `crew_noshow` incidents | Each runs full detect → impact → plan → `awaiting_approval` | | NOT TESTED |
INC-03 | F04 | `POST /api/incidents` with unknown event type, negative/zero/non-numeric duration, >365d duration, or >80-char asset_id | HTTP 400 or 422 with clean error message | | NOT TESTED |
INC-04 | F04 | `POST /api/incidents` containing `health`/`telemetry`/`service_status` or `source: asset_health` | HTTP 400 redirecting to asset-health endpoint | | NOT TESTED |
INC-05 | F04 | Double-click / rapid submit on Chaos console event button | Does not corrupt state; no unhandled UI errors | | NOT TESTED |
INC-06 | F05 | Submit `POST /api/asset-health` twice with identical `event_id` and payload | First 202; second 202 with `duplicate: true` and same `incident_id` | | NOT TESTED |
INC-07 | F05 | Submit `POST /api/asset-health` with same `event_id` and different readings | HTTP 409 `Alarm ID already used for different readings` | | NOT TESTED |
INC-08 | F07 | Verify Impact analysis tabs (`Affected services`, `Passengers`, `Crew warnings`) match API response | Accurate counts, no NaN/undefined, empty state clears cleanly | | NOT TESTED |
INC-09 | F08 | Verify Recovery options A/B/C show cost, pax affected, confidence, EU-style exposure, crew safety, blockers | Deterministic metrics present; advisory LLM label clearly distinguished | | NOT TESTED |
INC-10 | F09 | Approve selected valid option with current `plan_version` | HTTP 200, executes plan, creates work order, prepares multilingual notifications, status `done` | | NOT TESTED |
INC-11 | F09 | Approve with stale `plan_version` or after status is already `done` | HTTP 409 conflict | | NOT TESTED |
INC-12 | F09 | Approve invalid option_id, invalid action, or non-empty `edits` | HTTP 400 | | NOT TESTED |
INC-13 | F09 | Reject plan with feedback twice; attempt 3rd rejection | First two re-plan with incremented `plan_version`; 3rd returns HTTP 409 requiring highest-confidence safe option | | NOT TESTED |
INC-14 | F09 | Expired approval triggers `POST /api/incidents/{id}/decision` and then `POST /api/incidents/{id}/review` | Decision returns 409 expired; fresh review regenerates options | | NOT TESTED |
INC-15 | F10 | Trigger early repair `POST /api/incidents/{id}/replan` once, then a second time | First replans on same thread with reduced duration; second returns HTTP 409 | | NOT TESTED |
INC-16 | F11 | Run What-if simulator (`constraints`, `cancel`, `delay`) | HTTP 200 `dry_run: true`, zero DB writes/audit log entries/seat changes | | NOT TESTED |
INC-17 | F11 | What-if with invalid action, unknown service ID, negative seats, or delay_hours > 48 | HTTP 400 / 422 | | NOT TESTED |
INC-18 | F12 | Verify inventory recheck, booking updates, work order creation, and savings estimate in DB after approval | Consistent seat counts, no negative seats, savings basis labeled estimated | | NOT TESTED |
INC-19 | F24 | Open Incident report view (`GET /api/incidents/{id}/audit`) and check print/export | Timeline, plans, decisions, executions, notifications match incident; note GET audit side effect | | NOT TESTED |
INC-20 | F24 | Verify SSE stream (`GET /api/incidents/{id}/stream`) updates live and stops cleanly after logout | Events stream without errors; stream terminates when session invalidated | | NOT TESTED |
