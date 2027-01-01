"""初始化数据库表、管理员账号，并尝试修正 mihomo 策略组。
由 install.sh 调用，也可手动运行：sudo /opt/srvpanel/.venv/bin/python /opt/srvpanel/init_db.py
"""
import os, pwd, secrets, sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import bcrypt

from app import config, db, proxy


def cred_path():
    p = os.environ.get("SP_CRED_FILE")
    if p:
        return p
    su = os.environ.get("SUDO_USER")
    if su:
        try:
            return os.path.join(pwd.getpwnam(su).pw_dir, "srvpanel-credentials.txt")
        except KeyError:
            pass
    return os.path.join(os.path.expanduser("~"), "srvpanel-credentials.txt")


def ensure_mysql_database():
    import pymysql
    d = dict(config.DB)
    name = d.pop("database")
    d.pop("autocommit", None)
    try:
        c = pymysql.connect(**d)
        with c.cursor() as cur:
            cur.execute(f"CREATE DATABASE IF NOT EXISTS `{name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci")
        c.close()
    except Exception as e:
        print(f"[init] 无法连接 MySQL 或建库失败：{e}", file=sys.stderr)
        print("[init] 请确认 MySQL 已运行、账号有建库权限；或改用 SQLite（install.sh --db sqlite）", file=sys.stderr)
        sys.exit(1)


def main():
    if config.DB_DRIVER == "mysql":
        ensure_mysql_database()
    db.init_schema()
    store = "MySQL " + config.DB.get("database", "") if config.DB_DRIVER == "mysql" else "SQLite " + config.DB_PATH
    print(f"[init] 存储后端：{store}，表已就绪")

    username = (os.environ.get("SP_ADMIN_USER") or "").strip() or "webadmin"
    row = db.query("SELECT id FROM srvpanel_users WHERE username=%s", (username,))
    if row:
        print(f"[init] 管理员 {username} 已存在，保留原密码")
        return
    pw = os.environ.get("SP_ADMIN_PASSWORD") or "".join(
        secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789") for _ in range(16))
    h = bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()
    db.execute("INSERT INTO srvpanel_users (username, password_hash) VALUES (%s,%s)", (username, h))
    cp = cred_path()
    try:
        with open(cp, "w") as f:
            f.write(f"""srvpanel 面板登录凭据
========================
URL       : http://<服务器IP>:{config.PORT}
用户名    : {username}
密码      : {pw}
生成时间  : {__import__('time').strftime('%Y-%m-%d %H:%M:%S')}
登录后可在「设置」页修改密码
""")
        os.chmod(cp, 0o600)
        print(f"[init] 已创建管理员 {username}，凭据写入 {cp}")
    except OSError as e:
        print(f"[init] 已创建管理员 {username}，但写凭据文件失败（{e}）")
        print(f"[init] 用户名：{username}  密码：{pw}")
    if os.environ.get("SUDO_USER"):
        try:
            u = pwd.getpwnam(os.environ["SUDO_USER"])
            os.chown(cp, u.pw_uid, u.pw_gid)
        except Exception:
            pass

    try:
        r = proxy.ensure_config(apply=True)
        if r.get("applied"):
            print("[init] mihomo 策略组已更新（AUTO + PROXY 兜底 + SELECT）")
        elif r.get("skipped"):
            print(f"[init] 跳过 mihomo 配置：{r.get('reason')}")
        elif r.get("error"):
            print(f"[init] mihomo 策略组更新失败：{r.get('error')}")
    except Exception as e:
        print(f"[init] mihomo 配置处理异常（不影响面板启动）：{e}")


if __name__ == "__main__":
    main()
