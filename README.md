# oMLX for Home Assistant (Unofficial)

Unofficial integration for Home Assistant's built-in Marketplace (formerly
HACS) for [oMLX](https://github.com/jundot/omlx) servers. It does two
things: it polls the server's admin stats API and exposes them as Home
Assistant entities, and it adds a conversation agent backed by the server's
OpenAI-compatible chat endpoint, so oMLX models can power Assist (including
tool calling to control exposed entities). The polling interval is
adjustable from HA itself via a number entity. This project is not
affiliated with or endorsed by oMLX.

Last tested on **oMLX 0.8.6rc1** and verified live against a current oMLX
server (Dec 2026).

> **100% vibe coded.** Every file in this repository was written by an AI
> assistant through conversation — no human typed the code. It works against a
> real oMLX server, but treat it as experimental: read it, test it, and keep
> backups. No warranty, no affiliation with oMLX.

## Features

- Conversation agent for Assist: streamed responses, tool calling (expose
  entities to enable tools), image attachments, and reasoning output shown
  as thinking content, with the model switchable at runtime.
- 51 sensors per server: session and all-time counters, speeds, memory,
  cache (incl. free space), request phases, device info, discovered models,
  today's usage, and settings.
- Adjustable polling intervals: 15 s idle / 5 s with a model loaded.
- Human-readable values that still graph (see below).
- Reconfigure and re-authentication flows built in.
- Diagnostics download with the API key redacted.
- Action buttons: reload models, clear stats/caches.
- Efficient polling: all-time stats throttled, unchanged sensors not rewritten,
  and exponential backoff while the server is unreachable.

## Install

1. In the Marketplace (formerly HACS), add this repository as a **custom
   repository** of type **Integration**:

   ```
   https://github.com/alxvw/ha-omlx
   ```

   Then install "oMLX (Unofficial)" and restart Home Assistant.
   - Or copy `custom_components/omlx` into `config/custom_components/`
     manually.
2. **Settings → Devices & services → Add integration → oMLX**.
3. Enter the server host (default `127.0.0.1`; a pasted URL or `host:port`
   is accepted too), port (default `8000`) and the
   **main** oMLX API key. Leave the key empty if authentication is disabled.
   The key is stored by Home Assistant in its config entry, not in this repo.

To change host, port or key later, open the device in
**Settings → Devices & services** and choose **Reconfigure** — no need to
delete the integration. If the key is rotated or rejected, Home Assistant
prompts you to re-authenticate instead.

## Update interval

Two number entities, both 1–3600 seconds in steps of 1:

- **Update interval (no model loaded)** — default 15 s.
- **Update interval (model loaded)** — default 5 s.

The effective interval switches automatically based on whether the stats
payload lists any loaded models. Changing either applies immediately (for
the currently active state) and is persisted in the config entry, so it
survives restarts. Intervals below 5 s work, but on low-power hardware
they increase recorder/database load from frequently changing counters
(uptime, tokens under load).

## Entities

One device per configured server, with 51 sensors:

- Current **session** (counters reset when the oMLX process restarts): total
  tokens served, requests, prompt/completion/cached tokens, cache efficiency,
  prefill and generation speed, uptime, active, waiting, prefilling and
  generating requests, loaded
  model count, model memory used and limit, memory-pressure values and level,
  plus SSD/hot cache sizes, SSD free space, limits and entry counts.
- **All-time** copies (prefixed "All-time") of the traffic and performance
  counters, fetched with `?scope=alltime`. Session stats are fetched on every
  poll; all-time stats refresh at most every 5 minutes to keep request load
  low on low-power hardware. The eight sensors that exist in both scopes
  carry a "Session" prefix; their counterparts carry the "All-time" prefix
  instead.

Device-info sensors (chip, GPU cores, total memory) are fetched once;
the discovered-models count refreshes hourly (the models endpoint returns
a large payload and the set changes rarely). Today's usage sensors and
read-only settings sensors (max concurrent requests, max context window,
idle timeout) refresh every 5 minutes alongside the all-time stats.

If a poll fails, entities go unavailable and recover on the next successful
poll.

Memory and cache values are numeric byte sensors, so they graph normally in
Home Assistant. They suggest a GiB display unit and also expose a
`human_readable` attribute (e.g. `209.27 MiB`, `116.89 GiB`).

Token counters are numeric in millions of tokens (`M tokens`, graphable) with
`human_readable` (auto K/M/G) and exact `raw_value` attributes. Uptime is
stored in seconds but suggested for display in minutes.

## Buttons

- **Reload models**: rescan the model directories.
- **Clear session stats** / **Clear all-time stats**: reset the respective
  counters.
- **Clear SSD cache** / **Clear hot cache**: empty the respective KV cache.

## Conversation agent

The device also exposes a conversation agent backed by the oMLX server's
OpenAI-compatible `/v1/chat/completions` endpoint (responses stream).
Select it in Assist
settings. By default it uses the first loaded model (or the first
discovered model if none is loaded); set a specific model in the
**Chat model** field under **Reconfigure**, or change it any time with the
**Chat model** dropdown on the device page (choose `auto` for automatic;
the dropdown value takes precedence once used).
Tool calling uses Home Assistant's LLM API — expose
entities in **Settings → Voice assistants → Expose entities** to let the
agent control them. Image attachments are sent to the model. Reasoning
output streams as thinking content. Requires Home Assistant 2025.9
or newer.

## Readable values with graphs

Keep the sensor numeric for graphs and show the readable attribute next to it:

```yaml
type: entities
entities:
  - type: attribute
    entity: sensor.YOUR_MODEL_MEMORY_USED
    attribute: human_readable
    name: Model memory (readable)
```

Or in a Markdown card:
`{{ state_attr('sensor.YOUR_MODEL_MEMORY_USED', 'human_readable') }}`.
A History Graph card on the same numeric entity keeps the graph.

## Behavior when the server is unreachable

- Sensors become unavailable; they recover automatically on the next
  successful poll.
- For the first 5 minutes of an outage, probing keeps your refresh
  interval (at most every 15 s when refresh is faster). After that it
  backs off exponentially — doubling per failure up to 30 minutes, or
  your configured interval if that is longer.
- The first successful poll resets probing to your normal interval.
- At Home Assistant startup with the server already down, Home Assistant's
  own setup-retry backoff applies.
- An authentication rejection (HTTP 401/403) does not enter this loop:
  Home Assistant prompts you to re-authenticate.

## Storage and recorder impact

This integration writes no files itself. The storage it causes on the Home
Assistant host comes from Home Assistant core:

- The recorder stores a state row whenever a sensor's value actually
  changes. Unchanged sensors are not rewritten (the integration only writes
  state when a value, its readable attributes, or availability change).
- Long-term statistics rows are generated by the recorder for sensors with
  a state class (counters and measurements) — roughly a handful of rows per
  entity per hour. If you do not need long-term graphs for a sensor, turn
  off **Include in statistics** in that entity's settings.
- To reduce recorder load overall: raise the update interval, disable
  statistics for sensors you do not graph, or exclude this integration's
  entities via the `exclude:` filter under the `recorder:` section of
  `configuration.yaml`.
- Changing the update interval rewrites the config entry (one small
  `.storage` write per change); nothing else in this integration writes to
  storage during normal polling.

## License

Copyright (C) 2026 alxvw. Licensed under the GNU General Public License
v3.0 or later (GPL-3.0-or-later). See `LICENSE`.
The oMLX icon in `custom_components/omlx/brand/` remains under its upstream
Apache-2.0 terms (see Notes).

## Notes

- The stats endpoint requires the **main** API key; sub keys return 401 on
  every admin endpoint (verified live, Dec 2026).
- Home Assistant stores config-entry secrets in
  `.storage/core.config_entries` as plain text (standard for all
  integrations). The key is masked in the UI; protect your config directory
  and backups.
- `cache_efficiency` is passed through exactly as oMLX reports it.
- HTTP is used by default. Tick **Use HTTPS** only when oMLX sits behind a
  TLS-terminating proxy (untick **Verify SSL certificate** only for
  self-signed certificates on equipment you control); oMLX itself serves
  plain HTTP. Prefer localhost or a trusted LAN/VPN for the plain-HTTP
  mode, since the API key travels in the `Authorization` header.
- **Download diagnostics** on the device page includes the stats payload
  with the API key redacted.
- The icon is the oMLX glyph from [jundot/omlx](https://github.com/jundot/omlx),
  used under its Apache-2.0 license for identification only. Apache-2.0 does
  not grant trademark rights; this project is unofficial and unaffiliated.
- Marketplace metadata lives in `hacs.json` (the filename is retained for
  compatibility); integration metadata in
  `custom_components/omlx/manifest.json`.
