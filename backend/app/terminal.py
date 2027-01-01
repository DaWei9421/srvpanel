import asyncio, fcntl, os, pty, signal, struct, termios
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from . import auth

router = APIRouter()


def _spawn_shell(cols=100, rows=30):
    pid, fd = pty.fork()
    if pid == 0:
        env = {
            "TERM": "xterm-256color", "HOME": "/root", "USER": "root", "LOGNAME": "root",
            "SHELL": "/bin/bash", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "COLORTERM": "truecolor",
        }
        try:
            os.chdir("/root")
            os.execvpe("/bin/bash", ["/bin/bash", "-l"], env)
        except Exception:
            os._exit(1)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    return pid, fd


@router.websocket("/api/ws/term")
async def term_ws(ws: WebSocket, cols: int = 100, rows: int = 30):
    token = ws.query_params.get("token") or ws.cookies.get("sp_session")
    user = auth.ws_user(token)
    if not user:
        await ws.close(code=4401)
        return
    await ws.accept()
    cols = max(20, min(cols, 400))
    rows = max(5, min(rows, 200))
    pid, fd = _spawn_shell(cols, rows)
    os.set_blocking(fd, False)
    loop = asyncio.get_running_loop()
    closed = False

    def cleanup():
        nonlocal closed
        if closed:
            return
        closed = True
        try:
            os.kill(pid, signal.SIGHUP)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass
        try:
            os.waitpid(pid, os.WNOHANG)
        except Exception:
            pass

    def on_readable():
        try:
            data = os.read(fd, 65536)
        except (BlockingIOError, InterruptedError):
            return
        except OSError:
            data = b""
        if not data:
            try:
                loop.remove_reader(fd)
            except Exception:
                pass
            cleanup()
            asyncio.create_task(_safe_close(ws))
            return
        asyncio.create_task(_safe_send(ws, data))

    loop.add_reader(fd, on_readable)

    try:
        while True:
            msg = await ws.receive_text()
            if msg.startswith("{"):
                try:
                    import json
                    obj = json.loads(msg)
                except Exception:
                    obj = None
                if isinstance(obj, dict):
                    if obj.get("t") == "r":
                        c = max(20, min(int(obj.get("c", cols)), 400))
                        r = max(5, min(int(obj.get("r", rows)), 200))
                        try:
                            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", r, c, 0, 0))
                            os.kill(pid, signal.SIGWINCH)
                        except Exception:
                            pass
                        continue
                    if obj.get("t") == "i":
                        try:
                            os.write(fd, str(obj.get("d", "")).encode())
                        except OSError:
                            break
                        continue
                    continue
            try:
                os.write(fd, msg.encode())
            except OSError:
                break
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        try:
            loop.remove_reader(fd)
        except Exception:
            pass
        cleanup()


async def _safe_send(ws, data):
    try:
        await ws.send_bytes(data)
    except Exception:
        pass


async def _safe_close(ws):
    try:
        await ws.close()
    except Exception:
        pass
