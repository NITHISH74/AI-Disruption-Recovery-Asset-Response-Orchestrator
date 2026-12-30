# QA Audit Inventory — Syncria AI

Extraction source: manual code audit of `app/main.py` (lines 1-1415), `app/access.py` (lines 1-80), `app/release.py` (lines 1-82), `static/index.html` (lines 1-40), `schema.sql` (lines 1-52).
*(Note: automated CLI extraction command could not be run because `run_command` failed with `powershell: executable file not found in %PATH%`.)*

Total HTTP endpoints in `app/main.py`: **47** (plus `/static/*` and optional `/perception/*` mounts, and `/openapi.json` disabled when `APP_ENV=production`).

ID | Module | Feature | Source / Endpoints | Roles | Risk
---|---|---|---|---|---
F01 | Dashboard | Control room SPA (`/`), static assets (`/static/*`), optional `/perception/*` | `GET /`, `static/index.html` | Controller | normal
F02 | Authentication | Controller login (`POST /api/login`), HttpOnly cookie, logout (`POST /api/logout`) | `app/main.py`, `app/access.py` | Controller | critical
F03 | Session & CSRF | Session verification (`GET /api/session`), `x-syncria-browser` / `Sec-Fetch-Site` CSRF guard, security headers/CSP | `app/main.py` (`protect_dashboard`) | Controller | critical
F04 | Incident creation | Create disruption incident (`POST /api/incidents`; `storm`, `signal`, `engine`, `crew_noshow`) | `app/main.py` | Controller | critical
F05 | Asset-health alarm | Submit equipment alarm (`POST /api/asset-health`), idempotent UUID5 | `app/main.py`, `app/health_events.py` | Controller | high
F06 | Telemetry feeds | Flight/train/equipment ingestion (`POST /api/telemetry/flight`, `/train`, `/equipment`) with bearer feed tokens >=32 chars | `app/main.py`, `app/telemetry.py` | Machine (feed token) | high
F07 | Impact analysis | Cascade, missed connections, crew risks, priority passengers | `app/engine.py`, `app/agents.py` | Controller | high
F08 | Recovery planning | Options A/B/C, cost, confidence, EU-style exposure, Graphify/local memory | `app/recovery.py`, `app/agents.py`, `app/finance.py` | Controller | high
F09 | Approval gate | Approve/reject plan (`POST /api/incidents/{id}/decision`), plan version conflict, timeout, two-rejection rule, fresh review (`POST /api/incidents/{id}/review`) | `app/main.py` (`graph_decision`, `fresh_review`) | Controller | critical
F10 | Re-planning | Early repair replan (`POST /api/incidents/{id}/replan`, `POST /api/replan`) | `app/main.py` | Controller | high
F11 | What-if simulator | Dry-run simulation (`POST /api/incidents/{id}/what-if`) with no writes/reservations | `app/main.py` | Controller | normal
F12 | Execution | Atomic plan execution, inventory recheck, ticketing gateway, savings estimate | `app/operations.py`, `app/integrations.py` | Controller | critical
F13 | Notifications | Multilingual notices (`en`, `hi`, `ta`, `es`), channel queue/drain, delivery summary (`GET /api/incidents/{id}/delivery`) | `app/notifications.py`, `app/delivery.py`, `app/main.py` | Controller, Passenger | high
F14 | Delivery receipts | Bearer receipt webhook (`POST /api/alerts/receipt`) & Twilio SMS callback (`POST /api/alerts/twilio/{ref}`) | `app/main.py`, `app/delivery.py` | Machine (token/HMAC) | high
F15 | Email notice | Send email notice (`POST /api/incidents/{id}/email-notice`) via SMTP | `app/main.py`, `app/email_delivery.py` | Controller | normal
F16 | Passenger access | Issue 15-min HMAC `pax.*` link (`POST /api/incidents/{id}/passenger-token`), passenger onboarding (`POST /api/passenger/onboard`), standalone `/static/journey.html` | `app/main.py`, `app/access.py` | Controller, Passenger | critical
F17 | Passenger self-service | View booking notices (`GET /api/incidents/{id}/passengers`), alternatives (`GET /api/incidents/{id}/alternatives`), rebook (`POST /api/rebooking`) | `app/main.py` | Controller, Passenger | critical
F18 | Voice assistant | 4-language passenger Q&A (`POST /api/incidents/{id}/voice`) + optional TinyASR worker | `app/main.py`, `app/passenger_assistant.py` | Controller, Passenger | normal
F19 | Telephone rebooking | Issue 12-digit code (`POST /api/incidents/{id}/telephone-code`), Twilio Voice webhook (`POST /api/telephone/{step}`) | `app/main.py`, `app/telephone.py` | Controller, Passenger (Twilio) | high
F20 | Work orders | List (`GET /api/work_orders`) and transition (`PATCH /api/work_orders/{order_id}`: `in_progress`/`done`) | `app/main.py`, `app/store.py` | Controller, Maintenance | high
F21 | Crew legality & handover | Duty roster (`GET /api/crew`) and shift handover snapshot (`POST /api/handover`) | `app/main.py`, `app/controller_tools.py` | Controller | normal
F22 | ROI & Watches | Monthly estimated savings (`GET /api/roi`), forecast watches (`GET /api/watches`), simulate watch (`POST /api/watches`, disabled in prod) | `app/main.py`, `app/weather.py` | Controller, Observer | normal
F23 | Schedule & Incidents | Paginated schedule (`GET /api/schedule`), latest active (`GET /api/incidents/latest`), list (`GET /api/incidents`), get (`GET /api/incidents/{id}`) | `app/main.py` | Controller, Observer (`/schedule` only) | normal
F24 | Incident audit & SSE | Audit report & print export (`GET /api/incidents/{id}/audit`), real-time SSE (`GET /api/incidents/{id}/stream`) | `app/main.py` | Controller | normal
F25 | Crowd & Field tools | Report/read crowd (`POST /api/crowd`, `GET /api/crowd/{incident_id}`), field samples (`POST /api/field/voice`, `POST /api/field/crowd`, `GET /api/field/zones`) | `app/main.py`, `app/field.py` | Controller | normal
F26 | Health & Metrics | Liveness (`GET /api/health`), readiness (`GET /health`), process metrics (`GET /api/metrics`) | `app/main.py`, `app/monitoring.py` | Public (`/health`, `/api/health`), Controller/Observer (`/api/metrics`) | normal
F27 | Memory / Graphify | Recall comparable outcomes & record execution outcome | `app/incident_memory.py` | Controller | normal
F28 | Operator rules | YAML rules validation & application (`SYNCRIA_RULES_FILE`) | `app/operator_rules.py` | Controller | high
F29 | Data integrity & recovery | Rollback on mid-way failure, restart recovery (`recover_pending`), checkpoint retirement | `app/main.py`, `app/store.py` | System | critical
F30 | RBAC / Shared Postgres | Supabase Auth + `auth.sessions` check, `staff_permitted` role enforcement (`controller`, `maintenance`, `observer`, `passenger`), RLS | `app/access.py`, `schema.sql` | All | critical

