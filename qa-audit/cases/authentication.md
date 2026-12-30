# QA Audit Cases — Authentication (F02, F03)

Status: PASS, FAIL, BLOCKED, NOT TESTED, N/A

## AUTH-01 | Controller login — happy path
Steps:
1. POST /api/login with valid CONTROLLER_EMAIL / CONTROLLER_PASSWORD
2. Verify 200, token present, email matches, Set-Cookie syncria_session set
Expected: Token issued, session cookie HttpOnly SameSite=Strict
Actual: |
Evidence: evidence/AUTH-01_login_api.json
Status: PASS

## AUTH-02 | Controller login — wrong password
Steps:
1. POST /api/login with valid email, wrong password
Expected: 401 Invalid credentials, no token
Actual: 401 Invalid credentials or authentication unavailable
Evidence: evidence/AUTH-02_wrong_password.json
Status: PASS

## AUTH-03 | Controller login — missing email
Steps:
1. POST /api/login with empty email, valid password
Expected: 401 Invalid credentials
Actual: 401 Invalid credentials
Evidence: evidence/AUTH-03_missing_email.json
Status: PASS

## AUTH-04 | Protected endpoint without auth
Steps:
1. GET /api/incidents with no Authorization header and no cookie
Expected: 401 Controller login required
Actual: 401 Controller login required
Evidence: evidence/AUTH-04_no_auth.json
Status: PASS

## AUTH-05 | Session verification
Steps:
1. Login, capture token
2. GET /api/session with Bearer token
Expected: 200, email returns controller@syncria.demo
Actual: 200, email=controller@syncria.demo, production=false
Evidence: evidence/AUTH-05_session.json
Status: PASS

## AUTH-06 | Logout
Steps:
1. Login, capture token
2. POST /api/logout with Bearer token
Expected: 200 status signed_out, cookie cleared
Actual: |
Evidence: evidence/AUTH-06_logout_api.json
Status: NOT TESTED

## AUTH-07 | Expired session
Steps:
1. Login, capture token
2. Wait for expiry (or manipulate) and retry protected call
Expected: 401
Actual: |
Evidence: evidence/AUTH-07_expired_session_api.json
Status: NOT TESTED

## AUTH-08 | Role x feature matrix — Controller allowed (partial)
Steps:
Called GET /api/schedule, /api/crew, /api/roi, /api/watches, /api/handover with controller token
Expected: 200 on each
Actual: 200 on each
Evidence: evidence/SCH-01_schedule.json, CREW-01_crew.json, ROI-01_roi.json, WATCH-01_watches.json, HAND-01_handover.json
Status: PASS (partial — metrics, decision, review not yet tested)

## AUTH-04b | No auth on protected read endpoints (schedule/crew/roi/watches)
Steps:
1. GET /api/schedule, /api/crew, /api/roi, /api/watches with no token
Expected: 401 on each
Actual: 401 Controller login required on each
Evidence: evidence/AUTH-04_api_schedule_noauth.json, AUTH-04_api_crew_noauth.json, AUTH-04_api_roi_noauth.json, AUTH-04_api_watches_noauth.json
Status: PASS

## AUTH-09 | Role x feature matrix — Observer denied (Supabase only)
Steps:
1. Obtain observer token (Supabase shared deploy only)
2. Call POST /api/incidents
Expected: 403 Insufficient permissions
Actual: |
Evidence: evidence/AUTH-09_observer_denied_api.json
Status: NOT TESTED (no observer account provisioned in local SQLite)

## AUTH-10 | Role x feature matrix — Maintenance limited (Supabase only)
Steps:
1. Obtain maintenance token
2. GET /api/work_orders — expect 200
3. PATCH /api/work_orders/{id} — expect 200
4. POST /api/incidents — expect 403
Actual: |
Evidence: evidence/AUTH-10_maintenance_limited_api.json
Status: NOT TESTED (no maintenance account provisioned)

## AUTH-11 | Direct API call without browser header (non-production)
Steps:
1. Call protected API with Bearer token but no x-syncria-browser header
Expected: 200 (non-production allows)
Actual: |
Evidence: evidence/AUTH-11_no_browser_header_api.json
Status: NOT TESTED

## Coverage
- Happy path: AUTH-01
- Wrong password: AUTH-02
- Missing fields: AUTH-03
- No auth: AUTH-04
- Session: AUTH-05, AUTH-07
- Logout: AUTH-06
- Role matrix: AUTH-08, AUTH-09, AUTH-10
