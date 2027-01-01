import json, os, threading

BASE_DIR = os.environ.get("SP_BASE_DIR", "/opt/srvpanel")
DATA_DIR = os.path.join(BASE_DIR, "data")
STATIC_DIR = os.path.join(BASE_DIR, "static")
ENV_FILE = os.path.join(DATA_DIR, "srvpanel.env")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")


def _load_env_file():
    """读取 install.sh 写入的 data/srvpanel.env，环境变量优先于文件。"""
    try:
        with open(ENV_FILE) as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())
    except FileNotFoundError:
        pass


_load_env_file()

PORT = int(os.environ.get("SP_PORT", "8090"))
SESSION_TTL = 12 * 3600
ALLOWED_NETS = [x.strip() for x in os.environ.get("SP_ALLOWED_NETS", "127.0.0.1/32,192.168.0.0/24").split(",") if x.strip()]

# 存储：默认 SQLite（零依赖）；SP_DB_DRIVER=mysql 时用 MySQL
DB_DRIVER = os.environ.get("SP_DB_DRIVER", "sqlite").lower()
DB_PATH = os.environ.get("SP_DB_PATH", os.path.join(DATA_DIR, "srvpanel.db"))
DB = dict(
    host=os.environ.get("SP_DB_HOST", "127.0.0.1"),
    port=int(os.environ.get("SP_DB_PORT", "3306")),
    user=os.environ.get("SP_DB_USER", "srvpanel"),
    password=os.environ.get("SP_DB_PASSWORD", ""),
    database=os.environ.get("SP_DB_NAME", "srvpanel"),
    charset="utf8mb4", autocommit=True,
)

# 代理（mihomo）：未安装时相关功能显示为“已停止”，面板其余功能不受影响
MIHOMO_CONFIG = os.environ.get("SP_MIHOMO_CONFIG", "/etc/mihomo/config.yaml")
MIHOMO_PROVIDER = os.environ.get("SP_MIHOMO_PROVIDER", "/etc/mihomo/providers/sub.yaml")
MIHOMO_API = os.environ.get("SP_MIHOMO_API", "http://127.0.0.1:9090")
MIHOMO_PROXY = os.environ.get("SP_MIHOMO_PROXY", "http://127.0.0.1:7890")
PROBE_URL = os.environ.get("SP_PROBE_URL", "http://www.gstatic.com/generate_204")

KEY_UNITS = [x.strip() for x in os.environ.get(
    "SP_KEY_UNITS", "ssh.socket,gdm,mysql,ufw,mihomo,srvpanel,NetworkManager,cron").split(",") if x.strip()]

DEFAULT_SETTINGS = {"auto_direct": True}
_lock = threading.Lock()


def load_settings():
    try:
        with open(SETTINGS_FILE) as f:
            data = json.load(f)
    except Exception:
        data = {}
    out = dict(DEFAULT_SETTINGS)
    out.update(data)
    return out


def save_settings(patch):
    with _lock:
        cur = load_settings()
        cur.update(patch)
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(cur, f, ensure_ascii=False, indent=2)
        os.replace(tmp, SETTINGS_FILE)
        os.chmod(SETTINGS_FILE, 0o600)
        return cur
