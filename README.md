# Syncria AI

Syncria is a transport-disruption control-room **demo** using synthetic data. It includes a Python/FastAPI backend and a browser frontend served by the same local process. It is not a production transport system; do not use real passenger data.

See the [production release runbook](deploy/README.md) for startup checks, staged verification, deployment gates and rollback.

## Agent architecture and technical approach

### Architecture at a glance

Syncria uses a LangGraph workflow inside one backend application. Detector, impact analyst and planner now make optional LLM-assisted structured assessments from deterministic tool evidence; the validated planner recommendation is advisory. They are not independent services, and the LLM does not autonomously choose or call tools. Python rules and database transactions remain authoritative for operational calculations and execution.

```text
  Controller browser (HTML / CSS / JavaScript)
       |  REST: events, decisions, passengers, work orders
       |  SSE: incident state and agent activity
       v
  FastAPI backend  <---- optional Open-Meteo weather forecasts
       |
       +--> Detector: simulated disruption / WATCH advisory
       |
       +--> LangGraph thread, identified by incident ID
              detect --> impact --> plan --> APPROVAL INTERRUPT
                                       ^          |
                                       | reject   | approve
                                       +----------+--> execute --> notify --> end
                                                     |
                                                     v
                          SQLite transaction OR Supabase PostgreSQL RPC
                          (bookings, seats, work orders, outcomes, logs)

  Detector / impact / planner: deterministic tool evidence --> LLM JSON --> validation --> fallback
  Repair finished early: same incident --> impact --> new plan --> approval again
```

The frontend talks to the FastAPI API. The API and incident graph read and write through the storage adapter; the browser does **not** receive the Supabase service-role key. WATCH advisories are separate from the incident graph and do not execute recovery actions.

### Agent responsibilities

| Role / activity label | Responsibility | Implementation |
|---|---|---|
| **Detector** (`detector`) | Records a simulated disruption and its expected recovery; can record a simulated or forecast weather WATCH. A WATCH is advisory only. | Event ingestion in `app/main.py`; optional Open-Meteo polling in `app/weather.py`. |
| **Impact analyst** (`impact`) | Identifies affected services and bookings, missed connections, passenger tiers and crew-duty risks. | Deterministic `compute_cascade()` in `app/engine.py`. |
| **Recovery planner** (`planner`) | Compares three recovery plans with seat assignments, itemized costs, rule checks and historical adjustments. | `app/recovery.py` and `app/intelligence.py` |
| **Conductor** (`conductor`) | Coordinates incident state, pauses for controller approval, routes rejection back to planning, and handles early-repair re-planning. | LangGraph in `app/graph.py` and orchestration endpoints in `app/main.py`. |
| **Executor** (`executor`) | Verifies the approval version, rechecks inventory and dispatches maintenance when applicable. | `ExecutionAgent` in `app/operations.py`, atomic storage in `app/store.py` and the PostgreSQL function from `phase61.sql`. |
| **Communicator** (`communicator`) | Creates in-app multilingual notifications and checks current passenger offers. | `NotificationAgent` in `app/operations.py` and templates in `app/notifications.py`. |
| **Triage** (`triage`) | Proposes an inspection team and repair window before approval. | Rule profiles in `app/operations.py` and the work-order API. |
| **Memory** (`memory`) | Recalls local outcomes and optionally exchanges seating summaries through Graphify. | `app/incident_memory.py` |

Agent activity is stored in `agent_log` and shown in the activity panel. The graph itself has six nodes: `detect`, `impact`, `plan`, `approve`, `execute`, and `notify`. Approval and work-order activity are application steps, not autonomous agents.

### How an incident moves through the system

1. **Detect:** A controller uses the Chaos Console to inject a synthetic storm, signal failure, engine fault, or crew absence. The API records an event and creates an incident; no recovery action has yet been executed.
2. **Analyze:** The impact step reads the current synthetic network and calculates the affected services, bookings, connections and crew risks. The result is stored in the incident state.
3. **Plan.** The planner ranks eligible strategies using the selected objective. The agent may separately identify a validated, crew-safe preference. The controller sees operating assumptions, risks, estimated costs and booking groups.
4. **Human approval.** LangGraph pauses at `interrupt()`. After two rejections only the highest-confidence eligible crew-safe option can be approved. A controller must confirm execution.
5. **Execute:** The selected plan is executed in a single SQLite transaction or PostgreSQL RPC transaction. The executor checks current seat availability again, applies service and booking changes, records the execution result and outcome, and creates a work order where relevant. Execution is idempotent for an incident and plan version.
6. **Communicate:** The communicator creates in-app notifications using deterministic language templates and stores them after execution. Travelers in the demo can view messages and choose an available alternative. This is a synthetic demo, not actual email/SMS delivery.
7. **Re-plan when needed:** If repair finishes early, the recovery time and event are updated. The same incident thread re-enters impact analysis, creates a new plan version, supersedes older options and pauses for a new approval. Already executed actions are not rolled back.

The incident ID is the LangGraph thread ID. SQLite stores checkpoints beside the local database. Supabase deployments require Postgres checkpoints and a working DATABASE_URL.

### Technical approach and design choices

- **Deterministic operational core.** Python calculates impact, cost, confidence and booking allocations. The storage layer checks inventory during execution.
- **Priority and coordinated groups:** Rebooking scores start at medic 100, gold 80, silver 60 and regular 40, with bonuses for a tight connection and family/elderly flags. Bookings are processed in global score order. Pure-Python K-Means groups affected bookings by route, departure time and priority-related features. A group moves together when its suggested vehicle can fit all eligible members without jumping the priority queue; otherwise the executor logs a split and handles displaced bookings individually. Bookings on services that were not canceled are not moved.
- **Learning from outcomes.** The historical adjustment uses observed seating outcomes for the same incident type and option letter. The score remains a heuristic.
- **LLM-assisted roles:** Detector, impact and planner use strict JSON/Pydantic outputs, verified against deterministic evidence before caching or use. Planner may recommend a safe candidate; the controller remains responsible for approval. Invalid responses or unavailable providers fall back to rules. The model cannot alter operational data or execute tools. To avoid unvalidated free text, the handover, passenger answers and notifications use templates in the active workflow. The model is not guaranteed to return usable structured output.
- **Real-time visibility:** The backend persists state and agent logs and exposes an SSE stream. The browser consumes state updates and logs to update the dashboard and activity panel; the stream reads the stored state in a loop rather than using a separate message broker.
- **Weather as context:** Optional Open-Meteo forecasts for BLR/BOM/DEL can raise a 12-hour WATCH banner. Forecast failures are ignored, and a WATCH does not create a disruption or change the deterministic recovery plan. Current-weather context for a simulated storm is also optional.
- **Persistence and access** Local SQLite uses configured controller credentials. Supabase uses verified controller sessions and PostgreSQL RPCs. Passenger access requires a booking-scoped bearer token or a controller session.

