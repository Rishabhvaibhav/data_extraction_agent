"""Tests for Obscura browser integration, tree extraction, and end-to-end BrowserAgent."""

from __future__ import annotations

import http.server
import json
import socketserver
import threading
import unittest
from typing import Any

from agent.browser_agent import BrowserAgent
from agent.config import resolve_obscura_binary
from agent.obscura_client import ObscuraConfig, ObscuraMCPClient
from agent.schemas import ExtractionStore, build_tree_record
from agent.tools import create_agent_tools
from agent.tree_extractor import extract_tree_records

PAGES: dict[str, str] = {
    "/": """<!doctype html>
<html>
<head><title>Knowledge Base</title></head>
<body>
  <main>
    <h1 id="t1">Title 1. General Provisions</h1>
    <p>Overview of general provisions.</p>
    <h2 id="c1">Chapter 1. Definitions</h2>
    <h3 id="s1">Sec. 1.01. Scope</h3>
    <p>This title governs core rules and definitions.</p>
    <h3 id="s2">Sec. 1.02. Construction</h3>
    <p>Words include singular and plural forms.</p>
    <h2 id="c2">Chapter 2. Administration</h2>
    <p>Covers administrative procedures.</p>
  </main>
</body>
</html>""",
    "/index": """<!doctype html>
<html>
<head><title>Portal Index</title></head>
<body>
  <main>
    <h1>Documentation Portal</h1>
    <ul>
      <li>Getting Started
        <ul>
          <li><a href="/branch-install">Installation</a>: How to set up Obscura.</li>
        </ul>
      </li>
      <li>Reference
        <ul>
          <li><a href="/branch-api">API Guide</a>: Endpoint reference.</li>
        </ul>
      </li>
    </ul>
  </main>
</body>
</html>""",
    "/branch-install": """<!doctype html>
<html>
<head><title>Installation</title></head>
<body>
  <main>
    <h2>Prerequisites</h2>
    <p>Requires macOS or Linux binary.</p>
    <h2>Run Server</h2>
    <p>Start with obscura mcp or obscura serve.</p>
  </main>
</body>
</html>""",
    "/branch-api": """<!doctype html>
<html>
<head><title>API Guide</title></head>
<body>
  <main>
    <h2>Endpoints</h2>
    <p>Supports CDP WebSockets and JSON-RPC MCP tools.</p>
  </main>
</body>
</html>""",
}


class _FixtureHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        html = PAGES.get(self.path, "<html><body><h1>404</h1></body></html>")
        self.send_response(200 if self.path in PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode("utf-8"))

    def log_message(self, format: str, *args: Any) -> None:
        return


class _LocalTestServer:
    def __init__(self) -> None:
        self._srv = socketserver.TCPServer(("127.0.0.1", 0), _FixtureHandler)
        self.port = self._srv.server_address[1]
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self._srv.shutdown()
        self._srv.server_close()


class UnitTests(unittest.TestCase):
    def test_resolve_obscura_binary(self) -> None:
        binary = resolve_obscura_binary()
        self.assertTrue(binary.exists())

    def test_build_tree_record_and_store(self) -> None:
        store = ExtractionStore(task="test task")
        rec1 = build_tree_record(
            ["Title 1", "Chapter 1", "Sec. 1.01"],
            "Scope text.",
            source_url="https://example.com#s1",
        )
        store.add_tree_records([rec1])
        out = store.to_output_dict()
        self.assertEqual(out["structure_type"], "tree")
        self.assertEqual(out["max_depth"], 3)
        self.assertEqual(out["data"][0]["level1"], "Title 1")
        self.assertEqual(out["data"][0]["level2"], "Chapter 1")
        self.assertEqual(out["data"][0]["level3"], "Sec. 1.01")
        self.assertEqual(out["data"][0]["content"], "Scope text.")


class ObscuraIntegrationTests(unittest.TestCase):
    def test_heading_tree_and_branch_crawl(self) -> None:
        with _LocalTestServer() as base_url:
            cfg = ObscuraConfig(stealth=True, allow_private_network=True)
            with ObscuraMCPClient(cfg) as client:
                client.navigate(f"{base_url}/")
                extracted = extract_tree_records(client, mode="headings")
                records = extracted["records"]
                self.assertEqual(len(records), 4)
                self.assertEqual(records[0]["level1"], "Title 1. General Provisions")
                self.assertEqual(records[0]["content"], "Overview of general provisions.")
                self.assertEqual(records[1]["level2"], "Chapter 1. Definitions")
                self.assertEqual(records[1]["level3"], "Sec. 1.01. Scope")
                self.assertTrue(records[1]["source_url"].endswith("#s1"))

                # Test nested list extraction + crawl_tree_branches tool
                client.navigate(f"{base_url}/index")
                nested = extract_tree_records(client, mode="nested_list")
                self.assertEqual(len(nested["records"]), 2)
                self.assertEqual(nested["records"][0]["level1"], "Getting Started")
                self.assertEqual(nested["records"][0]["level2"], "Installation")

                store = ExtractionStore(task="crawl branches")
                tools = {t.name: t for t in create_agent_tools(client, store)}
                branches = [
                    {"levels": ["Getting Started", "Installation"], "url": f"{base_url}/branch-install"},
                    {"levels": ["Reference", "API Guide"], "url": f"{base_url}/branch-api"},
                ]
                res_json = json.loads(
                    tools["crawl_tree_branches"].invoke(
                        {"branches_json": json.dumps(branches), "extract_subheadings": True}
                    )
                )
                self.assertEqual(res_json["records_added"], 3)
                out = store.to_output_dict()
                self.assertEqual(out["structure_type"], "tree")
                self.assertEqual(out["max_depth"], 3)
                self.assertEqual(out["data"][0]["level1"], "Getting Started")
                self.assertEqual(out["data"][0]["level2"], "Installation")
                self.assertEqual(out["data"][0]["level3"], "Prerequisites")
                self.assertEqual(out["data"][0]["content"], "Requires macOS or Linux binary.")


def run_live_agent_smoke_test() -> dict[str, Any]:
    """Run an end-to-end BrowserAgent test against the local fixture server with the configured LLM."""
    with _LocalTestServer() as base_url:
        agent = BrowserAgent(
            obscura_config=ObscuraConfig(stealth=True, allow_private_network=True),
            max_steps=15,
        )
        task = (
            f"Go to {base_url}/ and extract all hierarchical sections into a JSON tree "
            "with level1, level2, level3, and content."
        )
        return agent.run(task)


if __name__ == "__main__":
    unittest.main()
