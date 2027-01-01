import re, subprocess

UNIT_RE = re.compile(r"^[A-Za-z0-9@._:\\-]{1,128}$")
PROPS = "Id,Description,ActiveState,SubState,LoadState,UnitFileState,ActiveEnterTimestampMonotonic,NRestarts"


def _uptime_sec():
    with open("/proc/uptime") as f:
        return float(f.read().split()[0])


def _fmt(sec):
    sec = int(max(0, sec))
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m = sec // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def _show(units):
    units = [u for u in units if UNIT_RE.match(u)]
    if not units:
        return []
    cmd = ["systemctl", "show", f"--property={PROPS}", "--no-pager"] + units
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    up = _uptime_sec()
    res = []
    for block in out.strip().split("\n\n"):
        kv = {}
        for line in block.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k] = v
        if "Id" not in kv:
            continue
        since = 0
        if kv.get("ActiveEnterTimestampMonotonic") and kv.get("ActiveState") == "active":
            try:
                since = up - int(kv["ActiveEnterTimestampMonotonic"]) / 1e6
            except Exception:
                since = 0
        res.append({
            "name": kv.get("Id", ""), "desc": kv.get("Description", ""),
            "state": kv.get("ActiveState", "unknown"), "sub": kv.get("SubState", ""),
            "load": kv.get("LoadState", ""), "enabled": kv.get("UnitFileState", ""),
            "uptime": _fmt(since) if since > 0 else "-",
            "marker": "●" if kv.get("ActiveState") == "active" else "○",
        })
    return res


def key_services():
    from . import config
    return _show(config.KEY_UNITS)


def list_services(query=""):
    cmd = ["systemctl", "list-units", "--type=service", "--all", "--no-legend", "--no-pager", "--plain"]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    res = []
    q = query.lower()
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 4:
            continue
        name, load, active, sub = parts[0], parts[1], parts[2], parts[3]
        desc = parts[4] if len(parts) > 4 else ""
        if q and q not in name.lower() and q not in desc.lower():
            continue
        res.append({"name": name, "load": load, "state": active, "sub": sub, "desc": desc})
    return res


def action(unit, act):
    if not UNIT_RE.match(unit):
        raise ValueError("非法服务名")
    if act not in ("start", "stop", "restart", "reload", "enable", "disable"):
        raise ValueError("非法操作")
    r = subprocess.run(["systemctl", act, unit], capture_output=True, text=True, timeout=30)
    return {"ok": r.returncode == 0, "out": (r.stdout + r.stderr).strip()[:400]}


def journal(unit="", lines=120, since=""):
    lines = max(10, min(int(lines), 2000))
    cmd = ["journalctl", "--no-pager", "-o", "short-iso", "-n", str(lines)]
    if unit:
        if not UNIT_RE.match(unit):
            raise ValueError("非法服务名")
        cmd += ["-u", unit]
    if since:
        cmd += ["--since", since]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        return r.stdout
    except Exception as e:
        return f"读取日志失败: {e}"


def syslog_tail(lines=80):
    lines = max(10, min(int(lines), 500))
    try:
        r = subprocess.run(["tail", "-n", str(lines), "/var/log/syslog"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return r.stdout
    except Exception:
        pass
    return journal(lines=lines)