## Feature count: 30 | Mapped HTTP endpoints: 47/47

## Static observations / potential gaps to verify dynamically
- **Auth inconsistency (RBAC login):** `POST /api/login` (`app/main.py`) rejects anyone who is not `is_controller(result.user)`, and `GET /api/session` calls `authorize()` with empty `method`/`path` (denying `maintenance` and `observer`). Confirm whether those roles intentionally obtain Supabase JWTs outside `/api/login`.
- **GET endpoints with DB side effects:** `GET /api/incidents/{id}/audit` logs `'Controller opened incident audit report'` and `GET /api/crew` logs a crew duty snapshot on every GET.
- **Endpoints with no dedicated UI button:** `POST /api/telemetry/*`, `POST /api/alerts/receipt`, `POST /api/alerts/twilio/{ref}`, `POST /api/passenger/onboard`, `POST /api/field/*`, `GET /api/incidents/{id}/delivery`, `GET /api/metrics` (confirm expected API-only surface).
- **Duplicate/no-op route:** `POST /api/replan` returns `{'message': 'No active incident to re-plan'}` regardless of active state.
- **In-memory SQLite session cap:** `SessionTokens` in `app/access.py` evicts oldest entries at 1,024 active tokens and resets on server restart (expected for local demo, verify in tests).
- **Unreachable/legacy paths:** `ENABLE_LEGACY_FLOW=1` branches in `decide`, `replan`, `rebook`.
- **Confirmed N/A capabilities:** Payments, File uploads, Offline/PWA, Multi-org tenancy (single-org RBAC only).
