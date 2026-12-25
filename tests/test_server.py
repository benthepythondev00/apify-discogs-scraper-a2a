import http.server
import json
import pathlib
import sys
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import generate_card  # noqa: E402
import server  # noqa: E402

PRODUCT_URL = "https://apify.com/benthepythondev/discogs-scraper"
FAILURE_URL = "__actor_failure__"
EMPTY_URL = "__no_results__"
SLOW_URL = "__slow__"

FIXTURE_ROWS = [
    {
        "id": 7445961,
        "type": "release",
        "title": "Daft Punk - Discovery",
        "year": "2001",
        "country": "Europe",
        "genre": ["Electronic"],
        "style": ["House", "Disco"],
        "format": ["Vinyl", "LP", "Album"],
        "label": ["Virgin"],
        "catno": "7243 8 49606 1 1",
        "barcode": ["724384960612"],
        "master_id": 23838,
        "thumb": "https://i.discogs.com/thumb/R-150.jpg",
        "cover_image": "https://i.discogs.com/image/R.jpg",
        "url": "https://www.discogs.com/release/7445961",
        "resource_url": "https://api.discogs.com/releases/7445961",
        "search_query": "daft punk",
        "scraped_at": "2026-12-25T16:00:00+00:00",
    },
    {
        "id": 23838,
        "type": "master",
        "title": "Daft Punk - Discovery",
        "year": "2001",
        "country": "Europe",
        "genre": ["Electronic"],
        "style": ["House"],
        "format": ["CD", "Album"],
        "label": ["Virgin"],
        "catno": "V2940",
        "barcode": [],
        "master_id": None,
        "thumb": "https://i.discogs.com/thumb/M-150.jpg",
        "cover_image": "",
        "url": "https://www.discogs.com/master/23838",
        "resource_url": "https://api.discogs.com/masters/23838",
        "search_query": "daft punk",
        "scraped_at": "2026-12-25T16:00:00+00:00",
    },
    {
        "id": 123456,
        "type": "release",
        "title": "Various - French House",
        "year": "1997",
        "country": "France",
        "genre": ["Electronic", "Funk / Soul"],
        "style": ["House", "Disco"],
        "format": ["Vinyl", "12\""],
        "label": ["Roulé", "Virgin"],
        "catno": "ROULE 001",
        "barcode": ["none"],
        "master_id": 99999,
        "thumb": None,
        "cover_image": "https://i.discogs.com/image/R2.jpg",
        "url": "https://www.discogs.com/release/123456",
        "resource_url": "https://api.discogs.com/releases/123456",
        "search_query": "daft punk",
        "scraped_at": "2026-12-25T16:00:00+00:00",
    },
    {
        "id": 4242,
        "type": "artist",
        "title": "Daft Punk",
        "year": None,
        "country": None,
        "genre": [],
        "style": [],
        "format": [],
        "label": [],
        "catno": "",
        "barcode": [],
        "master_id": None,
        "thumb": "https://i.discogs.com/thumb/A-150.jpg",
        "cover_image": "https://i.discogs.com/image/A.jpg",
        "url": "https://www.discogs.com/artist/4242",
        "resource_url": "https://api.discogs.com/artists/4242",
        "search_query": "daft punk",
        "scraped_at": "2026-12-25T16:00:00+00:00",
    },
]

DEFAULT_INPUT = {
    "searchQuery": "daft punk",
    "type": "release",
    "genre": "",
    "year": "",
    "maxResults": 5,
}


class MockApify(http.server.ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address):
        super().__init__(address, MockApifyHandler)
        self.lock = threading.Lock()
        self.actor_inputs = []
        self.runs = {}
        self.aborts = []
        self.counter = 0
        self.token = "test-token"


class MockApifyHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        return query.get("token", [""])[0] == self.server.token

    def do_POST(self):
        if not self._authorized():
            return self._send(401, {"error": {"type": "unauthorized"}})
        path = urllib.parse.urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        query = str(body.get("searchQuery") or "")
        if path == "/v2/acts/benthepythondev~discogs-scraper/runs":
            with self.server.lock:
                self.server.counter += 1
                run_id = f"run-{self.server.counter}"
                dataset_id = f"ds-{self.server.counter}"
                status = "RUNNING"
                message = "Done! Pushed 4 result row(s)."
                empty = False
                if query == FAILURE_URL:
                    status = "FAILED"
                    message = "Simulated actor failure"
                elif query == EMPTY_URL:
                    status = "SUCCEEDED"
                    message = "The run finished and found no results for this input."
                    empty = True
                run = {
                    "id": run_id,
                    "status": status,
                    "defaultDatasetId": dataset_id,
                    "statusMessage": message,
                    "slow": query == SLOW_URL,
                    "empty": empty,
                }
                self.server.runs[run_id] = run
                self.server.actor_inputs.append(body)
            return self._send(200, {"data": run})
        if path.startswith("/v2/actor-runs/") and path.endswith("/abort"):
            run_id = path.split("/")[3]
            with self.server.lock:
                run = self.server.runs.get(run_id)
                if run:
                    run["status"] = "ABORTED"
                self.server.aborts.append(run_id)
            return self._send(200, {"data": run or {}})
        return self._send(404, {"error": {"type": "record-not-found"}})

    def do_GET(self):
        if not self._authorized():
            return self._send(401, {"error": {"type": "unauthorized"}})
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/v2/actor-runs/"):
            run_id = path.split("/")[3]
            with self.server.lock:
                run = self.server.runs.get(run_id)
                if not run:
                    return self._send(404, {"error": {"type": "record-not-found"}})
                if run["status"] == "RUNNING" and not run.get("slow"):
                    run["status"] = "SUCCEEDED"
                payload = {
                    "id": run["id"],
                    "status": run["status"],
                    "defaultDatasetId": run["defaultDatasetId"],
                    "statusMessage": run["statusMessage"],
                }
            return self._send(200, {"data": payload})
        if path.startswith("/v2/datasets/") and path.endswith("/items"):
            dataset_id = path.split("/")[3]
            with self.server.lock:
                empty = any(
                    run.get("defaultDatasetId") == dataset_id and run.get("empty") for run in self.server.runs.values()
                )
            if empty:
                return self._send(
                    200, [{"status": "no_results", "message": "The run finished and found no results for this input."}]
                )
            return self._send(200, FIXTURE_ROWS)
        return self._send(404, {"error": {"type": "record-not-found"}})


