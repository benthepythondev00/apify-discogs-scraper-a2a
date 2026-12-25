# Discogs Scraper A2A Agent

A self-hostable [Agent-to-Agent (A2A) v1.0](https://a2a-protocol.org/latest/) Agent Card and JSON-RPC 2.0 server for the public [Discogs Scraper - Vinyl, Releases & Labels Apify Actor](https://apify.com/benthepythondev/discogs-scraper). AI agents discover the card at `/.well-known/agent-card.json`, read its two skills, and send tasks to `POST /a2a`. The server runs the Apify Actor, maps the response to A2A task artifacts, and returns structured Discogs release rows or a deterministic catalog summary.

The Actor searches the public Discogs music database by keyword, record type, genre and 4-digit year, and returns title, year, country, genre, style, format, label, catalog number, barcode, master_id, cover art and Discogs links. It uses the public Discogs API directly, paginates automatically, waits between pages to respect Discogs rate limits, and needs no proxy or browser. Everything in this repository uses the Python standard library on Python 3.9 or newer, with no third-party dependencies.

## What is in this repository

| File | Purpose |
| --- | --- |
| `server.py` | A2A v1.0 HTTP server: `GET /.well-known/agent-card.json`, `GET /.well-known/agents.json`, `POST /a2a` (JSON-RPC 2.0), `GET /health`, `GET /`. |
| `agent-card.json` | Committed A2A v1.0 Agent Card for the Discogs Scraper agent. |
| `agents.json` | `agents.json` catalog entry (array format) with the agent's two capabilities and JSON Schemas. |
| `data/discogs-scraper-actor.json` | Snapshot of the live Apify Store metadata used to build the card. |
| `scripts/generate_card.py` | Regenerates the card, catalog and snapshot from the public Apify Store API (`--write`, `--check`). |
| `tests/test_server.py` | Offline test suite: card schema, JSON-RPC methods, task lifecycle, cancellation, auth, text intent parsing, summary math and a local mock of the Apify API. |
| `Dockerfile` | Container entry point for the server. |

## Quick start

```bash
git clone https://github.com/benthepythondev00/apify-discogs-scraper-a2a.git
cd apify-discogs-scraper-a2a
python3 -m unittest discover -s tests -v

export APIFY_TOKEN=<your Apify API token>
export A2A_PUBLIC_URL=https://your-agent-host.example
python3 server.py --host 127.0.0.1 --port 8787
```

`GET /health` returns `{"status": "healthy"}`. The Agent Card is served at `http://127.0.0.1:8787/.well-known/agent-card.json`.

Environment variables:

| Variable | Required | Purpose |
| --- | --- | --- |
| `APIFY_TOKEN` | yes for searches | Apify API token used to run `benthepythondev/discogs-scraper`. |
| `A2A_PUBLIC_URL` | recommended | Public HTTPS origin baked into the served card and catalog URLs. |
| `A2A_BEARER_TOKEN` | when exposed publicly | When set, `POST /a2a` requires `Authorization: Bearer <token>` and the served card declares the bearer scheme. |
| `APIFY_BASE_URL` | no | Override the Apify API base (default `https://api.apify.com`). |
| `A2A_ACTOR_ID` | no | Override the Actor id (default `benthepythondev~discogs-scraper`). |
| `A2A_RUN_TIMEOUT` | no | Seconds to wait for one Actor run (default `240`). |

The committed `agent-card.json` and `agents.json` use the RFC 2606 reserved host `https://apify-discogs-scraper-a2a.example.com` as the deployment placeholder. The server replaces that origin at request time with `A2A_PUBLIC_URL` (or the request `Host` header), so the card served at `/.well-known/agent-card.json` always advertises the real endpoint. If you deploy at `https://agent.example.org`, set `A2A_PUBLIC_URL=https://agent.example.org` and the served interface URL becomes `https://agent.example.org/a2a`.

## Agent Card

The card at `GET /.well-known/agent-card.json` follows the A2A v1.0 AgentCard shape:

- `supportedInterfaces`: one JSON-RPC interface (`protocolBinding: "JSONRPC"`, `protocolVersion: "1.0"`) at `/a2a`.
- `provider`: `benthepythondev`, `https://apify.com/benthepythondev`.
- `documentationUrl` and skill links: the live product page on apify.com, https://apify.com/benthepythondev/discogs-scraper.
- `capabilities`: `streaming`, `pushNotifications` and `extendedAgentCard` are `false`.
- `skills`: `discogs.search_releases` and `discogs.catalog_summary`.
- Caching headers: `Cache-Control: public, max-age=3600` and an `ETag` (conditional `If-None-Match` returns 304).
- `iconUrl`: the live Actor icon from the Store snapshot.

The same server serves `GET /.well-known/agents.json`, an array-based multi-agent catalog entry with each capability's `input_schema` and `output_schema` (see [agents.json spec](https://www.a2a-registry.org/resources/agents-json-spec)).

## Skills

Both skills map directly to the Apify Actor input:

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `searchQuery` | string | no | Artist, album or release keyword matched by the Discogs database search, up to 500 printable characters. Default `"daft punk"` (the Actor's live example input). A `query` alias is accepted. |
| `type` | string | no | `release` (one specific pressing), `master` (groups all versions of a recording), `artist` or `label`. Default `release`. |
| `genre` | string | no | Optional genre filter such as `Electronic`, `Rock` or `Jazz`, up to 100 printable characters. |
| `year` | string | no | Optional 4-digit release year such as `1997`. A JSON integer is accepted. Empty means any year. |
| `maxResults` | integer | no | 1 to 10000 result rows. Default 5 (the Actor's live example input; the Actor input schema default is 50). |

A `searchQuery` or `genre` is required; the Actor fails with a clear message when both are empty. The A2A server validates this before starting a run and returns a JSON-RPC invalid-params error instead. The server always sends the four Actor fields `searchQuery`, `type`, `genre` and `year` plus `maxResults`, using the defaults above.

### `discogs.search_releases`

Runs the Discogs Scraper Actor for the requested search and returns one structured row per Discogs result. Output artifact: JSON with `skill`, `input`, `count`, `items`, `runId`, `datasetId` and `source` (the apify.com product URL), plus a plain-text summary part.

Row fields:

| Field | Type | Description |
| --- | --- | --- |
| `id` | integer | Discogs release, master, artist or label id. |
| `type` | string | `release`, `master`, `artist` or `label`. |
| `title` | string | Discogs result title (for releases usually `Artist - Title`). |
| `year` | string or null | Release year text as returned by Discogs. |
| `country` | string or null | Release country as returned by Discogs. |
| `genre` | array of strings | Discogs genres for the result. |
| `style` | array of strings | Discogs styles such as House, Disco or Techno. |
| `format` | array of strings | Format breakdown such as Vinyl, LP, CD, Album. |
| `label` | array of strings | Record label names. |
| `catno` | string | Catalog number for the pressing. |
| `barcode` | array of strings | Barcodes associated with the result. |
| `master_id` | integer or null | Master release id grouping versions, when present. |
| `thumb` | string or null | Small cover art URL. |
| `cover_image` | string or null | Full-size cover art URL. |
| `url` | string | Discogs page URL. |
| `resource_url` | string | Discogs API resource URL. |
| `search_query` | string | The `searchQuery` that produced the row. |
| `scraped_at` | string | ISO 8601 UTC timestamp from the Actor run. |

Notes from the Actor's documented behavior:

- The Actor queries `https://api.discogs.com/database/search` directly with a 30 second request timeout, 100 results per page, and a 1.2 second pause between pages. On HTTP 429 it waits 5 seconds and retries the same page.
- On a non-200 Discogs response the Actor logs the error and stops paging; rows already collected are kept. A failed or empty page ends pagination.
- An Actor run that returns zero rows ends `TASK_STATE_COMPLETED` with `count: 0`, `items: []` and a `note` explaining the empty result. If the dataset contains a `no_results` marker, the server drops the marker from `items` and includes its message in `note`.
- A run that ends `FAILED`, `ABORTED` or `TIMED-OUT` produces a failed task carrying the Apify run status message; no rows are invented.
- Billing is per returned result row (`apify-default-dataset-item`). Empty searches push no rows and are not charged for results.

### `discogs.catalog_summary`

Runs the same search and computes deterministic aggregates from the returned rows only:

- `result_count`
- `by_type`, `by_country` and `by_year`: row counts, top 15 each, sorted by count then label
- `year_stats`: `years_counted`, `min_year`, `max_year`, `median_year` and `mean_year` over numeric 4-digit years
- `by_genre`, `by_style`, `by_format` and `by_label`: value counts over list fields, top 15 each; duplicate values within one row (case-insensitive) count once per row
- `rows_with_cover_image`, `rows_with_thumb`, `rows_with_barcode`, `rows_with_catno`, `rows_with_master_id`
- `missing_fields`: core output fields absent or empty on at least one row
- `note` reminding that counts reflect returned rows only

No figure is estimated or invented. Missing or empty values are counted under `unknown` in the breakdown counters, and placeholder values such as `none` or `unknown` in barcode and catno do not count as populated.

## JSON-RPC endpoint

Send JSON-RPC 2.0 requests to `POST /a2a` with the A2A `A2A-Version: 1.0` header. Methods implemented: `SendMessage`, `GetTask`, `ListTasks`, `CancelTask`. Unsupported capabilities return the A2A error codes: `-32004` for streaming and extended card requests, `-32003` for push notification configuration, `-32001` for unknown tasks, `-32002` for canceling a finished task, `-32009` for an unsupported `A2A-Version`.

Search example:

```bash
curl -s -X POST http://127.0.0.1:8787/a2a \
  -H 'Content-Type: application/json' \
  -H 'A2A-Version: 1.0' \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "SendMessage",
    "params": {
      "message": {
        "messageId": "msg-1",
        "role": "ROLE_USER",
        "parts": [
          {"data": {"searchQuery": "daft punk", "type": "release", "genre": "Electronic", "year": "2001", "maxResults": 25}}
        ]
      }
    }
  }'
```

The response is `{"result": {"task": {...}}}` with `status.state` set to `TASK_STATE_COMPLETED` and the rows in `artifacts[0].parts[0].data`. A plain-text part also works: `"Search Discogs for daft punk type=release genre=Electronic year=2001 limit 25"` maps to the fields above, `"Look up Nirvana Nevermind releases in 1991 limit 10"` maps to `searchQuery: "Nirvana Nevermind"`, `type: "release"`, `year: "1991"`, `maxResults: 10`, and `"Find Discogs releases"` uses the default `daft punk` query. Add `configuration.returnImmediately: true` to return the task before the Actor finishes, then poll `GetTask` or call `CancelTask`.

Summary example: include `"skill": "discogs.catalog_summary"` in the data part, or write a request such as `"Summarize Discogs results for daft punk"` or `"Catalog breakdown for jazz releases in 1959 limit 25"`.

A task is kept in process memory (last 500 tasks) and is not persisted across restarts. Use `historyLength` and `includeArtifacts` on `GetTask` and `ListTasks` to control response size.

## Deploying

Run behind an HTTPS reverse proxy and set `A2A_PUBLIC_URL` to the public origin. Set `A2A_BEARER_TOKEN` whenever the endpoint is reachable from the public internet, because every request runs the paid Apify Actor on the server's Apify account.

```bash
docker build -t discogs-scraper-a2a .
docker run --rm -p 8787:8787 \
  -e APIFY_TOKEN=<your Apify token> \
  -e A2A_PUBLIC_URL=https://your-agent-host.example \
  -e A2A_BEARER_TOKEN=<random token> \
  discogs-scraper-a2a
```

## Registry discovery

- Agent Card: `https://<your-host>/.well-known/agent-card.json`
- Multi-agent catalog: `https://<your-host>/.well-known/agents.json`
- Public A2A registries can index the card URL once the server is reachable; the A2A protocol discovery guide lists well-known URI and registry mechanisms: https://a2a-protocol.org/latest/topics/agent-discovery/

## Keeping the card current

```bash
python3 scripts/generate_card.py --check   # compares live Apify Store metadata with the committed files
python3 scripts/generate_card.py --write   # refreshes data/discogs-scraper-actor.json, agent-card.json and agents.json
```

The generator reads the public Apify Store API and needs no key. `--check` exits non-zero if the Actor title, description, version, icon, categories, pricing model or example input drifts from the committed snapshot.

## Pricing and terms

The Discogs Scraper Actor is pay-per-event on Apify. In the committed snapshot of the live Store metadata (Actor version 1.0.6, 195 total runs, 5 users all time, 0 users in the last 30 days), the Actor Start event is $0.00005 per event on the Free plan (one event per GB of memory, minimum one) and each returned result row is $0.002 on the Free plan; paid Apify plans receive tiered discounts ($0.000045 and $0.0018 on Bronze, $0.0000425 and $0.0017 on Silver, $0.00004 and $0.0016 on Gold). Each result is pushed as one dataset item. Live prices, plan discounts, limits and terms are on the product page:
https://apify.com/benthepythondev/discogs-scraper

This project is an independent A2A wrapper around the public Apify Actor. It is not endorsed by Apify or by Discogs. Discogs is a trademark of Zink Media, LLC. The Actor page on apify.com is the authoritative source for pricing and terms.

## License

MIT. See `LICENSE`.
