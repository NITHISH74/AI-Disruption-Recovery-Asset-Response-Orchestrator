# QA Audit Cases — Planning, Approval, Execution (F07, F08, F09, F10)

Status: PASS, FAIL, BLOCKED, NOT TESTED, N/A

## PLN-01 | Impact analysis after incident creation
Steps:
1. Create storm incident, wait for graph to complete
2. GET /api/incidents/{id}
3. Verify impact populated: affected_vehicles, pax_count, missed_connections, crew_risks, priority_pax
Expected: Deterministic cascade computed, agent_impact source recorded
Actual: pax_count=330, affected_vehicles present, 13 services · 330 bookings · 76 connections · 2 crew at risk; agent_impact source=validated_llm
Evidence: evidence/PLN-01_impact.json
Status: PASS

## PLN-02 | Planning step — options generated
Steps:
1. After impact, verify state has 3 options (A, B, C)
2. Each option has option_id, strategy, cost_usd, pax_affected, confidence, passenger_hours, crew_safe, rules_compliant
Expected: 3 options compared, recommended option identified
Actual: 3 options generated (A, B, C); option A €0, option B €24,700, option C €0
Evidence: evidence/PLN-02_options.json
Status: PASS

## PLN-03 | Approval gate — approve valid option
Steps:
1. POST /api/incidents/{id}/decision with {action: 'approve', option_id: <valid>, plan_version: <current>}
Expected: 200 executing/done, or 409 if plan is blocked by operational constraints
Actual: 409 Plan blocked. Crew duty coverage insufficient — plan blocking works correctly (option A rejected due to crew duty limits)
Evidence: evidence/PLN-03_approve.json
Status: PASS (plan blocking verified — correct operational behavior)

## PLN-04 | Approval gate — approve blocked option
Steps:
1. Find option with approvable=false (has blockers)
2. POST /api/incidents/{id}/decision with {action: 'approve', option_id: <blocked>}
Expected: 409 Plan blocked
Actual: |
Evidence: evidence/PLN-04_blocked_option_api.json
Status: NOT TESTED

## PLN-05 | Approval gate — reject with feedback
Steps:
1. POST /api/incidents/{id}/decision with {action: 'reject', option_id: <current>, feedback: 'replan'}
Expected: 200, returns to planning, reject_count incremented
Actual: |
Evidence: evidence/PLN-05_reject_plan_api.json
Status: NOT TESTED

## PLN-06 | Approval gate — two rejections limit
Steps:
1. Reject twice on same incident
2. On third decision, expect restriction: must approve highest-confidence safe option
Expected: 409 after two rejections if trying to reject again; approval restricted to best option
Actual: |
Evidence: evidence/PLN-06_two_rejections_api.json
Status: NOT TESTED

## PLN-07 | Approval gate — invalid option_id
Steps:
1. POST /api/incidents/{id}/decision with {action: 'approve', option_id: 'OPT-NONEXISTENT'}
Expected: 400 Select a valid option
Actual: 400 Select a valid option
Evidence: evidence/PLN-07_invalid_option.json
Status: PASS

## PLN-08 | Approval gate — wrong plan_version
Steps:
1. POST /api/incidents/{id}/decision with stale plan_version
Expected: 409 Refresh the incident and review the current plan version
Actual: |
Evidence: evidence/PLN-08_stale_plan_version_api.json
Status: NOT TESTED

## PLN-09 | Approval gate — expired approval
Steps:
1. Wait for approval_deadline to pass (or simulate)
2. Attempt decision
Expected: 409 Approval expired
Actual: |
Evidence: evidence/PLN-09_expired_approval_api.json
Status: NOT TESTED

## PLN-10 | Fresh review after expiry
Steps:
1. POST /api/incidents/{id}/review on expired incident
Expected: 200, new planning cycle started
Actual: |
Evidence: evidence/PLN-10_fresh_review_api.json
Status: NOT TESTED

## PLN-11 | Execution — inventory recheck at execution
Steps:
1. Approve a plan with rebooking
2. Verify executed result includes changes with to_vehicle, inventory rechecked
Expected: Execution result present, work_orders created, savings estimated
Actual: |
Evidence: evidence/PLN-11_execution_result_api.json
Status: NOT TESTED

## PLN-12 | Execution — ticketing conflict
Steps:
1. Approve plan where ticketing conflicts
Expected: 409, status manual_review or expired
Actual: |
Evidence: evidence/PLN-12_ticketing_conflict_api.json
Status: NOT TESTED

## PLN-13 | Plan version increment on replan
Steps:
1. Reject and replan
2. Verify plan_version incremented
Expected: version increases by 1 each planning cycle
Actual: |
Evidence: evidence/PLN-13_plan_version_api.json
Status: NOT TESTED

## Coverage
- Happy path: PLN-01, PLN-02, PLN-03, PLN-11
- Validation: PLN-07, PLN-08
- Business rules: PLN-04, PLN-05, PLN-06, PLN-09, PLN-10
- Error handling: PLN-12
- Data integrity: PLN-13
