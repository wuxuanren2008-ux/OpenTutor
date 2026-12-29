"""Non-sensitive settings for OpenTutor Classroom. Never load the old browser credentials."""
import json
import os
import tempfile
import secrets
import threading
from urllib.parse import urlsplit

import paths

CONFIG_PATH = os.path.join(paths.data_dir(), "classroom-settings.json")
DEFAULTS = {
    "revision": "", "provider": "offline", "subscription_consent": "", "antigravity_model": "", "base_url": "http://127.0.0.1:1234/v1", "model": "local-model",
    "ollama_base_url": "http://127.0.0.1:11434", "ollama_model": "qwen2.5",
    "magpie_model": "", "temperature": 0.4, "timeout": 300,
}
SUBSCRIPTIONS = ("codex", "antigravity")
PROVIDERS = (*SUBSCRIPTIONS, "magpie", "ollama", "openai", "offline")
_lock = threading.RLock()
_session_key = ""
_session_origin = ""


def _check_url(value, local=False):
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        loopback = host in ("localhost", "127.0.0.1", "::1")
        if (not host or parsed.scheme not in ("http", "https") or parsed.username is not None
                or parsed.password is not None or parsed.query or parsed.fragment or
                (not loopback and (local or parsed.scheme != "https")) or not (parsed.port or 1)):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("Ollama 需使用本机地址。远程兼容接口需 HTTPS，请勿在地址中填写密钥。")
    return value.rstrip("/")


def _read():
    data = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            user = json.load(f)
            if isinstance(user, dict):
                data.update({k: user[k] for k in DEFAULTS if k in user})
    except (OSError, ValueError):
        pass
    return data


def get_config():
    with _lock:
        cfg = _read()
        # A copied v2.0 config or ambient environment must never opt someone into a service.
        if (os.getenv("OPEN_TUTOR_PROVIDER") == "offline" or cfg["provider"] not in PROVIDERS
                or (cfg["provider"] in SUBSCRIPTIONS and cfg["subscription_consent"] != cfg["provider"])):
            cfg["provider"] = "offline"
        cfg["base_url"] = _check_url(cfg["base_url"])
        cfg["ollama_base_url"] = _check_url(cfg["ollama_base_url"], local=True)
        # An environment key is bound to the endpoint specified at startup, never a form-supplied URL.
        origin = os.environ.get("OPEN_TUTOR_API_BASE", "").rstrip("/")
        env_key = os.environ.get("OPEN_TUTOR_API_KEY", "") if origin == cfg["base_url"] else ""
        cfg["api_key"] = (_session_key if _session_origin == cfg["base_url"] else "") or env_key
        return cfg


def save_config(patch, *, authorized=False):
    global _session_key, _session_origin
    with _lock:
        cfg = _read()
        for k in ("provider", "base_url", "model", "magpie_model", "ollama_base_url", "ollama_model"):
            if k in patch and isinstance(patch[k], str) and patch[k].strip():
                cfg[k] = patch[k].strip()[:500]
        if cfg["provider"] not in PROVIDERS:
            raise ValueError("模型来源无效")
        if cfg["provider"] in SUBSCRIPTIONS:
            if os.getenv("OPEN_TUTOR_PROVIDER") == "offline":
                raise ValueError("当前实例已限制为离线模式。")
            if not authorized:
                raise ValueError("请到讲解课堂的「模型设置」中授权连接订阅。")
            cfg["subscription_consent"] = cfg["provider"]
            cfg["antigravity_model"] = patch.get("antigravity_model", "") if cfg["provider"] == "antigravity" else ""
        else:
            cfg["subscription_consent"] = ""
            cfg["antigravity_model"] = ""
        if cfg["provider"] == "magpie":
            import gateway
            if cfg.get("magpie_model") not in {r["id"] for r in gateway.models()}:
                raise ValueError("本机 Magpie 未返回此模型。请打开 Magpie 再刷新。")
        cfg["base_url"] = _check_url(cfg["base_url"])
        cfg["ollama_base_url"] = _check_url(cfg["ollama_base_url"], local=True)
        if cfg["provider"] != "openai" or patch.get("api_key") or patch.get("clear_key") or _session_origin != cfg["base_url"]:
            _session_key = str(patch.get("api_key") or "").strip() if cfg["provider"] == "openai" else ""
            _session_origin = cfg["base_url"]
        cfg["revision"] = secrets.token_hex(12)
        root = os.path.dirname(CONFIG_PATH)
        os.makedirs(root, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=root, delete=False, mode="w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(f.name, CONFIG_PATH)
        return get_config()


def public_config():
    cfg = get_config()
    cfg.pop("subscription_consent", None)
    cfg["api_key_set"] = bool(cfg.pop("api_key", ""))
    return cfg
