import hmac, secrets, threading, time
import bcrypt
from fastapi import Request, HTTPException
from . import config, db

COOKIE = "sp_session"
_lock = threading.Lock()
_sessions = {}   # token -> {user, exp, ip}
_fails = {}      # ip -> {count, until}

MAX_FAILS = 5
LOCK_SECONDS = 300


def _cleanup():
    now = time.time()
    for k in [k for k, v in _sessions.items() if v["exp"] < now]:
        _sessions.pop(k, None)
    for k in [k for k, v in _fails.items() if v.get("until", 0) < now and v["count"] == 0]:
        _fails.pop(k, None)


def verify(username, password):
    rows = db.query("SELECT username, password_hash FROM srvpanel_users WHERE username=%s", (username,))
    if not rows:
        return False
    try:
        return bcrypt.checkpw(password.encode(), rows[0]["password_hash"].encode())
    except Exception:
        return False


def login(ip, username, password):
    now = time.time()
    with _lock:
        st = _fails.get(ip)
        if st and st.get("until", 0) > now:
            left = int(st["until"] - now)
            raise HTTPException(429, f"登录失败次数过多，请 {left} 秒后重试")
        if verify(username, password):
            token = secrets.token_urlsafe(32)
            _sessions[token] = {"user": username, "exp": now + config.SESSION_TTL, "ip": ip}
            _fails.pop(ip, None)
            _cleanup()
            return token
        st = _fails.setdefault(ip, {"count": 0, "until": 0})
        st["count"] += 1
        if st["count"] >= MAX_FAILS:
            st["until"] = now + LOCK_SECONDS
            st["count"] = 0
        return None


def logout(token):
    _sessions.pop(token, None)


def current_user(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "未登录")
    with _lock:
        s = _sessions.get(token)
        if not s or s["exp"] < time.time():
            _sessions.pop(token, None)
            raise HTTPException(401, "会话已过期")
        return s["user"]


def ws_user(token):
    with _lock:
        s = _sessions.get(token or "")
        if s and s["exp"] > time.time():
            return s["user"]
    return None


def change_password(username, old, new):
    if not verify(username, old):
        raise HTTPException(400, "原密码不正确")
    if len(new) < 8:
        raise HTTPException(400, "新密码至少 8 位")
    h = bcrypt.hashpw(new.encode(), bcrypt.gensalt()).decode()
    db.execute("UPDATE srvpanel_users SET password_hash=%s WHERE username=%s", (h, username))
