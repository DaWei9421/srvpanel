import os, sqlite3, threading
from . import config

_local = threading.local()


def _is_sqlite():
    return config.DB_DRIVER == "sqlite"


def conn():
    c = getattr(_local, "c", None)
    if c is None:
        if _is_sqlite():
            os.makedirs(os.path.dirname(os.path.abspath(config.DB_PATH)), exist_ok=True)
            c = sqlite3.connect(config.DB_PATH, isolation_level=None)
            c.row_factory = sqlite3.Row
        else:
            import pymysql
            c = pymysql.connect(**config.DB)
        _local.c = c
    elif not _is_sqlite():
        c.ping(reconnect=True)
    return c


def _sql(sql):
    return sql.replace("%s", "?") if _is_sqlite() else sql


def query(sql, args=()):
    c = conn()
    if _is_sqlite():
        cur = c.execute(_sql(sql), args)
        return [dict(r) for r in cur.fetchall()]
    import pymysql.cursors
    with c.cursor(pymysql.cursors.DictCursor) as cur:
        cur.execute(sql, args)
        return cur.fetchall()


def execute(sql, args=()):
    c = conn()
    if _is_sqlite():
        cur = c.execute(_sql(sql), args)
        return cur.lastrowid
    with c.cursor() as cur:
        cur.execute(sql, args)
        return cur.lastrowid


_MYSQL_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS srvpanel_users (
        id INT AUTO_INCREMENT PRIMARY KEY,
        username VARCHAR(64) NOT NULL UNIQUE,
        password_hash VARCHAR(128) NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        updated_at DATETIME DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS srvpanel_audit (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        ts DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3),
        user VARCHAR(64), ip VARCHAR(64),
        module VARCHAR(32), action VARCHAR(64), target TEXT, note VARCHAR(255),
        KEY idx_audit_ts (ts)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
    """CREATE TABLE IF NOT EXISTS srvpanel_proxy_events (
        id BIGINT AUTO_INCREMENT PRIMARY KEY,
        ts DATETIME(3) DEFAULT CURRENT_TIMESTAMP(3),
        level VARCHAR(16), event VARCHAR(64), detail VARCHAR(255),
        KEY idx_pe_ts (ts)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4""",
]

_SQLITE_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS srvpanel_users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT NOT NULL UNIQUE,
        password_hash TEXT NOT NULL,
        created_at TEXT DEFAULT (datetime('now', 'localtime')),
        updated_at TEXT DEFAULT (datetime('now', 'localtime'))
    )""",
    """CREATE TABLE IF NOT EXISTS srvpanel_audit (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT DEFAULT (datetime('now', 'localtime')),
        user TEXT, ip TEXT, module TEXT, action TEXT, target TEXT, note TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS srvpanel_proxy_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT DEFAULT (datetime('now', 'localtime')),
        level TEXT, event TEXT, detail TEXT
    )""",
]


def init_schema():
    c = conn()
    if _is_sqlite():
        for sql in _SQLITE_SCHEMA:
            c.execute(sql)
        return
    with c.cursor() as cur:
        for sql in _MYSQL_SCHEMA:
            cur.execute(sql)


def audit(user, ip, module, action, target="", note=""):
    try:
        execute(
            "INSERT INTO srvpanel_audit (user, ip, module, action, target, note) VALUES (%s,%s,%s,%s,%s,%s)",
            (user, ip, module, action, str(target)[:2000], str(note)[:255]),
        )
    except Exception:
        pass


def audit_recent(limit=20):
    if _is_sqlite():
        return query(
            "SELECT substr(ts, 6, 14) AS ts, user, ip, module, action, target "
            "FROM srvpanel_audit ORDER BY id DESC LIMIT %s", (int(limit),))
    return query(
        "SELECT DATE_FORMAT(ts, '%%m-%%d %%H:%%i:%%s') AS ts, user, ip, module, action, target "
        "FROM srvpanel_audit ORDER BY id DESC LIMIT %s", (int(limit),))


def proxy_event(level, event, detail=""):
    try:
        execute(
            "INSERT INTO srvpanel_proxy_events (level, event, detail) VALUES (%s,%s,%s)",
            (level, event, str(detail)[:255]),
        )
    except Exception:
        pass


def proxy_events(limit=40):
    if _is_sqlite():
        return query(
            "SELECT id, substr(ts, 6, 14) AS ts, level, event, detail "
            "FROM srvpanel_proxy_events ORDER BY id DESC LIMIT %s", (int(limit),))
    return query(
        "SELECT id, DATE_FORMAT(ts, '%%m-%%d %%H:%%i:%%s') AS ts, level, event, detail "
        "FROM srvpanel_proxy_events ORDER BY id DESC LIMIT %s", (int(limit),))
