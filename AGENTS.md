# AGENTS.md — oMLX (Unofficial) for Home Assistant

Unofficial Home Assistant custom integration (Marketplace/HACS custom
repository, GPL-3.0-or-later) that polls an oMLX LLM server's admin stats
API and exposes them as HA entities. The code was AI-written ("vibe coded")
at the maintainer's direction; treat robustness as paramount: upstream APIs
(oMLX JSON, HA internals) drift, and several bugs below were only caught by
CI or live-server checks.

## Layout

```
custom_components/omlx/
  __init__.py     setup/unload, PLATFORMS = sensor+number+button+conversation+select
  const.py        domain, config keys, defaults/throttles/backoff constants
  coordinator.py  API client, host parsing, data coordinator, helpers
  config_flow.py  setup / reconfigure / reauth flows
  sensor.py       51 sensors (43 base + 8 all-time)
  number.py       2 poll-interval entities (idle / model-loaded)
  button.py       5 admin action buttons (see warning below)
  conversation.py conversation agent (HA ChatLog API, tool calling)
  select.py       chat-model dropdown (auto / loaded / discovered models)
  diagnostics.py  minimal: redacted config + stats only (keep it minimal)
  strings.json    canonical English source strings
  translations/   en.json (runtime copy of strings.json) + de/es/fr/it/nl/ro
  brand/          icon.png (256) + icon@2x.png (512), official oMLX glyph
  manifest.json   keys MUST stay sorted: domain, name, then alphabetical
hacs.json         Marketplace metadata (filename retained for compatibility)
tests/test_helpers.py   committed unit tests (stdlib unittest + HA stubs)
.github/workflows/      lint.yml, hassfest.yml, marketplace.yml
LICENSE           GPL-3.0 text; oMLX icon remains upstream Apache-2.0
LICENSES/         Apache-2.0 text + NOTICE attribution for the oMLX icon
README.md         user docs (keep accurate; no emojis)
```

## Architecture essentials

- **Coordinator** (`OMLXDataUpdateCoordinator`, `always_update=False`):
  session stats every poll; all-time stats + discovered-model count
  throttled (300 s / 3600 s); device-info fetched once and cached (strip
  `owner_hash` before storing — it must never reach entities/diagnostics).
  Due fetches run concurrently via `asyncio.gather(return_exceptions=True)`;
  classify results per endpoint: session failure fails the update, all-time
  failure keeps stale data (or fails if none), non-auth device/models/usage/
  settings failures are swallowed (debug log), 401/403 raises reauth,
  cancellation always propagates. Polls are serialized with an asyncio lock
  so button actions and in-flight polls cannot overwrite each other.
- **Dual poll intervals:** effective interval is the *loaded* value (default
  5 s) while `active_models.models` is non-empty, else the *idle* value
  (default 15 s). Both are number entities persisted in entry options.
- **Outage backoff:** failures probe at the effective interval (floor 15 s)
  for a 5-minute grace period, then double per failure up to 30 min (or the
  configured interval if longer). Success or an interval change resets it.
  Auth failures (401/403) raise `ConfigEntryAuthFailed` → HA reauth flow.
- **Sensors:** dotted-path lookups into the merged payload
  (`data["alltime"]`, `data["device_info"]`, `data["models_total"]` are
  coordinator-injected). Token counters are scaled to millions (unit
  `M tokens`, key-derived — no per-description field). Byte sensors are
  native bytes with GiB suggested unit plus a `human_readable` attribute in
  *binary* labels (KiB/MiB/GiB/TiB/PiB). Uptime: seconds native, minutes
  suggested. Non-finite floats become unknown (`None`), never reach HA.
  Entities dedup state writes (value + attributes + availability signature)
  and must call `super()._handle_coordinator_update()`, not write directly.
- **Buttons:** POST then `async_refresh()`; errors surface as
  `HomeAssistantError`. **Never re-add a Restart-server button** — it broke
  the maintainer's oMLX on macOS and was removed deliberately.
