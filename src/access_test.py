"""Tests for loopback-only dashboard entries.

These go through the real FastAPI routes, the real JSON state file (in a
temporary directory) and a real HTTP backend bound to 127.0.0.1.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

import state_manager
from access import for_client, is_loopback_client, visible_to


class TestLoopbackClient:
    @pytest.mark.parametrize("host", ["127.0.0.1", "127.0.0.2", "::1", "::ffff:127.0.0.1"])
    def test_this_machine_is_loopback(self, host):
        assert is_loopback_client(host)

    @pytest.mark.parametrize("host", ["10.0.0.43", "192.168.1.9", "::ffff:10.0.0.5", "fe80::1", "", None, "testclient"])
    def test_other_or_unknown_clients_are_not(self, host):
        assert not is_loopback_client(host)

    def test_unmarked_entries_are_visible_to_everyone(self):
        assert visible_to({"name": "plain"}, "10.0.0.5")

    def test_loopback_only_entry_is_hidden_from_the_network(self):
        items = [{"name": "a"}, {"name": "private", "loopback_only": True}, {"name": "b"}]
        assert [i["name"] for i in for_client(items, "10.0.0.5")] == ["a", "b"]
        assert [i["name"] for i in for_client(items, "127.0.0.1")] == ["a", "private", "b"]


class _Page(BaseHTTPRequestHandler):
    def do_GET(self):
        body = b"<!doctype html><html><body>private triptych app</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def private_site(tmp_path, monkeypatch):
    """A real loopback-only backend pinned as a loopback_only website."""
    backend = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    thread = threading.Thread(target=backend.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(state_manager, "get_state_path", lambda: tmp_path / "state.json")
    url = f"http://127.0.0.1:{backend.server_address[1]}"
    state_manager.add_website("Private App", url, loopback_only=True)
    state_manager.add_website("Shared App", url)
    yield url
    backend.shutdown()
    backend.server_close()


def _client(host):
    from server import app
    return TestClient(app, client=(host, 50000))


class TestLoopbackOnlyRoutes:
    def test_add_website_persists_the_flag_only_when_asked(self, private_site, tmp_path):
        websites = json.loads((tmp_path / "state.json").read_text())["websites"]
        assert websites["Private App"]["loopback_only"] is True
        assert "loopback_only" not in websites["Shared App"]

    def test_local_browser_lists_and_opens_it(self, private_site):
        client = _client("127.0.0.1")
        names = [item["name"] for item in client.get("/api/processes").json()["processes"]]
        assert "Private App" in names and "Shared App" in names
        assert 'data-name="Private App"' in client.get("/").text
        response = client.get("/proxy/Private App/")
        assert response.status_code == 200
        assert "private triptych app" in response.text

    def test_network_client_cannot_list_or_reach_it(self, private_site):
        client = _client("10.0.0.5")
        names = [item["name"] for item in client.get("/api/processes").json()["processes"]]
        assert "Private App" not in names and "Shared App" in names
        # The page echoes a requested name into SELECTED_PROCESS for any URL;
        # what matters is that the entry is not rendered or reachable.
        assert 'data-name="Private App"' not in client.get("/").text
        assert 'data-name="Private App"' not in client.get("/Private App").text
        assert 'data-name="Shared App"' in client.get("/Private App").text
        for path in ("/proxy/Private App", "/proxy/Private App/", "/proxy/Private App/api/generators"):
            response = client.get(path)
            assert response.status_code == 404
            assert "private triptych app" not in response.text
        assert client.post("/proxy/Private App/api/runs", json={}).status_code == 404

    def test_network_client_still_reaches_unmarked_entries(self, private_site):
        response = _client("10.0.0.5").get("/proxy/Shared App/")
        assert response.status_code == 200
        assert "private triptych app" in response.text

    def test_network_websocket_is_refused(self, private_site):
        from starlette.websockets import WebSocketDisconnect
        with pytest.raises(WebSocketDisconnect) as refused:
            with _client("10.0.0.5").websocket_connect("/proxy/Private App/ws"):
                pass
        assert refused.value.code == 1008
