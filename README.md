# Syncria AI

**A transport control room for disruption recovery and asset response.**

When a runway closes, which passengers will miss connections? Can a train absorb the overflow? Which plan keeps crews within their duty limits? Syncria compares recovery options, shows the trade-offs and waits for a controller to approve a plan before changing bookings.

[Run locally](#run-locally) · [Try the demo](#try-the-demo) · [Explore the architecture](#how-the-agents-work) · [Configure integrations](#optional-integrations) · [Run tests](#testing-and-performance)

| Local demo | Recovery workflow | Passenger languages | License |
|---|---|---|---|
| SQLite with synthetic data | LangGraph with human approval | English · Hindi · Tamil · Spanish | [Apache 2.0](LICENSE) |

> [!NOTE]
> **Demo-ready. Production deployment is on hold.** The local workflow runs without cloud accounts or AI keys after installation. Live transport, ticketing, messaging and field validation have separate prerequisites. See [What has been verified](#what-has-been-verified).

## What you can do

| In the control room | What Syncria does |
|---|---|
| **Detect disruptions** | Simulate storms, engine faults, rail signal failures and crew absences. Receive authenticated flight, rail and equipment reports. Forecast watches are advisory. |
| **Trace the impact** | Identify affected services, bookings, missed connections, crew-duty risks and passengers who need priority assistance. |
| **Compare recovery plans** | Review cost breakdowns, delay, seat coverage, confidence, operational constraints and reasons a plan is blocked. Try changes in a read-only what-if simulation. |
| **Recover journeys** | Allocate seats in priority order, search flight, rail and bus connections, protect unaffected segments and recheck inventory at execution. |
| **Coordinate repairs** | Estimate inspection and clearance windows, dispatch applicable work orders, track progress and replan when repairs finish early. |
| **Keep travelers informed** | Publish multilingual in-app notices, answer booking-specific questions and offer eligible exchanges with explicit passenger confirmation. |
| **Review operations** | Inspect the incident timeline, decisions, crew warnings, handover summaries, delivery counts and estimated savings. Financial estimates are planning aids. |

## Run locally

Use **Python 3.12**, Git and a modern browser. Run commands from the repository root. The default demo uses one FastAPI process to serve the dashboard, passenger pages and API. Node.js, Rust, Supabase and model keys are optional.

### 1. Get the project

Skip this step if you already have the repository open.

```sh
git clone https://github.com/NITHISH74/AI-Disruption-Recovery-Asset-Response-Orchestrator.git
cd AI-Disruption-Recovery-Asset-Response-Orchestrator
```

### 2. Install dependencies

Choose the instructions for your system. The commands use the virtual environment directly, so activation is optional.

**Windows · PowerShell**

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

**macOS or Linux**

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"
```

The last command prints a random passenger signing key. Save it for the next step. For a pinned installation, use `requirements.lock` in place of `requirements.txt`.

### 3. Configure the demo

Open `.env` in the repository root. Set the following values, replacing the email, password and signing key. Use a unique local password. SQLite sign-in works directly with these credentials.

```dotenv
APP_ENV=development
DB_BACKEND=sqlite
CHECKPOINTER=sqlite
SYNCRIA_DB=syncria.db

CONTROLLER_EMAIL=you@example.com
CONTROLLER_PASSWORD=replace-with-your-own-password
PASSENGER_SIGNING_KEY=paste-the-generated-key-here
REQUIRE_CONTROLLER_LOGIN=1
SECURE_COOKIES=0

ENABLE_LEGACY_FLOW=0
APPROVAL_TIMEOUT_SECONDS=1800
ENABLE_WEATHER=0
ENABLE_FORECAST=0
```

> [!IMPORTANT]
> The setup commands preserve any existing `.env`. For a fully isolated demo, use a fresh checkout and leave optional provider, Graphify, ticketing, messaging and operator-rule settings blank. Selecting SQLite alone does not disable external integrations. Keep secrets out of Git and frontend code.

### 4. Start the application

**Windows · PowerShell**

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS or Linux**

```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

| Open | What to expect |
|---|---|
| [Dashboard](http://127.0.0.1:8000/) | Sign in with the controller email and password from `.env`. |
| [Health check](http://127.0.0.1:8000/health) | `db.backend` is `sqlite` and `db.status` is `reachable`. With no model keys, `llm.status` is `template_only`. |
| [Interactive API reference](http://127.0.0.1:8000/docs) | Explore request schemas and endpoints in development mode. |

Keep the terminal open. Press **Ctrl+C** to stop. Repeat the start command after editing `.env`.

## Try the demo

A fresh SQLite database starts with **40 flights, 20 trains, 1,100 synthetic passengers and 1,500 bookings**. The seeded network covers Bengaluru, Delhi and Mumbai. Bus routes require additional inventory.

1. **Create an incident.** Select **Storm** in the Chaos console. Watch **Agent activity** as Syncria identifies affected services.
2. **Inspect the impact.** Check missed connections, priority passengers and crew warnings.
3. **Compare options.** Look at total cost, passenger-hours, available seats and confidence. Open the plan details to see blockers and proposed assignments.
4. **Exercise the approval gate.** Approve an eligible Option B to demonstrate rebooking, or reject a proposal with feedback to generate another version.
5. **Verify execution.** Check the updated schedule, applicable work orders, decision history and multilingual notices. In **Passenger view**, choose a traveler with an available alternative and confirm an exchange.

**Repeat with fresh data.** Approval changes local inventory. Stop the server, set `SYNCRIA_DB=syncria-rehearsal-2.db` to a new filename and restart. Syncria creates a separate database and checkpoint file. Switch back to the original filename to revisit the earlier run.

For a timed presentation, see the [five-minute demo runbook](DEMO.md).

## How the agents work

Syncria has **eight cooperating roles** and **six LangGraph nodes**. The conductor manages the workflow. Memory and triage contribute during planning and execution. The controller owns the approval decision.

```mermaid
flowchart TD
    Input["Dashboard · telemetry · asset alarms"] --> Detect["1 · Detect"]
    Detect --> Impact["2 · Assess impact"]
    Impact --> Plan["3 · Generate and score plans"]
    Memory["Memory · comparable outcomes"] --> Plan
    Triage["Triage · inspection and clearance"] --> Plan
    Plan --> Gate{"4 · Controller approval"}
    Gate -->|Reject with feedback| Plan
    Gate -->|Timeout| Review["Expired · fresh review required"]
    Gate -->|Approve current version| Execute["5 · Recheck inventory and execute"]
    Execute -->|Success| Notify["6 · Publish passenger updates"]
    Execute -->|Ticketing conflict| Manual["Manual reconciliation"]
    Notify --> Memory
    Notify --> Channels["In-app · configured email, SMS and push"]
```

| Role | Responsibility | Main implementation |
|---|---|---|
| **Conductor** | Maintains incident state, checkpoints, approval interrupts and replanning. | [graph.py](app/graph.py) · [main.py](app/main.py) |
| **Detector** | Interprets incoming reports and identifies the service, asset and disruption window. | [telemetry.py](app/telemetry.py) · [health_events.py](app/health_events.py) |
| **Impact analyst** | Computes the affected network, passengers, onward connections and crew margins. | [engine.py](app/engine.py) |
| **Planner** | Generates candidate plans, allocates seats and compares feasible outcomes. | [recovery.py](app/recovery.py) · [itineraries.py](app/itineraries.py) |
| **Triage** | Selects a response team and estimates inspection, repair and clearance time. | [operations.py](app/operations.py) |
| **Executor** | Checks the approval version, coordinates ticketing and commits booking and inventory changes. | [integrations.py](app/integrations.py) · [store.py](app/store.py) |
| **Communicator** | Builds localized notices and manages passenger offers and outbound delivery. | [notifications.py](app/notifications.py) · [delivery.py](app/delivery.py) |
| **Memory** | Recalls comparable outcomes before planning and records the result after execution. | [incident_memory.py](app/incident_memory.py) |

### How the planner chooses a recommendation

| Option | Typical strategy | Main trade-off |
|---|---|---|
| **A · Delay** | Retain bookings and wait for recovery. | Less rebooking, potentially longer waits and missed connections. |
| **B · Cancel and rebook** | Compare cancellation combinations and move affected passengers to available services. | Earlier recovery may consume scarce seats and increase cost. |
| **C · Alternate route** | Use an eligible alternate corridor or compare replacement services. | Feasibility depends on the disruption, crew and transfer rules. |

The planner checks capacity, transfer times, crew coverage, budgets and connection protection. It prioritizes passengers using service tier, connection urgency and assistance needs. It searches direct journeys first, then paths with one or two transfers. A later disruption can replace a single segment while retaining the rest of a journey.

**Confidence** is a rule-based planning score. Delays, unassigned passengers, missed connections and uncertain crew coverage can lower it. Comparable outcomes can adjust it. It is not a calibrated probability of success.

**AI assistance** is optional. The detector, impact analyst and planner use structured outputs validated with Pydantic in [agents.py](app/agents.py). The deterministic engine supplies the operational facts and eligibility checks. A model can explain a trade-off or advise on a plan. Only a controller can authorize execution. The default approval window is 30 minutes.

### Technology map

| Layer | Technology and design |
|---|---|
| Browser | HTML, custom CSS and JavaScript in [static/](static/). Server-sent events stream incident activity. |
| API and orchestration | Python, FastAPI, Uvicorn, Pydantic and LangGraph. The approval interrupt persists across requests. |
| Recovery calculations | Python with optional Rust kernels through PyO3 for impact scans, route indexing, seat allocation, candidate metrics and passenger priority. |
| Persistence | SQLite for a local demo or Supabase PostgreSQL for shared data. LangGraph uses the matching checkpoint backend. |
| Operational controls | Versioned plans, booking-scoped access, audit logs, request IDs, authenticated `/api/metrics` and recovery of pending notifications. |
| External systems | HTTPS telemetry and ticket gateways, Graphify MCP, SMTP, Twilio and a configurable push gateway. |

## Optional integrations

The following commands use `python` from the virtual environment. On Windows substitute `.\.venv\Scripts\python.exe`, or use `.venv/bin/python` on macOS and Linux.

### Browser voice and crowd detection

Download the pinned models and runtimes **before starting or restarting FastAPI**.

```sh
python scripts/install_perception.py
```

The installer verifies checksums and stores assets in `.cache/perception/`. Use localhost or HTTPS and grant browser permissions only when needed.

- **Passenger voice.** In Passenger view, open a private booking link, select a language and speak or type a question. [TinyASR](https://github.com/dkaraush/tinyasr) transcribes audio in a WebAssembly worker. Review the transcript before submitting. Read-aloud voices depend on the device. Booking changes require confirmation.
- **Camera.** MediaPipe and EfficientDet Lite0 count people inside a selected zone. The display smooths up to five samples. Frames remain in the browser. Set `CROWD_DENSITY_ENABLED=1` to report aggregate readings. A recent high reading can extend a clearance estimate.
- **Field measurements.** Controller endpoints `POST /api/field/voice` and `POST /api/field/crowd` measure word error rate and count error against human references. Camera estimates need site-specific checks before operational use.

Treat passenger links as private credentials. Signed links expire after 15 minutes. Use an isolated browser profile for shared kiosks.

### Language models and memory

| Capability | Settings and behavior |
|---|---|
| Model routing | Configure `GEMINI_API_KEY`, `OPENROUTER_API_KEY` or `GROQ_API_KEY`. The example configuration tries Gemini, then the OpenRouter free router, then Groq. Verify model availability for your account. |
| Cost controls | `LLM_MODEL` and `LLM_FALLBACK` set the order. `LLM_MAX_CALLS` and `LLM_MAX_TOKENS` limit usage. Failed or unavailable model calls can fall back to deterministic output. |
| Graphify | Set `GRAPHIFY_MCP_URL`, `GRAPHIFY_MCP_TOKEN` and `GRAPHIFY_REPOSITORY`. Synchronous recall uses remote outcomes first. Missing configuration or an outage activates the application database fallback. A successful empty recall stays empty. |
| Weather | `ENABLE_WEATHER=1` adds weather context. `ENABLE_FORECAST=1` enables periodic forecast watches. |

### Shared database and access

Use a **separate, empty Supabase demo project** for synthetic data. Keep the SQLite setup for a standalone rehearsal.

1. Apply [schema.sql](schema.sql), [seed.sql](seed.sql), [phase3.sql](phase3.sql), [phase4.sql](phase4.sql), [phase6.sql](phase6.sql), [phase61.sql](phase61.sql), [telephone.sql](deploy/telephone.sql) and [operational.sql](deploy/operational.sql) in order. Skip synthetic seeding on an operational database.
2. Set `DB_BACKEND=supabase` and `CHECKPOINTER=postgres`. Configure `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY` and a direct or session-mode `DATABASE_URL`. Keep privileged credentials on the backend.
3. Use a confirmed Supabase Auth account matching `CONTROLLER_EMAIL`. Keep controller login enabled. Sign in with the account password. Supabase authenticates the shared deployment.
4. Restart FastAPI and check `/health`. Verify schedule dates before creating an incident.

The controller approves plans. Observer and maintenance API roles have narrower permissions. Passenger access is scoped to authorized bookings. Only enable passenger onboarding with verified, unique reservation contacts.

### Transport, ticketing and notifications

See [OPERATIONS.md](OPERATIONS.md) for payloads, environment variables, database prerequisites and live acceptance checks. [`.env.example`](.env.example) lists the configuration keys.

- **Feeds** accept authenticated flight, train and equipment reports, map external IDs and reject stale updates. Inventory snapshots update registered services. [The polling script](scripts/pull_provider.py) expects normalized JSON from a provider or upstream adapter.
- **Ticketing** uses idempotent issue, exchange and void requests. Failed issuance triggers reverse-order compensation. An uncertain result requires reconciliation against the ticket journal.
- **Operator rules** load from `SYNCRIA_RULES_FILE`. Start with [operator_rules.example.yaml](operator_rules.example.yaml) and obtain approved rates, repair windows, transfer constraints, crew limits and corridor permissions. The example intentionally lacks approval.
- **Notifications** publish in-app updates automatically. Configure `SYNCRIA_CHANNELS` for outbound email, SMS and push. Delivery tracking distinguishes submission, delivery, bounce, retry and opt-out. Final status requires provider callbacks.
- **Telephone rebooking** uses signed Twilio callbacks, a short-lived access code and guided speech or keypad input in four languages. Callers review the offer and explicitly confirm.

## Testing and performance

Run from the repository root in an isolated development environment.

```sh
python -m pip install pytest httpx
python -m pytest -q
```

| Check | Command | Prerequisites |
|---|---|---|
| Recovery and integration fixtures | `python -m pytest -q tests/test_operational.py` | Python test environment |
| Dashboard, schedule and perception | `node tests/test_recovery_ui.cjs` · `node tests/test_schedule_ui.cjs` · `node tests/test_perception.cjs` | Node.js |
| Static frontend build | `npm run build` | Node.js and npm. Output goes to `dist/`. |
| Disposable PostgreSQL workflows | `python scripts/validate_phase1.py` | Local `initdb`, `pg_ctl` and `postgrest` on PATH, plus Python `cryptography` |
| Planner benchmark | `python -m scripts.bench_planner --scale 10 --repeats 5` | Synthetic data, no supplier calls |

### Optional Rust acceleration

With a Rust toolchain and native build tools installed, run `python -m pip install ./rust`. Enable individual kernels in `.env` and restart the server.

```dotenv
SYNCRIA_NATIVE_IMPACT=1
SYNCRIA_NATIVE_ROUTES=1
SYNCRIA_NATIVE_SEATS=1
SYNCRIA_NATIVE_OPTIONS=1
SYNCRIA_NATIVE_PRIORITY=1
```

Python remains the default when the extension is unavailable. Compare output hashes, runtime and peak process memory on the same data before enabling acceleration. See the [Rust guide](rust/README.md) for parity tests and benchmark options.

## What has been verified

| Area | Evidence and remaining work |
|---|---|
| Local recovery | SQLite and disposable PostgreSQL tests covered approval, concurrent decisions, inventory rollback, restart recovery and a three-segment journey with a middle-leg replacement. |
| Graphify | The hosted service acknowledged writes. Live recall returned no matching outcomes. Confidence adjustment passed with simulated Graphify responses. Check workspace consolidation and review before relying on live learning. |
| Transport and reservations | Mapping, stale-event handling, inventory updates and ticket compensation were exercised with fixtures. Real supplier contracts and sandbox transactions remain open. |
| Messaging | SMTP authentication succeeded. Signed voice fixtures passed in four languages. End-to-end mail delivery, bounces, SMS, push receipts and a real telephone call remain open. |
| Business rules and field data | Configurable rules and measurement endpoints are available. Operator sign-off and representative station trials remain open. |

Replacement searches cover up to three segments. Self-service supports eligible first-leg exchanges. Multiple simultaneous disruptions on one journey can require manual intervention.

## Troubleshooting

| Symptom | First check |
|---|---|
| Controller login fails | Confirm `DB_BACKEND`, the matching account and the email and password. Restart after changing `.env`. |
| Dashboard shows old incidents or fewer seats | SQLite persists changes. Use a fresh `SYNCRIA_DB` filename for a new rehearsal. |
| No model-generated text | `template_only` is expected without keys. The health check reports configuration and does not call model providers. |
| Voice or camera is unavailable | Install the perception assets, restart FastAPI and check browser permissions. Typed assistance remains available. |
| Approval is blocked | Inspect the plan blockers, service times and inventory. Request fresh review if the plan expired or the timetable changed. |
| Port 8000 is busy | Start Uvicorn with `--port 8001` and open the matching address. |

---

[Demo runbook](DEMO.md) · [Operational integration guide](OPERATIONS.md) · [Environment template](.env.example) · [License](LICENSE)
