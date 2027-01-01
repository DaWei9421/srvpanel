import os, re, shutil, stat as stat_mod
from datetime import datetime
from typing import Optional
import aiofiles
from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from . import auth, db

router = APIRouter(prefix="/api/files")

TEXT_EXT = {
    ".txt", ".md", ".log", ".conf", ".cfg", ".ini", ".yaml", ".yml", ".json", ".xml", ".toml",
    ".py", ".js", ".ts", ".vue", ".css", ".html", ".sh", ".bash", ".zsh", ".service", ".socket",
    ".env", ".list", ".repo", ".properties", ".gradle", ".java", ".c", ".h", ".cpp", ".go", ".rs",
    ".sql", ".csv", ".tsv", ".diff", ".patch", ".rules", ".txt", ".rst", ".gitignore", ".sudoers",
}
MAX_READ = 2 * 1024 * 1024
MAX_WRITE = 4 * 1024 * 1024


def _abs(p: str) -> str:
    if not p or "\x00" in p:
        raise HTTPException(400, "非法路径")
    p = os.path.normpath(p)
    if not p.startswith("/"):
        p = "/" + p
    return p


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def _is_text(path, size):
    ext = os.path.splitext(path)[1].lower()
    if ext in TEXT_EXT:
        return True
    if size > 512 * 1024 and ext not in TEXT_EXT:
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
        if b"\x00" in head:
            return False
        head.decode("utf-8")
        return True
    except Exception:
        return False


