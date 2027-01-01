#!/usr/bin/env bash
# srvpanel 一键部署 / 升级脚本
# 用法：sudo ./install.sh [选项]     （不带 --db 参数重复执行 = 原地升级，保留数据与配置）
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="${SP_INSTALL_DIR:-/opt/srvpanel}"
ENV_FILE="$DEST/data/srvpanel.env"
SERVICE="srvpanel"

PORT=""; NETS=""
DB_DRIVER=""; DB_HOST=""; DB_PORT=""; DB_USER=""; DB_PASSWORD=""; DB_NAME=""
ADMIN_USER=""; ADMIN_PASSWORD=""
PIP_INDEX=""; NO_START=0

usage() {
  cat <<'EOF'
用法：sudo ./install.sh [选项]

  --port N              面板监听端口（默认 8090）
  --allowed-nets LIST   允许访问的网段，逗号分隔（默认 127.0.0.1/32,192.168.0.0/24）
  --db sqlite|mysql     存储后端（默认 sqlite；升级时默认沿用原配置）
  --db-host H           MySQL 主机（默认 127.0.0.1）
  --db-port P           MySQL 端口（默认 3306）
  --db-user U           MySQL 用户
  --db-password PW      MySQL 密码
  --db-name N           MySQL 库名（默认 srvpanel）
  --admin-user U        管理员用户名（默认 webadmin）
  --admin-password PW   指定初始密码（默认随机生成 16 位）
  --pip-index URL       pip 镜像源（例如 https://mirrors.aliyun.com/pypi/simple/）
  --no-start            只安装/升级，不启动服务
  -h, --help            显示本帮助

需要：Linux + systemd + python3 (>=3.10)。mihomo 为可选组件，未安装时面板代理模块显示为“已停止”。
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:-}"; shift 2 ;;
    --allowed-nets) NETS="${2:-}"; shift 2 ;;
    --db) DB_DRIVER="${2:-}"; shift 2 ;;
    --db-host) DB_HOST="${2:-}"; shift 2 ;;
    --db-port) DB_PORT="${2:-}"; shift 2 ;;
    --db-user) DB_USER="${2:-}"; shift 2 ;;
    --db-password) DB_PASSWORD="${2:-}"; shift 2 ;;
    --db-name) DB_NAME="${2:-}"; shift 2 ;;
    --admin-user) ADMIN_USER="${2:-}"; shift 2 ;;
    --admin-password) ADMIN_PASSWORD="${2:-}"; shift 2 ;;
    --pip-index) PIP_INDEX="${2:-}"; shift 2 ;;
    --no-start) NO_START=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "未知选项：$1（--help 查看帮助）" >&2; exit 1 ;;
  esac
done

if [ "$(id -u)" -ne 0 ]; then
  echo "[!] 需要 root 权限，尝试用 sudo 重新执行..."
  exec sudo -E bash "$0" "$@"
fi

say() { printf '\033[1;36m[srvpanel]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[srvpanel] %s\033[0m\n' "$*" >&2; exit 1; }

command -v systemctl >/dev/null || die "未找到 systemd（systemctl），本脚本仅支持 systemd 系统"

# ---------- Python 检查 ----------
PY="$(command -v python3 || true)"
[ -n "$PY" ] || die "未找到 python3，请先安装 python3（>=3.10）"
"$PY" - <<'EOF' || die "python3 版本过低，需要 >= 3.10"
import sys
sys.exit(0 if sys.version_info >= (3, 10) else 1)
EOF
if ! "$PY" -c 'import venv, ensurepip' >/dev/null 2>&1; then
  say "安装 python3-venv / python3-pip ..."
  if command -v apt-get >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-pip
  elif command -v dnf >/dev/null; then
    dnf install -y -q python3-pip
  elif command -v yum >/dev/null; then
    yum install -y -q python3-pip
  else
    die "缺少 python3-venv，请手动安装后重试"
  fi
fi

# ---------- 读取旧配置（升级时沿用） ----------
OLD_DRIVER=""; OLD_HOST=""; OLD_PORT=""; OLD_USER=""; OLD_PASSWORD=""; OLD_NAME=""; OLD_NETS=""
if [ -f "$ENV_FILE" ]; then
  OLD_DRIVER="$(sed -n 's/^SP_DB_DRIVER=//p' "$ENV_FILE" | tail -1)"
  OLD_HOST="$(sed -n 's/^SP_DB_HOST=//p' "$ENV_FILE" | tail -1)"
  OLD_PORT="$(sed -n 's/^SP_DB_PORT=//p' "$ENV_FILE" | tail -1)"
  OLD_USER="$(sed -n 's/^SP_DB_USER=//p' "$ENV_FILE" | tail -1)"
  OLD_PASSWORD="$(sed -n 's/^SP_DB_PASSWORD=//p' "$ENV_FILE" | tail -1)"
  OLD_NAME="$(sed -n 's/^SP_DB_NAME=//p' "$ENV_FILE" | tail -1)"
  OLD_NETS="$(sed -n 's/^SP_ALLOWED_NETS=//p' "$ENV_FILE" | tail -1)"
