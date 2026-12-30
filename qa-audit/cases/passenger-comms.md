# Test Cases: Passengers, Multilingual Comms & Operations Tools

Case ID | Feature ID | Steps | Expected | Actual | Status | Evidence
---|---|---|---|---|---|---
PAX-01 | F13 | Verify notifications generated in all 4 languages (`en`, `hi`, `ta`, `es`) | Correct UTF-8 rendering, no garbled text or raw template placeholders | | NOT TESTED |
PAX-02 | F16 | Controller issues passenger link (`POST /api/incidents/{id}/passenger-token`) and opens `/static/journey.html#<token>` | Loads only that passenger/booking; expires after 15 min | | NOT TESTED |
PAX-03 | F16 | Open `/static/journey.html` without token | Clean empty/error state; no JS crash or leaked data | | NOT TESTED |
PAX-04 | F17 | List alternatives (`GET /api/incidents/{id}/alternatives`) and confirm rebooking (`POST /api/rebooking`) | Seat decremented atomically; repeat rebooking rejected with HTTP 409 | | NOT TESTED |
PAX-05 | F17 | Attempt rebooking on incident not in `done` state or unavailable vehicle | HTTP 409 | | NOT TESTED |
PAX-06 | F18 | Submit voice QA (`POST /api/incidents/{id}/voice`) in `en`, `hi`, `ta`, `es` | Validated response in requested language; empty or >500-char question returns HTTP 400 | | NOT TESTED |
PAX-07 | F19 | Request telephone code (`POST /api/incidents/{id}/telephone-code`) when Twilio not configured | HTTP 503 `Telephone booking is not configured` | | NOT TESTED |
PAX-08 | F19 | `POST /api/telephone/start` with invalid/missing `X-Twilio-Signature` or payload > 8192 bytes | Rejected (401/403 or 413) | | NOT TESTED |
PAX-09 | F15 | `POST /api/incidents/{id}/email-notice` with SMTP unconfigured or invalid scope | Clean 404/409/503 error; no unhandled traceback or secret leak | | NOT TESTED |
PAX-10 | F14 | `POST /api/alerts/receipt` with missing/wrong bearer token | HTTP 403 `Invalid receipt token` | | NOT TESTED |
OPS-01 | F20 | Work orders view: list (`GET /api/work_orders`), start (`in_progress`), complete (`done`) | Status transitions persist; invalid status returns HTTP 400; invalid transition returns HTTP 409 | | NOT TESTED |
OPS-02 | F21 | Crew duty monitor (`GET /api/crew`) and Shift handover (`POST /api/handover`) | Roster renders with alerts; handover text generates and copies cleanly | | NOT TESTED |
OPS-03 | F22 | ROI (`GET /api/roi`) and Watches (`GET /api/watches`, `POST /api/watches`) | ROI counts latest executed plan per incident only; simulated watch displays advisory banner | | NOT TESTED |
OPS-04 | F23 | Scheduled services pagination (`GET /api/schedule?offset=...&limit=...`), Previous/Next buttons | Accurate total, no duplicate/missing rows, invalid limit >500 returns HTTP 422 | | NOT TESTED |
OPS-05 | F25 | Crowd reporting (`POST /api/crowd`) when disabled (`CROWD_DENSITY_ENABLED!=1`) or stale timestamp | HTTP 404 (disabled) or HTTP 422 (stale/missing tz) | | NOT TESTED |
OPS-06 | F26 | `GET /api/health`, `GET /health`, `GET /api/metrics` | Health checks return 200; metrics return bounded counters without secrets | | NOT TESTED |
OPS-07 | F01 | Check 375x812, 768x1024, 1440x900 layouts, keyboard navigation, contrast, focus states | No horizontal overflow or clipped controls; WCAG 2.2 AA basics pass | | NOT TESTED |
