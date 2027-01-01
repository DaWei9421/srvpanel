import ipaddress, os
from contextlib import asynccontextmanager
from typing import Optional
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from . import auth, config, db, files_api, monitor, proxy, services, terminal

NETS = [ipaddress.ip_network(n) for n in config.ALLOWED_NETS]


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _allowed(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(addr in n for n in NETS)


@asynccontextmanager
async def lifespan(app):
    os.makedirs(config.DATA_DIR, exist_ok=True)
    os.makedirs(os.path.join(config.STATIC_DIR, "assets"), exist_ok=True)
    try:
        db.init_schema()
    except Exception as e:
        print("[srvpanel] 数据库初始化失败:", e, flush=True)
    monitor.start()
    proxy.start()
    print("[srvpanel] started on :%d" % config.PORT, flush=True)
    yield


app = FastAPI(title="srvpanel", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware("http")
async def guard(request: Request, call_next):
    if not _allowed(_ip(request)):
        return JSONResponse({"detail": "禁止访问：来源 IP 不在允许网段内"}, status_code=403)
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


class LoginBody(BaseModel):
    username: str
    password: str


@app.post("/api/login")
async def login(body: LoginBody, request: Request, response: Response):
    ip = _ip(request)
    token = auth.login(ip, body.username.strip(), body.password)
    if not token:
        db.audit(body.username, ip, "auth", "login_fail")
        raise HTTPException(401, "用户名或密码错误")
    response.set_cookie(auth.COOKIE, token, max_age=config.SESSION_TTL, httponly=True,
                        samesite="lax", path="/")
    db.audit(body.username, ip, "auth", "login")
    return {"ok": True, "user": body.username}


@app.post("/api/logout")
def logout(request: Request, response: Response, user: str = Depends(auth.current_user)):
    token = request.cookies.get(auth.COOKIE)
    auth.logout(token)
    response.delete_cookie(auth.COOKIE, path="/")
    db.audit(user, _ip(request), "auth", "logout")
    return {"ok": True}


@app.get("/api/me")
def me(user: str = Depends(auth.current_user)):
    return {"user": user}


class PasswordBody(BaseModel):
    old: str
    new: str


@app.post("/api/password")
def change_password(body: PasswordBody, request: Request, user: str = Depends(auth.current_user)):
    auth.change_password(user, body.old, body.new)
    db.audit(user, _ip(request), "auth", "password_change")
    return {"ok": True}


# ---------------- 监控 ----------------
@app.get("/api/sys/overview")
def sys_overview(user: str = Depends(auth.current_user)):
    data = monitor.overview()
    try:
        data["services"] = services.key_services()
    except Exception:
        data["services"] = []
    try:
        data["proxy"] = proxy.status()
    except Exception as e:
        data["proxy"] = {"running": False, "error": str(e)}
    return data


# ---------------- 服务与日志 ----------------
@app.get("/api/services")
def get_services(q: Optional[str] = None, user: str = Depends(auth.current_user)):
    if q:
        return {"services": services.list_services(q)[:80]}
    return {"services": services.key_services()}


@app.get("/api/services/all")
def get_all_services(q: str = "", user: str = Depends(auth.current_user)):
    return {"services": services.list_services(q)[:120]}


class UnitAction(BaseModel):
    name: str
    action: str


@app.post("/api/services/action")
def service_action(body: UnitAction, request: Request, user: str = Depends(auth.current_user)):
    try:
        r = services.action(body.name, body.action)
    except ValueError as e:
        raise HTTPException(400, str(e))
    db.audit(user, _ip(request), "services", body.action, body.name, r.get("out", "")[:200])
    if not r["ok"]:
        raise HTTPException(500, r["out"] or "操作失败")
    return r


@app.get("/api/logs")
def get_logs(unit: str = "", lines: int = 120, user: str = Depends(auth.current_user)):
    return {"unit": unit, "text": services.journal(unit=unit, lines=lines)}


@app.get("/api/logs/syslog")
def get_syslog(lines: int = 80, user: str = Depends(auth.current_user)):
    return {"text": services.syslog_tail(lines)}


# ---------------- 代理 ----------------
class ToggleBody(BaseModel):
    on: bool


class SelectBody(BaseModel):
    node: str


@app.get("/api/proxy/status")
def proxy_status(user: str = Depends(auth.current_user)):
    data = proxy.status()
    data["events"] = db.proxy_events(30)
    return data


@app.post("/api/proxy/power")
def proxy_power(body: ToggleBody, request: Request, user: str = Depends(auth.current_user)):
    return proxy.power(body.on, user, _ip(request))


@app.post("/api/proxy/autostart")
def proxy_autostart(body: ToggleBody, request: Request, user: str = Depends(auth.current_user)):
    return proxy.autostart(body.on, user, _ip(request))


@app.post("/api/proxy/select")
def proxy_select(body: SelectBody, request: Request, user: str = Depends(auth.current_user)):
    return proxy.select(body.node, user, _ip(request))


@app.post("/api/proxy/settings")
def proxy_settings(body: ToggleBody, request: Request, user: str = Depends(auth.current_user)):
    return proxy.set_auto_direct(body.on, user, _ip(request))


@app.get("/api/proxy/delaytest")
def proxy_delaytest(user: str = Depends(auth.current_user)):
    return proxy.delay_test()


@app.post("/api/proxy/config/repair")
def proxy_config_repair(request: Request, user: str = Depends(auth.current_user)):
    r = proxy.ensure_config(apply=True)
    db.audit(user, _ip(request), "proxy", "config_repair")
    return r


@app.get("/api/proxy/events")
def proxy_events(limit: int = 30, user: str = Depends(auth.current_user)):
    return {"events": db.proxy_events(limit)}


# ---------------- 设置 / 审计 ----------------
@app.get("/api/settings")
def get_settings(request: Request, user: str = Depends(auth.current_user)):
    s = config.load_settings()
    host = monitor.host_info()
    return {
        "user": user, "port": config.PORT, "allowed_nets": config.ALLOWED_NETS,
        "client_ip": _ip(request), "https": False, "terminal_user": "root",
        "auto_direct": bool(s.get("auto_direct", True)), "host": host,
        "audit": db.audit_recent(20),
    }


# ---------------- 路由挂载 ----------------
app.include_router(files_api.router, dependencies=[Depends(auth.current_user)])
app.include_router(terminal.router)

os.makedirs(os.path.join(config.STATIC_DIR, "assets"), exist_ok=True)
app.mount("/assets", StaticFiles(directory=os.path.join(config.STATIC_DIR, "assets")), name="assets")


@app.get("/{full_path:path}")
def spa(full_path: str):
    if full_path.startswith("api/"):
        raise HTTPException(404, "接口不存在")
    target = os.path.normpath(os.path.join(config.STATIC_DIR, full_path))
    if full_path and target.startswith(config.STATIC_DIR + os.sep) and os.path.isfile(target):
        return FileResponse(target)
    index = os.path.join(config.STATIC_DIR, "index.html")
    if os.path.isfile(index):
        return FileResponse(index)
    return JSONResponse({"detail": "前端尚未构建"}, status_code=503)
