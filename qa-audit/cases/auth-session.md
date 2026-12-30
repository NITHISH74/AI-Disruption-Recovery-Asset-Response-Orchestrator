# Test Cases: Authentication, Session & RBAC

Case ID | Feature ID | Steps | Expected | Actual | Status | Evidence
---|---|---|---|---|---|---
AUTH-01 | F02 | Unauthenticated `GET /api/session` | HTTP 401, `Controller login required` | | NOT TESTED |
AUTH-02 | F02 | `POST /api/login` with empty email/password | Client validation or HTTP 401/422 | | NOT TESTED |
AUTH-03 | F02 | `POST /api/login` with invalid credentials (`invalid-qa@example.com` / wrong password) | HTTP 401, generic error (`Invalid credentials`), no stack trace | | NOT TESTED |
AUTH-04 | F02 | `POST /api/login` with valid controller credentials | HTTP 200, sets `HttpOnly`, `SameSite=Strict` `syncria_session` cookie (and `Secure` if `SECURE_COOKIES=1`) | | NOT TESTED |
AUTH-05 | F02 | Session fixation / rotation: login twice | Each login issues a distinct opaque token | | NOT TESTED |
AUTH-06 | F03 | `GET /api/session` with valid session cookie + `x-syncria-browser: 1` (or Bearer token) | HTTP 200 returning controller email | | NOT TESTED |
AUTH-07 | F02 | `POST /api/logout` then reuse old token/cookie on `GET /api/session` | Cookie cleared; old token rejected with HTTP 401 | | NOT TESTED |
AUTH-08 | F03 | Mutating request with cookie auth and `Sec-Fetch-Site: cross-site` | HTTP 403 `Use the application origin` | | NOT TESTED |
AUTH-09 | F03 | Direct unauthenticated calls to protected endpoints (`/api/incidents`, `/api/schedule`, `/api/work_orders`, `/api/metrics`, `/api/roi`, `/api/crew`, `/api/watches`) | All return HTTP 401 | | NOT TESTED |
AUTH-10 | F03 | Unauthenticated `POST /api/incidents`, `POST /api/asset-health`, `POST /api/handover` | All return HTTP 401 | | NOT TESTED |
AUTH-11 | F30 | Supabase `maintenance` role: allowed `GET /api/work_orders`, `PATCH /api/work_orders/{id}`; denied `/api/incidents`, `/api/schedule`, `/api/session` | 200 on allowed; 403 on denied | | NOT TESTED |
AUTH-12 | F30 | Supabase `observer` role: allowed `GET /api/schedule`, `/api/watches`, `/api/roi`, `/api/metrics`; denied `/api/incidents`, `/api/work_orders`, mutating routes | 200 on allowed; 403 on denied | | NOT TESTED |
AUTH-13 | F30 | Supabase `POST /api/login` as `maintenance` or `observer` | Verify whether blocked (static review flagged mismatch) | | NOT TESTED |
AUTH-14 | F16 | Tampered / expired `pax.*` capability token on `/api/incidents/{id}/passengers`, `/alternatives`, `/voice`, `/api/rebooking` | HTTP 401 (invalid signature) or HTTP 403 (expired / wrong booking scope) | | NOT TESTED |
AUTH-15 | F16 | Valid `pax.*` token for booking A used to access booking B (IDOR) | HTTP 403 `Booking access denied` | | NOT TESTED |
AUTH-16 | F06 | Telemetry feed endpoints with missing/invalid token or unconfigured feed token (<32 chars) | HTTP 404 (disabled) or HTTP 401 (invalid credential) | | NOT TESTED |
