# Operational integration and acceptance guide

Phase 5 remains on hold. The adapters use the contracts below. No vendor-specific payload or booking protocol has been certified. Keep all credentials on the server. Test with isolated provider accounts and approved recipients.

## Storage and policy

For an isolated PostgreSQL test database use the schema and phase migrations in scripts/validate_phase1.py, including the revised phase61.sql, deploy/telephone.sql and deploy/operational.sql. Use a privileged backend connection. SQLite creates its own test tables. Ticket receipts contain sensitive booking references. Limit access and establish retention before collecting passenger data.

Use operator_rules.example.yaml as a template for SYNCRIA_RULES_FILE. The example fails validation until an approver is named. Obtain actual rates, revision, eligibility rules, corridor authorizations, inspection and clearance times, transfer minimums and roster limits. The approver field records an assertion. Keep approval evidence and control access to the file separately. Production requires a rules file, SMTP credentials and an HTTPS ticket gateway. A rule change during review invalidates execution. Request a new review. Euro bands are planning estimates only. Jurisdiction, passenger eligibility and exceptions need operator review.

## Memory

Run `python scripts/check_graph_memory.py` with Graphify variables in .env. This creates temporary SQLite incidents and writes an isolated synthetic marker to the configured Graphify repository. Keep its printed verification ID. To retry recall without another write, run `python scripts/check_graph_memory.py VERIFICATION_ID`. Verify both responded logs and a nonzero applied confidence adjustment. A stored note can await consolidation and workspace review. An empty remote response is authoritative. Production outcomes use a separate prefix. Only exact structured markers contribute to planning. A single remote sample can change confidence by up to three points. Local fallback retains the three-sample threshold.

## Providers and tickets

Set SYNCRIA_SERVICE_MAP to a trusted JSON file such as

```json
{"flight":{"external-flight":"AK-204"},"train":{"external-rail":"TR-1201"},"equipment":{"external-signal":"S-12"}}
```

Use the authenticated telemetry routes in README.md or run `python scripts/pull_provider.py flight`, substituting train or equipment as needed. Each poll fetches a JSON array via HTTPS bearer authentication using SYNCRIA_<FEED>_URL and SYNCRIA_<FEED>_API_TOKEN. Configure SYNCRIA_INTAKE_URL as the API origin and distinct feed bearer tokens. Schedule polling externally. Provide a normalization adapter upstream if the vendor schema differs. Poll only recent events with stable unique IDs and timezone-aware timestamps. Supply a single authoritative publisher per service.

Flight and train reports can carry an inventory object with departure, arrival, capacity and available_seats. These snapshots replace inventory on existing scheduled services. They do not create new routes or import passenger manifests. The newest observation per service wins. A newer event prevents approval of the older report. Validate supplier revision ordering, seat holds, sales races and interrupted imports before using real inventory.

SYNCRIA_TICKET_URL must route internal booking and service IDs to operators. Supply SYNCRIA_TICKET_TOKEN. The gateway must accept bearer-authenticated JSON POSTs with Idempotency-Key. Each /issue or /exchange request contains reference, booking_id, service_id, previous_legs and segment_index. Return status confirmed, the same reference, pnr and ticket_id. Repeating a key must return the same result. /void accepts reference and must restore the prior reservation on exchange reversal. Return voided or absent and prevent a delayed issue from succeeding after void. Test ambiguous timeouts and reconciliation with the provider.

An issuance failure triggers compensation in reverse order. Inspect ticket_journal and resolve issuing, reconcile or disputed confirmed records with the operator before a new attempt. Recovery can require manual review after an interruption. This is a compensating transaction with external dependencies. A local rollback alone cannot reverse a vendor ticket. Review throughput before large manifests because issuance is synchronous per segment. Replacement searches cover at most three segments. Simultaneous disruptions on several legs may still require intervention. Self-service covers eligible first-leg swaps.

## Communications

Set SYNCRIA_CHANNELS to email,sms,push for all three. Production includes email automatically. SMTP accepts SYNCRIA_SMTP_HOST, PORT, USER and PASSWORD with the same prefix or SMTP_HOST, SMTP_PORT, SMTP_USERNAME and SMTP_PASSWORD. Set SYNCRIA_EMAIL_FROM to an authorized sender. Port 465 uses implicit TLS and other ports use STARTTLS.

Preload alert_contacts with passenger ID, channel, destination and opted_in=1 for verified recipients. An explicit zero suppresses sending. Email otherwise uses the trusted passenger contact. SMS and push require an explicit opt-in. The worker submits generic localized alerts and retries failures up to three times. Review unknown submissions before resending. A relay timeout after acceptance can cause duplicates. GET /api/incidents/{id}/delivery shows counts. Persist provider opt-outs via the receipt adapter.

Send HTTPS bearer-authenticated POST /api/alerts/receipt using SYNCRIA_RECEIPT_TOKEN of at least 32 characters. Send reference and status delivered, bounced, failed or opted_out. Map the email Message-ID local part or push reference to the receipt. The relay needs a separate provider webhook or bounce processor. Push uses SYNCRIA_PUSH_URL and SYNCRIA_PUSH_TOKEN with reference, target, title and body, and expects an id. Twilio SMS uses TWILIO_ACCOUNT_SID, TWILIO_FROM, TWILIO_AUTH_TOKEN and the public TWILIO_VOICE_BASE_URL for signed status callbacks.

Twilio Voice accepts /api/telephone/start?lang=hi or en, ta, es. The default menu accepts a language number followed by # or a 12-digit access code. Spoken digits, numbered offers and explicit confirmation use a constrained vocabulary. Verify available recognition languages and configured TWILIO_VOICE_EN, HI, TA and ES voice names on the actual account. Test code reuse, rejected signatures, capacity changes, opt-outs, bounces and confirmation with approved test contacts.

## Field measurements

SYNCRIA_ZONES_FILE points to a JSON array of normalized rectangles such as

```json
[{"name":"gate-a","left":0.1,"right":0.9,"top":0.2,"bottom":1,"capacity":40}]
```

The example is uncalibrated. Pair each on-device count with a simultaneous manual count. Controller POST /api/field/crowd takes zone, manual, detected and capacity. POST /api/field/voice takes language, accent, noise_db, reference and transcript. Use consented, nonidentifying test phrases. Text is processed in memory. The database stores counts and cohort metadata. Endpoints return cumulative mean absolute count error by zone and word error rate by language, accent and 10 dB noise band. Agree sample sizes and tolerances before the trial. Validate independent holdout samples and repeat after camera or model changes.
