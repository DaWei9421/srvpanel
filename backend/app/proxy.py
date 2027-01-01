import base64, os, re, shutil, subprocess, threading, time
from urllib.parse import quote, unquote
import httpx, yaml
from fastapi import HTTPException
from . import config, db

_state = {
    "ok": None, "fails": 0, "latency": None, "ts": 0, "switched": False,
    "prev_select": None, "egress": None, "egress_ts": 0,
}
_kick = threading.Event()
_started = False
_lock = threading.Lock()
CUSTOM_GROUPS = ("AUTO", "PROXY", "SELECT", "DIRECT", "REJECT")


# ---------------- systemctl ----------------
def _run(*args, timeout=20):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout + r.stderr).strip()
    except Exception as e:
        return 1, str(e)


def is_active(unit="mihomo"):
    rc, out = _run("systemctl", "is-active", unit, timeout=8)
    return out == "active"


def is_enabled(unit="mihomo"):
    rc, out = _run("systemctl", "is-enabled", unit, timeout=8)
    return out in ("enabled", "static", "enabled-runtime")


# ---------------- mihomo API ----------------
def _api(method, path, body=None, timeout=4.0):
    url = config.MIHOMO_API + path
    with httpx.Client(trust_env=False, timeout=timeout) as c:
        r = c.request(method, url, json=body)
        return r.status_code, (r.json() if r.content else None)


def _proxies():
    code, data = _api("GET", "/proxies")
    if code != 200 or not isinstance(data, dict):
        return None
    proxies = data.get("proxies", {})
    # 订阅 provider 里的节点在部分版本只出现在 /providers/proxies
    if "SELECT" in proxies:
        missing = [n for n in proxies["SELECT"].get("all", []) if n not in proxies]
        if missing:
            try:
                code2, prov = _api("GET", "/providers/proxies")
                if code2 == 200 and isinstance(prov, dict):
                    for pv in (prov.get("providers") or {}).values():
                        for item in pv.get("proxies") or []:
                            proxies.setdefault(item["name"], item)
            except Exception:
                pass
    return proxies


def _current_select():
    try:
        code, data = _api("GET", "/proxies/" + quote("SELECT", safe=""))
        if code == 200 and isinstance(data, dict):
            return data.get("now")
    except Exception:
        pass
    return None


def _select_put(name):
    try:
        code, _ = _api("PUT", "/proxies/" + quote("SELECT", safe=""), {"name": name})
        return code in (200, 204)
    except Exception:
        return False


# ---------------- 配置生成 ----------------
def build_groups(auto_direct=True, providers=None, inline_names=None):
    providers = providers or []
    inline_names = inline_names or []
    auto = {
        "name": "AUTO", "type": "url-test", "url": config.PROBE_URL.replace("http://", "https://"),
        "interval": 60, "tolerance": 50, "lazy": False,
    }
    sel = {"name": "SELECT", "type": "select", "proxies": ["PROXY", "AUTO", "DIRECT"] + inline_names}
    if providers:
        auto["use"] = providers
        sel["use"] = providers
    if inline_names:
        auto["proxies"] = inline_names
    return [
        auto,
        {
            "name": "PROXY", "type": "fallback", "url": config.PROBE_URL.replace("http://", "https://"),
            "interval": 30, "lazy": False,
            "proxies": ["AUTO", "DIRECT"] if auto_direct else ["AUTO"],
        },
        sel,
    ]


