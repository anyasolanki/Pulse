# Pulse

Know what's happening before everyone else.

**[Open Pulse](https://pulse-attention-radar.vercel.app)** · **[Explore the archived example](https://pulse-attention-radar.vercel.app/?mode=snapshot)**

The public app uses a small hosted collector and Redis. The original Kafka/Flink/ClickHouse stack remains available locally. Both show collection times and missing-history states.

Pulse is a local prototype for detecting emerging internet topics. It collects Hacker News story observations, preserves history, and ranks stories whose recent attention growth has accelerated. A separate opt-in Reddit collector stores public submission-level metrics for a second source; it is not yet mixed into the HN detector or presented as a cross-source match.

## Data path

```text
HN API → Python → Kafka observations ─────────→ ClickHouse raw history
                       ↓                                 ↓
                  Flink SQL                    5/30/60-minute deltas
             event-time minute windows          + original evidence
                       ↓
                Kafka window results → ClickHouse story_windows_v2

Local Pulse calls ─────────────────────────────→ PostgreSQL transactional history

Browser-local watchlist ───────────────────────→ PostgreSQL transactional history

Open an investigation ─────────────────────────→ Wikimedia reference lookup + recent page-view context
```

Raw history is independent of Flink window completion. Even observations arriving after a window closes remain available for investigation. The archived fields are normalized API observations, not full original HN JSON responses.

## Start locally

Requires Python 3.9+ and Docker with Compose v2. Allocate approximately 6 GB RAM to Docker. Services use local development credentials and bind exposed ports to localhost.

On macOS, if Docker or its credential helper is missing from your terminal path:

```sh
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
```

```sh
docker compose up -d --build
```

Wait for a registered task manager in the [Flink dashboard](http://localhost:8081), then:

```sh
python3 scripts/pipeline.py start
python3 scripts/check_pipeline.py
```

`start` refuses to submit when another job is active or a saved restore point exists. If you previously stopped the pipeline with a savepoint, use `restore` instead. The live check waits up to five minutes for recent event-time windows.

For an existing phase-1 database, apply the additive migration once (safe to repeat):

```sh
docker compose exec -T clickhouse clickhouse-client --user pulse --password pulse-local --multiquery < infra/clickhouse/002_observations.sql
```

Fresh databases run it automatically. The old processing-time table and topic are retained for comparison; current queries use `story_windows_v2`.

## Investigate a story

Find recently observed IDs:

```sh
docker compose exec clickhouse clickhouse-client --user pulse --password pulse-local --query "SELECT story_id, argMax(title, observed_at) AS title, max(observed_at) AS latest FROM pulse.observations FINAL GROUP BY story_id ORDER BY latest DESC LIMIT 10"
```

Use one of those IDs:

```sh
python3 scripts/story_history.py 49593563 --evidence
```

The JSON includes 5/30/60-minute score and comment changes, rates per actual elapsed minute, freshness, sampling gaps, and both endpoint observations. `--evidence` adds every available sample from the last 63 minutes. `--as-of 2026-09-08T07:05:00Z` queries a historical point. Late data can revise historical query results: `--as-of` is an observation-time cutoff, not a snapshot of what the database knew then.

ClickHouse connection overrides: `CLICKHOUSE_URL`, `CLICKHOUSE_USER`, and `CLICKHOUSE_PASSWORD`.

## Meaning of the metrics

- The poller samples up to 50 new plus 50 top stories, deduplicating list overlap. Polls take time, followed by a 60-second pause. This is not complete HN coverage.
- Score and comments are cumulative snapshots. Their differences are net changes, not exact counts of new votes or comments. Decreases are preserved.
- Each horizon uses the latest sample and the most recent sample at or before its target boundary. Both endpoints must be within three minutes of their target time. Rates use actual elapsed time, which is returned explicitly.
- Missing boundary history produces null changes with `insufficient_history`; stale latest data produces `stale`. An interior gap longer than three minutes produces `sampling_gap`: endpoint changes are still returned, but intermediate acceleration is unknown. `complete` means sampling met this tolerance, not that every HN event was captured.
- Flink windows use `observed_at` (UTC collection time), not story publication or processing time. A two-minute watermark allowance handles bounded reordering. Completion waits for later observations to advance the watermark; a fully idle stream does not close its final windows on a wall-clock timer.
- Events arriving behind the watermark may be excluded from Flink windows. Raw history still stores them, and attention queries use raw history. Rebuilding a window with a different late-arrival order can yield a different result; event-time attribution alone is not universal deterministic replay.
- Delivery remains at least once. Queries use `FINAL` on `ReplacingMergeTree` to collapse immutable raw event keys and repeated window keys. Do not sum cumulative snapshots or query physical duplicate rows as logical activity.
- Story IDs are not cross-source topic identities. There is no historical anomaly baseline or Pulse Score yet.

## Find accelerating stories

```sh
python3 scripts/radar.py
python3 scripts/radar.py --format json --output .pulse/radar.json
```

The report compares approximately the last five minutes against the preceding fifteen. It runs on demand over raw history; Kafka/Flink and the ingestion service continue collecting independently. Use `--as-of` for a historical cutoff and `--limit` for the Markdown display length. JSON includes all decisions, even stories that did not qualify.

Each result links to the HN discussion, explains rate and volume changes, and includes the collection times used as evidence. Stale and incomplete stories are excluded and counted separately. An empty candidate list is a valid result.

See [detector rules and validation](docs/detector-v1.md) and the [saved live report](docs/reports/radar-snapshot.md). The initial thresholds are explicitly provisional, not learned or statistically calibrated.

For a coverage and signal-frequency check across historical cutoffs:

```sh
python3 scripts/evaluate_detector.py --lookback-minutes 60 --step-minutes 5
```

This reports available history and candidate IDs at each cutoff. It excludes future observation times but is not a point-in-time arrival-log backtest or a measure of predictive accuracy.

## Investigation API

The FastAPI service runs locally at `http://localhost:8000`. Start it against the running database with `docker compose up -d --build api`. Interactive endpoint documentation is at [localhost:8000/docs](http://localhost:8000/docs).

| Route | Purpose |
| --- | --- |
| `/health` | Database availability and recent collection freshness; stale collection returns 503 |
| `/v1/radar?limit=10` | Ranked candidates plus eligibility/exclusion counts and rules |
| `/v1/stories?limit=20&offset=0` | Recently sampled stories, including quiet ones |
| `/v1/stories/{story_id}/history` | Attention changes and raw samples over the last 63 minutes |
| `/v1/stories/{story_id}/explanation` | Candidate/quiet/excluded decision and channel-level evidence |
| `/v1/stories/{story_id}/wikipedia` | On-demand Wikipedia reference context and the last 14 completed daily page-view buckets |
| `/v1/reddit/posts` | Recent Reddit submissions and their latest observed metrics |
| `/v1/reddit/posts/{post_id}/history` | Reddit's source-specific raw observations over two hours |
| `POST /v1/stories/{story_id}/predictions` | Lock a local `yes` or `no` 24-hour call |
| `/v1/predictions` | Calls associated with the current browser |
| `/v1/profile` | Browser-local verified accuracy, prediction count, and average lead time |
| `POST /v1/stories/{story_id}/watchlist` | Save a recently observed HN story to this browser's watchlist |
| `/v1/watchlist` | Browser-local saved stories |
| `POST /v1/predictions/resolve` | Evaluate expired calls from archived HN observations |

All `/v1` routes accept `as_of`, a timezone-aware ISO timestamp. Future or malformed cutoffs and invalid IDs/limits return 422. An unavailable observation store returns a sanitized 503. A story with no observations in the requested interval returns 404; this does not mean the story never existed. Empty rankings return 200 with coverage counts so insufficient evidence is distinguishable from quiet activity. Use `evidence=false` to omit raw samples from history responses.

The API uses the same calculation code as the CLI. Requests have bounded observation windows and run as synchronous FastAPI handlers so database reads do not block the event loop. It is bound to localhost; authentication, caching, WebSockets and public deployment are not implemented. `/health` checks collection/database freshness, not Flink checkpoint health.

When an investigation opens, Pulse also makes a small, on-demand Wikimedia lookup using the HN title. It returns the top automated Wikipedia search result only as **reference context**, never as a verified topic match or detector input. The API retrieves a title, short description, and up to 14 fully completed daily page-view buckets, then keeps that result in its process memory for 15 minutes. It does not persist Wikipedia content or metrics. The frontend links to the source and labels an unavailable or missing result rather than inventing context. `WIKIMEDIA_USER_AGENT` can override the descriptive default request identifier; keep a contact URL or email in any custom value. The lookup sends one search request and, only when a result exists, one page-view request; it honours rate-limit responses with a local cooldown.

## Make and resolve a call

PostgreSQL stores the small transactional part of Pulse: each browser gets a random local ID, and it can lock one `yes` or `no` call per HN story with a 50–100% confidence choice. The ID stays in that browser’s local storage; there is no account, sync, or public profile yet.

A call asks whether the story will appear in the top ten HN detector candidates at any five-minute check during the next 24 hours. The choice is immutable. A background worker checks for expired calls every 60 seconds and evaluates archived HN observations without reading past the deadline. The browser can also request resolution when it returns. A result is `unverifiable`, rather than `no`, if collection coverage misses more than 10% of those checks.

Open a story in the local frontend, choose **YES** or **NO**, set your confidence, then use **My calls** to see the locked call and any resolved result. The record shows accuracy only for resolved calls and average lead time only for correct YES calls; collection gaps remain separate as `unverifiable`. PostgreSQL starts automatically with `docker compose up -d --build`; its development data is in the `postgres-data` Docker volume. Fresh databases apply the confidence column automatically. For an existing database, apply the additive migration once:

```sh
docker compose exec -T postgres psql -U pulse -d pulse -c "ALTER TABLE predictions ADD COLUMN IF NOT EXISTS confidence SMALLINT NOT NULL DEFAULT 50 CHECK (confidence BETWEEN 50 AND 100);"
```

Use **Watch story** in an investigation to save it locally without making a call. **Watchlist** lets you return to or remove saved stories. It records only the HN story ID, title, destination URL, and time it was saved. For an existing database, apply the watchlist migration once:

```sh
docker compose exec -T postgres psql -U pulse -d pulse < infra/postgres/003_watchlist.sql
```

## Background prediction resolution

The `resolution-worker` Compose service processes up to ten expired calls per pass without a browser visit. A PostgreSQL session advisory lock prevents overlapping worker batches. Terminal updates are conditional on `pending`, so a simultaneous browser resolution cannot overwrite an already resolved call. Exceptions leave calls pending for a later pass; logs report counts without observation payloads or connection details.

For existing databases, apply the worker index and start the service:

```sh
docker compose exec -T postgres psql -U pulse -d pulse < infra/postgres/004_resolution_worker.sql
docker compose up -d --build resolution-worker
docker compose logs --tail 30 resolution-worker
```

A manual single pass is available with `python -m api.resolution_worker --once`. Configure batch size and polling with `--batch-size` (1–100) and `--interval-seconds`. One-shot mode exits nonzero on failed work. The worker finishes its current batch on shutdown, then exits; an interrupted process releases its session lock when PostgreSQL detects the disconnect.

This is a single-batch worker, not a distributed job queue. It rereads evidence for each call. Repeatedly failing calls remain at the front of the due queue, so a full batch of persistent failures can delay later work; dead-letter handling and per-call backoff are future improvements.

## Reddit source: approval required

Reddit's current Responsible Builder Policy requires explicit approval before any API data access. It directs developers to the [Developer Platform](https://developers.reddit.com/) and says to [file a ticket](https://support.reddithelp.com/hc/en-us/requests/new) when the use case is not supported there. Pulse must not collect Reddit data until that approval is granted and the app has a registered developer profile and app-profile label.

The code and storage schema are present but the Docker collector has a mandatory approval guard. Do not set `REDDIT_ACCESS_APPROVED=yes`, add credentials, or start `reddit-ingestion` until Reddit approves the use case. The planned scope is deliberately limited to public submission-level metrics for selected subreddits; it does not store authors or post bodies, infer characteristics about users, or join Reddit users to off-platform identities. When approval arrives, copy `.env.example` to `.env`, record the approval's app-profile label, and add the approved credentials there. `.env` is ignored by Git.

The registered Devvit app is named `pulse-signal-2026`; its local source is in `integrations/reddit-devvit/`. It is a bare, buildable starting point and has not been playtested, installed in a subreddit, or submitted for review. Verify its local build with `cd integrations/reddit-devvit && npm run build`. `npm run playtest` uploads and installs the app, while `npm run publish` files an app-review request, so neither is part of the local setup.

Once approved, start collection and confirm it is receiving data:

```sh
docker compose --profile reddit up -d --build reddit-ingestion
docker compose exec clickhouse clickhouse-client --user pulse --password pulse-local --query "SELECT subreddit, count() FROM pulse.reddit_observations FINAL GROUP BY subreddit ORDER BY count() DESC"
```

The collector retains only post-level fields needed for Pulse (title, subreddit, permalink, creation time, score, comment count, and vote ratio). The raw Reddit table automatically removes observations after 30 days.

Until approval, the Reddit endpoint correctly returns no posts:

```sh
curl 'http://127.0.0.1:8000/v1/reddit/posts'
```

The Reddit routes are intentionally source-specific for now. A post ID and an HN story ID do not establish that they describe the same topic; cross-source matching needs an explicit evidence rule before it can produce combined alerts.

Run the complete suite (60 analytics/worker/hosted tests plus 22 API tests) with Python 3.12 supplied by Docker:

```sh
docker compose run --rm --build --no-deps api-tests
```

The original `python3 -m unittest discover -s tests -v` command still runs the dependency-free analytics suite. API tests live separately under `tests/api`.

## Local frontend

The Radar and Investigate screens live in `frontend/` and connect to the local API through the same origin. Keep the Docker API running, then start the frontend:

```sh
cd frontend
npm run dev -- --hostname 127.0.0.1 --port 3000
```

Open `http://127.0.0.1:3000`. The Radar view refreshes every 30 seconds and makes empty rankings explicit. Select any recently observed story to inspect its 5/30/60-minute changes, detector explanation, charts, original samples, and a 24-hour call. **My calls** shows the browser-local forecast history. Observation gaps longer than three minutes appear as chart breaks and amber evidence-table rows.

The frontend is deliberately local because its live data service runs on this Mac. It does not authenticate users, publish the data, or provide a remote deployment. Validate it with:

```sh
cd frontend
npm run build
```

## Public live radar

The public app at [pulse-attention-radar.vercel.app](https://pulse-attention-radar.vercel.app) has its own lightweight read-only backend:

```text
GitHub Actions (target: every 5 minutes)
  → Python collector (20 new + 20 top HN stories, deduplicated)
  → Upstash Redis (90 minutes of observations, reports expire after 2 hours)
  → Vercel read-only API (60-second CDN cache)
  → React Radar and Investigate (refreshes every minute)
```

This path does not run Kafka or Flink in the cloud. The full streaming implementation above remains a separate local deployment. The public service stores only public submission metrics; it has no accounts, predictions, or watchlists.

### Hosted detection and freshness

The hosted version `hn-hosted-15m-v1` compares the last 15 minutes with the preceding 45. It uses a seven-minute sample-boundary/gap tolerance, at least three recent samples and seven baseline samples. A qualifying channel needs twice the baseline rate and at least 15 comments or 30 score points, plus 9 comments or 15 score points above baseline expectation. These are provisional heuristics, not calibrated predictive claims. The local five-minute detector is unchanged.

The hosted attention cards show 15/30/60-minute differences, with actual elapsed times. Charts break across gaps longer than seven minutes. Eligibility requires roughly an hour of continuous history; a newly started collector can show current stories before any qualify. Failed or missing collections do not become zero activity.

GitHub schedules can be delayed or dropped, and GitHub disables scheduled workflows in public repositories after 60 days without repository activity. This is periodic collection with no timing guarantee. The public API labels data older than 15 minutes as delayed. If storage or the collector becomes unavailable, the UI explicitly falls back to the September 8, 2026 example. [The example](https://pulse-attention-radar.vercel.app/?mode=snapshot) is also always selectable. Live investigation links retain their collection cutoff for up to two hours; expired links show a clear error and a path back to Radar.

### Collection and storage safety

The collector uses a 180-second Redis lease, bounded parallel HN requests, deterministic deduplication, and a fenced atomic publication: an expired worker cannot overwrite a newer batch. Failed collection preserves the last good report. Only 90 minutes of observations are retained; all data keys have a two-hour TTL. The public API uses a read-only Redis token and never exposes database credentials. The collector's write token is stored as an encrypted GitHub repository secret.

The database is on the free plan with automatic upgrades disabled. Free-tier limits still apply; hitting a quota can interrupt collection and trigger the example fallback. No paid infrastructure is required for this configuration.

### Build, test, and deploy

```sh
cd frontend
npm ci
npm run typecheck:demo
npm run build:demo
npm run preview:demo -- --host 127.0.0.1
```

Local static preview has no serverless API, so it intentionally exercises the example fallback. `frontend/dist-demo` is the deployment artifact and includes a single read-only function in `api/live.mjs`:

```sh
npx vercel@latest deploy frontend/dist-demo --prod --project pulse-attention-radar --scope anyasolankis-projects
```

Vercel production environment names: `KV_REST_API_URL` and `KV_REST_API_READ_ONLY_TOKEN`. GitHub repository secrets: `PULSE_REDIS_URL` and `PULSE_REDIS_TOKEN`. Never commit their values. The workflow is `.github/workflows/collect-live.yml`, which can also be dispatched manually. To test a batch with the Vercel-managed environment locally:

```sh
npx vercel@latest env run --project pulse-attention-radar --environment production --scope anyasolankis-projects -- python3 -m hosted.collector
node --test tests/hosted-api.test.mjs
```

The archived example can be regenerated with `python3 scripts/export_demo.py` while the local ClickHouse history is available. Changing its date also requires updating the example label and `DEMO_AS_OF` in `frontend/lib/demo.ts`.

## Stop and restore

Save open windows and source offsets before shutting down:

```sh
python3 scripts/pipeline.py stop
docker compose down
```

Restart services, wait for Flink readiness, and restore:

```sh
docker compose up -d
python3 scripts/pipeline.py restore
python3 scripts/pipeline.py status
```

Savepoints and checkpoints live in the `flink-state` Docker volume. The local `.pulse/savepoint.json` records the restore path and SQL checksum. Keep it and the volume. Restore refuses a changed SQL definition because state compatibility needs review.

This is a single-node development cluster, not automatic JobManager high availability. Worker failures can recover from checkpoints while the JobManager survives. After an unplanned JobManager loss, restoring the last saved point may replay newer Kafka records; inspect retained checkpoints when a more recent recovery point is needed. Kafka retains seven days of data, so recovery also depends on source offsets still being available. Do not remove Docker volumes if you want to keep history or recovery state.

## Validation

```sh
python3 -m unittest discover -s tests -v
python3 scripts/check_pipeline.py
python3 scripts/check_history.py
```

The history check compares a closed event-time window with raw evidence, then republishes one existing observation twice and verifies both consumer offsets, deduplication and an unchanged closed window. It creates no synthetic stories. Requires an active v2 job and completed windows.

For a direct ingestion preview without Docker or third-party Python packages:

```sh
python3 -m ingestion.hacker_news --stdout --once --limit 3
```

See `docs/phase-2-verification.md` for storage/recovery validation and `docs/detector-v1.md` for detector validation. Next: gather a longer, more varied history and evaluate which alerts were useful before tuning thresholds or introducing a Pulse Score.

## References

- [Hacker News API](https://github.com/HackerNews/API)
- [Flink Kafka SQL connector](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/connectors/table/kafka/)
- [Flink savepoints](https://nightlies.apache.org/flink/flink-docs-release-1.20/docs/ops/state/savepoints/)
- [ClickHouse Kafka engine](https://clickhouse.com/docs/engines/table-engines/integrations/kafka)
- [Reddit Data API Terms](https://redditinc.com/policies/data-api-terms)
- [Wikimedia REST API reference](https://www.mediawiki.org/wiki/API:REST_API/Reference)
- [Wikimedia API usage guidelines](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_API_Usage_Guidelines)
