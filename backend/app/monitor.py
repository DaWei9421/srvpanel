import collections, os, socket, subprocess, threading, time
import psutil
from . import config

HIST = collections.deque(maxlen=1800)   # 2s 采样，保留约 1 小时
_latest = {"cores": [], "procs": [], "net": {"iface": "", "rx": 0.0, "tx": 0.0}}
_prev_net = {}
_started = False
_lock = threading.Lock()


def _net_iface():
    try:
        for name, addrs in psutil.net_if_addrs().items():
            for a in addrs:
                if a.family == socket.AF_INET and a.address == config.ALLOWED_NETS[1].split("/")[0].rsplit(".", 1)[0] + ".199":
                    return name
    except Exception:
        pass
    stats = psutil.net_if_stats()
    best = ""
    for name, st in stats.items():
        if st.isup and not name.startswith(("lo", "docker", "veth", "br-")):
            return name
    return best or "lo"


IFACE = _net_iface()


def _temps():
    out = []
    try:
        for chip, entries in (psutil.sensors_temperatures() or {}).items():
            for e in entries:
                if e.current is None:
                    continue
                out.append({"chip": chip, "label": e.label or chip, "current": round(e.current, 1),
                            "high": e.high, "critical": e.critical})
    except Exception:
        pass
    return out


def _disk_temps():
    out = []
    for n in ("nvme", "drivetemp", "hdd"):
        try:
            for chip, entries in (psutil.sensors_temperatures() or {}).items():
                if chip.startswith(n):
                    for e in entries:
                        if e.current is not None:
                            out.append(round(e.current, 1))
        except Exception:
            pass
    return out


def _sample_once():
    now = time.time()
    cpu = psutil.cpu_percent(interval=None)
    per = psutil.cpu_percent(interval=None, percpu=True)
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    nio = psutil.net_io_counters(pernic=True).get(IFACE)
    rx = tx = 0.0
    if nio:
        prev = _prev_net.get(IFACE)
        if prev:
            dt = max(0.1, now - prev[0])
            rx = round(max(0, nio.bytes_recv - prev[1]) / dt / 1048576, 3)
            tx = round(max(0, nio.bytes_sent - prev[2]) / dt / 1048576, 3)
        _prev_net[IFACE] = (now, nio.bytes_recv, nio.bytes_sent)
    entry = {"t": now, "cpu": round(cpu, 1), "mem": round(vm.percent, 1), "rx": rx, "tx": tx}
    with _lock:
        HIST.append(entry)
        _latest["cores"] = [round(c, 1) for c in per]
        _latest["net"] = {"iface": IFACE, "rx": rx, "tx": tx}

    # 进程 TOP（cpu_percent 依赖 psutil 的进程缓存，第二次起准确）
    procs = []
    for p in psutil.process_iter(["pid", "name", "username", "cpu_percent", "memory_info"]):
        try:
            info = p.info
            mem = info["memory_info"].rss if info["memory_info"] else 0
            procs.append({"pid": info["pid"], "name": info["name"] or "?",
                          "user": info["username"] or "?", "cpu": round(info["cpu_percent"] or 0, 1),
                          "mem": round(mem / 1048576, 1)})
        except Exception:
            continue
    procs.sort(key=lambda x: (-x["cpu"], -x["mem"]))
    with _lock:
        _latest["procs"] = procs[:8]


def _loop():
    psutil.cpu_percent(interval=None)
    psutil.cpu_percent(interval=None, percpu=True)
    psutil.process_iter(["pid"])
    # 预热进程 cpu_percent 缓存
    for p in psutil.process_iter(["pid", "cpu_percent"]):
        pass
    while True:
        try:
            _sample_once()
        except Exception:
            pass
        time.sleep(2)


def start():
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, daemon=True, name="sampler").start()


def _fmt_uptime(sec):
    sec = int(sec)
    d, sec = divmod(sec, 86400)
    h, sec = divmod(sec, 3600)
    m = sec // 60
    if d:
        return f"{d} 天 {h} 小时"
    if h:
        return f"{h} 小时 {m} 分"
    return f"{m} 分钟"


def host_info():
    os_name = "Linux"
    try:
        with open("/etc/os-release") as f:
            for line in f:
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')
                    break
    except Exception:
        pass
    kernel = ""
    try:
        kernel = os.uname().release
    except Exception:
        pass
    cpu_model = ""
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    cpu_model = line.split(":", 1)[1].strip()
                    break
    except Exception:
        pass
    ips = []
    try:
        for name, addrs in psutil.net_if_addrs().items():
            if name == "lo":
                continue
            for a in addrs:
                if a.family == socket.AF_INET:
                    ips.append({"iface": name, "ip": a.address})
    except Exception:
        pass
    primary_ip = next((x["ip"] for x in ips if x["iface"] == IFACE), ips[0]["ip"] if ips else "")
    return {
        "hostname": socket.gethostname(), "os": os_name, "kernel": kernel,
        "cpu_model": cpu_model, "cores": psutil.cpu_count(logical=True),
        "ips": ips, "ip": primary_ip, "iface": IFACE,
        "boot": psutil.boot_time(), "uptime": _fmt_uptime(time.time() - psutil.boot_time()),
    }


