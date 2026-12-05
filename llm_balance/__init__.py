"""Query the remaining balance of the DeepSeek account behind a model profile."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import httpx
import yaml

from chrys.extensions import Extension, ToolError

extension = Extension()

DEFAULT_BASE_URL = "https://api.deepseek.com"
BALANCE_PATH = "/user/balance"
TIMEOUT_SECONDS = 10.0
MAX_ERROR_BODY = 200
CURRENCY_SYMBOLS = {"CNY": "¥", "USD": "$"}


@dataclass(frozen=True)
class _SelectedProfile:
    path: Path
    data: dict[str, Any]
    active: bool


def _config_dir() -> Path:
    """iCode's configuration directory. Tests replace this function."""
    appdata = os.environ.get("APPDATA")
    if os.name == "nt" and appdata:
        return Path(appdata) / "chrys"
    return Path.home() / ".chrys"


def _active_selector() -> str:
    """The id of the profile iCode currently uses, then the persisted pointer."""
    live = os.environ.get("CHRYS_MODEL_PROFILE", "").strip()
    if live:
        return live
    settings = _config_dir() / "settings.yaml"
    try:
        doc = yaml.safe_load(settings.read_text(encoding="utf-8")) or {}
    except OSError, yaml.YAMLError:
        return ""
    if not isinstance(doc, dict):
        return ""
    node: Any = doc
    for part in ("model", "profile", "active"):
        node = node.get(part) if isinstance(node, dict) else None
    if isinstance(node, str):
        return node.strip()
    flat = doc.get("model.profile.active")
    return flat.strip() if isinstance(flat, str) else ""


def _load_profiles() -> tuple[list[tuple[Path, dict[str, Any]]], dict[str, str]]:
    """Read every profile file; track unreadable ones by filename stem."""
    profiles: list[tuple[Path, dict[str, Any]]] = []
    broken: dict[str, str] = {}
    directory = _config_dir() / "models"
    if directory.is_dir():
        for path in sorted(directory.glob("*.yaml")):
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError) as exc:
                broken[path.stem] = f"{path}: {type(exc).__name__}"
                continue
            if not isinstance(data, dict):
                broken[path.stem] = f"{path}: not a mapping"
                continue
            profiles.append((path, data))
    return profiles, broken


def _select_profile(selector: str) -> _SelectedProfile:
    profiles, broken = _load_profiles()
    active = False
    if not selector:
        selector = _active_selector()
        active = True
        if not selector:
            raise ToolError(
                "No active model profile. Choose one in /models, or pass profile=<id or name>.",
                code="no_profile",
            )
    if selector in broken:
        raise ToolError(f"The model profile file cannot be read: {broken[selector]}", code="profile_invalid")
    by_id = [(path, data) for path, data in profiles if str(data.get("id", "")) == selector]
    if by_id:
        return _SelectedProfile(*by_id[0], active)
    by_name = [(path, data) for path, data in profiles if str(data.get("name", "")) == selector]
    if len(by_name) == 1:
        return _SelectedProfile(*by_name[0], active)
    if len(by_name) > 1:
        raise ToolError(
            f"More than one model profile is named {selector!r}; pass the profile id instead.",
            code="ambiguous_profile",
        )
    raise ToolError(f"No model profile matches {selector!r}.", code="profile_not_found")


def _deepseek_origin(profile: dict[str, Any]) -> str:
    """The scheme://host of the profile's base URL, after a DeepSeek check."""
    provider = str(profile.get("provider", "") or "")
    base = str(profile.get("base_url", "") or "").strip().rstrip("/")
    host = ""
    if base:
        try:
            url = httpx.URL(base)
        except (httpx.InvalidURL, ValueError) as exc:
            raise ToolError(
                f"The model profile has an invalid base URL: {type(exc).__name__}.",
                code="profile_invalid",
            ) from exc
        host = url.host or ""
    if provider != "deepseek-openai" and not (host == "api.deepseek.com" or host.endswith(".api.deepseek.com")):
        target = provider or host or "an unknown provider"
        raise ToolError(
            f"Balance is only supported for DeepSeek profiles (this profile uses {target}).",
            code="unsupported_provider",
        )
    if not base:
        return DEFAULT_BASE_URL
    return f"{url.scheme}://{url.host}" + (f":{url.port}" if url.port else "")


