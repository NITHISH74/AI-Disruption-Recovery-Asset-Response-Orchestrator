# Syncria release runbook

**Release decision — hold real traffic.** Use a separate staging project with representative synthetic records. The connected project is a demo. Do not promote its seed data, credentials, passenger links or historical estimates.

## 1. Prepare the environment

Use the [server template](production.env.example) with the platform's secret manager. Serve the browser and API together behind one HTTPS origin. The image listens on port 8000. Use one Uvicorn worker per container for initial validation. Set the proxy to preserve streaming responses, disable buffering on the incident stream and allow graceful shutdown. Redact URL queries, authorization, cookies, request bodies and passenger data in access and error logs. Limit login, onboarding, rebooking and incident submission rates at the ingress.

- Keep the local development file separate. Production startup rejects SQLite, a local controller password, demo dates, automatic reseeding, legacy execution, disabled authentication, non-secure cookies and wildcard or insecure origins. Leave ALLOWED_ORIGINS empty for same-origin use.
- Use the same Supabase project for Auth, REST and DATABASE_URL. Use a direct or session-mode PostgreSQL connection. Checkpoint setup uses a session search path. Allow for the checkpoint connection, the guard pool and concurrent transactions when sizing the database. Configure trusted certificates and verify the TLS path with the deployment provider.
- Provision a verified controller in Auth. Set CONTROLLER_EMAIL to that identity. Keep the controller password in Auth only. Enable leaked-password protection where supported and require MFA for administrators. Decide whether to require application-level MFA before approval. The current application verifies the controller email and active Supabase session but does not enforce MFA.
- Set a high-entropy PASSENGER_SIGNING_KEY in the secret manager. Rotation invalidates outstanding passenger links. Link issuance requires a trusted identity check by the operator. If using account onboarding, first import normalized unique contacts from the reservation system and enable ENABLE_PASSENGER_ONBOARDING. No contact import is required for controller-issued booking links.
- Provider keys are optional for deterministic operation. Preserve the requested Gemini 3.8 Flash, Gemini 2.5 Flash, OpenRouter Free and Groq fallback order. Measure provider latency and check quotas before rollout. OpenRouter stays restricted to its free route. Verify account billing independently. Keep Graphify disabled until its separate credentials and data-sharing policy are approved.
- Enable forecast polling on a single designated instance if needed. Current metrics, rate controls for provider retries and background loops are process-local. Use shared monitoring and edge throttling before scaling out.

## 2. Prepare data and database

1. Take a backup and rehearse restoration. On a fresh isolated Supabase project, review and apply schema.sql, phase3.sql, phase4.sql, phase6.sql and phase61.sql in that order from the repository root. For an existing project review a schema diff first. Do not replay historical migrations against a populated database. Never include seed.sql or scripts/add_demo_data.sql in a production release.
2. Confirm service-side REST access and restricted client roles. Grant the application role only the permissions needed for its tables, procedures, session checks and checkpoint schema. On first startup the backend creates or upgrades the syncria_checkpoints schema. For a new installation, start one isolated instance with ingress closed before running the live gate. Verify it can create, read and retire checkpoints.
3. Review [indexes.sql](indexes.sql). Execute it as individual statements with autocommit outside a transaction. Check for equivalent existing indexes, available space and invalid indexes after interruption. It covers 15 missing foreign-key indexes identified on the demo project and two common lookup paths. No live changes have been applied.
4. Import current asset, crew, service, passenger and booking records. Reconcile inventory, passenger ownership and timetable changes with the authoritative operator systems. The app writes to its own database. External reservation, dispatch and telemetry systems require explicit integration and reconciliation.
5. Replace illustrative USD rates, alternate corridors, repair estimates and crew assumptions with operator-approved rules. Confirm aircraft and rail routing constraints and unknown-roster handling. Test actual communication channels. Current traveler updates are in-app.

## 3. Build and verify

Run from the repository root with Python 3.12, Node and a clean virtual environment. Use isolated test credentials.

```sh
python -m pip install --require-hashes -r requirements.lock
python -m pip check
python scripts/install_perception.py
npm run build
python -m pip install pytest playwright
python -m pytest -q
node tests/test_schedule_ui.cjs
node tests/test_recovery_ui.cjs
node tests/test_perception.cjs
python scripts/validate_phase1.py
docker build --pull -t syncria:staging .
```

The PostgreSQL harness requires a writable .venv folder, local PostgreSQL utilities and PostgREST. It creates a separate cluster, simulates a crash and uses fixture Auth identities. See the [browser tests](../README.md#phase-4-voice-crowd-monitoring-and-health-alarms) for local Chrome and speech assets. The container build downloads checksum-pinned models. Keep the resulting image private, scan it, record its immutable digest and retain the previous digest.

Run the following inside the staged image with the intended secrets injected. Do not place credential values in shell history.

```sh
python scripts/check_release.py --live
```

The command returns 0 on success, 1 for a blocker and 2 for a configuration-only pass without live checks. It does not log in, write to the database or call models. It checks production configuration, model integrity, database objects, controller identity, RLS, execution permissions, upcoming inventory, schedule validity, optional contacts and a REST sample. It cannot verify operational correctness or regulatory approval.

## 4. Acceptance and rollout

- Check /api/health for process liveness and /health for database and checkpointer readiness. Block traffic on HTTP 503. Confirm the HTTP-only secure session survives page reload, logout revokes it, unauthenticated access fails and observer, maintenance and passenger access stays within scope. Use real staging Auth accounts for this step.
- Send a synthetic health alarm against a future staging service. Repeat its event ID and confirm a single incident. Review costs and crew status, reject a plan, approve the new version and check a single execution. Change inventory during another review and verify rollback. Verify restart recovery, one initial notification per affected traveler, rebooking confirmation, maintenance progress and the audit trail.
- Verify HTTPS camera and microphone permissions, four languages, typical noise and accents, crowd calibration and accessibility on target devices. Camera counts remain advisory. Review privacy notices, data retention, processors and consent before using traveler data.
- Agree latency, throughput and error thresholds. Load test a realistic mix of planning, streaming, ticket changes and monitoring. The synthetic planner benchmark excludes database and network latency. Monitor 5xx responses, failed recovery, expired approvals, stale inventory conflicts, provider timeouts, budget exhaustion, checkpoint growth and notification lag. The authenticated /api/metrics endpoint is per worker.
- Open traffic gradually only after all checks pass and the operations owner signs off. Keep the controller approval gate enabled.

## 5. Rollback

Stop new incident intake and approvals, drain in-flight requests, and capture pending incident IDs and execution versions. Route traffic to the last compatible image. Preserve the database, notification history and idempotency records. Check /health and reconcile committed changes with the operator before reopening. Do not replay a completed plan or revert live seat assignments by restoring a stale snapshot. For database corruption, restore to an isolated project and reconcile separately with the operations owner.