def _fmt_time(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


@router.get("")
def list_dir(path: str = "/", user: str = Depends(auth.current_user)):
    p = _abs(path)
    if not os.path.exists(p):
        raise HTTPException(404, "路径不存在")
    if not os.path.isdir(p):
        raise HTTPException(400, "不是目录")
    entries = []
    try:
        with os.scandir(p) as it:
            for e in it:
                try:
                    st = e.stat(follow_symlinks=False)
                    is_link = e.is_symlink()
                    is_dir = e.is_dir(follow_symlinks=True)
                    kind = "dir" if is_dir else ("link" if is_link else "file")
                    mode = oct(stat_mod.S_IMODE(st.st_mode))[2:].zfill(4)
                    ent = {
                        "name": e.name, "path": os.path.join(p, e.name), "type": kind,
                        "size": 0 if is_dir else st.st_size,
                        "mtime": _fmt_time(st.st_mtime), "mtime_ts": int(st.st_mtime),
                        "mode": mode, "is_text": False,
                    }
                    if not is_dir:
                        ent["is_text"] = _is_text(e.path, st.st_size)
                    entries.append(ent)
                except Exception:
                    continue
    except PermissionError:
        raise HTTPException(403, "权限不足")
    entries.sort(key=lambda x: (x["type"] != "dir", x["name"].lower()))
    usage = None
    try:
        u = shutil.disk_usage(p)
        usage = {"total": round(u.total / 2**30, 1), "used": round(u.used / 2**30, 1),
                 "free": round(u.free / 2**30, 1), "pct": round(u.used / u.total * 100, 1)}
    except Exception:
        pass
    parent = os.path.dirname(p.rstrip("/")) or "/"
    return {"path": p, "parent": parent, "entries": entries, "usage": usage}


@router.get("/read")
def read_file(path: str, user: str = Depends(auth.current_user)):
    p = _abs(path)
    if not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    size = os.path.getsize(p)
    if size > MAX_READ:
        raise HTTPException(413, f"文件过大（{size / 1048576:.1f} MB），请下载后查看")
    try:
        with open(p, "rb") as f:
            raw = f.read()
    except PermissionError:
        raise HTTPException(403, "权限不足")
    if b"\x00" in raw[:8192]:
        return {"path": p, "binary": True, "size": size}
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        content = raw.decode("utf-8", errors="replace")
    return {"path": p, "binary": False, "size": size, "content": content, "mtime": _fmt_time(os.path.getmtime(p))}


@router.post("/write")
async def write_file(request: Request, user: str = Depends(auth.current_user)):
    body = await request.json()
    p = _abs(body.get("path", ""))
    content = body.get("content")
    if not isinstance(content, str):
        raise HTTPException(400, "内容缺失")
    if len(content.encode()) > MAX_WRITE:
        raise HTTPException(413, "内容过大")
    if os.path.isdir(p):
        raise HTTPException(400, "目标是目录")
    existed = os.path.exists(p)
    try:
        async with aiofiles.open(p, "w", encoding="utf-8") as f:
            await f.write(content)
    except PermissionError:
        raise HTTPException(403, "权限不足")
    except OSError as e:
        raise HTTPException(400, f"写入失败: {e}")
    db.audit(user, _ip(request), "files", "write", p, f"{len(content)} chars")
    return {"ok": True, "path": p, "created": not existed}


@router.post("/mkdir")
async def mkdir(request: Request, user: str = Depends(auth.current_user)):
    body = await request.json()
    base = _abs(body.get("path", "/"))
    name = body.get("name", "").strip()
    if not name or "/" in name or name in (".", ".."):
        raise HTTPException(400, "目录名不合法")
    target = os.path.normpath(os.path.join(base, name))
    if os.path.exists(target):
        raise HTTPException(409, "已存在同名项")
    try:
        os.makedirs(target)
    except PermissionError:
        raise HTTPException(403, "权限不足")
    db.audit(user, _ip(request), "files", "mkdir", target)
    return {"ok": True, "path": target}


@router.post("/rename")
async def rename(request: Request, user: str = Depends(auth.current_user)):
    body = await request.json()
    src = _abs(body.get("path", ""))
    new_path = body.get("new_path")
    new_name = (body.get("new_name") or "").strip()
    if not os.path.exists(src):
        raise HTTPException(404, "源路径不存在")
    if src == "/":
        raise HTTPException(400, "不能重命名根目录")
    if new_path:
        dst = _abs(new_path)
    else:
        if not new_name or "/" in new_name or new_name in (".", ".."):
            raise HTTPException(400, "名称不合法")
        dst = os.path.join(os.path.dirname(src), new_name)
    if dst == src:
        return {"ok": True, "path": dst}
    if os.path.exists(dst):
        raise HTTPException(409, "目标已存在")
    try:
        os.rename(src, dst)
    except PermissionError:
        raise HTTPException(403, "权限不足")
    except OSError as e:
        raise HTTPException(400, f"重命名失败: {e}")
    db.audit(user, _ip(request), "files", "rename", f"{src} -> {dst}")
    return {"ok": True, "path": dst}


@router.post("/delete")
async def delete(request: Request, user: str = Depends(auth.current_user)):
    body = await request.json()
    paths = body.get("paths") or ([body["path"]] if body.get("path") else [])
    recursive = bool(body.get("recursive", True))
    if not paths:
        raise HTTPException(400, "未指定路径")
    results = []
    for raw in paths:
        p = _abs(raw)
        if p == "/":
            raise HTTPException(400, "禁止删除根目录")
        if not os.path.lexists(p):
            results.append({"path": p, "ok": False, "err": "不存在"})
            continue
        try:
            if os.path.islink(p) or os.path.isfile(p):
                os.unlink(p)
            elif os.path.isdir(p):
                if recursive:
                    shutil.rmtree(p)
                else:
                    os.rmdir(p)
            else:
                os.unlink(p)
            results.append({"path": p, "ok": True})
            db.audit(user, _ip(request), "files", "delete", p, "recursive" if recursive else "")
        except PermissionError:
            results.append({"path": p, "ok": False, "err": "权限不足"})
        except OSError as e:
            results.append({"path": p, "ok": False, "err": str(e)})
    return {"ok": all(r["ok"] for r in results), "results": results}


@router.post("/chmod")
async def chmod(request: Request, user: str = Depends(auth.current_user)):
    body = await request.json()
    p = _abs(body.get("path", ""))
    mode = str(body.get("mode", "")).strip()
    if not os.path.lexists(p):
        raise HTTPException(404, "路径不存在")
    if not re.fullmatch(r"[0-7]{3,4}", mode):
        raise HTTPException(400, "权限格式应为八进制，如 755")
    try:
        os.chmod(p, int(mode, 8))
    except PermissionError:
        raise HTTPException(403, "权限不足")
    db.audit(user, _ip(request), "files", "chmod", p, mode)
    return {"ok": True, "mode": mode}


@router.post("/upload")
async def upload(request: Request, path: str = Form("/"), overwrite: bool = Form(False),
                 file: UploadFile = File(...), user: str = Depends(auth.current_user)):
    base = _abs(path)
    if not os.path.isdir(base):
        raise HTTPException(400, "目标目录不存在")
    name = os.path.basename((file.filename or "").replace("\\", "/"))
    if not name or name in (".", ".."):
        raise HTTPException(400, "文件名不合法")
    target = os.path.join(base, name)
    if os.path.isdir(target):
        raise HTTPException(409, "目标是目录")
    if os.path.exists(target) and not overwrite:
        raise HTTPException(409, "同名文件已存在")
    tmp = target + ".spupload.tmp"
    size = 0
    try:
        async with aiofiles.open(tmp, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                await out.write(chunk)
        os.replace(tmp, target)
    except PermissionError:
        raise HTTPException(403, "权限不足")
    except Exception as e:
        try:
            os.unlink(tmp)
        except Exception:
            pass
        raise HTTPException(500, f"上传失败: {e}")
    db.audit(user, _ip(request), "files", "upload", target, f"{size} bytes")
    return {"ok": True, "path": target, "size": size}


@router.get("/download")
def download(path: str, request: Request, user: str = Depends(auth.current_user)):
    p = _abs(path)
    if not os.path.isfile(p):
        raise HTTPException(404, "文件不存在")
    size = os.path.getsize(p)
    fname = os.path.basename(p)
    start, end = 0, size - 1
    status = 200
    rng = request.headers.get("range")
    if rng and rng.startswith("bytes="):
        try:
            s, e = rng[6:].split("-", 1)
            if s:
                start = int(s)
                if e:
                    end = min(int(e), size - 1)
            elif e:
                start = max(0, size - int(e))
            if start > end or start >= size:
                raise HTTPException(416, "Range 超出范围")
            status = 206
        except HTTPException:
            raise
        except Exception:
            start, end = 0, size - 1
    length = end - start + 1
    headers = {
        "Content-Length": str(length),
        "Content-Disposition": f"attachment; filename*=UTF-8''{__import__('urllib.parse').parse.quote(fname)}",
        "Accept-Ranges": "bytes",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"

    def gen():
        remaining = length
        with open(p, "rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(1024 * 512, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(gen(), status_code=status, headers=headers, media_type="application/octet-stream")