def ensure_config(apply=False):
    src = config.MIHOMO_CONFIG
    if not os.path.isfile(src):
        return {"ok": False, "skipped": True, "applied": False, "reason": f"未找到 {src}（未安装 mihomo，跳过）"}
    try:
        with open(src) as f:
            data = yaml.safe_load(f) or {}
        providers = list((data.get("proxy-providers") or {}).keys())
        inline_names = [p.get("name") for p in (data.get("proxies") or []) if isinstance(p, dict) and p.get("name")]
        if not providers and not inline_names:
            return {"ok": False, "skipped": True, "applied": False,
                    "reason": "配置里没有节点来源（proxy-providers / proxies），跳过策略组重写"}
        backup = src + ".panelbak"
        if not os.path.exists(backup):
            shutil.copy2(src, backup)
        auto_direct = bool(config.load_settings().get("auto_direct", True))
        data["proxy-groups"] = build_groups(auto_direct, providers, inline_names)
        rules = []
        for r in data.get("rules") or []:
            if isinstance(r, str) and r.upper().startswith("MATCH,"):
                rules.append("MATCH,SELECT")
            else:
                rules.append(r)
        if not any(isinstance(r, str) and r.upper().startswith("MATCH,") for r in rules):
            rules.append("MATCH,SELECT")
        data["rules"] = rules
        tmp = src + ".pantmp"
        with open(tmp, "w") as f:
            yaml.safe_dump(data, f, sort_keys=False, allow_unicode=True, default_flow_style=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, src)
    except Exception as e:
        return {"ok": False, "applied": False, "error": str(e)}
    applied = False
    if apply and is_active():
        try:
            code, _ = _api("PUT", "/configs?force=true", {"path": src}, timeout=8)
            applied = code in (200, 204)
        except Exception:
            applied = False
    return {"ok": True, "applied": applied, "auto_direct": auto_direct}


# ---------------- 探活线程 ----------------
def _check():
    t0 = time.time()
    try:
        r = httpx.get(config.PROBE_URL, proxy=config.MIHOMO_PROXY, timeout=3.0,
                      trust_env=False, follow_redirects=False)
        return (200 <= r.status_code < 400), int((time.time() - t0) * 1000)
    except Exception:
        return False, None


def _egress_refresh():
    now = time.time()
    if _state.get("egress") and now - _state.get("egress_ts", 0) < 300:
        return
    cur = _current_select()
    via_proxy = cur is not None and cur != "DIRECT"
    url = "http://ip-api.com/json/?fields=status,country,regionName,city,isp,query&lang=zh-CN"
    try:
        kw = dict(timeout=6.0, trust_env=False)
        if via_proxy:
            kw["proxy"] = config.MIHOMO_PROXY
        r = httpx.get(url, **kw)
        d = r.json()
        if d.get("status") == "success":
            _state["egress"] = {"ip": d.get("query"), "country": d.get("country"),
                                "region": d.get("regionName"), "city": d.get("city"),
                                "isp": d.get("isp"), "via": "proxy" if via_proxy else "direct"}
            _state["egress_ts"] = now
    except Exception:
        pass


def _node_delay(name):
    """经控制口直接测某节点的延迟，由 mihomo 自己发起，不经过 SELECT 的走向。"""
    try:
        path = "/proxies/" + quote(name, safe="") + "/delay?url=" + quote(config.PROBE_URL, safe="") + "&timeout=3000"
        code, data = _api("GET", path, timeout=6.0)
        if code == 200 and isinstance(data, dict):
            d = data.get("delay")
            if isinstance(d, (int, float)) and d > 0:
                return int(d)
    except Exception:
        pass
    return None


def _upstream_delay(target):
    """测“回退前选路”(PROXY/AUTO/具体节点)的上游链路是否可用，返回延迟 ms 或 None。
    SELECT=DIRECT 时同样有效：延迟测试直连目标节点，而不是走 7890 的当前选路。"""
    proxies = _proxies() or {}
    t = target or "PROXY"
    node = None
    if t == "PROXY":
        n = (proxies.get("PROXY") or {}).get("now")
        if n == "AUTO":
            node = (proxies.get("AUTO") or {}).get("now")
        elif n and n != "DIRECT":
            node = n
        else:
            return None  # fallback 组自身已判定直连，说明其健康检查认为节点全挂
    elif t == "AUTO":
        node = (proxies.get("AUTO") or {}).get("now")
    else:
        node = t if t in proxies else None
    if not node or node in CUSTOM_GROUPS:
        return None
    return _node_delay(node)


