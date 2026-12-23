# oMLX for Home Assistant (Unofficial)

Unofficial custom integration connecting Home Assistant to an
[oMLX](https://github.com/jundot/omlx) LLM server, for installation through
Home Assistant's built-in Marketplace (formerly HACS). It gives oMLX two
roles in Home Assistant:

- **Conversation agent for Assist** — chat with your oMLX models from
  Assist, with tool calling so the model can control exposed entities.
- **Monitoring and control** — server statistics, cache and usage sensors,
  admin action buttons, and polling intervals adjustable from Home
  Assistant itself.

Last tested against **oMLX 0.8.7** (Dec 2026). Requires
**Home Assistant 2025.9.0 or newer**.

> **100% vibe coded.** Every file in this repository was written by an AI
> assistant through conversation — no human typed the code. It works
> against a real oMLX server, but treat it as experimental: read it, test
> it, and keep backups. No warranty, no affiliation with oMLX or Home
> Assistant.

## Features

### Conversation agent

- Select the oMLX agent in Assist settings and talk to your models.
- Responses **stream** token by token; reasoning models show their output
  as thinking content instead of leaving the UI idle.
- **Tool calling** via Home Assistant's LLM API — expose entities in
  **Settings → Voice assistants → Expose entities** and the agent can
  control them.
- Image attachments are sent to the model; non-image files are skipped
  and images are capped at 20 MiB.
- The chat model can be changed at runtime from the device page (see
  entity list below); no reconfiguration needed.

### Monitoring

- **51 sensors per server**: session and all-time counters and speeds,
  memory pressure, SSD/hot cache, request phases, device info,
  discovered-model count, today's usage, and read-only settings.
- Human-readable values that still graph: byte sensors stay numeric with
  a `human_readable` attribute, token counters use `M tokens` with an
  exact `raw_value` attribute (see "Readable values" below).

### Control

- Two adjustable polling intervals (idle / model-loaded).
- Five admin buttons: reload models, clear session stats, clear all-time
  stats, clear SSD cache, clear hot cache.
- Reconfigure and re-authentication flows built in.
- Diagnostics download with the API key redacted.

## Installation

1. In the Marketplace, add this repository as a **custom repository** of
   type **Integration**:

   ```
   https://github.com/alxvw/ha-omlx
   ```

2. Install **oMLX (Unofficial)** and restart Home Assistant.
   (Manual alternative: copy `custom_components/omlx` into
   `config/custom_components/`.)
3. Go to **Settings → Devices & services → Add integration → oMLX** and
   fill in the setup form:

   | Field | Default | Notes |
   |---|---|---|
   | Host | `127.0.0.1` | Name, IP, URL, or `host:port` — pasted forms are accepted (URL paths are ignored) |
   | Port | `8000` | |
   | API key | _(empty)_ | The oMLX **main** API key; leave empty if authentication is disabled |
   | Use HTTPS | off | Only when oMLX sits behind a TLS-terminating proxy |
   | Verify SSL certificate | on | Untick only for self-signed certificates on equipment you control |
   | Chat model | _(empty)_ | Optional; empty means automatic model selection |

Setup validates against the live server before creating the entry.

Notes:

- Pasting `http(s)://` in the Host field also sets **Use HTTPS**; a pasted
  `host:port` wins over the Port field only when that field was left
  untouched (default during setup, stored/suggested port during Reconfigure
  and re-authentication).
- Only the scheme, host, and port are taken from a pasted URL; any path
  prefix (for example `/omlx`) is ignored, so oMLX must be reachable at the
  server root.
- The admin endpoints require the **main** API key. Sub-keys are rejected
  with HTTP 401 (verified live, Dec 2026); wrong or missing keys behave
  the same way.
- oMLX serves plain HTTP itself. Prefer localhost or a trusted LAN/VPN,
  since the API key travels in the `Authorization` header.
- To change host, port, or key later, use **Reconfigure** on the device
  page — no need to delete the integration. If the key is rotated or
  rejected, Home Assistant prompts for re-authentication instead.

## Using the conversation agent

1. In **Settings → Voice assistants**, select the oMLX agent.
2. Optionally expose entities (**Expose entities**) to enable tool
   calling.
3. Talk or type as usual — including attaching images.

Which model answers, in order of precedence:

1. The **Chat model** dropdown on the device page (choose `auto` for
   automatic).
2. The **Chat model** field set during setup or Reconfigure.
3. Automatic: the first loaded model, otherwise the first discovered
   model.

## Entities

One device per configured server.

### Sensors (51)

- **Session counters** (reset when the oMLX process restarts): total
  tokens served, total requests, prompt/completion/cached tokens, cache
  efficiency, average prefill and generation speeds, uptime.
- **All-time mirrors** of the eight traffic/performance counters above,
  prefixed "All-time" (session versions are prefixed "Session").
- **Runtime**: active, waiting, prefilling, and generating requests;
  loaded model count; model memory used and limit; memory-pressure
  values and level; SSD/hot cache sizes, limits, and entry counts; SSD
  cache free space.
- **Device info** (fetched once): chip name, GPU cores, total memory.
- **Discovered models**: count of models on disk (refreshed hourly — the
  models endpoint returns a large payload and the set changes rarely).
- **Today's usage** (refreshed every 5 minutes): requests,
  prompt/completion/total/cached tokens, cache efficiency, generation
  and prefill speeds, average request time.
- **Settings** (read-only, refreshed every 5 minutes): max concurrent
  requests, max context window, idle timeout.

#### Readable values

Memory and cache values are numeric byte sensors, so they graph
normally. They suggest a GiB display unit and also expose a
`human_readable` attribute in binary units (KiB/MiB/GiB/TiB/PiB), e.g.
`116.89 GiB`. Token counters are numeric in millions of tokens
(`M tokens`) with `human_readable` (auto K/M/G) and exact `raw_value`
attributes. Uptime is stored in seconds and suggested for display in
minutes. Example attribute card:

```yaml
type: entities
entities:
  - type: attribute
    entity: sensor.your_model_memory_used
    attribute: human_readable
    name: Model memory (readable)
```

### Controls

- **Update interval (no model loaded)** — number entity, default 15 s.
- **Update interval (model loaded)** — number entity, default 5 s.
  Both accept 1–3600 s in steps of 1, apply immediately, and persist
  across restarts. The effective interval switches automatically based
  on whether any model is loaded.
- **Chat model** — dropdown select: `auto`, loaded models, discovered
  models, and the configured model. Changing it takes effect at once.
- **Buttons**: Reload models (rescan model directories); Clear session
  stats; Clear all-time stats; Clear SSD cache; Clear hot cache.

## How polling works

- Session stats are fetched on every poll. All-time stats, today's
  usage, and settings refresh at most every 5 minutes; the discovered
  model count hourly; device info once.
- Unchanged sensors are not rewritten, keeping recorder/database load
  low on low-power hardware.
- If the session poll fails (or all-time stats fail before any successful
  fetch), entities become unavailable and recover on the next successful
  poll. A failure of the throttled device, models, usage, or settings
  endpoints keeps their previous values until the next scheduled attempt.
  For the first 5 minutes of an outage, probing continues at your
  configured interval (never faster than every 15 s); after that it backs
  off exponentially, doubling per failure up to 30 minutes (or your
  configured interval if longer). Success resets probing to normal. At
  Home Assistant startup with the server already down, Home Assistant's
  own setup-retry backoff applies.
- An authentication rejection (HTTP 401/403) from any endpoint does not
  enter the backoff loop: Home Assistant prompts you to re-authenticate.

### Storage and recorder impact

This integration writes no files itself. Recorder load comes from
Home Assistant core:

- A state row is stored only when a sensor's value actually changes.
- Long-term statistics rows are generated for sensors with a state
  class — up to 12 rows per entity per hour. Turn off **Include in
  statistics** on entities you do not graph to reduce this.
- Changing an interval or the chat model rewrites the config entry (one
  small `.storage` write per change); normal polling writes nothing else.

## Troubleshooting

- **401 / re-authentication prompt**: use the oMLX **main** API key —
  sub-keys and wrong keys are rejected by every admin endpoint. Update
  the key via Reconfigure or the re-authentication flow HA offers.
- **Entities unavailable**: check host/port reachability from the
  Home Assistant host to the oMLX server, and that HTTPS settings match
  how the server is exposed (plain HTTP by default).
- **Diagnostics**: the device page's **Download diagnostics** includes
  the stats payload with the API key redacted, which is enough to
  report most problems.

## License

Copyright (C) 2026 alxvw. Licensed under the GNU General Public License
v3.0 or later (GPL-3.0-or-later); see [LICENSE](LICENSE).

The oMLX icon in `custom_components/omlx/brand/` is the upstream oMLX
glyph, used under its Apache-2.0 license for identification only (see
[LICENSES/Apache-2.0.txt](LICENSES/Apache-2.0.txt) and [NOTICE](NOTICE)).
Apache-2.0 does not grant trademark rights; this project is unofficial
and unaffiliated with oMLX.
