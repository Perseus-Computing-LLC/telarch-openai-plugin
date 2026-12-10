"""The inspector template URI is named after the release (issue 22).

In the 0.3.2 retest of 2026-11-28, ChatGPT rendered the inspector with the version badge v0.3.1 while the server
returned the 0.3.2 page: ChatGPT keeps the template it fetched under a ui:// URI and does not fetch it again when
the page changes. The URI was ui://telarch/inspector-v1.html from 0.1.0 to 0.3.2.
"""
from __future__ import annotations

import re

from telarch_testlib import edge_rpc_many

def rpc(method, params):
    return edge_rpc_many([{"jsonrpc": "2.0", "id": 1, "method": method, "params": params}])[0]


def server_version():
    return rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})["result"]["serverInfo"]["version"]


def test_the_template_uri_carries_the_release():
    version = server_version()
    uri = f"ui://telarch/inspector-{version}.html"
    tool = next(t for t in rpc("tools/list", {})["result"]["tools"] if t["name"] == "telarch_open_inspector")
    assert tool["_meta"]["openai/outputTemplate"] == uri
    assert tool["_meta"]["ui"]["resourceUri"] == uri
    assert [r["uri"] for r in rpc("resources/list", {})["result"]["resources"]] == [uri]
    page = rpc("resources/read", {"uri": uri})["result"]["contents"][0]
    assert page["uri"] == uri and version in page["text"]


def test_every_earlier_uri_still_reads_and_returns_the_current_page():
    current = rpc("resources/read", {"uri": f"ui://telarch/inspector-{server_version()}.html"})["result"]["contents"][0]
    for old in ("ui://telarch/inspector-v1.html", "ui://telarch/inspector-0.3.3.html", "ui://telarch/inspector-0.3.2.html", "ui://telarch/inspector-0.3.1.html"):
        page = rpc("resources/read", {"uri": old})["result"]["contents"][0]
        assert page["uri"] == old
        assert page["text"] == current["text"] and page["mimeType"] == current["mimeType"] and page["_meta"] == current["_meta"]


def test_other_uris_are_still_refused():
    for uri in ("ui://telarch/inspector-v2.html", "ui://telarch/inspector-0.3.html", "ui://telarch/inspector-1.2.3.html.x",
                "ui://other/inspector-0.3.3.html", "ui://telarch/inspector-0.3.3.htm", "ui://telarch/../inspector-v1.html"):
        answer = rpc("resources/read", {"uri": uri})
        assert answer["error"]["code"] == -32602, (uri, answer)