fi
[ -n "$PORT" ] || PORT=8090
[ -n "$NETS" ] || NETS="${OLD_NETS:-127.0.0.1/32,192.168.0.0/24}"
[ -n "$DB_DRIVER" ] || DB_DRIVER="${OLD_DRIVER:-sqlite}"
[ -n "$DB_HOST" ] || DB_HOST="${OLD_HOST:-127.0.0.1}"
[ -n "$DB_PORT" ] || DB_PORT="${OLD_PORT:-3306}"
[ -n "$DB_USER" ] || DB_USER="${OLD_USER:-srvpanel}"
[ -n "$DB_PASSWORD" ] || DB_PASSWORD="${OLD_PASSWORD:-}"
[ -n "$DB_NAME" ] || DB_NAME="${OLD_NAME:-srvpanel}"

case "$DB_DRIVER" in
  sqlite) ;;
  mysql)
    [ -n "$DB_PASSWORD" ] || die "使用 MySQL 需提供 --db-password"
    ;;
  *) die "--db 只能是 sqlite 或 mysql" ;;
esac

# ---------- 复制程序文件 ----------
say "部署程序文件到 $DEST ..."
mkdir -p "$DEST/data"
rm -rf "$DEST/app"
cp -r "$SRC_DIR/backend/app" "$DEST/app"
cp "$SRC_DIR/backend/init_db.py" "$DEST/init_db.py"
cp "$SRC_DIR/backend/requirements.txt" "$DEST/requirements.txt"
rm -rf "$DEST/static"
cp -r "$SRC_DIR/static" "$DEST/static"
find "$DEST" -name '__pycache__' -type d -prune -exec rm -rf {} +

say "准备 Python 虚拟环境 ..."
[ -x "$DEST/.venv/bin/python" ] || "$PY" -m venv "$DEST/.venv"
PIP_ARGS=(-q --disable-pip-version-check)
[ -n "$PIP_INDEX" ] && PIP_ARGS+=(-i "$PIP_INDEX")
"$DEST/.venv/bin/python" -m pip install "${PIP_ARGS[@]}" --upgrade pip >/dev/null
"$DEST/.venv/bin/python" -m pip install "${PIP_ARGS[@]}" -r "$DEST/requirements.txt"

# ---------- 写运行配置 ----------
umask_old="$(umask)"; umask 077
cat > "$ENV_FILE" <<EOF
# 由 install.sh 生成，可手工修改后 systemctl restart srvpanel
SP_PORT=$PORT
SP_ALLOWED_NETS=$NETS
SP_DB_DRIVER=$DB_DRIVER
SP_DB_HOST=$DB_HOST
SP_DB_PORT=$DB_PORT
SP_DB_USER=$DB_USER
SP_DB_PASSWORD=$DB_PASSWORD
SP_DB_NAME=$DB_NAME
EOF
umask "$umask_old"
chmod 600 "$ENV_FILE"

# ---------- 权限：代码与数据全部归 root ----------
chown -R root:root "$DEST"
chmod 700 "$DEST/data"

# ---------- 初始化数据库 / 管理员 / mihomo 策略组 ----------
say "初始化数据库与管理员账号 ..."
(
  cd "$DEST"
  SP_ADMIN_USER="${ADMIN_USER:-webadmin}" SP_ADMIN_PASSWORD="${ADMIN_PASSWORD:-}" \
    "$DEST/.venv/bin/python" "$DEST/init_db.py"
)

# ---------- 安装 systemd 服务 ----------
say "安装 systemd 服务 ..."
sed "s#/opt/srvpanel#$DEST#g" "$SRC_DIR/deploy/srvpanel.service" > "/etc/systemd/system/$SERVICE.service"
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null

if [ "$NO_START" -eq 0 ]; then
  systemctl restart "$SERVICE"
  sleep 1.5
  if systemctl is-active --quiet "$SERVICE"; then
    say "服务已启动（systemd: $SERVICE）"
  else
    journalctl -u "$SERVICE" -n 20 --no-pager || true
    die "服务启动失败，请查看上面日志（journalctl -u $SERVICE）"
  fi
else
  say "已按 --no-start 跳过启动（systemctl start $SERVICE 可手动启动）"
fi

# ---------- 完成提示 ----------
IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
[ -n "$IP" ] || IP="<服务器IP>"
CRED_FILE="${SUDO_USER:+$(getent passwd "$SUDO_USER" | cut -d: -f6)/srvpanel-credentials.txt}"
[ -n "${CRED_FILE:-}" ] || CRED_FILE="$HOME/srvpanel-credentials.txt"
echo
say "部署完成 ✔"
say "访问地址   : http://$IP:$PORT"
say "允许网段   : $NETS"
if [ "$DB_DRIVER" = "mysql" ]; then STORE_DESC="mysql ($DB_NAME@$DB_HOST:$DB_PORT)"; else STORE_DESC="sqlite ($DEST/data/srvpanel.db)"; fi
say "存储后端   : $STORE_DESC"
say "凭据文件   : $CRED_FILE （仅首次创建管理员时生成）"
say "服务管理   : systemctl status|restart|stop $SERVICE"