def request(url, method="GET", payload=None, headers=None, raw=None):
    data = None
    request_headers = {"X-IE-Probe": "1"}
    if raw is not None:
        data = raw.encode("utf-8") if isinstance(raw, str) else raw
        request_headers["Content-Type"] = "application/json"
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    if headers:
        request_headers.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=request_headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class A2AServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mock = MockApify(("127.0.0.1", 0))
        cls.mock_url = f"http://127.0.0.1:{cls.mock.server_address[1]}"
        cls.mock_thread = threading.Thread(target=cls.mock.serve_forever, daemon=True)
        cls.mock_thread.start()
        client = server.ApifyClient(
            token="test-token",
            base_url=cls.mock_url,
            actor="benthepythondev~discogs-scraper",
            timeout=5,
            poll_interval=0.01,
        )
        cls.httpd = server.create_server("127.0.0.1", 0, client=client, public_url="", bearer_token="")
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.mock.shutdown()
        cls.mock.server_close()

    def rpc(self, method, params=None, headers=None, request_id=1):
        payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            payload["params"] = params
        status, _, body = request(self.base + "/a2a", "POST", payload, headers)
        self.assertEqual(status, 200)
        return json.loads(body.decode("utf-8"))

    def message(self, data=None, text=None, context_id=None, task_id=None):
        parts = []
        if data is not None:
            parts.append({"data": data, "mediaType": "application/json"})
        if text is not None:
            parts.append({"text": text, "mediaType": "text/plain"})
        message = {"messageId": "msg-" + str(time.time_ns()), "role": "ROLE_USER", "parts": parts}
        if context_id:
            message["contextId"] = context_id
        if task_id:
            message["taskId"] = task_id
        return message

    def last_actor_input(self):
        with self.mock.lock:
            return self.mock.actor_inputs[-1]

    # ---- discovery files -------------------------------------------------------------------------------------------

    def test_card_is_valid_a2a_v1(self):
        status, headers, body = request(self.base + "/.well-known/agent-card.json")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Access-Control-Allow-Origin"), "*")
        self.assertIn("max-age=3600", headers.get("Cache-Control", ""))
        self.assertTrue(headers.get("ETag"))
        card = json.loads(body)
        committed = json.loads((ROOT / "agent-card.json").read_text(encoding="utf-8"))
        self.assertEqual(generate_card.validate_card(committed), [])
        self.assertEqual(card["supportedInterfaces"][0]["url"], self.base + "/a2a")
        self.assertEqual(card["skills"], committed["skills"])
        self.assertEqual(card["provider"], committed["provider"])
        self.assertEqual(card["capabilities"], committed["capabilities"])
        self.assertEqual(card["documentationUrl"], PRODUCT_URL)
        self.assertEqual(
            card["provider"], {"organization": "benthepythondev", "url": "https://apify.com/benthepythondev"}
        )
        self.assertEqual(len(card["skills"]), 2)
        self.assertEqual(
            {s["id"] for s in card["skills"]},
            {"discogs.search_releases", "discogs.catalog_summary"},
        )
        etag = headers["ETag"]
        status2, _, body2 = request(
            self.base + "/.well-known/agent-card.json", headers={"If-None-Match": etag}
        )
        self.assertEqual(status2, 304)
        self.assertEqual(body2, b"")

    def test_card_uses_configured_public_url(self):
        card = self.httpd.a2a.card_for("https://agent.example.org")
        self.assertEqual(card["supportedInterfaces"][0]["url"], "https://agent.example.org/a2a")
        catalog = self.httpd.a2a.agents_for("https://agent.example.org")
        self.assertEqual(catalog[0]["url"], "https://agent.example.org/a2a")
        self.assertEqual(catalog[0]["agent_card_url"], "https://agent.example.org/.well-known/agent-card.json")

    def test_agents_catalog_is_valid_array(self):
        status, _, body = request(self.base + "/.well-known/agents.json")
        self.assertEqual(status, 200)
        catalog = json.loads(body)
        self.assertIsInstance(catalog, list)
        self.assertEqual(len(catalog), 1)
        agent = catalog[0]
        for key in ("name", "description", "url", "version", "capabilities", "authentication"):
            self.assertIn(key, agent)
        self.assertEqual(agent["url"], self.base + "/a2a")
        self.assertEqual([c["name"] for c in agent["capabilities"]], ["search_releases", "catalog_summary"])
        for cap in agent["capabilities"]:
            self.assertEqual(cap["input_schema"]["type"], "object")
            props = cap["input_schema"]["properties"]
            self.assertEqual(props["searchQuery"]["default"], generate_card.DEFAULT_SEARCH)
            self.assertEqual(props["type"]["enum"], generate_card.VALID_TYPES)
            self.assertEqual(props["maxResults"]["minimum"], 1)
            self.assertEqual(props["maxResults"]["maximum"], generate_card.MAX_RESULTS_LIMIT)
            self.assertEqual(cap["input_schema"]["required"], [])
            self.assertFalse(cap["input_schema"]["additionalProperties"])

    def test_health_index_aliases_and_404(self):
        status, _, body = request(self.base + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "healthy")
        status, _, body = request(self.base + "/")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["product_url"], PRODUCT_URL)
        status, _, _ = request(self.base + "/agent-card.json")
        self.assertEqual(status, 200)
        status, _, _ = request(self.base + "/agents.json")
        self.assertEqual(status, 200)
        status, _, _ = request(self.base + "/does-not-exist")
        self.assertEqual(status, 404)
        status, _, _ = request(self.base + "/a2a")
        self.assertEqual(status, 405)
        status, _, _ = request(self.base + "/", "OPTIONS")
        self.assertEqual(status, 204)

    def test_committed_files_match_snapshot(self):
        snapshot = json.loads(
            (ROOT / "data" / "discogs-scraper-actor.json").read_text(encoding="utf-8")
        )
        card = json.loads((ROOT / "agent-card.json").read_text(encoding="utf-8"))
        agents = json.loads((ROOT / "agents.json").read_text(encoding="utf-8"))
        base = card["supportedInterfaces"][0]["url"][: -len("/a2a")]
        self.assertEqual(card, generate_card.build_card(snapshot, base))
        self.assertEqual(agents, generate_card.build_agents(snapshot, base))
        self.assertEqual(card["name"], snapshot["title"])
        self.assertEqual(card["description"], snapshot["description"])
        self.assertEqual(card["version"], snapshot["version"])
        self.assertEqual(card["iconUrl"], snapshot["picture_url"])
        self.assertEqual(snapshot["actor"], "benthepythondev/discogs-scraper")
        self.assertEqual(snapshot["store_url"], PRODUCT_URL)
        self.assertEqual(snapshot["actor_id"], "h04Bx2zxWAMDPS4HJ")
        self.assertEqual(
            snapshot["example_input"],
            {"searchQuery": "daft punk", "type": "release", "genre": "", "year": "", "maxResults": 5},
        )
        self.assertEqual(snapshot["pricing"]["model"], "PAY_PER_EVENT")
        self.assertEqual(
            [e["key"] for e in snapshot["pricing"]["events"]],
            ["apify-actor-start", "apify-default-dataset-item"],
        )
        self.assertEqual(snapshot["pricing"]["events"][0]["price_usd_free"], 0.00005)
        self.assertEqual(snapshot["pricing"]["events"][1]["price_usd_free"], 0.002)

    def test_prose_and_catalog_policy(self):
        snapshot = json.loads(
            (ROOT / "data" / "discogs-scraper-actor.json").read_text(encoding="utf-8")
        )
        for name in ("README.md", "llms.txt"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("\u2014", text, name)
            self.assertNotIn("\u2013", text, name)
            self.assertNotIn("github.io", text, name)
        for name in ("agent-card.json", "agents.json"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("github.io", text, name)
            self.assertNotIn("\u2013", text, name)
            self.assertNotIn("\u2014", text.replace(snapshot["title"], ""), name)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(PRODUCT_URL, readme)
        for name in ("README.md", "llms.txt", "agent-card.json", "agents.json"):
            lowered = (ROOT / name).read_text(encoding="utf-8").lower()
            for forbidden in (
                "gumroad.com",
                "rapidapi.com",
                "api.market",
                "mcpize",
                "zyla",
                "apilayer",
                "apihub",
                "listingrail",
                "whop.com",
                "stripe.com",
                "paddle.com",
                "lemonsqueezy",
                "paypal",
            ):
                self.assertNotIn(forbidden, lowered, f"{forbidden} in {name}")

    # ---- JSON-RPC core ---------------------------------------------------------------------------------------------

    def test_send_message_search_releases_completed(self):
        data = {"searchQuery": "daft punk", "type": "release", "genre": "Electronic", "year": "2001", "maxResults": 25}
        response = self.rpc("SendMessage", {"message": self.message(data=data)})
        self.assertNotIn("error", response)
        task = response["result"]["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_COMPLETED")
        self.assertEqual(len(task["artifacts"]), 1)
        artifact = task["artifacts"][0]
        payload = artifact["parts"][0]["data"]
        self.assertEqual(payload["skill"], "discogs.search_releases")
        self.assertEqual(payload["count"], len(FIXTURE_ROWS))
        self.assertEqual(payload["items"], FIXTURE_ROWS)
        self.assertEqual(payload["source"], PRODUCT_URL)
        self.assertEqual(payload["input"], data)
        self.assertIn(PRODUCT_URL, artifact["parts"][1]["text"])
        self.assertEqual([m["role"] for m in task["history"]], ["ROLE_USER", "ROLE_AGENT"])
        self.assertEqual(task["status"]["message"]["role"], "ROLE_AGENT")
        self.assertEqual(self.last_actor_input(), data)

    def test_send_message_text_intent(self):
        response = self.rpc(
            "SendMessage",
            {"message": self.message(text="Search Discogs for daft punk type=release genre=Electronic year=2001 limit 25")},
        )
        self.assertNotIn("error", response)
        payload = response["result"]["task"]["artifacts"][0]["parts"][0]["data"]
        self.assertEqual(payload["skill"], "discogs.search_releases")
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "daft punk", "type": "release", "genre": "Electronic", "year": "2001", "maxResults": 25},
        )

        response = self.rpc(
            "SendMessage",
            {"message": self.message(text='{"searchQuery": "nirvana nevermind", "type": "master", "maxResults": 10}')},
        )
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "nirvana nevermind", "type": "master", "genre": "", "year": "", "maxResults": 10},
        )

        response = self.rpc(
            "SendMessage",
            {"message": self.message(text="Look up Nirvana Nevermind releases in 1991 limit 10")},
        )
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "Nirvana Nevermind", "type": "release", "genre": "", "year": "1991", "maxResults": 10},
        )

        response = self.rpc(
            "SendMessage",
            {"message": self.message(text="Find jazz labels genre=Jazz type=label")},
        )
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "jazz labels", "type": "label", "genre": "Jazz", "year": "", "maxResults": 5},
        )

    def test_send_message_default_input(self):
        response = self.rpc("SendMessage", {"message": self.message(data={})})
        self.assertNotIn("error", response)
        self.assertEqual(self.last_actor_input(), DEFAULT_INPUT)

        response = self.rpc("SendMessage", {"message": self.message(text="Find Discogs releases")})
        self.assertNotIn("error", response)
        self.assertEqual(self.last_actor_input(), DEFAULT_INPUT)

    def test_genre_only_is_allowed(self):
        response = self.rpc("SendMessage", {"message": self.message(data={"genre": "Jazz"})})
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "", "type": "release", "genre": "Jazz", "year": "", "maxResults": 5},
        )

    def test_send_message_catalog_summary_skill(self):
        response = self.rpc(
            "SendMessage",
            {
                "message": self.message(
                    data={"skill": "discogs.catalog_summary", "searchQuery": "daft punk", "maxResults": 25}
                )
            },
        )
        self.assertNotIn("error", response)
        task = response["result"]["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_COMPLETED")
        payload = task["artifacts"][0]["parts"][0]["data"]
        summary = payload["summary"]
        self.assertEqual(summary["result_count"], 4)
        self.assertEqual(summary["by_type"], {"artist": 1, "master": 1, "release": 2})
        self.assertEqual(summary["by_country"], {"Europe": 2, "France": 1, "unknown": 1})
        self.assertEqual(summary["by_year"], {"2001": 2, "1997": 1, "unknown": 1})
        self.assertEqual(
            summary["year_stats"],
            {"years_counted": 3, "min_year": 1997, "max_year": 2001, "median_year": 2001.0, "mean_year": 1999.7},
        )
        self.assertEqual(summary["by_genre"], {"Electronic": 3, "Funk / Soul": 1})
        self.assertEqual(summary["by_style"], {"Disco": 2, "House": 3})
        self.assertEqual(summary["by_format"], {"Album": 2, "Vinyl": 2, "CD": 1, "LP": 1, '12"': 1})
        self.assertEqual(summary["by_label"], {"Virgin": 3, "Roulé": 1})
        self.assertEqual(summary["rows_with_cover_image"], 3)
        self.assertEqual(summary["rows_with_thumb"], 3)
        self.assertEqual(summary["rows_with_barcode"], 1)
        self.assertEqual(summary["rows_with_catno"], 3)
        self.assertEqual(summary["rows_with_master_id"], 2)
        self.assertEqual(
            summary["missing_fields"],
            [
                "year",
                "country",
                "genre",
                "style",
                "format",
                "label",
                "catno",
                "barcode",
                "master_id",
                "thumb",
                "cover_image",
            ],
        )
        self.assertIn("returned rows", summary["note"])
        self.assertIn("no figure is estimated", summary["note"])
        text = task["artifacts"][0]["parts"][1]["text"]
        self.assertIn("Discogs catalog summary for 4 result row(s)", text)
        self.assertIn("Years (3 counted): min 1997, max 2001, median 2001.0, mean 1999.7", text)
        self.assertIn(PRODUCT_URL, text)

    def test_send_message_summary_from_text(self):
        response = self.rpc(
            "SendMessage",
            {"message": self.message(text="Summarize Discogs results for daft punk")},
        )
        self.assertNotIn("error", response)
        payload = response["result"]["task"]["artifacts"][0]["parts"][0]["data"]
        self.assertEqual(payload["skill"], "discogs.catalog_summary")
        self.assertEqual(self.last_actor_input(), DEFAULT_INPUT)

        response = self.rpc(
            "SendMessage",
            {"message": self.message(text="Catalog breakdown for jazz releases in 1959 limit 25")},
        )
        self.assertNotIn("error", response)
        payload = response["result"]["task"]["artifacts"][0]["parts"][0]["data"]
        self.assertEqual(payload["skill"], "discogs.catalog_summary")
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "jazz", "type": "release", "genre": "", "year": "1959", "maxResults": 25},
        )

    def test_accepts_wrapped_input_arguments_and_query_alias(self):
        response = self.rpc(
            "SendMessage",
            {
                "message": self.message(
                    data={"skill": "discogs.search_releases", "input": {"searchQuery": "nina simone", "maxResults": 5}}
                )
            },
        )
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "nina simone", "type": "release", "genre": "", "year": "", "maxResults": 5},
        )

        response = self.rpc(
            "SendMessage",
            {"message": self.message(data={"arguments": {"query": "led zeppelin", "year": 1971}})},
        )
        self.assertNotIn("error", response)
        self.assertEqual(
            self.last_actor_input(),
            {"searchQuery": "led zeppelin", "type": "release", "genre": "", "year": "1971", "maxResults": 5},
        )

    def test_invalid_params_errors(self):
        cases = [
            {"searchQuery": 123},
            {"searchQuery": "x" * 501},
            {"searchQuery": "bad\x00query"},
            {"genre": 42},
            {"type": "album"},
            {"type": True},
            {"year": "19"},
            {"year": "abcd"},
            {"year": True},
            {"maxResults": 0},
            {"maxResults": 10001},
            {"maxResults": "many"},
            {"maxResults": True},
            {"unknown": 1},
            {"skill": "discogs.nope"},
        ]
        for data in cases:
            response = self.rpc("SendMessage", {"message": self.message(data=data)})
            self.assertEqual(response["error"]["code"], -32602, data)
            self.assertEqual(response["error"]["data"][0]["reason"], "INVALID_PARAMS")

    def test_invalid_message_shapes(self):
        response = self.rpc("SendMessage", {})
        self.assertEqual(response["error"]["code"], -32602)
        response = self.rpc(
            "SendMessage", {"message": {"messageId": "m1", "role": "ROLE_AGENT", "parts": [{"text": "hi"}]}}
        )
        self.assertEqual(response["error"]["code"], -32602)
        response = self.rpc("SendMessage", {"message": {"messageId": "m2", "role": "ROLE_USER", "parts": []}})
        self.assertEqual(response["error"]["code"], -32602)

    def test_task_lifecycle_and_listing(self):
        context_id = "ctx-lifecycle-1"
        sent = self.rpc(
            "SendMessage",
            {"message": self.message(data={"searchQuery": "daft punk"}, context_id=context_id)},
        )
        task = sent["result"]["task"]
        task_id = task["id"]
        got = self.rpc("GetTask", {"id": task_id})
        self.assertEqual(got["result"]["id"], task_id)
        self.assertEqual(got["result"]["contextId"], context_id)
        self.assertEqual(got["result"]["status"]["state"], "TASK_STATE_COMPLETED")
        got_no_history = self.rpc("GetTask", {"id": task_id, "historyLength": 0})
        self.assertNotIn("history", got_no_history["result"])
        listed = self.rpc("ListTasks", {"contextId": context_id, "pageSize": 10, "includeArtifacts": False})
        result = listed["result"]
        self.assertEqual(result["totalSize"], 1)
        self.assertEqual(result["tasks"][0]["id"], task_id)
        self.assertNotIn("artifacts", result["tasks"][0])
        filtered = self.rpc("ListTasks", {"contextId": context_id, "status": "TASK_STATE_COMPLETED"})
        self.assertEqual(filtered["result"]["totalSize"], 1)
        filtered = self.rpc("ListTasks", {"contextId": context_id, "status": "TASK_STATE_FAILED"})
        self.assertEqual(filtered["result"]["totalSize"], 0)

    def test_list_tasks_pagination(self):
        context_id = "ctx-page-1"
        for i in range(3):
            self.rpc(
                "SendMessage",
                {"message": self.message(data={"searchQuery": f"query {i}"}, context_id=context_id)},
            )
        page1 = self.rpc("ListTasks", {"contextId": context_id, "pageSize": 2})["result"]
        self.assertEqual(len(page1["tasks"]), 2)
        self.assertTrue(page1["nextPageToken"])
        page2 = self.rpc(
            "ListTasks", {"contextId": context_id, "pageSize": 2, "pageToken": page1["nextPageToken"]}
        )["result"]
        self.assertEqual(len(page2["tasks"]), 1)
        self.assertEqual(page2["nextPageToken"], "")

    def test_get_and_cancel_unknown_and_terminal(self):
        missing = self.rpc("GetTask", {"id": "nope"})
        self.assertEqual(missing["error"]["code"], -32001)
        self.assertEqual(missing["error"]["data"][0]["reason"], "TASK_NOT_FOUND")
        cancel_missing = self.rpc("CancelTask", {"id": "nope"})
        self.assertEqual(cancel_missing["error"]["code"], -32001)
        sent = self.rpc("SendMessage", {"message": self.message(data={"searchQuery": "daft punk"})})
        task_id = sent["result"]["task"]["id"]
        cancel_done = self.rpc("CancelTask", {"id": task_id})
        self.assertEqual(cancel_done["error"]["code"], -32002)
        self.assertEqual(cancel_done["error"]["data"][0]["reason"], "TASK_NOT_CANCELABLE")

    def test_unknown_method_and_unsupported_capabilities(self):
        response = self.rpc("NopeMethod", {})
        self.assertEqual(response["error"]["code"], -32601)
        for method in ("SendStreamingMessage", "SubscribeToTask", "GetExtendedAgentCard"):
            response = self.rpc(method, {})
            self.assertEqual(response["error"]["code"], -32004, method)
            self.assertEqual(response["error"]["data"][0]["reason"], "UNSUPPORTED_OPERATION")
        response = self.rpc("CreateTaskPushNotificationConfig", {})
        self.assertEqual(response["error"]["code"], -32003)

    def test_version_header(self):
        response = self.rpc("ListTasks", {}, headers={"A2A-Version": "0.3"})
        self.assertEqual(response["error"]["code"], -32009)
        response = self.rpc("ListTasks", {}, headers={"A2A-Version": "1.0"})
        self.assertNotIn("error", response)

    def test_return_immediately_and_cancel(self):
        response = self.rpc(
            "SendMessage",
            {
                "message": self.message(data={"searchQuery": SLOW_URL}),
                "configuration": {"returnImmediately": True},
            },
        )
        task = response["result"]["task"]
        task_id = task["id"]
        self.assertIn(task["status"]["state"], ("TASK_STATE_SUBMITTED", "TASK_STATE_WORKING"))
        deadline = time.time() + 3
        while time.time() < deadline:
            with self.mock.lock:
                if self.mock.actor_inputs and self.mock.actor_inputs[-1].get("searchQuery") == SLOW_URL:
                    break
            time.sleep(0.01)
        canceled = self.rpc("CancelTask", {"id": task_id})
        self.assertEqual(canceled["result"]["status"]["state"], "TASK_STATE_CANCELED")
        deadline = time.time() + 3
        while time.time() < deadline and not self.mock.aborts:
            time.sleep(0.01)
        self.assertTrue(self.mock.aborts)
        got = self.rpc("GetTask", {"id": task_id})
        self.assertEqual(got["result"]["status"]["state"], "TASK_STATE_CANCELED")

    def test_return_immediately_completes(self):
        response = self.rpc(
            "SendMessage",
            {
                "message": self.message(data={"searchQuery": "daft punk"}),
                "configuration": {"returnImmediately": True},
            },
        )
        task_id = response["result"]["task"]["id"]
        deadline = time.time() + 3
        state = None
        got = None
        while time.time() < deadline:
            got = self.rpc("GetTask", {"id": task_id})
            state = got["result"]["status"]["state"]
            if state in ("TASK_STATE_COMPLETED", "TASK_STATE_FAILED"):
                break
            time.sleep(0.02)
        self.assertEqual(state, "TASK_STATE_COMPLETED")
        self.assertEqual(got["result"]["artifacts"][0]["parts"][0]["data"]["count"], len(FIXTURE_ROWS))

    def test_actor_failure_becomes_failed_task(self):
        response = self.rpc("SendMessage", {"message": self.message(data={"searchQuery": FAILURE_URL})})
        task = response["result"]["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_FAILED")
        self.assertIn("FAILED", task["status"]["message"]["parts"][0]["text"])
        self.assertEqual(task["artifacts"], [])

    def test_empty_or_no_results_marker_completes_with_zero_rows(self):
        response = self.rpc("SendMessage", {"message": self.message(data={"searchQuery": EMPTY_URL})})
        self.assertNotIn("error", response)
        task = response["result"]["task"]
        self.assertEqual(task["status"]["state"], "TASK_STATE_COMPLETED")
        payload = task["artifacts"][0]["parts"][0]["data"]
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["items"], [])
        self.assertIn("no Discogs result rows", payload["note"])
        self.assertIn("found no results", payload["note"])

        response = self.rpc(
            "SendMessage",
            {"message": self.message(data={"skill": "discogs.catalog_summary", "searchQuery": EMPTY_URL})},
        )
        summary = response["result"]["task"]["artifacts"][0]["parts"][0]["data"]["summary"]
        self.assertEqual(summary["result_count"], 0)
        self.assertEqual(summary["by_type"], {})
        self.assertEqual(summary["year_stats"]["years_counted"], 0)
        self.assertIsNone(summary["year_stats"]["median_year"])
        self.assertEqual(summary["missing_fields"], [])

    def test_bearer_auth_and_missing_apify_token(self):
        client = server.ApifyClient(token="", base_url=self.mock_url, timeout=5, poll_interval=0.01)
        httpd = server.create_server("127.0.0.1", 0, client=client, public_url="", bearer_token="secret-token")
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            status, _, body = request(base + "/.well-known/agent-card.json")
            self.assertEqual(status, 200)
            card = json.loads(body)
            self.assertIn("bearerAuth", card.get("securitySchemes", {}))
            status, _, _ = request(
                base + "/a2a",
                "POST",
                {"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {}},
            )
            self.assertEqual(status, 401)
            status, _, body = request(
                base + "/a2a",
                "POST",
                {"jsonrpc": "2.0", "id": 1, "method": "SendMessage", "params": {"message": self.message(data={})}},
                headers={"Authorization": "Bearer secret-token"},
            )
            self.assertEqual(status, 200)
            task = json.loads(body)["result"]["task"]
            self.assertEqual(task["status"]["state"], "TASK_STATE_FAILED")
            self.assertIn("APIFY_TOKEN", task["status"]["message"]["parts"][0]["text"])
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_json_parse_error_and_batch(self):
        status, _, body = request(self.base + "/a2a", "POST", raw="{not json")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["error"]["code"], -32700)

        status, _, body = request(
            self.base + "/a2a",
            "POST",
            payload=[
                {"jsonrpc": "2.0", "id": 1, "method": "ListTasks", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "NopeMethod", "params": {}},
            ],
        )
        self.assertEqual(status, 200)
        batch = json.loads(body)
        self.assertEqual(len(batch), 2)
        self.assertIn("result", batch[0])
        self.assertEqual(batch[1]["error"]["code"], -32601)

    def test_summarize_handles_malformed_rows(self):
        summary = server.summarize_results(
            [
                "not-a-dict",
                {"status": "no_results", "message": "empty"},
                {"title": "Only Title", "year": "unknown", "genre": ["Rock", "rock", "Rock"]},
            ]
        )
        self.assertEqual(summary["result_count"], 1)
        self.assertEqual(summary["by_year"], {"unknown": 1})
        self.assertEqual(summary["year_stats"]["years_counted"], 0)
        self.assertEqual(summary["by_genre"], {"Rock": 1})
        self.assertIn("id", summary["missing_fields"])
        self.assertNotIn("year", summary["missing_fields"])


if __name__ == "__main__":
    unittest.main()
