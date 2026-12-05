import asyncio
import importlib.util
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

EXTENSION_PATH = Path(os.environ["LLM_BALANCE_EXT"])


def load_extension():
    locations = [str(EXTENSION_PATH.parent)] if EXTENSION_PATH.name == "__init__.py" else None
    spec = importlib.util.spec_from_file_location(
        "_chrys_extension_llm_balance", EXTENSION_PATH, submodule_search_locations=locations
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_extension_declares_the_tool():
    module = load_extension()
    tools = {tool.name: tool for tool in module.extension.tools}
    assert "llm_balance" in tools
    assert tools["llm_balance"].requires_approval is False


@pytest.fixture
def ext(tmp_path, monkeypatch):
    module = load_extension()
    monkeypatch.setattr(module, "_config_dir", lambda: tmp_path)
    monkeypatch.delenv("CHRYS_MODEL_PROFILE", raising=False)
    (tmp_path / "models").mkdir()
    return module


def write_profile(tmp_path, profile_id, **fields):
    data = {"id": profile_id, "name": fields.pop("name", profile_id), **fields}
    (tmp_path / "models" / f"{profile_id}.yaml").write_text(
        yaml.safe_dump(data), encoding="utf-8"
    )


def write_active(tmp_path, profile_id):
    doc = {"model": {"profile": {"active": profile_id}}}
    (tmp_path / "settings.yaml").write_text(yaml.safe_dump(doc), encoding="utf-8")


def test_missing_active_profile(ext):
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "no_profile"


def test_unknown_profile(ext):
    write_profile(ext._config_dir(), "p1", provider="deepseek-openai")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance("missing"))
    assert caught.value.code == "profile_not_found"


def test_ambiguous_profile_name(ext, tmp_path):
    write_profile(tmp_path, "a", name="Same", provider="deepseek-openai")
    write_profile(tmp_path, "b", name="Same", provider="deepseek-openai")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance("Same"))
    assert caught.value.code == "ambiguous_profile"


def test_active_profile_from_env(ext, tmp_path, monkeypatch):
    write_profile(tmp_path, "p1", name="Active One", provider="deepseek-openai")
    monkeypatch.setenv("CHRYS_MODEL_PROFILE", "p1")
    selected = ext._select_profile("")
    assert selected.data["name"] == "Active One"
    assert selected.active is True


def test_active_profile_from_settings(ext, tmp_path):
    write_profile(tmp_path, "p1", name="Settings One", provider="deepseek-openai")
    write_active(tmp_path, "p1")
    selected = ext._select_profile("")
    assert selected.data["name"] == "Settings One"


def test_broken_profile_file(ext, tmp_path):
    (tmp_path / "models" / "broken.yaml").write_text("not: [valid", encoding="utf-8")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance("broken"))
    assert caught.value.code == "profile_invalid"


def test_unsupported_provider(ext, tmp_path):
    write_profile(tmp_path, "p1", provider="openai", base_url="https://api.openai.com", api_key="sk-test")
    write_active(tmp_path, "p1")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "unsupported_provider"


def test_missing_api_key(ext, tmp_path):
    write_profile(tmp_path, "p1", provider="deepseek-openai", base_url="https://api.deepseek.com")
    write_active(tmp_path, "p1")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "missing_api_key"


def test_origin_strips_path(ext):
    assert (
        ext._deepseek_origin({"provider": "deepseek-openai", "base_url": "https://api.deepseek.com/v1"})
        == "https://api.deepseek.com"
    )
    assert ext._deepseek_origin({"provider": "deepseek-openai", "base_url": ""}) == "https://api.deepseek.com"


class _Server:
    def __init__(self):
        self.status = 200
        self.body = "{}"
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.requests.append(
                    {"path": self.path, "auth": self.headers.get("Authorization")}
                )
                payload = outer.body.encode("utf-8")
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def server():
    instance = _Server()
    yield instance
    instance.close()


BALANCE = {
    "is_available": True,
    "balance_infos": [
        {
            "currency": "CNY",
            "total_balance": "110.00",
            "granted_balance": "10.00",
            "topped_up_balance": "100.00",
        }
    ],
}


def deepseek_profile(tmp_path, server, *, key="sk-test", name="DeepSeek V3"):
    write_profile(
        tmp_path,
        "p1",
        name=name,
        provider="deepseek-openai",
        base_url=server.base_url,
        api_key=key,
        bypass_proxy=True,
    )
    write_active(tmp_path, "p1")


def test_single_currency(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = json.dumps(BALANCE)
    out = asyncio.run(ext.llm_balance())
    assert "profile: DeepSeek V3 (active)" in out
    assert "Available: yes" in out
    assert "CNY  total ¥110.00  (topped up ¥100.00, granted ¥10.00)" in out
    assert server.requests[0]["path"] == "/user/balance"
    assert server.requests[0]["auth"] == "Bearer sk-test"


def test_multiple_currencies(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = json.dumps(
        {
            "is_available": True,
            "balance_infos": [
                {"currency": "CNY", "total_balance": "10.00", "granted_balance": "1.00", "topped_up_balance": "9.00"},
                {"currency": "USD", "total_balance": "2.50", "granted_balance": "0.50", "topped_up_balance": "2.00"},
            ],
        }
    )
    out = asyncio.run(ext.llm_balance())
    assert "CNY  total ¥10.00" in out
    assert "USD  total $2.50" in out


def test_unavailable_account(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = json.dumps({"is_available": False, "balance_infos": BALANCE["balance_infos"]})
    out = asyncio.run(ext.llm_balance())
    assert "Available: no" in out


def test_selected_profile_marker(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = json.dumps(BALANCE)
    out = asyncio.run(ext.llm_balance("p1"))
    assert "(selected)" in out


def test_unauthorized(ext, tmp_path, server):
    deepseek_profile(tmp_path, server, key="sk-secret")
    server.status = 401
    server.body = "{}"
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "unauthorized"
    assert "sk-secret" not in str(caught.value)


def test_http_error(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.status = 500
    server.body = "boom"
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "http_error"
    assert "500" in str(caught.value)


def test_bad_json(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = "not json"
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "bad_response"


def test_missing_balance_entries(ext, tmp_path, server):
    deepseek_profile(tmp_path, server)
    server.body = json.dumps({"is_available": True})
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "bad_response"


def test_unreachable(ext, tmp_path):
    write_profile(
        tmp_path,
        "p1",
        provider="deepseek-openai",
        base_url="http://127.0.0.1:1",
        api_key="sk-test",
        bypass_proxy=True,
    )
    write_active(tmp_path, "p1")
    with pytest.raises(ext.ToolError) as caught:
        asyncio.run(ext.llm_balance())
    assert caught.value.code == "unreachable"