def _disks():
    out = []
    seen = set()
    for part in psutil.disk_partitions(all=False):
        if part.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay", "efivarfs"):
            continue
        if part.device in seen:
            continue
        seen.add(part.device)
        try:
            u = psutil.disk_usage(part.mountpoint)
        except Exception:
            continue
        out.append({"device": part.device, "mount": part.mountpoint, "fstype": part.fstype,
                    "total": round(u.total / 2**30, 1), "used": round(u.used / 2**30, 1),
                    "free": round(u.free / 2**30, 1), "pct": round(u.percent, 1)})
    return out


def _history(points=120):
    with _lock:
        data = list(HIST)
    if not data:
        return {"times": [], "cpu": [], "mem": [], "rx": [], "tx": []}
    if len(data) > points:
        step = len(data) / points
        buckets = []
        for i in range(points):
            a = int(i * step)
            b = max(a + 1, int((i + 1) * step))
            chunk = data[a:b]
            if not chunk:
                continue
            buckets.append({
                "t": chunk[-1]["t"],
                "cpu": round(sum(c["cpu"] for c in chunk) / len(chunk), 1),
                "mem": round(chunk[-1]["mem"], 1),
                "rx": round(sum(c["rx"] for c in chunk) / len(chunk), 3),
                "tx": round(sum(c["tx"] for c in chunk) / len(chunk), 3),
            })
        data = buckets
    return {
        "times": [time.strftime("%H:%M:%S", time.localtime(d["t"])) for d in data],
        "cpu": [d["cpu"] for d in data],
        "mem": [d["mem"] for d in data],
        "rx": [d["rx"] for d in data],
        "tx": [d["tx"] for d in data],
    }


def _disk_io():
    try:
        io = psutil.disk_io_counters()
        return {"read": round(io.read_bytes / 2**30, 1), "write": round(io.write_bytes / 2**30, 1)}
    except Exception:
        return {"read": 0, "write": 0}


def overview():
    with _lock:
        cores = list(_latest["cores"])
        procs = list(_latest["procs"])
        last = HIST[-1] if HIST else {"cpu": 0, "mem": 0, "rx": 0, "tx": 0}
    vm = psutil.virtual_memory()
    sm = psutil.swap_memory()
    freq = 0.0
    try:
        f = psutil.cpu_freq()
        if f:
            freq = round(f.current / 1000, 2)
    except Exception:
        pass
    load = os.getloadavg()
    temps = _temps()
    cpu_temp = None
    for t in temps:
        if "coretemp" in t["chip"] or "k10temp" in t["chip"] or "cpu" in t["chip"].lower():
            cpu_temp = t["current"]
            break
    if cpu_temp is None and temps:
        cpu_temp = temps[0]["current"]
    disks = _disks()
    root_disk = next((d for d in disks if d["mount"] == "/"), disks[0] if disks else None)
    hist = _history()
    return {
        "host": host_info(),
        "stats": {
            "cpu": last["cpu"], "freq": freq, "load1": round(load[0], 2), "load": " ".join(f"{x:.2f}" for x in load),
            "memUsed": round((vm.total - vm.available) / 2**30, 2), "memTotal": round(vm.total / 2**30, 2),
            "memPct": round(vm.percent, 1), "memAvail": round(vm.available / 2**30, 2),
            "cache": round((getattr(vm, "buffers", 0) + getattr(vm, "cached", 0)) / 2**30, 2),
            "swapUsed": round(sm.used / 2**30, 2), "swapTotal": round(sm.total / 2**30, 2), "swapPct": round(sm.percent, 1),
            "diskUsed": root_disk["used"] if root_disk else 0, "diskTotal": root_disk["total"] if root_disk else 0,
            "diskPct": root_disk["pct"] if root_disk else 0,
            "temp": cpu_temp, "temps": temps, "diskTemps": _disk_temps(),
            "netRx": last["rx"], "netTx": last["tx"], "iface": IFACE,
            "procs": psutil.pids().__len__(), "uptime": _fmt_uptime(time.time() - psutil.boot_time()),
            "diskIo": _disk_io(),
        },
        "cores": cores,
        "procs": procs,
        "disks": disks,
        "series": hist,
        "ts": int(time.time()),
    }
