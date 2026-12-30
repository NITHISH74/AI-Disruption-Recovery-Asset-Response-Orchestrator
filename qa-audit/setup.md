# QA Audit Setup — Syncria AI

## Application under test
- **Name:** Syncria AI — transport control room for disruption recovery and asset response
- **Repo path:** `C:\Users\Nithish\Documents\GitHub\AI-Disruption-Recovery-Asset-Response-Orchestrator`
- **URL (local demo):** `http://127.0.0.1:8000/`
- **API docs:** `http://127.0.0.1:8000/docs`
- **Health check:** `http://127.0.0.1:8000/health`
- **Start command (Windows PowerShell):** `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- **Start command (macOS/Linux):** `.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- **Build / commit under test:** working tree (unverified — `git rev-parse` blocked by shell error; see Blockers below)
- **Environment:** local demo, SQLite backend (`SYNCRIA_DB=syncria.db`), `APP_ENV=development` (pending user confirmation)
- **Test data:** seeded SQLite — 40 flights, 20 trains, 1,100 synthetic passengers, 1,500 bookings; network covers Bengaluru (BLR), Delhi (DEL), Mumbai (BOM)
- **Data reset method:** stop server, set `SYNCRIA_DB` to a new filename, restart (creates a fresh seeded DB); or restore from a backup copy of `syncria.db`

## Roles and test accounts
| Role | Permissions | Test account (to be configured in `.env`) |
|------|-------------|-------------------------------------------|
| Controller | Full access: create incidents, approve/reject plans, view all routes | `CONTROLLER_EMAIL` / `CONTROLLER_PASSWORD` |
| Observer | Read-only: `/api/schedule`, `/api/watches`, `/api/roi`, `/api/metrics` | Supabase user with `syncria_role=observer` (shared deploy only) |
| Maintenance | Work orders read + PATCH own orders | Supabase user with `syncria_role=maintenance` (shared deploy only) |
| Passenger | Booking-scoped access via signed link (expires 15 min) | Signed passenger link per booking |

> Two accounts per role are needed for isolation tests; not yet provisioned for the local SQLite demo (single controller account). **Ask user to confirm** before proceeding with role x feature matrix that needs a second controller account.

## Applicable modules (from README + code)
- Dashboard / control room UI (static HTML/JS, server-sent events)
- Incident creation (chaos console: storm, signal, engine, crew_noshow)
- Asset-health alarms and telemetry feeds (flight, train, equipment)
- Impact analysis (cascade, missed connections, crew risks, priority passengers)
- Recovery planning (options A/B/C, cost, confidence, regulatory exposure)
- Controller approval gate (approve / reject / timeout / fresh review)
- Execution (recheck inventory, ticketing, work orders, savings estimate)
- Notifications (multilingual: en, hi, ta, es; in-app; email/SMS/push configurable)
- Memory / Graphify recall (comparable outcomes)
- Crew legality, handover, ROI, watches
- Voice (TinyASR) and camera crowd detection (optional perception assets)
- Telephone rebooking (signed Twilio callbacks, 4 languages)

## Applicability gate (code + README check)
| Capability | Present? | Proof | Conditional module required? |
|------------|----------|-------|------------------------------|
| Payments | No | Savings/ROI are illustrative USD estimates only; no payment gateway in `app/main.py` | No |
| Multi-tenancy | No (single-org RBAC only) | `schema.sql` has no `tenant_id`/`org_id`; Supabase shared deployment enforces role-scoped access (`controller`, `maintenance`, `observer`, `passenger`) with RLS enabled (`app/access.py`) | No (role isolation IS required if Supabase is in scope) |
| AI / agents | Yes (optional) | LangGraph workflow (`app/graph.py`), advisory Pydantic-validated agents (`app/agents.py`), LLM providers Gemini/OpenRouter/Groq/OpenAI/Anthropic (`app/llm.py`); falls back to deterministic templates | Yes |
| File upload | No | No multipart/file-upload endpoints in `app/main.py` | No |
| Jobs / queues | Yes | Background daemon threads in `app/main.py` `lifespan` (`forecast-watch`, maintenance `recover_pending`, `notification-delivery`) + LangGraph checkpointer (`SqliteSaver`/`PostgresSaver`) | Yes (resilience) |
| Webhooks | Yes | `POST /api/telephone/{step}` (Twilio HMAC-SHA1), `POST /api/alerts/twilio/{ref}`, `POST /api/alerts/receipt` (bearer), telemetry feeds (`/api/telemetry/*`) | Yes |
| Offline / PWA | No | No service worker / PWA manifest found | No |
| Multiple languages | Yes | `en`, `hi`, `ta`, `es` passenger notices, voice QA, and telephone IVR | Yes (locales) |

## Tooling / Execution Blockers
- **Installed browsers:** EgoLite (`ego-browser`) and Brave (no Google Chrome installed — do NOT use the Chrome DevTools `browser` subagent; use `ego-browser` once shell works).
- `run_command` failed on every attempt with: `exec: "c:\\Users\\Nithish\\Documents\\GitHub\\AI-Disruption-Recovery-Asset-Response-Orchestrator\\powershell": executable file not found in %PATH%`.
  - Blocks: `ego-browser` CLI (EgoLite), `curl`/API timing scripts, `pytest`, `node tests/*.cjs`, dependency audit, and git secret scan.
  - Fix: Add `C:\Windows\System32\WindowsPowerShell\v1.0` to Windows `Path` (System/User environment variables) and restart Antigravity so `run_command` works.
  - After restart: run `ego-browser skill` and test the running app at `http://127.0.0.1:8000/` with EgoLite (plus API/pytest/security checks).

## Thresholds (default, user may change in setup.md before testing)
| Check | Pass |
|-------|------|
| Page load (LCP) | 2.5 s or less |
| Layout shift (CLS) | 0.1 or less |
| Responsiveness (INP) | 200 ms or less |
| API p95 reads / writes | 500 ms / 1 s |
| Load at expected peak | under 1% errors, p95 within budget |
| Accessibility | WCAG 2.2 AA |
| Dependencies | no unresolved Critical/High advisories without written reason |

## Approved exceptions
None recorded yet.

## Open questions for the user
1. Confirm target URL & whether the app is already running (e.g., `http://127.0.0.1:8000/`) and confirm environment (`development` local SQLite vs staging/Supabase).
2. Confirm test accounts/credentials for login verification (do NOT paste real secrets into chat if sensitive — confirm whether to use the local `.env` test controller account).
3. Is Supabase (shared deployment with `maintenance`, `observer`, and `passenger` roles) in scope, or only local SQLite?
4. Are LLM provider keys / Twilio / SMTP / ticket gateway sandboxes in scope, or should external integrations be tested as disabled / deterministic fallback?
5. Expected peak load (incidents/hour or concurrent users) and approval before any load tests, attack probes, or outbound messages/API calls.
6. Confirm how to proceed with live execution given the `powershell` PATH error in `run_command` (fix PATH/restart environment, or provide a running URL for browser testing via the browser subagent).