- **Flows:** setup validates against the real endpoint (401 → `invalid_auth`).
  Reconfigure has a form-shown flag because older HA passes entry data as
  `user_input` on the first call while newer HA passes `None` — do not
  simplify that away. Reauth follows core's `reauth -> reauth_confirm`
  pattern. Host fields accept names, IPs, URLs, and `host:port` (pasted port
  wins only when the Port field was left untouched: setup default or the
  stored/suggested port on Reconfigure and reauth; pasted URL scheme wins).

## oMLX API surface used (main API key as Bearer; sub-keys get 401)

- `GET /admin/api/stats?scope=session|alltime` — counters, speeds, uptime,
  `active_models` (loaded models, memory, pressure), `runtime_cache`.
- `GET /admin/api/device-info` — `{chip_name, chip_variant, memory_gb,
  gpu_cores, owner_hash}` (strip `owner_hash`).
- `GET /admin/api/models` — `{"models": [...]}`; only the count is used.
- `GET /admin/api/usage?range=today` — `totals` dict used for today's
  usage sensors (300 s throttle; null speeds on zero-traffic days).
- `GET /admin/api/global-settings` — nested sections; only
  `scheduler.max_concurrent_requests`, `sampling.max_context_window`,
  and `idle_timeout.idle_timeout_seconds` are exposed (read-only).
- `POST /admin/api/reload`, `/admin/api/stats/clear`,
  `/admin/api/stats/clear-alltime`, `/admin/api/ssd-cache/clear`,
  `/admin/api/hot-cache/clear` — button actions. **Never** add
  `/admin/api/server/restart`.

Verified live against the maintainer's server (Dec 2026): all endpoints
above except the clear actions return 200; Clear SSD cache was exercised
by the maintainer and works.

## Hard-won invariants (do not break)

- Fetch timestamps initialize to `float("-inf")`, never `0.0` — on a
  freshly booted host `time.monotonic()` can be < the throttle interval,
  which once made due fetches look recent for 5 minutes after boot (CI's
  fresh VMs caught this; dev machines don't).
- `strings.json` and `translations/en.json` must stay identical (runtime
  reads only `translations/<lang>.json`; hassfest validates `strings.json`).
  CI fails on drift. New locales mirror the exact key structure.
- Manifest keys sorted (domain, name, alphabetical) — hassfest enforces.
- `parse_host_port` must never raise on garbage input and must reject
  out-of-range ports (returns `None` → form port applies). Coordinator
  re-normalizes the stored host at startup so legacy entries self-heal.
- Diagnostics: keep minimal per maintainer preference. Whole-payload
  redaction (`api_key`, `owner_hash`) and non-finite sanitization only.
- Chat model precedence: entry options (Chat model dropdown) > entry data
  (Reconfigure field) > automatic (first loaded, else first discovered).
  Reconfigure clears the options override so its field takes effect;
  reauth preserves it. The dropdown always includes the configured model.
- Bump `version` in `manifest.json` for runtime-affecting changes
  (patch = fixes, minor = features). Tests/docs/CI-only changes don't need it.

## Develop / verify

No HA installation is needed for the committed tests (HA/aiohttp are
stubbed in `tests/test_helpers.py`):

```bash
python3 -m unittest discover -s tests                     # system Python
uv run --no-project --python 3.12 python -m unittest discover -s tests  # CI-equivalent
ruff check custom_components tests                        # pinned 0.17.7 in CI
python3 -m compileall -q custom_components tests
```

CI (all on push/PR; Hassfest + Marketplace also daily):
`Lint` (ruff + compile + JSON validity + strings==en drift check + unit
tests), `Hassfest`, `Marketplace` (hacs/action, category integration).

Before pushing: run the commands above, keep README claims matching the
code (sensor/button counts are script-verifiable), and confirm all three
workflows pass. Releases: `gh release create vX.Y.Z --target main` with
the manifest version bumped to match, then watch the tag CI runs. Note the
`gh` active account must be `alxvw` (owner) for pushes/releases to this repo.

Minimum supported HA is 2025.9.0 (`hacs.json`); HA APIs used here target
that release.
