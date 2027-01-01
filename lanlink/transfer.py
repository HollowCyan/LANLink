"""LAN file sharing over a tiny built-in HTTP server.

Any device that joins the hotspot can open ``http://<host>:<port>/`` in a
browser to download shared files or upload new ones - no client install,
no account, works on phones and consoles with a browser.

Design notes
------------
* Pure stdlib (``http.server``) - no extra dependency, Python 3.13 safe
  (the old ``cgi`` module is gone, so uploads use a raw-body protocol:
  ``POST /api/upload?name=<urlencoded>`` with the bytes as the body).
* Uploads stream to a temp file in chunks, then are renamed with an
  auto-uniquified name, so a half-finished transfer never shows up as a
  completed file.
* Every request is gated by :class:`lanlink.access.AccessManager` - a
  device denied by access control gets HTTP 403 before a single byte of
  the shared folder is exposed.
"""
from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional

LogFn = Callable[[str, str], None]
AccessFn = Callable[[str], bool]  # client ip -> allowed?

CHUNK = 1024 * 256
_SAFE_NAME = re.compile(r"[\\/:*?\"<>|\x00-\x1f]")


def default_share_dir() -> Path:
    from .config import appdata_dir

    p = appdata_dir() / "share"
    p.mkdir(parents=True, exist_ok=True)
    return p


def safe_name(name: str) -> str:
    """Strip path traversal and illegal characters from a peer-supplied name."""
    name = (name or "").strip().replace("\\", "/").split("/")[-1]
    name = _SAFE_NAME.sub("_", name).strip(" .")
    if name in ("", ".", ".."):
        return ""
    return name[:180]


def unique_path(folder: Path, name: str) -> Path:
    """Return ``folder/name``, appending `` (n)`` before the suffix if taken."""
    target = folder / name
    if not target.exists():
        return target
    stem, suffix = os.path.splitext(name)
    for n in range(1, 1000):
        cand = folder / f"{stem} ({n}){suffix}"
        if not cand.exists():
            return cand
    return folder / f"{stem} ({int(time.time())}){suffix}"


def human_size(n: int) -> str:
    f = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if f < 1024 or unit == "TB":
            return f"{f:.0f} {unit}" if unit == "B" else f"{f:.1f} {unit}"
        f /= 1024
    return f"{n} B"