def _probe_tick():
    if not is_active("mihomo"):
        with _lock:
            _state.update(ok=None, fails=0, latency=None, ts=time.time(),
                          switched=False, prev_select=None)
        return
    now = time.time()
    with _lock:
        switched = bool(_state.get("switched"))
        target = _state.get("prev_select") or "PROXY"

    if switched:
        # 已自动回退直连：此时 7890 走的是直连，不能再拿它判断节点是否恢复，
        # 必须用控制口直接测“回退前选路”的上游链路。
        ms = _upstream_delay(target)
        with _lock:
            _state["ts"] = now
            if ms:
                if _select_put(target):
                    _state["switched"] = False
                    _state["prev_select"] = None
                    _state["ok"] = True
                    _state["latency"] = ms
                    _state["fails"] = 0
                    label = "自动选路" if target == "PROXY" else target
                    db.proxy_event("ok", "代理恢复", f"上游 {label} 延迟 {ms} ms，已切回 {label}")
            else:
                _state["ok"] = False  # 上游仍不可用，保持直连
                _state["latency"] = None
        _egress_refresh()
        return

    ok, ms = _check()
    with _lock:
        prev = _state.get("ok")
        _state["ts"] = now
        if ok:
            _state["ok"] = True
            _state["latency"] = ms
            _state["fails"] = 0
            if prev is False:
                db.proxy_event("ok", "代理恢复", f"延迟 {ms} ms")
        else:
            _state["fails"] += 1
            if _state["fails"] >= 2:
                became_bad = prev is not False
                _state["ok"] = False
                if became_bad:
                    db.proxy_event("fail", "代理探活失败", "连续 2 次访问 generate_204 失败（超时 3s）")
                if not _state.get("switched") and config.load_settings().get("auto_direct", True):
                    cur = _current_select()
                    if cur and cur != "DIRECT" and _select_put("DIRECT"):
                        _state["switched"] = True
                        _state["prev_select"] = cur
                        db.proxy_event("warn", "已自动回退直连", f"原选路 {cur} → DIRECT；恢复判定改为直测上游链路")
    _egress_refresh()


def _probe_loop():
    _kick.wait(4)
    while True:
        _kick.clear()
        try:
            _probe_tick()
        except Exception:
            pass
        _kick.wait(30)


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_probe_loop, daemon=True, name="proxy-probe").start()


def kick():
    _kick.set()


# ---------------- 状态与操作 ----------------
INFO_NODE_KEYS = ("剩余流量", "套餐到期", "到期时间", "流量重置", "官网", "过期", "续费")


def _is_info_node(name):
    return any(k in name for k in INFO_NODE_KEYS)


def _provider_paths():
    """从 mihomo 配置里读所有订阅文件路径，读不到则退回 SP_MIHOMO_PROVIDER。"""
    paths = []
    try:
        with open(config.MIHOMO_CONFIG) as f:
            data = yaml.safe_load(f) or {}
        for pv in (data.get("proxy-providers") or {}).values():
            p = pv.get("path") if isinstance(pv, dict) else None
            if p:
                paths.append(p)
    except Exception:
        pass
    if not paths:
        paths = [config.MIHOMO_PROVIDER]
    return paths


def _provider_nodes():
    """服务未运行时的节点兜底：订阅文件是 base64 的 v2ray 链接，解析 # 后的名称。"""
    names = []
    for path in _provider_paths():
        try:
            raw = open(path, "rb").read().strip()
        except Exception:
            continue
        try:
            text = base64.b64decode(raw).decode("utf-8", "replace")
        except Exception:
            text = raw.decode("utf-8", "replace")
        for line in text.splitlines():
            line = line.strip()
            if not line or "#" not in line:
                continue
            name = unquote(line.split("#", 1)[1]).strip()
            if name and not _is_info_node(name) and name not in names:
                names.append(name)
    return names


