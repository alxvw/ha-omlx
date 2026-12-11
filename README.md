# oMLX for Home Assistant (Unofficial)

Unofficial HACS integration that polls an [oMLX](https://github.com/jundot/omlx)
server's `/admin/api/stats` endpoint and exposes its statistics as Home
Assistant entities. The polling interval is adjustable from HA itself via a
number entity. This project is not affiliated with or endorsed by oMLX.

Last tested on **oMLX 0.8.6rc1**.

> **100% vibe coded.** Every file in this repository was written by an AI
> assistant through conversation — no human typed the code. It works against a
> real oMLX server, but treat it as experimental: read it, test it, and keep
> backups. No warranty, no affiliation with oMLX.

## Install

1. Add this repository to HACS as a **custom repository** of type
   **Integration**, then install "oMLX" and restart Home Assistant.
   - Or copy `custom_components/omlx` into `config/custom_components/` manually.
2. **Settings → Devices & services → Add integration → oMLX**.
3. Enter the server host (default `127.0.0.1`), port (default `8000`) and the
   **main** oMLX API key. Leave the key empty if authentication is disabled.
   The key is stored by Home Assistant in its config entry, not in this repo.
   To change host, port or key later, open the device in **Settings → Devices &
   services** and choose **Reconfigure** — no need to delete the integration.

## Update interval

The device exposes an **Update interval** number entity (1–3600 seconds, step 1,
default 15 s). Changing it applies immediately and is persisted in the config
entry, so it survives restarts. Intervals below 5 s work, but on low-power
hardware they increase recorder/database load from frequently changing
counters (uptime, tokens under load).

## Entities

One device per configured server, with 32 sensors:

- Current **session** (counters reset when the oMLX process restarts): requests,
  total tokens served, prompt/completion/cached tokens, cache efficiency,
  prefill/generation speed, uptime, active/waiting requests, model memory use
  and limit, memory-pressure bytes and level, SSD/hot cache sizes, limits and
  entry counts.
- **All-time** copies (prefixed "All-time") of the traffic and performance
  counters, fetched with `?scope=alltime`. Session stats are fetched on every
  poll; all-time stats refresh at most every 5 minutes to keep request load low
  on low-power hardware.

If a poll fails, entities go unavailable and recover on the next successful
poll.

Memory and cache values are numeric byte sensors, so they graph normally in
Home Assistant. They suggest a GiB display unit and also expose a
`human_readable` attribute (e.g. `209.27 MB`, `116.89 GB`).

Token counters are numeric in millions of tokens (`M tokens`, graphable) with
`human_readable` (auto K/M) and exact `raw_value` attributes. Uptime is stored
in seconds but suggested for display in minutes.

## Readable values with graphs

Keep the sensor numeric for graphs and show the readable attribute next to it:

```yaml
type: entities
entities:
  - entity: sensor.YOUR_MODEL_MEMORY_USED
  - type: attribute
    entity: sensor.YOUR_MODEL_MEMORY_USED
    attribute: human_readable
    name: Model memory (readable)
```

Or in a Markdown card:
`{{ state_attr('sensor.YOUR_MODEL_MEMORY_USED', 'human_readable') }}`.
A History Graph card on the same numeric entity keeps the graph.

## Notes

- The stats endpoint requires the **main** API key; sub keys return 401.
- If the API key is rotated or rejected, Home Assistant prompts you to
  re-authenticate instead of retrying forever.
- If the server is unreachable, polling backs off exponentially — starting
  at least 60 s out regardless of your refresh setting, up to the 1-hour
  maximum — instead of hammering it at your chosen interval.
- **Download diagnostics** on the device page includes the stats payload with
  the API key redacted.
- Home Assistant stores config-entry secrets in `.storage/core.config_entries`
  as plain text (standard for all integrations). The key is masked in the UI;
  protect your config directory and backups.
- `cache_efficiency` is passed through exactly as oMLX reports it.
- Only `http://` is supported; put oMLX on localhost or behind your own proxy.
- The icon is the oMLX glyph from [jundot/omlx](https://github.com/jundot/omlx),
  used under its Apache-2.0 license for identification only. Apache-2.0 does not
  grant trademark rights; this project is unofficial and unaffiliated.
- HACS metadata lives in `hacs.json`; integration metadata in
  `custom_components/omlx/manifest.json`.
