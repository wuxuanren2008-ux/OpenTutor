"""Consent belongs to this installation. Only official CLIs manage sign-in and credentials."""
from __future__ import annotations

import os
import secrets
import subprocess
import tempfile
import threading
import time
import webbrowser

import antigravity
import config
import subscription

_guard = threading.RLock()
_current = None
_RUNNING = {"checking","waiting","verifying"}
_DOCS = {
    "codex": "https://developers.openai.com/codex/cli/",
    "antigravity": "https://antigravity.google/docs/install/",
}


def _service(name):
    if name not in config.SUBSCRIPTIONS:
        raise ValueError("请选择有效的订阅服务。")
    return subscription if name == "codex" else antigravity


def _clear_quota():
    subscription.revoke_requests()
    antigravity.invalidate_limits()
    subscription.invalidate_limits()


def _forget():
    global _current
    if _current is not None:
        _current["stop"].set()
    _current = None


def clear():
    with _guard:
        _forget()
        _clear_quota()


def _publish(task,stage,note,**extra):
    with _guard:
        if _current is not task or task["stop"].is_set():
            return False
        task.update(stage=stage,note=note,**extra)
        return True


def _browser_login(exe, task):
    # No login URL, code, cookie or account identifier passes through the UI or server logs.
    if not _publish(task, "waiting","请在系统浏览器中完成官方登录。回到这里后会自动检查。"):
        return False
    with tempfile.TemporaryDirectory(prefix="ot-login-") as tmp:
        proc = subprocess.Popen([exe,"login"], cwd=tmp,env=subscription._environment(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=subscription.NO_WINDOW)
        try:
            end=time.monotonic()+180
            while proc.poll() is None:
                if task["stop"].wait(.2) or time.monotonic()>=end or subscription._CLOSING.is_set():
                    return False
            return proc.returncode == 0
        finally:
            # The browser belongs to the user. Only close our own CLI process.
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def _check(task,allow_login):
    provider=task["provider"]
    service=_service(provider)
    try:
        if task["stop"].is_set():
            return
        exe=service.locate()
        if not exe:
            _publish(task,"missing","未找到官方 CLI。按安装指南完成安装，重开 OpenTutor 后再连接。")
            return
        info=service.status()
        if not info.get("logged_in"):
            if not allow_login:
                _publish(task,"login_required","未检测到订阅登录。点击下方按钮，在浏览器中完成登录。")
                return
            if not _browser_login(exe,task):
                _publish(task,"login_required","登录未完成或已超时。请重试，也可在终端登录后重新检查。")
                return
            if not _publish(task,"verifying","正在向官方 CLI 核实登录结果…"):
                return
            if not service.status().get("logged_in"):
                _publish(task,"login_required","尚未确认订阅登录。请确认使用的是订阅账号，再重新检查。")
                return
        if not _publish(task,"verifying","登录有效，正在确认可用模型…"):
            return
        rows=[]
        if provider=="antigravity":
            rows=service.models()
            if not rows:
                _publish(task,"failed","反重力没有返回可用模型。请检查网络与订阅，再重新检查。")
                return
            current = config.get_config().get("antigravity_model")
            model = current if current in {r["id"] for r in rows} else service.default_model(rows)
        else:
            model = service.configured_model() or "Codex 默认模型"
        _publish(task,"ready","已确认本机登录。点击「授权并使用」后才会连接 OpenTutor。",
                 models=rows,model=model,expires=time.monotonic()+240)
    except Exception:
        _publish(task,"failed","检查订阅失败。请确认官方 CLI 已安装并能正常登录。")


def _public():
    task = _current
    if task is None:
        return {"stage":"idle"}
    if task["stage"]=="ready" and time.monotonic()>task["expires"]:
        _forget()
        return {"stage":"expired","note":"本次登录检查已过期，请重新检查。"}
    return {key:task[key] for key in ("id","stage","provider","note","models","model") if key in task}


def read():
    with _guard:
        return _public()


def _matched(body):
    if (_current is None or body.get("id")!=_current["id"] or body.get("provider")!=_current["provider"]):
        raise ValueError("连接状态已经变化，请重新检查。")
    return _current


def change(action,body):
    global _current
    provider=body.get("provider")
    with _guard:
        if action=="disconnect":
            _forget()
            config.save_config({"provider":"offline","clear_key":True})
            _clear_quota()
            return config.public_config()
        if action=="cancel":
            if _current is None:
                return _public()
            _matched(body)
            _forget()
            return _public()
        _service(provider)
        if action=="guide":
            return {"opened":bool(webbrowser.open(_DOCS[provider]))}
        if os.getenv("OPEN_TUTOR_PROVIDER")=="offline":
            raise ValueError("当前应用只能离线使用。")
        if action in ("check","login"):
            if _current and _current["stage"] in _RUNNING:
                if _current["provider"]==provider:
                    return _public()
                raise ValueError("请先取消另一个登录请求。")
            if action=="login" and _matched(body)["stage"]!="login_required":
                raise ValueError("请先检查本机登录状态。")
            _forget()
            task={"id":secrets.token_hex(16),"stage":"checking","note":"正在检查本机登录…",
                  "provider":provider,"stop":threading.Event()}
            _current=task
            worker=threading.Thread(target=_check,args=(task,action=="login"),daemon=True)
            worker.start()
            return _public()
        if action=="authorize":
            task=_matched(body)
            if task["stage"]!="ready" or body.get("consent") is not True or time.monotonic()>task["expires"]:
                raise ValueError("请重新检查登录，确认授权后连接。")
            patch={"provider":provider}
            if provider=="antigravity":
                model=body.get("model")
                if model not in {r["id"] for r in task["models"]}:
                    raise ValueError("请选择反重力返回的可用模型。")
                patch["antigravity_model"]=model
            config.save_config(patch,authorized=True)
            _forget()
            _clear_quota()
            return config.public_config()
    raise ValueError("未知的连接操作。")


def limits(refresh=False):
    cfg=config.get_config()
    kind=cfg["provider"]
    if kind=="codex":
        info=subscription.limits(refresh)
    elif kind=="antigravity":
        info=antigravity.limits(cfg["antigravity_model"],refresh)
    else:
        info={"logged_in":False,"windows":[],"note":"尚未连接订阅。","checked":int(time.time())}
    latest=config.get_config()
    if (latest["provider"],latest["antigravity_model"]) != (kind,cfg["antigravity_model"]):
        raise ValueError("订阅已切换。")
    return {**info,"provider":kind}