def status():
    running = is_active("mihomo")
    enabled = is_enabled("mihomo")
    nodes, current, auto, api_ok = [], None, None, False
    proxies = _proxies() if running else None
    if proxies:
        api_ok = True
        sel = proxies.get("SELECT", {})
        current = sel.get("now")
        all_names = list(sel.get("all") or [])
        for n in all_names:
            if n in CUSTOM_GROUPS or _is_info_node(n):
                continue
            p = proxies.get(n) or {}
            hist = p.get("history") or []
            delay = hist[-1].get("delay", 0) if hist else 0
            nodes.append({"name": n, "type": p.get("type", ""), "alive": p.get("alive", True), "delay": delay or None})
        pr = proxies.get("PROXY", {})
        auto = {"now": pr.get("now"), "alive": pr.get("alive"), "type": pr.get("type")}
    else:
        nodes = [{"name": n, "type": "", "alive": True, "delay": None} for n in _provider_nodes()]
    with _lock:
        st = dict(_state)
    return {
        "running": running, "autostart": enabled, "api_ok": api_ok,
        "current": current, "auto": auto, "nodes": nodes,
        "probe": {"ok": st["ok"], "fails": st["fails"], "latency": st["latency"], "ts": st["ts"],
                  "switched": st["switched"]},
        "egress": st["egress"],
        "auto_direct": bool(config.load_settings().get("auto_direct", True)),
        "mixed": "127.0.0.1:7890", "controller": "127.0.0.1:9090",
        "config": config.MIHOMO_CONFIG,
    }


def power(on, user="", ip=""):
    if on:
        rc, out = _run("systemctl", "start", "mihomo", timeout=20)
    else:
        rc, out = _run("systemctl", "stop", "mihomo", timeout=20)
    if rc != 0:
        raise HTTPException(500, f"systemctl 执行失败: {out[:200]}")
    if on:
        for _ in range(12):
            if is_active():
                try:
                    code, _ = _api("GET", "/version", timeout=1.5)
                    if code == 200:
                        break
                except Exception:
                    pass
            time.sleep(0.25)
    kick()
    db.proxy_event("info", "代理已启动" if on else "代理已停止", f"by {user}")
    db.audit(user, ip, "proxy", "power", "on" if on else "off")
    return {"ok": True, "running": is_active()}


def autostart(on, user="", ip=""):
    rc, out = _run("systemctl", "enable" if on else "disable", "mihomo", timeout=20)
    if rc != 0:
        raise HTTPException(500, f"systemctl 执行失败: {out[:200]}")
    db.proxy_event("info", "开机自启已开启" if on else "开机自启已关闭", f"by {user}")
    db.audit(user, ip, "proxy", "autostart", "on" if on else "off")
    return {"ok": True, "autostart": is_enabled()}


def select(node, user="", ip=""):
    if not is_active():
        raise HTTPException(400, "代理服务未运行")
    if not node:
        raise HTTPException(400, "未指定节点")
    proxies = _proxies() or {}
    sel = proxies.get("SELECT", {})
    allowed = sel.get("all") or []
    if node not in allowed:
        raise HTTPException(400, "节点不存在")
    if _is_info_node(node):
        raise HTTPException(400, "该条目为订阅提示信息，不可选为节点")
    if not _select_put(node):
        raise HTTPException(500, "切换节点失败")
    with _lock:
        _state["switched"] = False
        _state["prev_select"] = None
    db.proxy_event("info", "切换节点", f"SELECT → {node}（by {user}）")
    db.audit(user, ip, "proxy", "select", node)
    kick()
    return {"ok": True, "current": node}


def delay_test():
    if not is_active():
        raise HTTPException(400, "代理服务未运行")
    try:
        code, data = _api("GET", "/group/AUTO/delay?url=" + quote(config.PROBE_URL, safe="") + "&timeout=3000", timeout=20)
        if code == 200 and isinstance(data, dict):
            return {"ok": True, "delays": data}
    except Exception:
        pass
    raise HTTPException(502, "测速失败")


def set_auto_direct(on, user="", ip=""):
    config.save_settings({"auto_direct": bool(on)})
    r = ensure_config(apply=True)
    db.proxy_event("info", "故障自动回直连已开启" if on else "故障自动回直连已关闭", f"by {user}")
    db.audit(user, ip, "proxy", "auto_direct", "on" if on else "off")
    kick()
    return {"ok": True, "auto_direct": bool(on), "applied": r["applied"]}
