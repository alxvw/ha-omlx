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

## Update interval

The device exposes an **Update interval** number entity (5–3600 seconds, step 5,
default 30 s). Changing it applies immediately and is persisted in the config
entry, so it survives restarts.

## Entities

One device per configured server, with 31 sensors:

- Current **session** (counters reset when the oMLX process restarts): requests,
  total tokens served, prompt/completion/cached tokens, cache efficiency,
  prefill/generation speed, uptime, active/waiting requests, model memory use
  and limit, memory-pressure bytes and level, SSD/hot cache sizes, limits and
  entry counts.
- **All-time** copies (prefixed "All-time") of the traffic and performance
  counters, fetched with `?scope=alltime`. Each poll makes two requests.

If a poll fails, entities go unavailable and recover on the next successful
poll.

Memory and cache values are numeric byte sensors, so they graph normally in
Home Assistant. They suggest a GiB display unit and also expose a
`human_readable` attribute (e.g. `209.27 MB`, `116.89 GB`).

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
- `cache_efficiency` is passed through exactly as oMLX reports it.
- Only `http://` is supported; put oMLX on localhost or behind your own proxy.
- The icon is the oMLX glyph from [jundot/omlx](https://github.com/jundot/omlx),
  used under its Apache-2.0 license for identification only. Apache-2.0 does not
  grant trademark rights; this project is unofficial and unaffiliated.
- HACS metadata lives in `hacs.json`; integration metadata in
  `custom_components/omlx/manifest.json`.