class _Handler(BaseHTTPRequestHandler):
    server_version = "LANLinkShare/1.0"
    protocol_version = "HTTP/1.1"

    # filled by make_server()
    share_dir: Path
    access_cb: AccessFn
    log_fn: LogFn
    app_name: str

    # ------------------------------------------------------------------
    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        try:
            self.log_fn("debug", f"[share] {self.address_string()} {fmt % args}")
        except Exception:
            pass

    def _deny(self) -> bool:
        ip = self.client_address[0]
        try:
            ok = bool(self.access_cb(ip))
        except Exception:
            ok = True
        if not ok:
            body = (
                "<!doctype html><meta charset='utf-8'><title>403</title>"
                "<body style='background:#0b1220;color:#e9f0f7;font-family:system-ui;"
                "display:flex;align-items:center;justify-content:center;height:90vh'>"
                "<div style='text-align:center'><div style='font-size:52px'>🚫</div>"
                "<h2>访问被拒绝</h2><p style='color:#7f92a8'>此设备已被 LANLink 权限管理禁止访问。</p>"
                "</div></body>"
            ).encode("utf-8")
            self.send_response(403)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True
            return True
        return False

    def _json(self, code: int, obj) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, code: int, text: str, ctype: str = "text/plain; charset=utf-8") -> None:
        body = text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if self._deny():
            return
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._text(200, _PAGE.format(app=self.app_name), "text/html; charset=utf-8")
            return
        if path == "/api/files":
            self._json(200, self._file_list())
            return
        if path == "/health":
            self._text(200, "LANLink share ok")
            return
        if path.startswith("/d/"):
            name = safe_name(urllib.parse.unquote(path[3:]))
            self._download(name)
            return
        self._text(404, "not found")

    def do_POST(self) -> None:  # noqa: N802
        if self._deny():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        name = safe_name((qs.get("name") or [""])[0])
        if parsed.path == "/api/upload":
            if not name:
                self._json(400, {"ok": False, "error": "文件名无效"})
                return
            self._upload(name)
            return
        if parsed.path == "/api/delete":
            if not name:
                self._json(400, {"ok": False, "error": "文件名无效"})
                return
            target = (self.share_dir / name).resolve()
            try:
                target.relative_to(self.share_dir.resolve())
            except ValueError:
                self._json(400, {"ok": False, "error": "非法路径"})
                return
            if target.is_file():
                target.unlink()
                self.log_fn("info", f"文件分享：{self.client_address[0]} 删除了 {name}")
                self._json(200, {"ok": True})
            else:
                self._json(404, {"ok": False, "error": "文件不存在"})
            return
        self._text(404, "not found")

    # ------------------------------------------------------------------
    def _file_list(self) -> list:
        out = []
        try:
            for p in sorted(self.share_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.is_file() and not p.name.startswith("."):
                    st = p.stat()
                    out.append(
                        {
                            "name": p.name,
                            "size": st.st_size,
                            "human": human_size(st.st_size),
                            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                        }
                    )
        except Exception:
            pass
        return out

    def _download(self, name: str) -> None:
        if not name:
            self._text(400, "bad name")
            return
        target = (self.share_dir / name).resolve()
        try:
            target.relative_to(self.share_dir.resolve())
        except ValueError:
            self._text(400, "bad path")
            return
        if not target.is_file():
            self._text(404, "file not found")
            return
        size = target.stat().st_size
        quoted = urllib.parse.quote(name)
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header(
            "Content-Disposition",
            f"attachment; filename*=UTF-8''{quoted}",
        )
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with target.open("rb") as f:
                while True:
                    chunk = f.read(CHUNK)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (ConnectionResetError, BrokenPipeError):
            pass

    def _upload(self, name: str) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json(400, {"ok": False, "error": "缺少文件内容"})
            return
        tmp = self.share_dir / f".part-{int(time.time()*1000)}-{os.getpid()}"
        written = 0
        try:
            with tmp.open("wb") as out:
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    written += len(chunk)
                    remaining -= len(chunk)
            final = unique_path(self.share_dir, name)
            tmp.replace(final)
            self.log_fn(
                "ok",
                f"文件分享：{self.client_address[0]} 上传了 {final.name}（{human_size(written)}）",
            )
            self._json(200, {"ok": True, "name": final.name, "size": written})
        except (ConnectionResetError, BrokenPipeError):
            self.log_fn("warn", f"文件分享：{self.client_address[0]} 的上传中断（{written} 字节）")
            tmp.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001
            tmp.unlink(missing_ok=True)
            self.log_fn("error", f"文件分享：上传失败 {exc}")
            self._json(500, {"ok": False, "error": str(exc)})


class FileShareServer:
    """Threaded HTTP file share bound to the whole LAN."""

    def __init__(self, log: Optional[LogFn] = None, access_cb: Optional[AccessFn] = None):
        self._log = log or (lambda _l, _m: None)
        self._access_cb = access_cb or (lambda _ip: True)
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._port = 0
        self.folder: Path = default_share_dir()

    # ------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def port(self) -> int:
        return self._port

    def url(self, host_ip: str) -> str:
        return f"http://{host_ip}:{self._port}/"

    def set_folder(self, folder: Path) -> None:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder

    # ------------------------------------------------------------------
    def start(self, port: int = 8765, folder: Optional[Path] = None) -> int:
        """Start the server; returns the bound port (may differ if busy)."""
        if self._httpd is not None:
            return self._port
        if folder is not None:
            self.set_folder(folder)
        last_err: Optional[Exception] = None
        for candidate in range(port, port + 20):
            try:
                httpd = self._make_httpd(candidate)
            except OSError as exc:
                last_err = exc
                continue
            self._httpd = httpd
            self._port = candidate
            self._thread = threading.Thread(
                target=httpd.serve_forever, name="lanlink-share", daemon=True
            )
            self._thread.start()
            self._log("ok", f"文件分享已启动：{self.url(_first_lan_ip())} · 目录 {self.folder}")
            return candidate
        raise RuntimeError(f"无法绑定文件分享端口 {port}–{port + 19}：{last_err}")

    def stop(self) -> None:
        httpd, self._httpd = self._httpd, None
        port, self._port = self._port, 0
        if httpd is None:
            return
        try:
            httpd.shutdown()
            httpd.server_close()
        except Exception:
            pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._log("info", f"文件分享已停止（端口 {port}）。")

    # ------------------------------------------------------------------
    def _make_httpd(self, port: int) -> ThreadingHTTPServer:
        share_dir = self.folder

        class _Server(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        handler = type(
            "BoundHandler",
            (_Handler,),
            {
                "share_dir": share_dir,
                # staticmethod: plain functions in a class dict would be
                # bound as methods and receive `self` as an extra argument.
                "access_cb": staticmethod(self._access_cb),
                "log_fn": staticmethod(self._log),
                "app_name": "LANLink",
            },
        )
        return _Server(("0.0.0.0", port), handler)

    # ------------------------------------------------------------------
    def list_files(self) -> list:
        out = []
        try:
            for p in sorted(self.folder.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.is_file() and not p.name.startswith("."):
                    st = p.stat()
                    out.append(
                        {
                            "name": p.name,
                            "size": st.st_size,
                            "human": human_size(st.st_size),
                            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
                        }
                    )
        except Exception:
            pass
        return out

    def add_files(self, paths: list[str]) -> int:
        """Copy local files into the share folder (host-side convenience)."""
        n = 0
        for src in paths:
            s = Path(src)
            if not s.is_file():
                continue
            dst = unique_path(self.folder, safe_name(s.name))
            try:
                shutil.copy2(s, dst)
                n += 1
            except Exception as exc:  # noqa: BLE001
                self._log("warn", f"文件分享：复制 {s.name} 失败：{exc}")
        if n:
            self._log("ok", f"文件分享：已加入 {n} 个文件到共享目录。")
        return n

    def remove_file(self, name: str) -> bool:
        target = (self.folder / safe_name(name)).resolve()
        try:
            target.relative_to(self.folder.resolve())
        except ValueError:
            return False
        if target.is_file():
            target.unlink()
            self._log("info", f"文件分享：已删除 {target.name}")
            return True
        return False


def _first_lan_ip() -> str:
    try:
        from . import native

        adapters = native.physical_adapters()
        for a in adapters:
            if a.ipv4 and not a.ipv4.startswith("169.254."):
                return a.ipv4
    except Exception:
        pass
    return "127.0.0.1"


# ---------------------------------------------------------------------------
_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{app} · 局域网文件分享</title>
<style>
:root{{--bg:#0b1220;--card:#111a25;--bd:#1d2b3a;--tx:#e9f0f7;--mu:#7f92a8;--ac:#2dd4bf;--bl:#5b9dff}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--tx);font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif;
background-image:radial-gradient(600px 300px at 20% -5%,rgba(45,212,191,.10),transparent),
radial-gradient(700px 340px at 90% 110%,rgba(167,139,250,.10),transparent);min-height:100vh}}
.wrap{{max-width:860px;margin:0 auto;padding:34px 18px 60px}}
header{{display:flex;align-items:center;gap:12px;margin-bottom:22px}}
.logo{{width:42px;height:42px;border-radius:11px;background:linear-gradient(135deg,#0ea5e9,#2dd4bf);
display:flex;align-items:center;justify-content:center;font-size:22px}}
h1{{font-size:21px;margin:0}}
.sub{{color:var(--mu);font-size:12.5px}}
.card{{background:var(--card);border:1px solid var(--bd);border-radius:14px;padding:18px 20px;margin-bottom:16px}}
h2{{font-size:14px;margin:0 0 12px;color:var(--mu);font-weight:600;letter-spacing:.4px}}
#drop{{border:1.5px dashed #2a3c50;border-radius:12px;padding:26px;text-align:center;color:var(--mu);
cursor:pointer;transition:.18s}}
#drop.hover{{border-color:var(--ac);color:var(--ac);background:rgba(45,212,191,.05)}}
#bar{{height:6px;background:#0e1723;border-radius:4px;overflow:hidden;margin-top:12px;display:none}}
#bar i{{display:block;height:100%;width:0;background:linear-gradient(90deg,#2dd4bf,#5b9dff);transition:width .15s}}
table{{width:100%;border-collapse:collapse}}
th{{text-align:left;font-size:12px;color:var(--mu);padding:8px 10px;border-bottom:1px solid var(--bd)}}
td{{padding:11px 10px;border-bottom:1px solid #16202c;font-size:14px}}
tr:last-child td{{border-bottom:none}}
td.n{{word-break:break-all}}
td.s,td.t{{color:var(--mu);white-space:nowrap;font-size:13px}}
a.dl{{color:var(--bl);text-decoration:none;font-weight:600}}
a.dl:hover{{text-decoration:underline}}
button{{background:#1a2634;color:var(--tx);border:1px solid var(--bd);border-radius:8px;
padding:5px 12px;font-size:13px;cursor:pointer}}
button:hover{{border-color:#fb7185;color:#fb7185}}
.empty{{color:var(--mu);text-align:center;padding:26px 0;font-size:13.5px}}
footer{{color:#4d5f74;font-size:12px;text-align:center;margin-top:26px}}
code{{background:#0e1723;padding:1px 7px;border-radius:6px;color:#5eead4}}
</style></head><body><div class="wrap">
<header><div class="logo">📡</div>
<div><h1>{app} · 局域网文件分享</h1>
<div class="sub">同一 Wi-Fi 下直接互传文件，无需安装任何应用</div></div></header>

<div class="card"><h2>上传文件</h2>
<div id="drop">点击选择文件，或直接拖拽到此处<br><small>支持一次多个文件 · 仅限本局域网设备</small></div>
<input type="file" id="file" multiple hidden>
<div id="bar"><i></i></div></div>

<div class="card"><h2>共享文件</h2>
<div id="list"><div class="empty">加载中…</div></div></div>

<footer>此页面由 <b>{app}</b> 在主机上提供 · 断开 Wi-Fi 即停止分享</footer>
</div>
<script>
const drop=document.getElementById('drop'),inp=document.getElementById('file'),
 bar=document.getElementById('bar'),bi=bar.querySelector('i');
drop.onclick=()=>inp.click();
inp.onchange=()=>{{upload(inp.files);inp.value=''}};
['dragover','dragenter'].forEach(e=>drop.addEventListener(e,ev=>{{ev.preventDefault();drop.classList.add('hover')}}));
['dragleave','drop'].forEach(e=>drop.addEventListener(e,ev=>{{ev.preventDefault();drop.classList.remove('hover')}}));
drop.addEventListener('drop',ev=>upload(ev.dataTransfer.files));
async function upload(files){{
 if(!files||!files.length)return;
 bar.style.display='block';
 for(const f of files){{
  try{{
   const r=await fetch('/api/upload?name='+encodeURIComponent(f.name),{{method:'POST',body:f}});
   const j=await r.json();
   if(!j.ok)alert('上传失败：'+(j.error||r.status));
  }}catch(e){{alert('上传失败：'+e)}}
 }}
 bi.style.width='100%';setTimeout(()=>{{bar.style.display='none';bi.style.width='0'}},600);
 refresh();
}}
async function del(name){{
 if(!confirm('删除「'+name+'」？'))return;
 await fetch('/api/delete?name='+encodeURIComponent(name),{{method:'POST'}});
 refresh();
}}
async function refresh(){{
 const el=document.getElementById('list');
 try{{
  const r=await fetch('/api/files');const files=await r.json();
  if(!files.length){{el.innerHTML='<div class="empty">共享目录还是空的 — 上传第一个文件吧</div>';return}}
  el.innerHTML='<table><tr><th>文件名</th><th>大小</th><th>修改时间</th><th></th></tr>'+
   files.map(f=>`<tr><td class="n">${{f.name}}</td><td class="s">${{f.human}}</td>`+
   `<td class="t">${{f.mtime}}</td><td style="text-align:right;white-space:nowrap">`+
   `<a class="dl" href="/d/${{encodeURIComponent(f.name)}}">下载</a> · `+
   `<button onclick="del(${{JSON.stringify(f.name).replace(/"/g,'&quot;')}})">删除</button></td></tr>`).join('')+
   '</table>';
 }}catch(e){{el.innerHTML='<div class="empty">加载失败：'+e+'</div>'}}
}}
refresh();setInterval(refresh,8000);
</script></body></html>"""