### Technology and code map

| Layer | Technology | Main files |
|---|---|---|
| Browser dashboard | HTML, CSS, vanilla JavaScript, fetch/SSE; optional Web Speech APIs | `static/index.html`, `static/style.css`, `static/app.js` |
| API and orchestration | Python, FastAPI, LangGraph, Uvicorn | `app/main.py`, `app/graph.py` |
| Deterministic intelligence | Python rules, scoring, priority ranking and pure-Python K-Means | `app/engine.py`, `app/intelligence.py` |
| Messaging and assistant | Language templates and rule-based intents | `app/notifications.py`, `app/passenger_assistant.py`, `app/llm.py` |
| Storage and execution | SQLite or Supabase/PostgreSQL; atomic SQL functions | `app/store.py`, `schema.sql`, `phase3.sql`, `phase4.sql`, `phase6.sql`, `phase61.sql` |
| Testing and demo readiness | pytest, pre-demo checks, runbook | `tests/`, `scripts/pre_demo_check.py`, `DEMO.md` |

Camera-based queue estimates use the optional local Phase 4 assets. Crew and gate auto-allocation and Bayesian negotiation remain outside this roadmap.

## Local setup: start here

Choose the guide for your computer:

- [Linux local setup](#linux-local-setup)
- [Windows local setup (PowerShell)](#windows-local-setup-powershell)
- [Optional: use Supabase instead of SQLite](#optional-use-supabase-instead-of-sqlite)
- [Verify, stop, and restart](#verify-stop-and-restart)

The quickest way to try the app is **SQLite mode**: no Supabase account, API key, database server, Node.js, or separate frontend server is needed. The first start automatically creates and seeds a local SQLite database.

### Prerequisites

| Requirement | Needed for | How to check / obtain it |
|---|---|---|
| Python **3.11 or newer**, with `pip` and virtual environment support | Required to run the backend and frontend | Linux: `python3 --version`. Windows PowerShell: `py --version`. On Windows, install Python from [python.org](https://www.python.org/downloads/windows/) and enable the Python launcher when prompted. |
| Git | Cloning the repository; optional if you download and extract its ZIP instead | Run `git --version`. Install from [git-scm.com](https://git-scm.com/downloads) or your Linux package manager. |
| A current browser | Viewing the dashboard | Chrome, Edge, or Firefox. Speech input depends on browser support and microphone permission; typing remains available. |
| Internet connection | Downloading Python packages during setup | Not needed for the SQLite demo after installation when live weather and LLM keys are disabled. |
| Node.js **18+** and npm | **Optional**, only for a separate frontend production build | `node --version` and `npm --version`; not needed to run the app locally. |
| Supabase project and credentials | **Optional**, for the shared database mode | Not needed for the local SQLite demo. See [Supabase setup](#optional-use-supabase-instead-of-sqlite). |
| Gemini/Groq API keys | **Optional**, for live generated text | Leave blank for deterministic template text. Live providers may have quotas or charges depending on your account. |
| `cloudflared` | **Optional**, only for an external tunnel | Not needed for localhost. See the [tunnel section](#phase-5-laptop-demo-and-optional-vercel-frontend). |

The example defaults to SQLite. Set a private controller email and a unique password in .env before signing in. Keep .env out of source control.

### Linux local setup

These steps use a terminal and Bash. For Ubuntu/Debian, install the prerequisites (other distributions use their own package manager):

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git nano
python3 --version     # must be 3.11 or newer
```

If your distribution's `python3` is older than 3.11, install a supported Python version and its matching `venv` package first. If you already have a checkout, skip `git clone` and `cd` into its repository root instead.

1. **Get the code:**

   ```bash
   git clone https://github.com/NITHISH74/AI-Disruption-Recovery-Asset-Response-Orchestrator.git
   cd AI-Disruption-Recovery-Asset-Response-Orchestrator
   ```

   Use the branch or revision containing these instructions if it has not yet been merged into the repository's default branch. Confirm `requirements.txt` and `app/main.py` exist in this directory.

2. **Create the virtual environment and install dependencies:**

   ```bash
   python3 -m venv .venv
   .venv/bin/python -m pip install --upgrade pip
   .venv/bin/python -m pip install -r requirements.txt
   ```

   These commands use the virtual environment directly; activation is not required.

3. **Configure the local demo:** If `.env` already exists, back it up and edit it instead of overwriting it. Otherwise:

   ```bash
   cp .env.example .env
   nano .env
   ```

   In the editor, **replace** the existing values with the following; do not add duplicate `DB_BACKEND` lines. Leave the key values empty for offline templates:

   ```dotenv
   DB_BACKEND=sqlite
   CHECKPOINTER=sqlite
   CONTROLLER_EMAIL=
   CONTROLLER_PASSWORD=
   ENABLE_WEATHER=0
   ENABLE_FORECAST=0
   REQUIRE_CONTROLLER_LOGIN=1
   SECURE_COOKIES=0
   ```

   Save and close the file. In nano: `Ctrl+O`, `Enter`, then `Ctrl+X`.

4. **Start the app** from the repository root:

   ```bash
   .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

5. Open **http://localhost:8000**. Sign in with your configured credentials. Keep the terminal running while using the app. Click **Storm** to create a simulated incident.

### Windows local setup (PowerShell)

1. Install **Python 3.11 or newer** from [python.org](https://www.python.org/downloads/windows/) and Git from [git-scm.com](https://git-scm.com/download/win), if they are not installed. During Python installation, enable the Python launcher; adding Python to PATH is also helpful. Open a **new PowerShell** window and check:

   ```powershell
   py --version       # must be 3.11 or newer
   git --version
   ```

2. **Get the code:**

   ```powershell
   git clone https://github.com/NITHISH74/AI-Disruption-Recovery-Asset-Response-Orchestrator.git
   cd AI-Disruption-Recovery-Asset-Response-Orchestrator
   ```

   If you already downloaded the repository, use `cd` to enter its folder. Use the branch or revision containing these instructions if it has not yet been merged into the default branch; `requirements.txt` and `app\main.py` should be present.

3. **Create the virtual environment and install dependencies:**

   ```powershell
   py -3 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```

   These commands call the virtual environment directly, so PowerShell activation and execution-policy changes are not needed. If `py -3` selects an older version, specify an installed version such as `py -3.11 -m venv .venv` instead.

4. **Configure the local demo:** If `.env` already exists, back it up and edit it instead of overwriting it. Otherwise:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   In Notepad, **replace** the existing values with the following and save the file; do not add duplicate `DB_BACKEND` lines. Leave provider keys empty for offline templates:

   ```dotenv
   DB_BACKEND=sqlite
   CHECKPOINTER=sqlite
   CONTROLLER_EMAIL=
   CONTROLLER_PASSWORD=
   ENABLE_WEATHER=0
   ENABLE_FORECAST=0
   REQUIRE_CONTROLLER_LOGIN=1
   SECURE_COOKIES=0
   ```

5. **Start the app** from the repository folder:

   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```

6. Open **http://localhost:8000**. Sign in with your configured credentials. Keep PowerShell open while using the app. Click **Storm** to create a simulated incident.

### Verify, stop, and restart

- With the app running, visit **http://localhost:8000/health**. In SQLite mode it should report `db.status` as `reachable` and, without API keys, `llm.status` as `template_only`. The health endpoint checks configuration, not a live LLM call.
- Stop the server with **Ctrl+C** in its terminal. To restart, return to the repository folder and repeat the platform's Uvicorn command above. Reinstalling packages is not normally necessary.
- SQLite data persists in `syncria.db` in the repository root by default. To reset **only the synthetic demo data**, stop the server first and delete that database file; the next start creates a fresh one. Do not delete your repository or a database containing data you need. An optional `SYNCRIA_DB` setting changes the database path.
- If port 8000 is already in use, replace `--port 8000` with e.g. `--port 8001` and open `http://localhost:8001` instead. If package installation fails, confirm Python is 3.11+ and that you are in the repository root with internet access. If login fails, confirm `.env` says `DB_BACKEND=sqlite` and restart the server.
- Use isolated synthetic data. Rotate any previously published demo password in Supabase Auth and revoke old sessions before deployment.

### Optional: use Supabase instead of SQLite

Use this only if you already have access to a Supabase project and want its shared database. It requires internet access; the local SQLite instructions above do not. Install the application dependencies using the Linux or Windows guide first.

1. For an **empty, separate demo project**, run the SQL files in the Supabase SQL Editor in this exact order: `schema.sql`, `seed.sql`, `phase3.sql`, `phase4.sql`, `phase6.sql`, then `phase61.sql`. The supplied project used during development already has these migrations applied. Do not run seed/reset operations on a shared project without checking its data first.
2. Edit the local `.env` file and replace the corresponding values with your project's settings:

   ```dotenv
   DB_BACKEND=supabase
   SUPABASE_URL=https://YOUR-PROJECT.supabase.co
   SUPABASE_ANON_KEY=YOUR_ANON_KEY
   SUPABASE_SERVICE_ROLE_KEY=YOUR_SERVICE_ROLE_KEY
   CONTROLLER_EMAIL=
   PASSENGER_SIGNING_KEY=
   REQUIRE_CONTROLLER_LOGIN=1
   CHECKPOINTER=postgres
   DATABASE_URL=
   SECURE_COOKIES=1
   ```

   Set the controller email to an existing verified account or provision it below. Use a private Postgres URL. Startup fails if the checkpoint store is unavailable. The database user needs permission to create the private syncria_checkpoints schema. Keep it outside the exposed API schemas and define a retention policy. Set secure cookies for HTTPS. Set `DEMO_SCHEDULE_DATE` to the UTC date of an existing synthetic timetable to replay the 06:00 cohort without changing the stored services. Leave it empty for today. Schedule rewriting on startup is disabled unless explicitly enabled via `REFRESH_DEMO_SCHEDULE=1`.
3. On a trusted machine, configure the service-role key and set CONTROLLER_PASSWORD to a unique secret before creating the controller account.

   ```bash
   # Linux
   .venv/bin/python scripts/create_demo_controller.py
   ```

   ```powershell
   # Windows PowerShell
   .\.venv\Scripts\python.exe scripts/create_demo_controller.py
   ```

   For provisioning only, set CONTROLLER_PASSWORD to a unique secret before running the script. Remove it from the shared server environment afterward. The script leaves existing accounts unchanged.
4. Start the app with your platform's Uvicorn command above, then open `http://localhost:8000/health` and sign in. The server uses Supabase for persistent data. Startup rolls seeded schedule dates forward; it does not undo previous executions or restore a fresh dataset. Use an isolated synthetic demo project.

### Laptop live-verification checklist

- [ ] Pause for approval, restart the backend, log in again, and resume the same incident before its deadline.
  For the restart test, save the incident ID shown in the dashboard. After restarting and signing in, an example API resume (replace the ID and option) is:

  ```sh
  # Set TOKEN to the access token returned by POST /api/login.
  curl -X POST http://localhost:8000/api/incidents/INC-REPLACE/decision \
    -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    -d '{"action":"approve","option_id":"B"}'
  ```

- [ ] Verify `/api/health`, log in with your configured account, reject a bad password, refresh the browser and confirm the session survives. Sign out and confirm dashboard APIs are blocked.
- [ ] Open browser DevTools; press **Storm** and confirm the red banner, impact, activity and three cards appear within three seconds. Press **Signal failure** and check rail services. This latency has not been measured against live Supabase from this environment.
- [ ] Approve B, then query `incidents`, `decisions`, `vehicles`, `bookings`, `execution_results`, `notifications`, `work_orders` and `agent_log` in Supabase. Confirm canceled services, rebooked bookings, decremented available seats, and one initial notification per affected passenger. Select a passenger, change their service, and verify the new booking, seat counts, and confirmation notification. The seeded network has around 190 storm bookings, not the illustrative 480.
- [ ] Temporarily clear all three LLM keys and verify the complete flow still uses templates. With a valid Gemini key, verify a live `get_llm` call; then clear both Gemini and OpenRouter keys and verify Groq independently. Example:

   ```sh
   python -c "from dotenv import load_dotenv; load_dotenv(); from app.llm import get_llm; print(get_llm('Reply briefly','Say hello','TEMPLATE FALLBACK'))"
   GEMINI_API_KEY='' OPENROUTER_API_KEY='' python -c "from dotenv import load_dotenv; load_dotenv(); from app.llm import get_llm; print(get_llm('Reply briefly','Say hello','TEMPLATE FALLBACK'))"
   ```

- [ ] Check DevTools for console errors and SSE events, and rehearse on disposable data. The sandbox's direct HTTPS handshake fails, so real Supabase Auth/PostgREST, external LLMs, and end-to-end browser latency remain laptop checks.

## Offline demo and tests

Set `DB_BACKEND=sqlite`, `CHECKPOINTER=sqlite`, `ENABLE_WEATHER=0` in `.env`, then run the same `uvicorn` command. The local demo login uses your configured credentials. SQLite persists vehicles, bookings, seat inventory, incidents, decision audit, work orders, and notifications in `syncria.db` (override with `SYNCRIA_DB`). Delete/reset the **demo database file**, never the repository, only when you intentionally want fresh synthetic data.

Install the test dependencies and run the suite from the repository root:

```bash
# Linux
.venv/bin/python -m pip install pytest httpx
.venv/bin/python -m pytest -q
```

```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m pip install pytest httpx
.\.venv\Scripts\python.exe -m pytest -q
```

Offline tests cover the prior flow, the interrupt/reject/approve path, SQLite transactional mutations, rechecking vanished seats, five-part multilingual notifications, self-service rebooking, login and protected routes, SSE event generation, checkpoint reconstruction, and a mocked Supabase adapter. A DOM smoke test exercised the login, plans, and passenger picker without reported jsdom errors; a real browser console still needs checking.

## Semantics and limitations

- The chaos feed replays a 06:00 UTC synthetic schedule so the demo is deterministic, regardless of actual wall time. Costs, duty checks, and alternate routing are simplified estimates. No real GDS, flight, rail, or weather-dependent booking integration exists.
- LangGraph uses `interrupt()` and `thread_id=incident_id`. Two rejections are allowed; after that the highest-confidence plan is required, **but a human must still explicitly approve it**. The decision is audited before the graph resumes. Approval is never automatic.
- Approvals expire after APPROVAL_TIMEOUT_SECONDS (default 1800). The dashboard requests fresh options through POST /api/incidents/{id}/review. Expiry never executes a plan. Supabase uses per-incident PostgreSQL advisory locks. Shared decisions require the displayed `plan_version`. Completed and expired workflows retire their replay checkpoints while retaining incident and decision history. Local SQLite is intended for one worker.
- Execution updates services, seats, bookings and a work order in one SQLite transaction or one Postgres RPC transaction. If no matching seat remains, the affected booking is canceled and its notification says no seat has been assigned. The RPC is idempotent per incident and plan version. A maintenance thread checks for unfinished notifications on startup and every 30 seconds. It reads the committed execution result and retries missing messages without reallocating inventory. Keep the API process running.
- Initial messages use four deterministic language templates and contain what, why, action, self-service choices and recovery time. The active workflow uses deterministic message templates; LLM-personalized notifications are not implemented. A confirmed rebooking appends a notification. No actual email/SMS is sent.
- For passenger access, generate PASSENGER_SIGNING_KEY with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and keep it private. After verifying traveler identity, an authenticated controller posts passenger_id and booking_id as JSON to `/api/incidents/{id}/passenger-token`. Deliver the returned 15-minute bearer token through a trusted channel. Include both IDs as query parameters for passengers and alternatives, or in the JSON body for voice and rebooking. Identity verification and delivery are external responsibilities. SQLite sessions are local to one process. Alternatively a trusted administrator can link a verified Supabase Auth account to a passenger via `app_metadata.syncria_passenger_id`. A current bearer session then grants passenger access only for matching booking rows. User-editable metadata grants no permissions. Shared session checks require read access to `auth.sessions` via the private database connection.
- Early repair starts dynamic re-planning and requires a fresh approval; previously executed actions are not reversed. The older simulated execution path exists solely for the original tests behind `ENABLE_LEGACY_FLOW=1`; do not enable it for the demo.

## LLM caching, accounting, and production configuration

All model requests use the `get_llm()` wrapper. Successful model responses are cached for 24 hours by a SHA-256 hash of the **model, system prompt, and exact input slice**; incident IDs are not part of the key. Equivalent sequential requests therefore reuse the result across incidents. If execution changes bookings or other inputs, the next incident's slice is different and a cache miss is correct. Templates are not cached. Calls without an incident context (for example a manual CLI test) are recorded under `__unscoped__`.

The backend creates `llm_cache` and `llm_usage` automatically in SQLite. On Supabase, the tables and service-only `syncria_llm_reserve` RPC are in `schema.sql` and have been applied to the supplied project. The RPC atomically reserves per-incident call/token budget across processes. Cache hits and template fallbacks have zero tokens and cost; live responses record provider-reported token counts and the reference cost from `app/llm_prices.py`. A timed-out response or missing provider usage is logged as `unknown` with **NULL cost** and its conservative reservation retained; it is not represented as free. Stale pending reservations are conservative and are not automatically released. If accounting is unavailable, the wrapper fails closed to templates rather than sending an unmetered request.

Default limits are 12 live **attempts** (including retries) and 25,000 tokens per incident; `LLM_MAX_CALLS` and `LLM_MAX_TOKENS` can lower but not raise them. Before a request, the guard reserves UTF-8 input bytes plus framing and maximum output, a conservative estimate rather than a provider-enforced token limit. Actual provider accounting may include overhead not reflected by the estimate, so these are application safeguards, not an absolute provider spending guarantee. A budget refusal writes one `agent_log` warning. A fresh cache hit is allowed before the guard, even after the budget is used up. SQLite uses an immediate transaction; Supabase uses a Postgres advisory transaction lock. Cache single-flight is process-local: simultaneous cache misses on different workers can still duplicate requests, although their budget reservations remain coordinated.

The default route tries Gemini 3.8 Flash, Gemini 2.5 Flash, [OpenRouter Free](https://openrouter.ai/docs/guides/routing/routers/free-router), then Groq GPT-OSS 120B and 20B. Set `LLM_MODEL` for the first model and `LLM_FALLBACK` for the comma-separated remaining models. Configure `GEMINI_API_KEY`, `OPENROUTER_API_KEY` and `GROQ_API_KEY` locally. Missing keys are skipped. A timeout, invalid structured proposal or provider error advances to the next model within the incident budget. Three request errors for a model pause that model for 30 seconds. A validated cached answer can satisfy the request before any live attempt.

OpenRouter accepts only `openrouter/free`, with zero prompt, completion and request price ceilings. Its underlying free model can vary. The Gemini and Groq aliases assume free-tier access for accounting. They cannot enforce billing settings on those accounts. Check eligibility with each provider before use. Use only approved synthetic inputs for external providers.

Cached responses are stored as plaintext in the server-side database with RLS enabled. Avoid putting sensitive personal data into model prompts; a hash key is not anonymization. Automatic background text enrichment is only launched when a provider key is configured; the wrapper itself checks cache before keys, so direct callers can retrieve a cached response offline. Live-provider and Supabase-client metering still require laptop verification in the restricted sandbox.

## Earlier repair and work orders (original prototype)

The repair button updates the recovery ETA, records an event, and restarts the incident graph at impact with a new version of the plan. Previously selected actions are not undone; a new plan requires a fresh approval. Work orders are listed across incidents and can be started or completed by an authenticated controller. `phase4.sql` is required after `phase3.sql` on a fresh Supabase setup; both Phase 4 migrations have been applied to the supplied project. SQLite migrates existing execution and option records into version 1. If a re-plan fails after the ETA is saved, the incident remains in `replanning` for operator investigation rather than executing an old plan.

## Phase 5: laptop demo and optional Vercel frontend

The FastAPI-served frontend is the lowest-risk laptop demo; follow the [Linux or Windows local setup](#local-setup-start-here) above. Node 18+ is only needed to build the static frontend, and `cloudflared` is only needed for the optional tunnel. No deployment or new account is required for the laptop-only demo.

For an optional external Vercel frontend and an existing Cloudflare quick tunnel, keep that server running and open a second terminal:

```sh
cloudflared tunnel --url http://localhost:8000
```

Copy the **HTTPS** `https://…trycloudflare.com` origin printed by cloudflared. It changes on each quick-tunnel restart. In your existing Vercel project set the **only frontend env var** `NEXT_PUBLIC_API_URL` to that tunnel origin, with no trailing path, and build/redeploy. The static build reads it at build time, so redeploy after the tunnel URL changes. Set the backend `.env` `ALLOWED_ORIGINS` to a comma-separated list of exact browser origins, e.g. `https://your-project.vercel.app,https://your-tunnel.trycloudflare.com`, then restart uvicorn (the cloudflared process may remain running). Include every exact Vercel preview hostname you use; no wildcard is needed. `ALLOWED_ORIGINS` is **backend-only**. Confirm `https://YOUR-TUNNEL/health` reports a reachable database. Configure Vercel's build command as `npm run build` and output directory as `dist` (also supplied in `vercel.json`). Build locally with:

```sh
NEXT_PUBLIC_API_URL=https://YOUR-TUNNEL.trycloudflare.com npm run build
```

`NEXT_PUBLIC_API_URL` is public; put no keys, paths or credentials in it. An unset value builds same-origin assets for a backend that serves the API at the same origin; an unset value on a standalone Vercel frontend will not reach the backend. REST and the authenticated streaming request use the configured origin and bearer token; streaming does not rely on third-party cookies. Keep the demo tunnel private. Do not use real data or treat this as production security. `SECURE_COOKIES=1` is appropriate for HTTPS, although cross-origin streaming uses bearer authentication rather than the cookie. The tunnel must remain running throughout the demo.

### Pre-demo checks

```sh
python scripts/pre_demo_check.py
# After starting the backend and filling .env with free-tier keys:
python scripts/pre_demo_check.py --live --api-url http://localhost:8000
```

The default checks use an isolated temporary SQLite database and mocked provider; live Supabase, Gemini, OpenRouter, Groq, and running-backend login are explicitly skipped. `--live` opts into real Gemini, OpenRouter Free and Groq calls, checks Supabase seed counts, and tests the running backend's demo login. It forces Gemini failure locally when testing the real Groq fallback, and uses temporary SQLite accounting for that check. No Supabase rows are intentionally written by the script. Check current free-tier eligibility and configured provider billing before running it. Exit **0** means all checks passed; **1** means failure; **2** means at least one skipped check (not an all-clear). The health endpoint tests database reachability and reports which LLM keys are configured, not a live LLM call or provider availability. See [DEMO.md](DEMO.md) for the full timed script and fallbacks.

## Phase 6 intelligence (demo scope)

Apply `phase6.sql` after `phase4.sql` for a new Supabase installation. The supplied project has the corresponding migration applied. The SQL executor now orders displaced bookings by tier, tight connection (scheduled connecting departure within 60 minutes after arrival), and family/elderly flags. Ties break by booking ID. A tight connection adds 20, a family or elderly flag adds 10 once; a tight connection is only counted when it is nonnegative and scheduled times are known. The displayed rank is among the affected **bookings**, not all passengers in the network. Executors still recheck actual seats.

Executed plan versions write an outcome atomically. Seating success includes plans with no displaced passengers. After three comparable samples, the adjusted rate is (successes + 1) / (samples + 2). The historical contribution is round(8 × (2 × rate − 1)), subject to the overall 40–98 score range. The `learning.applied` field reports the actual change.

`ENABLE_FORECAST=1` (default) polls Open-Meteo every 15 minutes for BLR/BOM/DEL. API errors are ignored and watches never create incidents or execute plans. `ENABLE_FORECAST=0` disables polling; the Chaos Console's simulated WATCH still works. Watches are forecasts, not guarantees. Data and log rows persist, and expired watches are omitted from the banner.

Each proposed group contains the booking IDs assigned to one replacement service. Apply `phase61.sql` after `phase6.sql` for Supabase group execution. PostgreSQL executes the existing RPC inside a transaction and rolls back on an allocation mismatch. SQLite can recompute a feasible replacement under the original constraints when inventory changes and records the revised estimate. Both paths keep retained bookings on their original services.

The passenger assistant supports typed input and local TinyASR transcription. Browser speech synthesis depends on installed voices. Deterministic answers query the booking and incident.

Planner cost components and available alternatives appear in the dashboard. The backend rechecks capacity when the passenger confirms.

## Phase 7: business-value estimates and controller tools

These tools use **synthetic demo data** and are not financial, legal, or operational advice. They do not integrate a GDS, payroll system, legal jurisdiction database, or actual claims data.

- **Estimated ROI:** for each executed plan, the manual baseline is `affected bookings × ($60 extra compensation + $25 × (disruption hours + 2 extra manual hours) + $20 extra cancellation exposure)`. Estimated savings are baseline minus the chosen plan's modeled USD cost; they may be negative and are not verified, realized savings. Monthly totals use the latest executed estimate per incident in the UTC month; multiple versions of one incident are **not** summed. Previous incidents without an estimate are excluded. Modeled EUR regulatory exposure is shown separately and not converted or added to the USD estimate.
- **Illustrative compensation:** an EU261-style teaching model applies €250 for distances up to 1,500 km, €400 up to 3,500 km, and €600 above that, for a canceled flight or an assumed delay of at least three hours. Flights only; each passenger is counted at most once per option using the largest estimated amount. Seeded BLR/BOM/DEL airport coordinates provide approximate great-circle distance when a distance is not supplied; unknown distances are omitted and counted separately. Delay uses the estimated departure delay as a proxy for arrival delay, not an actual arrival outcome. **The Indian synthetic routes are not established as EU261-covered.** Jurisdiction, extraordinary circumstances, notices, re-routing, reductions and other legal requirements are not assessed. The displayed exposure is a hypothetical scenario, not compensation owed; obtain qualified legal advice for real claims.
- **Incident report and timeline:** the Incident report view reads persisted logs, historical plan versions, decisions, execution results and notifications. Timeline durations are the intervals to the next recorded log, not measured task runtimes. Export uses the browser's print dialog. Reports can contain passenger notification content: treat exports as sensitive. Regulatory totals shown in the report are for the current options only; historical exposures are not reconstructed in Supabase.
- **What-if simulator:** the incident dashboard supports canceling one affected service or changing the disruption duration. It runs deterministic impact and plan generation on an in-memory copy and reads existing outcome history; it does not reserve seats, call an LLM, or write any DB rows. It intentionally does not write an `agent_log` row: logging would violate the strict zero-write dry-run guarantee. The result is a projection, not an approval or execution.
- **Crew duty monitor:** the roster view estimates used and remaining duty time from each duty start and configured limit, flags remaining duty below two hours and future assignments whose scheduled arrival exceeds the duty end. It is not a certified legality calculation and does not model rest, time-zone or jurisdiction-specific regulations. SQLite demo roster start times are inferred from synthetic data; roles may be unknown.
- **Shift handover:** the crew view generates a copyable summary of active incidents, pending approvals, recent stored decisions, duty warnings, and open work orders. Handover uses a deterministic template; free-form LLM handovers are disabled until grounded validation is available. Review it before operational use.

Python handles operational calculations. TinyASR uses a Rust WebAssembly build in the browser. There is no PyO3 dependency.

### Additional synthetic demo data

The optional `scripts/add_demo_data.sql` adds 30 flights/trains, 600 synthetic passengers and bookings, and 30 crew members with assignments to an existing seeded Supabase demo project. Its `DEMO7-` identifiers distinguish this batch, and inserts do not overwrite existing rows. Run it only on an isolated demo project after the normal seed and migrations; do not run it against real passenger data. Executing plans can subsequently change these records. The dashboard's scheduled-services table pages through the loaded network rather than showing only six rows; passenger notifications and incident activity still appear only after their respective workflows run. This batch is Supabase-specific and does not modify SQLite seed data.

### Structured LLM agent increment and limitations

Detector, impact and planner in `app/agents.py` each receive an allowlisted deterministic evidence slice, request JSON via the existing budgeted `get_llm()` wrapper, and validate with Pydantic and role-specific checks before a response may be cached or persisted. Impact numbers and IDs must match tool results exactly; recommendations must pass the existing crew/rules checks. Reasoning is represented by bounded categories, not arbitrary unverifiable prose. Detector passes a validated assessment to impact; impact passes one to planner. Executor remains deterministic and approval remains mandatory. LLM confidence adjustments are advisory and do not change deterministic confidence. The live call limit is 12 attempts per incident, including retries. Set `LLM_MAX_CALLS=0` to disable live calls. Check provider free-tier eligibility: zero-price aliases are accounting assumptions, not a billing guarantee.

This is a **partial** multi-agent increment: tools are called by application code in a fixed sequence, not dynamically selected via native model tool calls. Detector severity remains the existing feed rule rather than a new duration/traffic rule. Communicator, triage, and an LLM supervisor were not converted. In particular there is no validated duty-legal crew assignment. Malformed, ungrounded or unavailable model results fall back to deterministic behavior. Synthetic IDs and operational summaries may be sent to configured providers; never use real passenger data. Live provider, Supabase runtime and real-browser console verification remain outstanding.

## Offline planner profiling

Run `python -m scripts.bench_planner --scale 10 --repeats 5` for 15,000 synthetic bookings. Use `--scale 100` for 150,000. Run separately with `--memory --repeats 1` for Python allocations excluding the input fixture. Compare the result hashes on the same UTC day. The benchmark covers impact and option generation including seat allocation. It excludes database, model and network latency.

## Phase 1 operations and validation

The controller dashboard uses the single verified controller email. The additional API roles use existing Supabase Auth bearer sessions and admin-controlled `app_metadata.syncria_role`. Do not grant permissions through user-editable metadata. These roles have no separate dashboard.

| Role | Allowed API operations |
|---|---|
| observer | Read schedule, weather watches, ROI and metrics |
| maintenance | List work orders and update their status |
| passenger | Read or change only linked bookings through the passenger endpoints |

For optional passenger enrollment set `ENABLE_PASSENGER_ONBOARDING=1` only when the reservation system supplies authoritative, unique lowercase email addresses in `passengers.contact`. The default is off. The synthetic fixtures have no verified contacts. With a confirmed Supabase Auth bearer session, POST `passenger_id` and `booking_id` as JSON to `/api/passenger/onboard`. The backend checks the unique contact, current booking and any previous link before setting `app_metadata.syncria_passenger_id`. Reassignments need administrator review. Keep manual linking for shared contacts.

Authenticated `GET /api/metrics` returns worker-local request totals by route template and status class, cumulative request durations in seconds, and recovery and model counters. Metrics reset on worker restart. Aggregate per instance with an external collector before using these for alerts. Monitor recovery failures, HTTP 5xx responses and budget exhaustion. The request ID appears in response headers and structured server logs.

### Disposable integration test

Use a non-administrator account with the project virtual environment, PostgreSQL 17 binaries (`initdb`, `pg_ctl` and their libraries), and PostgREST 12 on PATH. Run `python scripts/validate_phase1.py` from the repository root. The harness builds a temporary loopback-only cluster in `.venv`, applies the SQL files and synthetic seed, and stops its processes on exit. It uses synthetic Auth identities and disables external models. Never expose the test PostgREST instance outside loopback. The harness deliberately exits one child process after the execution commit, resumes with a fresh worker, interrupts the first ten notifications and checks idempotent recovery. It tests passenger and staff permissions, duplicate rebooking, competing decisions and concurrent workflows. These timings describe local API tests, not production capacity.

The separate live pre-demo command uses real provider keys and a running server. Use a trusted backend URL only. The live checks make synthetic model requests and sign the test controller out. They do not approve plans.

## Phase 2 recovery intelligence

Open **Planning rules** before creating an incident. Saved proposals keep their original constraints. The what-if simulator uses the displayed rules, reloads inventory and compares the results with the saved proposal for each letter. Simulations have no reservation or execution side effects.

- **A** holds services until the end of the incident window.
- **B** evaluates a bounded set of cancellations based on crew coverage, earliest departure, half the affected services and full cancellation. Controller feedback containing a service ID can narrow the search. It compares same-mode preference with earliest arrival and protects onward connections first.
- **C** stages storm departures via RW-35L or uses the simulated signal bypass. For vehicle or crew incidents, or when the corridor is unavailable, it evaluates full transfer. Limited inventory can produce equivalent options.

The planner considers direct air and rail services between matching hubs and checks existing onward links. It does not construct new multi-leg tickets. The default wait limit is 24 hours. Connections and mode changes each require 30 minutes by default. Inventory is allocated in passenger priority order with booking ID as a deterministic tie-breaker. A known duty end or duty start plus limit is binding. Synthetic delay tolerance is advisory unless strict crew coverage is enabled. Strict coverage also rejects missing assignments. Local crew qualifications and rest rules require separate operator validation.

Use `event.constraints` on incident creation or `constraints` on the what-if endpoint. Supported fields are `objective` (balanced, cost or speed), `budget_usd`, `min_connection_min`, `mode_change_min`, `max_wait_hours`, `allow_cross_mode`, `protect_connections`, `strict_crew` and `alternate_available`. The simulator supports `cancel`, `delay` and `constraints` actions, `seats` and `crew_hours` maps keyed by service ID, and an `unavailable` service list.

### Illustrative USD estimates

Canceled bookings accrue 10% of fare when rebooked or the full fare when unassigned. Replacement processing costs $25, mode changes $20, connection support $75 per at-risk link and passenger delay $15 per hour. Delayed aircraft cost $180 per hour and trains $60. Alternate routing adds $350 per aircraft or $150 per train. Components round to whole dollars. Regulatory exposure is displayed separately. Replace these assumptions with operator data before financial use.

The planner sorts by eligibility, crew safety, unassigned count and objective score. Points include estimated cost, weighted passenger-hours multiplied by 20 for balanced, 60 for speed or zero for cost, plus 150 per at-risk link, 500 per unassigned booking and 250 per unassigned medic or gold booking. Confidence breaks ties. The confidence index starts at 98 with visible penalties for crew, missing coverage, seat shortages, connections, delay, tight inventory and constraints. Historical seating outcomes provide a limited adjustment. The index has no validated probability interpretation.

Run `python -m pytest -q`, `node tests/test_recovery_ui.cjs`, `node tests/test_schedule_ui.cjs` and `npm run build`. The disposable PostgreSQL harness in `scripts/validate_phase1.py` also verifies a concurrent seat change rolls back and actual assignments match the approved manifest.

## Phase 3 agent orchestration

LangGraph runs detection, impact analysis and planning, then pauses for explicit controller approval. The planning step calls the memory agent and estimates maintenance time. The controller brief separates the ranked proposal from any validated model advice and shows cost, delay, connection risk, confidence, and the proposed maintenance response. Operational agents use deterministic tools. A model cannot approve or execute a plan.

After approval, the execution agent verifies the decision version. The transaction records booking changes, a work order where applicable and a replayable execution result. The same transaction persists the estimated inspection window. PostgreSQL requires a matching asset in the asset registry. Crew absence goes to crew scheduling. No maintenance work order is needed for staffing alone.

The simulated dispatch window starts at execution. It uses the greater of the incident duration and the inspection minimum, then adds a verification allowance. The minimum and allowance in minutes are 30 and 15 for weather, 60 and 30 for signals, and 120 and 45 for engine faults. These are illustrative planning assumptions. Qualified personnel determine actual repair and clearance. Replanning preserves the original order and maintenance progress.

The notification agent prepares one initial in-app message per affected passenger per plan version. English, Hindi, Tamil and Spanish are supported. Authenticated passengers can choose from current offers for their own booking. The store rechecks inventory before recording the change and localized confirmation. A restart after execution resumes notification from the committed result.

### Optional Graphify memory

Local incident outcomes work without additional configuration. To enable remote memory in the backend, set these variables locally and restart the server.

| Variable | Value |
|---|---|
| `GRAPHIFY_MCP_URL` | Trusted HTTPS Graphify streamable HTTP endpoint exposing `remember` and `recall` |
| `GRAPHIFY_MCP_TOKEN` | Server-side bearer credential for that endpoint |
| `GRAPHIFY_REPOSITORY` | Repository identifier such as owner/name |

A Codex connector session does not automatically configure the running API. Each remote operation has a five-second timeout. Writes are best effort for executions with displaced bookings. A record contains the disruption type, option letter, seating result and a stable opaque reference derived from incident ID and plan version. Replays reuse the same session identifier. The controller sees only recognized, deduplicated markers returned in recall facts. Graphify summaries remain advisory. Local outcomes alone adjust confidence to avoid counting evidence twice. A responding server may still require workspace review before a note becomes visible.

Run `python -m pytest -q` for the offline suite including an in-process MCP server. The PostgreSQL validation harness checks the maintenance result across a simulated worker crash. Run `node tests/test_recovery_ui.cjs` for controller brief rendering and approval gating.

## Phase 4 voice, crowd monitoring and health alarms

### Local setup

After installing the Python requirements, run the following commands from the repository root.

```sh
python scripts/install_perception.py
npm run build
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The installer verifies SHA-256 hashes against `scripts/perception.json`. The downloaded models and runtimes live in the ignored `.cache/perception` directory. Install before starting FastAPI. Static hosting requires this step **before** building on the host, or publishing the locally built `dist` directory with its `perception` assets. A build without the assets can still serve typed booking assistance. Use HTTPS on phones and other remote devices. Localhost works for browser testing. No additional model API keys are needed.

### Passenger voice

Under **Passenger view**, select a traveler, then copy the private booking link for that verified traveler. The controller needs a configured `PASSENGER_SIGNING_KEY`. The link carries a signed, booking-scoped bearer token in the fragment. The mobile page removes the fragment on open. Treat the original link as sensitive until it expires in 15 minutes. Ending the kiosk session clears the display and local interaction state. The original link remains valid until expiration. Use an isolated browser profile for a shared kiosk. The passenger page resets after two minutes without input.

Choose English, Hindi, Tamil or Spanish. Tap Speak, ask about the journey and stop recording within 12 seconds. Check the transcript before submitting it. Ask to change the flight or train, then say or type an option number, or tap a service. Review the departure and explicitly confirm the change. Speech commands alone never commit a booking. Times in the offer list are UTC. This is a mobile web and kiosk flow. It does not accept telephone calls.

[TinyASR](https://github.com/dkaraush/tinyasr/tree/c2e03f26442ab2e4b9e14c3919a85eede2f86d84) runs locally in a dedicated WebAssembly worker with the selected language model and Silero VAD. The browser downloads about 32 to 39 MB for the selected model. Only submitted question text and booking scope go to the application. Read-aloud uses the browser speech service, whose available voices and network use depend on the device. Keep typed input available. Initial synthetic eSpeak clips produced poor recognition in Hindi, Tamil and Spanish. Short human recordings passed. Verify accuracy with representative accents, noise and devices before operational use.

### Camera monitoring

Open **Camera** in the dashboard, choose the entire frame or center lane and set a people threshold. Start the camera after confirming permission to monitor the area. [MediaPipe Tasks Vision](https://ai.google.dev/edge/mediapipe/solutions/vision/object_detector/web_js) with EfficientDet Lite0 detects people locally. It samples approximately every 800 ms plus inference time and counts boxes whose centers lie inside the zone. The displayed estimate is the median of up to five samples. After three samples, Busy begins at 75% of the chosen threshold and High begins at 100%. Stop, close the panel or leave the view to release the camera.

The estimate is an occupancy indicator. It cannot determine physical density, queue wait times, identities or safe occupancy. Occlusion and camera placement can cause errors. Frames are neither saved nor uploaded by this application. Operators must verify the scene. The estimate never triggers automated changes.

### Asset health

Authenticated controllers can use the dashboard or POST JSON to `/api/asset-health`. The example below uses a stable upstream event identifier.

```json
{"event_id":"sensor-42","asset_id":"AK-204","alarm":"engine_temperature","severity":"critical"}
```

Engine alarms use a scheduled flight ID. Rail alarms use a scheduled signal asset such as `S-12`. Supabase requires a registered maintenance asset. Reusing an event ID returns the original incident. Conflicting payloads return HTTP 409. A new incident uses the first matching scheduled departure as the simulated window start. The operational planning hours below are illustrative. Phase 3 inspection minimums and verification allowances still apply to work orders.

| Alarm | Warning hours | Critical hours |
|---|---:|---:|
| engine_vibration | 2 | 4 |
| engine_temperature | 3 | 5 |
| signal_loss | 1 | 3 |
| track_circuit | 2 | 4 |

The system automatically proposes a team, symptom, priority and estimate. Only controller approval dispatches the order and executes the recovery plan. No external equipment feed is connected by default.

### Verification

Run `python -m pytest -q`, `node tests/test_perception.cjs`, `node tests/test_recovery_ui.cjs`, and `node tests/test_schedule_ui.cjs`. The PostgreSQL harness also covers conflicting approvals of a signal alarm. The optional browser checks use installed Chrome and the Python Playwright package. Place a short WAV of “Where is my flight?” at `.venv/question.wav` and [OpenCV basketball1.png](https://github.com/opencv/opencv/blob/4.x/samples/data/basketball1.png) at `.venv/people.png`. Then run the following after building.

```sh
python scripts/fleurs_samples.py
python scripts/verify_perception.py .venv/question.wav .venv/people.png
python -m scripts.verify_kiosk .venv/question.wav
```

The fixture helper retrieves short development clips and reference text from [Google FLEURS](https://huggingface.co/datasets/google/fleurs) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Samples stay in the ignored virtual environment. The test compares normalized character sequences on one sample per language. It does not measure word error rate across a population. Browser verification uses a loopback server, synthetic data and virtual media devices.