def _api_key(profile: dict[str, Any]) -> str:
    key = profile.get("api_key")
    if not isinstance(key, str) or not key.strip():
        raise ToolError(
            "The model profile has no API key. Add one in Settings → Models.",
            code="missing_api_key",
        )
    return key.strip()


async def _fetch_balance(origin: str, profile: dict[str, Any]) -> dict[str, Any]:
    key = _api_key(profile)
    verify = profile.get("verify_ssl", True)
    verify = verify if isinstance(verify, bool) else True
    bypass = profile.get("bypass_proxy", False)
    trust_env = not (isinstance(bypass, bool) and bypass)
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    try:
        async with httpx.AsyncClient(
            timeout=TIMEOUT_SECONDS,
            verify=verify,
            trust_env=trust_env,
            follow_redirects=False,
        ) as client:
            response = await client.get(f"{origin}{BALANCE_PATH}", headers=headers)
    except httpx.TimeoutException as exc:
        raise ToolError(
            "DeepSeek did not answer in time; check the network or proxy.",
            code="unreachable",
        ) from exc
    except httpx.HTTPError as exc:
        raise ToolError(
            f"Could not reach DeepSeek ({type(exc).__name__}).",
            code="unreachable",
        ) from exc
    if response.status_code in (401, 403):
        raise ToolError(
            f"DeepSeek rejected the API key (HTTP {response.status_code}). Check it in Settings → Models.",
            code="unauthorized",
        )
    if not response.is_success:
        body = " ".join(response.text.split())[:MAX_ERROR_BODY]
        raise ToolError(
            f"DeepSeek answered HTTP {response.status_code}: {body}",
            code="http_error",
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise ToolError("DeepSeek returned a body that is not JSON.", code="bad_response") from exc
    if not isinstance(data, dict):
        raise ToolError("DeepSeek returned an unexpected body.", code="bad_response")
    return data


def _money(value: Any) -> str:
    return str(value) if isinstance(value, (str, int, float)) else "?"


def _format_balance(
    profile: dict[str, Any],
    active: bool,
    data: dict[str, Any],
    now: datetime,
) -> str:
    label = str(profile.get("name") or profile.get("id") or "unknown")
    marker = "active" if active else "selected"
    available = data.get("is_available")
    if not isinstance(available, bool):
        raise ToolError("DeepSeek's response is missing 'is_available'.", code="bad_response")
    infos = data.get("balance_infos")
    if not isinstance(infos, list) or not infos:
        raise ToolError("DeepSeek's response has no 'balance_infos' entries.", code="bad_response")
    lines = [
        f"DeepSeek balance — profile: {label} ({marker})",
        f"Available: {'yes' if available else 'no'}",
    ]
    for info in infos:
        if not isinstance(info, dict):
            raise ToolError("DeepSeek returned a malformed balance entry.", code="bad_response")
        currency = str(info.get("currency", "") or "?").strip() or "?"
        symbol = CURRENCY_SYMBOLS.get(currency, f"{currency} ")
        lines.append(
            f"{currency}  total {symbol}{_money(info.get('total_balance'))}  "
            f"(topped up {symbol}{_money(info.get('topped_up_balance'))}, "
            f"granted {symbol}{_money(info.get('granted_balance'))})"
        )
    lines.append(f"fetched at {now.strftime('%Y-%m-%d %H:%M')}")
    return "\n".join(lines)


@extension.tool(requires_approval=False)
async def llm_balance(
    profile: Annotated[str, "Model profile id or name to query; leave empty for the active profile"] = "",
) -> str:
    """Show the remaining balance of the DeepSeek account used by a model profile."""
    selected = _select_profile(profile.strip())
    origin = _deepseek_origin(selected.data)
    data = await _fetch_balance(origin, selected.data)
    return _format_balance(selected.data, selected.active, data, datetime.now(UTC).astimezone())
