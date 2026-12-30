# Local QA and PR #2 follow-up

## Local security, performance and accessibility

The QA runner reads the controller credentials from the existing `.env` and uses a disposable SQLite database. It runs on loopback and leaves provider credentials out of the server process. The browser run uses headless Edge and blocks off-origin requests.

| Area | Verified |
| --- | --- |
| Security | Protected schedule denied with HTTP 401, cross-origin cookie mutation denied with HTTP 403, untrusted CORS origin denied, session cookie flags, logout revocation, and security and cache headers on authorization errors |
| API timing | Schedule p95 90.0 ms, crew p95 269.8 ms, and storm planning p95 270.5 ms. All 92 requests succeeded |
| Browser timing | Login LCP 40–320 ms and CLS 0 across 375, 768, and 1440 px viewport widths |
| Accessibility | Keyboard plan selection, retained focus, visible focus outline, crew navigation, and page width at all three viewport sizes |
| Dependencies | Installed Python requirements are consistent according to `pip check` |

The API read checks used four concurrent workers. The storm planning check used one worker and disabled live integrations. Login timings are lab measurements. Production load, INP, advisory scanning, screen-reader behavior, and full WCAG conformance remain unverified.

Run with `python qa-audit/scripts/run_local_quality.py` using the local virtual environment, Playwright and Edge. The measurements are in [local-quality.json](retest-evidence/local-quality.json).

## Graphify PR #2 findings

| Finding | Resolution |
| --- | --- |
| The local token cache evicts live sessions at capacity | Expired entries are reclaimed. When capacity remains full, new logins receive HTTP 503 and existing sessions keep their original lifetime. |
| A missing crew assignment reference crashes schedule load | Stale service or crew references are skipped and valid assignments remain available. |
| Rust allocation can skip a service for later bookings | Only exhausted seats advance the shared cursor. Timing and transfer checks remain booking-specific. The current Python adapter already partitions its cursors by route, departure and mode. |
| Inbound connection metrics omit arrival delay | Python and Rust both include the arriving service's delay in the transfer calculation. |
| Two rejections can leave the controller stuck without a crew-safe option | The cards remain visible and approval stays disabled. The controller can request a fresh plan version through the approval gate. |
| An ungrouped multi-leg booking enters the grouped itinerary branch | PostgreSQL records an unassigned cancellation for the low-level case. Current reviewed manifests still roll back on a mismatch. SQLite avoids an unreviewed direct substitution. |
| A middle-leg rebooking records different replacement IDs | The booking keeps the itinerary's first segment as its primary service. The replacement field and execution record now both identify the replacement segment. |
| Re-running the additive demo seed keeps stale times | Scheduled synthetic services and their associated duty starts refresh. Existing capacity and canceled services are preserved. |

The SQL checks use disposable PostgreSQL. The same function update still needs to be applied separately to any shared database when deployment work resumes.
