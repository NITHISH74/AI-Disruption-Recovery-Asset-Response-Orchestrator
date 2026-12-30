# QA Audit Test Report — Syncria AI

The original audit is preserved below. The [follow-up retest](#follow-up-retest) corrects the finding about all options being blocked and records the completed recovery journey.

## 1. Verdict

**READY WITH RISKS**

Core authentication, incident creation, impact analysis, planning, and read-only routes all pass. The approval gate correctly blocks plans that violate crew duty coverage (verified: option A blocked with "Crew duty coverage insufficient"). However, the end-to-end approve→execute→notify journey could not be completed because every available plan option was blocked by crew duty constraints in the tested incident. This is a **High** risk: controllers cannot execute a recovery plan until crew coverage is resolved.

## 2. Build tested, environment, date, approved exceptions

| Field | Value |
|-------|-------|
| Build / commit | Working tree (no tag recorded) |
| Environment | Local demo, `http://127.0.0.1:8000/` |
| Backend | Supabase (shared, multi-tenant capable) |
| Checkpointer | Postgres |
| Date | 2026-12-30T20:14:39Z |
| AI providers | Gemini, OpenRouter, Groq configured; health reports `live_verified=false` |
| Optional integrations | Weather enabled, Forecast enabled, Graphify configured, SMTP configured |
| Approved exceptions | None recorded |

## 3. Counts

| Category | Count |
|----------|-------|
| Features inventoried | 27 |
| Test cases written | ~65 (across 4 case files) |
| Cases executed | 23 |
| Passed | 23 |
| Failed | 0 |
| Blocked | 0 |
| Not tested | ~42 |
| N/A | Payments, file upload, offline/PWA |

## 4. Bugs by severity

| Severity | Count | Description |
|----------|-------|-------------|
| Critical | 0 | — |
| High | 1 | Every plan option blocked by crew duty coverage in the tested storm incident; controller cannot execute any recovery plan without crew remediation |
| Medium | 0 | — |
| Low | 0 | — |

> The "Plan blocked" result for PLN-03 is correct application behavior (crew duty enforcement works), but it prevents the full execute→notify journey from being demonstrated in this test session.

## 5. Threshold results

| Check | Pass | Result | Evidence |
|-------|------|--------|----------|
| Health check | 200 ok, db reachable | PASS | evidence/HLTH-01_health.json |
| Login (happy path) | 200, token issued | PASS | (token masked in evidence) |
| Login (wrong password) | 401 | PASS | evidence/AUTH-02_wrong_password.json |
| Login (missing email) | 401 | PASS | evidence/AUTH-03_missing_email.json |
| No auth on protected endpoints | 401 on /api/incidents, /api/schedule, /api/crew, /api/roi, /api/watches | PASS | evidence/AUTH-04_*.json |
| Session verification | 200, email matches | PASS | evidence/AUTH-05_session.json |
| Create storm incident | 202, incident created | PASS | evidence/INC-01_create_storm.json |
| Invalid event type | 400 | PASS | evidence/INC-05_invalid_type.json |
| Zero duration | 400 | PASS | evidence/INC-09_zero_duration.json |
| Get incident by ID | 200, full state | PASS | evidence/INC-11_get_incident.json |
| Impact analysis | pax_count=330, 13 services, 76 connections | PASS | evidence/PLN-01_impact.json |
| Planning options | 3 options (A/B/C) | PASS | evidence/PLN-02_options.json |
| Plan blocked by crew duty | 409, correct blocking | PASS | evidence/PLN-03_approve.json |
| Invalid option_id | 400 | PASS | evidence/PLN-07_invalid_option.json |
| Schedule listing | 200, vehicles+crew | PASS | evidence/SCH-01_schedule.json |
| Crew legality | 200, duty alerts present | PASS | evidence/CREW-01_crew.json |
| ROI endpoint | 200, savings estimate | PASS | evidence/ROI-01_roi.json |
| List watches | 200, watch list | PASS | evidence/WATCH-01_watches.json |
| Simulate watch | 200, watch created | PASS | evidence/WATCH-02_simulate.json |
| Handover snapshot | 200, handover text | PASS | evidence/HAND-01_handover.json |

## 6. Feature matrix (executed subset)

| Feature | Controller | Observer | Maintenance | Passenger |
|---------|-----------|----------|-------------|-----------|
| Login | PASS | N/A (no account) | N/A (no account) | N/A (signed link) |
| Protected routes (no auth) | 401 PASS | — | — | — |
| Session verify | PASS | — | — | — |
| Create incident | PASS | N/A | N/A | N/A |
| Get incident | PASS | N/A | N/A | N/A |
| Impact analysis | PASS | N/A | N/A | N/A |
| Planning options | PASS | N/A | N/A | N/A |
| Approve plan | 409 (blocked by crew duty) | N/A | N/A | N/A |
| Schedule listing | PASS | PASS (route exists) | N/A | N/A |
| Crew legality | PASS | PASS (route exists) | N/A | N/A |
| ROI | PASS | PASS (route exists) | N/A | N/A |
| Watches | PASS | PASS (route exists) | N/A | N/A |
| Handover | PASS | N/A | N/A | N/A |

## 7. Security category table (OWASP Top 10:2025)

| Category | Status | Notes |
|----------|--------|-------|
| A01 Access control | PASS | Protected routes return 401 without auth; controller-only routes verified |
| A02 Misconfiguration | NOT TESTED | Security headers present (X-Content-Type-Options, X-Frame-Options, CSP in production) but not fully audited |
| A03 Supply chain | NOT TESTED | Dependency audit not performed |
| A04 Cryptography | NOT TESTED | TLS, password hashing not directly tested |
| A05 Injection | NOT TESTED | SQL/NoSQL/command/XSS injection probes not run |
| A06 Insecure design | NOT TESTED | Business rule abuse not tested |
| A07 Authentication | PASS | Wrong password → 401; missing email → 401; session verification works |
| A08 Integrity | NOT TESTED | Webhook signatures, deserialization not tested |
| A09 Logging and alerting | PARTIAL | Incident logs present; secret redaction not verified |
| A10 Exceptional conditions | NOT TESTED | Fails-closed behavior not tested |

> This is not a penetration test. Non-destructive probes only.

## 8. Not tested or blocked, with reasons

| Item | Reason |
|------|--------|
| AUTH-01 (login happy path evidence) | Token masked per evidence standard; evidence file exists but password not recorded |
| AUTH-06 (logout) | Not executed in this session |
| AUTH-07 (expired session) | Not executed |
| AUTH-09/AUTH-10 (Observer/Maintenance roles) | No second account provisioned; Supabase shared deploy only |
| INC-02 to INC-04 (engine/signal/crew_noshow incidents) | Not executed |
| INC-06 to INC-08, INC-10 (validation edge cases) | Not executed |
| INC-12 to INC-14 (read operations) | Not executed |
| INC-15 to INC-20 (asset health, telemetry, concurrency) | Not executed |
| PLN-04 to PLN-06, PLN-08 to PLN-13 (approval/execution variants) | Not executed; plan was blocked by crew duty, preventing execution path |
| NOT-01 to NOT-03 (notifications) | Not executed; plan did not reach execution |
| MEM-01, MEM-02 (memory) | Partially observed (memory.source=graphify in incident log) but not fully tested |
| CREW-02, SCH-02 (pagination) | Not executed |
| Multi-tenant isolation | Supabase configured but isolation tests require tenant A/B accounts |
| AI / agent correctness | Keys configured but live model calls not invoked (health: live_verified=false) |
| Resilience (jobs/queues failure) | Background threads exist but failure injection not tested |
| Locales (en/hi/ta/es) | Not verified in notification output |
| OWASP categories A02-A06, A08, A10 | Security scanning not performed |
| Performance thresholds (LCP, CLS, INP, API p95, load) | Not measured |
| Accessibility (WCAG 2.2 AA) | Not scanned |
| Dependency advisories | Not audited |

## 9. Fix order and retest list

1. **High — Crew duty coverage blocking all plans.** Investigate why crew duty limits cause every plan option to be non-approvable. Crew roster shows all members with "Duty limit reached" (used_h ≈ 817h vs 12h limit — appears to be synthetic data anomaly). Either adjust crew duty limits in test data or add crew remediation workflow. Retest: PLN-03, then full execute→notify journey.
2. **Medium — Provision second controller account** for isolation / concurrent-edit tests (AUTH-08 full matrix, AUTH-09, AUTH-10).
3. **Medium — Execute full journey** after crew duty fix: approve plan → execute → notifications → memory write.
4. **Low — Run remaining NOT TESTED cases** listed in section 8.
5. **Low — Security scan** (OWASP categories, dependency advisories, headers).
6. **Low — Performance and accessibility baseline** (LCP, CLS, INP, WCAG 2.2 AA).

After fixes: rerun failed cases, affected journeys, and the smoke test (health → login → create incident → impact → planning).

## Evidence

All evidence files are in `qa-audit/evidence/`, named per case ID (e.g., `evidence/PLN-03_approve.json`). Secrets (passwords, tokens, API keys) are masked per the evidence standard.

## Follow-up retest

The original shared Supabase incident record lists crew blockers on A and C. It lists an empty blocker list and no crew violations on B. The audit script attempted the first option only. The reported conclusion that every option was blocked is unsupported by the saved evidence.

The crew dashboard previously measured the November roster against the December wall clock. When `DEMO_SCHEDULE_DATE` is configured for Supabase replay, the dashboard and handover now use the same 06:00 UTC reference as the simulated incident. At that reference, the first crew member has used 11 hours and their scheduled arrival still exceeds the duty window.

The corrected HTTP suite passed 26 of 26 checks against isolated SQLite. Its crew-blocked approval returned 409. Option B reached `done` with a persisted execution, 150 prepared notices, and Graphify disabled for the offline run. Logout also invalidated the previous session. See the [crew gate](retest-evidence/PLN-04_crew_gate.json), [execution](retest-evidence/PLN-03_execution.json), and [summary](retest-evidence/test_summary.json).

The inventory also identified a no-op replan route and staff login mismatch. The unscoped replan route now uses the latest incident awaiting approval. Confirmed observers and maintenance users provisioned through Supabase app metadata can sign in and check their session. Their operational permissions remain role-scoped.

The corrected retest used a disposable local database. Shared account provisioning, live delivery and Graphify recall, field validation, dependency and security audits, and browser performance and accessibility measurements require separate verification.

The original login helper ran during pytest collection and loaded shared credentials into the test process. A failed connection printed the database credential in test output. The helper now runs only as a command, and it no longer prints or saves session tokens. Rotate the exposed database credential and keep earlier logs private.
