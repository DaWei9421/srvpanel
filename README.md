# srvpanel — 自建 Linux 服务器 Web 运维面板

单机自用的轻量运维面板，仅内网使用：监控看板、全盘文件管理、root Web 终端、systemd 服务与日志、mihomo 代理管理（开关/节点/探活/故障回直连）、设置与操作审计。
后端 FastAPI + psutil，前端 Vue 3 + ECharts + xterm.js，以 root 运行 systemd 服务，监听 `8090`。

## 一键部署

目标机器需为 Linux + systemd，装有 `python3`（>= 3.10）。

```bash
git clone <你的仓库地址> srvpanel
cd srvpanel
sudo ./install.sh
```

安装脚本会：装依赖 → 拷贝到 `/opt/srvpanel` → 建 venv 并装 Python 包 → 初始化数据库与管理员 → 配置 systemd 服务并启动 → 打印访问地址；初始密码写入运行者的 `~/srvpanel-credentials.txt`（600 权限）。

默认使用 **SQLite**（零外部依赖，数据在 `/opt/srvpanel/data/srvpanel.db`）。想用 MySQL：

```bash
sudo ./install.sh --db mysql --db-host 127.0.0.1 --db-user srvpanel --db-password '你的密码' --db-name srvpanel
```

其他选项（`./install.sh --help`）：`--port`、`--allowed-nets`、`--admin-password`、`--pip-index`、`--no-start`。

**升级**：`git pull && sudo ./install.sh`（不带参数会沿用原配置，保留数据和密码）。

**卸载**：`sudo systemctl disable --now srvpanel && sudo rm -rf /opt/srvpanel /etc/systemd/system/srvpanel.service && sudo systemctl daemon-reload`。

## 访问与安全

- 默认只允许 `127.0.0.1/32` 和 `192.168.0.0/24` 访问，其他来源 403；网段可用 `--allowed-nets "10.0.0.0/8,127.0.0.1/32"` 调整。
- 面板以 root 身份运行（文件管理以 `/` 为根、Web 终端直接是 root shell），**请只在可信内网使用**，并尽量改用强密码。
- 登录 bcrypt 校验、失败 5 次锁 5 分钟、HttpOnly 会话 12 小时；操作写审计表。
- 目前是 HTTP，如需加密可在面板前加反代/自签 HTTPS（尚未内置）。

## 功能

| 模块 | 说明 |
|---|---|
| 总览监控 | CPU 每核/频率、内存/Swap、磁盘与 IO、温度、网络速率、负载、TOP 进程、关键服务；后端保 1 小时历史 |
| 文件管理 | 以 `/` 为根浏览/上传/下载（支持 Range）/在线编辑文本/重命名/改权限/删除 |
| Web 终端 | WebSocket + pty 的 root shell，多标签、断线重连、移动端虚拟键条 |
| 服务与日志 | systemd 服务查询/启停/重启，journalctl 按服务查看，syslog 尾部 |
| 代理（mihomo） | 服务开关与开机自启、节点选择、批量测速、出口 IP/地区、事件记录；策略组自动整理为 `AUTO`(url-test 60s) + `PROXY`(fallback 30s) + `SELECT`；每 30s 探活，连续 2 次失败自动回退 `DIRECT`，改用控制口直测上游延迟、恢复后自动切回 |
| 设置 | 修改密码、查看允许网段与审计记录 |

mihomo 是可选组件：未安装 `/etc/mihomo/config.yaml` 时面板照常工作，代理模块显示“已停止”。如果已安装，安装脚本会尝试把 `proxy-groups` 重写为上述结构（原文件备份为 `config.yaml.panelbak`，节点来源自动识别 `proxy-providers` 与内联 `proxies`）。

## 目录结构

```
srvpanel/
├── install.sh            一键部署/升级脚本
├── deploy/srvpanel.service  systemd 单元模板
├── backend/
│   ├── requirements.txt
│   ├── init_db.py        建表 + 创建管理员 + 处理 mihomo 策略组
│   └── app/              FastAPI 后端（main/auth/db/monitor/files_api/terminal/services/proxy/config）
├── frontend/             Vue 3 + Vite 前端源码（npm install && npm run build 产物输出到 dist/）
└── static/               预构建好的前端产物，部署时直接使用，目标机器无需 Node.js
```

## 运行配置

安装后配置在 `/opt/srvpanel/data/srvpanel.env`（600 权限，`systemctl restart srvpanel` 生效）。全部可用环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `SP_PORT` | `8090` | 面板端口 |
| `SP_ALLOWED_NETS` | `127.0.0.1/32,192.168.0.0/24` | 允许访问的网段（逗号分隔） |
| `SP_DB_DRIVER` | `sqlite` | `sqlite` 或 `mysql` |
| `SP_DB_PATH` | `/opt/srvpanel/data/srvpanel.db` | SQLite 文件 |
| `SP_DB_HOST/PORT/USER/PASSWORD/NAME` | `127.0.0.1/3306/srvpanel/空/srvpanel` | MySQL 连接 |
| `SP_MIHOMO_CONFIG` | `/etc/mihomo/config.yaml` | mihomo 配置路径 |
| `SP_MIHOMO_API` | `http://127.0.0.1:9090` | mihomo 控制口 |
| `SP_MIHOMO_PROXY` | `http://127.0.0.1:7890` | mihomo 混合代理端口 |
| `SP_KEY_UNITS` | `ssh.socket,gdm,mysql,ufw,mihomo,srvpanel,NetworkManager,cron` | 监控里的关键服务列表 |

## 常见问题

- **登录后想改密码**：面板「设置」页，新密码≥8 位。忘记密码：从库中删掉 `srvpanel_users` 里对应用户后重跑 `sudo /opt/srvpanel/.venv/bin/python /opt/srvpanel/init_db.py` 生成新凭据（SQLite 可用 `sqlite3 /opt/srvpanel/data/srvpanel.db "delete from srvpanel_users"`）。
- **手机/平板访问**：同一网段直接打开 `http://服务器IP:8090`，界面已做响应式与底部导航。
- **代理模块报错“未找到配置”**：说明本机未装 mihomo，可忽略；装好 mihomo 后到面板代理设置里点「修复策略组」即可。
