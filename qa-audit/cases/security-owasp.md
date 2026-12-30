# Test Cases: Security (OWASP Top 10:2025), AI/Agents, Resilience & Performance

Note: Non-destructive checks only. Automated CLI scans (`pip-audit`, secret scan, load tests) are pending shell access + user approval. This audit is not a formal penetration test.

Case ID | Category / Feature | Steps | Expected | Actual | Status | Evidence
---|---|---|---|---|---|---
SEC-01 | A01 Access Control | Unauth requests to all protected routes + cross-booking `pax.*` IDOR + CSRF `Sec-Fetch-Site: cross-site` | Denied (401/403) | | NOT TESTED |
SEC-02 | A02 Misconfiguration | Check response headers on `/`, `/api/health`, `/health` (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control`, `CSP`) | Present and safe; note `CSP` only set in `APP_ENV=production` | | NOT TESTED |
SEC-03 | A03 Supply Chain | Audit `requirements.txt` / `requirements.lock` / `package.json` for Critical/High advisories | No unresolved Critical/High CVEs (requires shell) | | NOT TESTED |
SEC-04 | A04 Cryptography | Verify `SECURE_COOKIES`, HMAC-SHA256 `pax.*` tokens, `PASSENGER_SIGNING_KEY >= 32 bytes`, constant-time comparisons (`secrets.compare_digest`) | Properly enforced; prod rejects weak keys | | NOT TESTED |
SEC-05 | A05 Injection | SQL/XSS-like strings in incident `asset_id`, feedback, voice question, login email | Escaped in UI (`textContent`/safe rendering), parameterized SQL, no script execution | | NOT TESTED |
SEC-06 | A06 Insecure Design | Enforce two-rejection rule, no auto-execution without approval, plan_version conflict, what-if zero side effects | Business invariants cannot be bypassed | | NOT TESTED |
SEC-07 | A07 Authentication | Brute-force / rate limit check, session expiry, token eviction cap (1,024), logout invalidation | Document whether rate limiting exists on `/api/login` (static review: none seen in `app/main.py`) | | NOT TESTED |
SEC-08 | A08 Integrity | Twilio HMAC-SHA1 verification, receipt bearer token >=32 chars, Pydantic `extra='forbid'` on LLM agent outputs | Unsigned/tampered payloads rejected | | NOT TESTED |
SEC-09 | A09 Logging & Alerting | Verify structured JSON request logs, `X-Request-ID`, no passwords/tokens/PII in logs or `/health` | Redacted; prod `/health` omits provider map | | NOT TESTED |
SEC-10 | A10 Exceptional Conditions | Trigger 400/404/409/422/500 paths; check no stack traces leaked | Clean JSON `detail`, fails closed | | NOT TESTED |
SEC-11 | Secrets scan | Scan repo, git history, and static JS bundle for committed keys/tokens | Zero real secrets found (requires shell) | | NOT TESTED |
AI-01 | F07/F08/LLM | Run incident with LLM disabled (`template_only`) or failing provider | Clean deterministic fallback; zero hallucinated numbers | | NOT TESTED |
AI-02 | F18 Prompt Injection | Send prompt-injection text to `POST /api/incidents/{id}/voice` | Template/intent router ignores override instructions; no cross-booking data leak | | NOT TESTED |
AI-03 | F08 Budget & Cache | Confirm `LLM_MAX_CALLS <= 12`, `LLM_MAX_TOKENS <= 25000`, circuit breaker, no runaway spend | Bounded (requires live test/pytest) | | NOT TESTED |
RES-01 | F29 Restart Recovery | Kill/restart server with pending incident in SQLite/checkpoint DB | `recover_pending` recovers/expires safely with no data loss (requires shell) | | NOT TESTED |
RES-02 | F29 Existing Suites | Run `pytest -q`, `node tests/test_recovery_ui.cjs`, `test_schedule_ui.cjs`, `test_perception.cjs` | All pass (requires shell) | | NOT TESTED |
PERF-01 | Performance | Measure LCP (<=2.5s), CLS (<=0.1), blocking time/INP proxy, API p95 reads (<=500ms) / writes (<=1s) | Within `setup.md` thresholds | | NOT TESTED |
A11Y-01 | Accessibility | WCAG 2.2 AA check (labels, contrast >=4.5:1, keyboard nav, focus rings, target sizes >=24x24) | Pass on login, dashboard, and journey views | | NOT TESTED |
