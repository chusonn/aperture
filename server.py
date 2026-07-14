#!/usr/bin/env python3
"""
server.py — local-server mode for Aperture.

A zero-dependency (stdlib-only) local web app that serves the glassmorphism UI
and processes REAL folders on disk using the shared batch_images engine — so
HEIC works natively and there are no uploads or ZIPs; output lands straight in
the folder you choose.

Run:
    py server.py            # opens http://localhost:8765 in your browser
    py server.py --no-browser --port 8765

Everything runs locally on your machine; nothing leaves it.
"""

import argparse
import base64
import io
import json
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_images as engine
from PIL import Image, ImageOps

HEIC_SUFFIX = {".heic", ".heif"}


# --------------------------------------------------------------------------- #
# engine glue
# --------------------------------------------------------------------------- #
def make_options(o: dict) -> engine.Options:
    opt = engine.Options()
    opt.resize_mode = o.get("mode", "fit")
    opt.width = int(o.get("w", 1280)); opt.height = int(o.get("h", 900))
    opt.scale = float(o.get("scale", 50)); opt.max_side = int(o.get("maxSide", 1600))
    fmt = o.get("fmt", "jpeg")
    opt.out_format = None if fmt == "keep" else ("jpg" if fmt == "jpeg" else fmt)
    opt.quality = int(o.get("quality", 88))
    opt.strip_exif = bool(o.get("strip", True))
    opt.rename = (o.get("rename") or None)
    wm = o.get("wm", "off")
    opt.wm_logo = o.get("wmLogo") if wm == "logo" else None
    opt.wm_text = o.get("wmText") if wm == "text" else None
    opt.wm_position = o.get("wmPos", "bottom-right")
    opt.wm_opacity = float(o.get("wmOp", 60)) / 100
    opt.wm_scale = float(o.get("wmSz", 18)) / 100
    return opt


def _is_heic(path: Path) -> bool:
    """Detect HEIC by content — catches iPhone photos renamed to .jpg."""
    if path.suffix.lower() in HEIC_SUFFIX:
        return True
    try:
        with open(path, "rb") as f:
            head = f.read(12)
        return head[4:8] == b"ftyp" and head[8:12].lower() in (
            b"heic", b"heif", b"heix", b"mif1", b"hevc", b"msf1")
    except Exception:
        return False


def scan_folder(path: str) -> dict:
    p = Path(path)
    if not p.is_dir():
        return {"ok": False, "error": "That folder does not exist."}
    imgs = engine.gather_files(p, recursive=True)
    heic = sum(1 for f in imgs if _is_heic(f))     # by content, not just extension
    vids = engine.count_videos(p, recursive=True)
    return {"ok": True, "folder": str(p), "images": len(imgs), "heic": heic,
            "videos": vids, "sample": str(imgs[0]) if imgs else None}


def thumb_bytes(path: str, box: int = 400) -> bytes:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((box, box), Image.LANCZOS)
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=85)
        return buf.getvalue()


def preview_after(path: str, opt: engine.Options, box: int = 800) -> dict:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        work = im.copy(); work.thumbnail((box, box), Image.LANCZOS)
    out = engine.render(work, opt)
    if out.mode == "RGBA":
        out = out.convert("RGB")
    buf = io.BytesIO(); out.save(buf, "JPEG", quality=88)
    data = base64.b64encode(buf.getvalue()).decode()
    return {"after": "data:image/jpeg;base64," + data, "dims": f"{out.width}×{out.height}"}


def pick_path(kind: str, title: str) -> str:
    """Open a native dialog in a subprocess (avoids tkinter-threading issues)."""
    fn = "askdirectory" if kind == "dir" else "askopenfilename"
    code = (
        "import tkinter, tkinter.filedialog as fd;"
        "r=tkinter.Tk(); r.withdraw(); r.attributes('-topmost', True);"
        f"print(fd.{fn}(title={title!r}) or '')"
    )
    try:
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
        return out.stdout.strip()
    except Exception:
        return ""


def run_job(job: dict, emit):
    """Process a folder, calling emit(done, total) for progress. Returns summary."""
    opt = make_options(job.get("options", {}))
    src = Path(job["inPath"]); dst = Path(job["outPath"])
    per_sub = bool(job.get("perSub")); recursive = bool(job.get("recursive"))

    groups = []
    if per_sub:
        subs = [p for p in sorted(src.iterdir()) if p.is_dir()]
        if subs:
            for p in subs:
                groups.append((engine.gather_files(p, recursive), dst / p.name))
        else:
            groups.append((engine.gather_files(src, recursive), dst))
    else:
        groups.append((engine.gather_files(src, recursive), dst))

    total = sum(len(f) for f, _ in groups)
    done = ok = skipped = 0
    emit(0, total)
    for files, ddir in groups:
        for i, f in enumerate(files, start=1):
            try:
                engine.process_image(f, ddir, opt, index=i, total=len(files))
                ok += 1
            except Exception:
                skipped += 1
            done += 1
            emit(done, total)
    vids = engine.count_videos(src, recursive=True) if per_sub else engine.count_videos(src, recursive)
    return {"ok": ok, "skipped": skipped, "videos": vids, "total": total, "out": str(dst)}


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep the console quiet
        pass

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        if u.path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/api/thumb":
            try:
                return self._send(200, thumb_bytes(q["path"][0], int(q.get("w", ["400"])[0])), "image/jpeg")
            except Exception as e:
                return self._send(404, {"error": str(e)})
        if u.path == "/api/process":
            return self._sse_process(json.loads(q["job"][0]))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        try:
            if u.path == "/api/browse":
                b = self._body()
                kind = "file" if b.get("file") else "dir"
                return self._send(200, {"path": pick_path(kind, b.get("title", "Choose"))})
            if u.path == "/api/scan":
                return self._send(200, scan_folder(self._body()["path"]))
            if u.path == "/api/preview":
                b = self._body()
                return self._send(200, preview_after(b["sample"], make_options(b.get("options", {}))))
        except Exception as e:
            return self._send(400, {"error": str(e)})
        return self._send(404, {"error": "not found"})

    def _sse_process(self, job):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

        def emit(done, total):
            self.wfile.write(f"event: progress\ndata: {json.dumps({'done': done, 'total': total})}\n\n".encode())
            self.wfile.flush()
        try:
            summary = run_job(job, emit)
            self.wfile.write(f"event: done\ndata: {json.dumps(summary)}\n\n".encode())
        except Exception as e:
            self.wfile.write(f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n".encode())
        self.wfile.flush()


# --------------------------------------------------------------------------- #
# the page (glassmorphism, tailored to the on-disk folder workflow)
# --------------------------------------------------------------------------- #
PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Aperture — Server Mode</title>
<style>
:root{--bg-1:#130e2b;--bg-2:#241145;--bg-3:#3a1650;--glow-a:#8b6dff;--glow-b:#e26dff;--glow-c:#3a2a6a;
--glass:rgba(255,255,255,.06);--glass-2:rgba(255,255,255,.09);--border:rgba(255,255,255,.14);--bstrong:rgba(255,255,255,.26);
--text:#f3f0fc;--muted:#aca4d0;--faint:#7c749d;--accent:#8b6dff;--accent-2:#e26dff;--cyan:#42d7cf;
--grad:linear-gradient(135deg,var(--accent),var(--accent-2));--radius:18px;color-scheme:dark;
--mono:ui-monospace,"Cascadia Code",Consolas,monospace;--sans:"Segoe UI Variable Text","Segoe UI",system-ui,sans-serif;}
:root[data-theme=dark]{color-scheme:dark}
:root[data-theme=light]{--bg-1:#efe9ff;--bg-2:#f6ecff;--bg-3:#ffe9f4;--glow-a:#b9a3ff;--glow-b:#ffb0e0;--glow-c:#d9ccff;
--glass:rgba(255,255,255,.55);--glass-2:rgba(255,255,255,.72);--border:rgba(120,90,190,.18);--bstrong:rgba(120,90,190,.34);
--text:#241b3d;--muted:#5f5680;--faint:#8b83a8;color-scheme:light;}
*{box-sizing:border-box}html,body{height:100%}
body{margin:0;color:var(--text);font-family:var(--sans);background:var(--bg-1);overflow-x:hidden;-webkit-font-smoothing:antialiased}
.aurora{position:fixed;inset:0;z-index:-1;background:
radial-gradient(60% 50% at 15% 10%,color-mix(in srgb,var(--glow-a) 55%,transparent),transparent 70%),
radial-gradient(55% 45% at 85% 20%,color-mix(in srgb,var(--glow-b) 45%,transparent),transparent 70%),
radial-gradient(60% 60% at 60% 100%,color-mix(in srgb,var(--glow-c) 60%,transparent),transparent 70%),
linear-gradient(160deg,var(--bg-1),var(--bg-2) 55%,var(--bg-3))}
.glass{background:var(--glass);backdrop-filter:blur(20px) saturate(140%);-webkit-backdrop-filter:blur(20px) saturate(140%);
border:1px solid var(--border);border-radius:var(--radius);box-shadow:0 20px 60px rgba(8,4,24,.4)}
header{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:14px;padding:14px 22px;margin:14px}
.brand{display:flex;align-items:center;gap:12px;font-weight:800;letter-spacing:-.02em;font-size:19px}
.mark{width:30px;height:30px;border-radius:9px;background:var(--grad);position:relative;flex:0 0 auto}
.mark::after{content:"";position:absolute;inset:8px;border-radius:50%;border:2px solid #fff;border-right-color:transparent;transform:rotate(20deg)}
.brand small{display:block;font-weight:500;font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted)}
.pill{margin-left:6px;font-size:10px;letter-spacing:.1em;text-transform:uppercase;background:color-mix(in srgb,var(--cyan) 22%,transparent);
color:var(--cyan);border:1px solid color-mix(in srgb,var(--cyan) 40%,transparent);padding:3px 8px;border-radius:99px}
.spacer{flex:1}
.gbtn{background:var(--glass-2);border:1px solid var(--border);color:var(--text);padding:9px 14px;border-radius:11px;font:inherit;font-size:13px;cursor:pointer}
.gbtn:hover{border-color:var(--bstrong)}
button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
main{max-width:1240px;margin:0 auto;padding:8px 22px 130px}
.grid{display:grid;grid-template-columns:1fr 360px;gap:18px;margin-top:16px}
@media(max-width:900px){.grid{grid-template-columns:1fr}}
.panel{padding:16px}.panel h2{font-size:12px;text-transform:uppercase;letter-spacing:.13em;color:var(--muted);margin:0 0 12px;font-weight:650}
.folderrow{display:flex;gap:10px;align-items:center;margin-bottom:10px}
.folderrow input{flex:1;background:var(--glass-2);border:1px solid var(--border);color:var(--text);padding:10px 12px;border-radius:10px;font:inherit;font-size:13px}
.cta{background:var(--grad);color:#fff;border:none;padding:11px 18px;border-radius:11px;font:inherit;font-weight:650;cursor:pointer}
.cta:hover{filter:brightness(1.07)}.cta:disabled{opacity:.5;cursor:default;filter:none}
.scan{display:flex;gap:20px;flex-wrap:wrap;font-size:13px;color:var(--muted);margin:4px 0 14px}
.scan b{color:var(--text);font-family:var(--mono)}.scan .hi{color:var(--cyan)}
.compare{position:relative;width:100%;aspect-ratio:16/10;border-radius:12px;overflow:hidden;background:#0004;user-select:none}
.compare img{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}
.aw{position:absolute;inset:0;overflow:hidden;width:50%}.aw img{width:200%;max-width:none}
.handle{position:absolute;top:0;bottom:0;left:50%;width:2px;background:var(--cyan);cursor:ew-resize}
.handle::after{content:"";position:absolute;top:50%;left:50%;width:32px;height:32px;transform:translate(-50%,-50%);border-radius:50%;background:var(--cyan);border:3px solid #fff;box-shadow:0 4px 14px #0006}
.tag{position:absolute;top:10px;padding:4px 10px;border-radius:99px;font-size:11px;font-weight:650;text-transform:uppercase;background:#0006;color:#fff}
.tag.b{left:10px}.tag.a{right:10px;background:color-mix(in srgb,var(--cyan) 80%,#000)}
.readout{display:flex;gap:18px;margin-top:12px;font-size:13px;flex-wrap:wrap}.readout b{font-family:var(--mono)}
.set{margin-bottom:16px}.set label.row{display:flex;justify-content:space-between;font-size:13px;margin-bottom:7px;color:var(--muted)}
.val{font-family:var(--mono);font-size:12px;color:var(--text)}
select,input[type=text],input[type=number]{width:100%;background:var(--glass-2);border:1px solid var(--border);color:var(--text);padding:9px 11px;border-radius:10px;font:inherit;font-size:13px}
.csel{position:relative}
.csel-trigger{width:100%;display:flex;align-items:center;justify-content:space-between;gap:8px;background:var(--glass-2);border:1px solid var(--border);color:var(--text);padding:9px 11px;border-radius:10px;font:inherit;font-size:13px;cursor:pointer;text-align:left}
.csel-trigger:hover{border-color:var(--bstrong)}
.csel-trigger .chev{width:12px;height:12px;flex:0 0 auto;opacity:.7;transition:transform .15s}
.csel.open .csel-trigger .chev{transform:rotate(180deg)}
.csel-menu{position:absolute;top:calc(100% + 5px);left:0;right:0;z-index:60;background:#241145;border:1px solid var(--bstrong);border-radius:11px;box-shadow:0 18px 44px rgba(0,0,0,.45);padding:5px;max-height:280px;overflow:auto}
:root[data-theme=light] .csel-menu{background:#fff}
.csel-menu.hidden{display:none}
.csel-opt{padding:9px 11px;border-radius:8px;color:var(--text);font-size:13px;cursor:pointer;white-space:nowrap}
.csel-opt:hover{background:var(--glass-2)}
.csel-opt.sel{background:var(--grad);color:#fff}
.dims{display:flex;gap:8px}.dims>div{flex:1}.hidden{display:none!important}
.seg{display:flex;background:var(--glass-2);border:1px solid var(--border);border-radius:10px;padding:3px;gap:3px}
.seg button{flex:1;background:transparent;border:none;color:var(--muted);padding:7px;border-radius:7px;font:inherit;font-size:12.5px;cursor:pointer}
.seg button.on{background:var(--grad);color:#fff}
input[type=range]{width:100%;accent-color:var(--accent)}
.chk{display:flex;align-items:center;gap:9px;font-size:13px;margin:8px 0;cursor:pointer}.chk input{width:16px;height:16px;accent-color:var(--accent)}
.note{font-size:11.5px;color:var(--faint);line-height:1.5;margin-top:6px}
.actionbar{position:fixed;left:0;right:0;bottom:0;z-index:30;padding:14px 22px;display:flex;align-items:center;gap:16px;margin:0 14px 14px}
.count{font-size:13px;color:var(--muted)}.count b{color:var(--text);font-family:var(--mono)}
.progress{flex:1;height:8px;border-radius:99px;background:var(--glass-2);border:1px solid var(--border);overflow:hidden}
.progress span{display:block;height:100%;width:0;background:var(--grad);transition:width .1s}
</style></head>
<body><div class="aurora"></div>
<header class="glass"><div class="brand"><div class="mark"></div><div>Aperture <small>Batch Image Studio</small></div></div>
<span class="pill">Server mode · HEIC ready</span><div class="spacer"></div>
<button class="gbtn" id="themeBtn">◐ Theme</button></header>
<main>
 <section class="panel glass">
  <h2>Folders</h2>
  <div class="folderrow"><input id="inPath" placeholder="Input folder — click Browse…"><button class="gbtn" onclick="browse('inPath','Choose the input folder')">Browse…</button></div>
  <div class="folderrow"><input id="outPath" placeholder="Output folder"><button class="gbtn" onclick="browse('outPath','Choose the output folder')">Browse…</button></div>
  <label class="chk"><input type="checkbox" id="recursive"> Include sub-folders</label>
  <label class="chk"><input type="checkbox" id="perSub"> One output folder per sub-folder</label>
  <div class="scan" id="scan"></div>
 </section>
 <div class="grid">
  <div class="panel glass">
   <h2>Before / After</h2>
   <div class="compare" id="compare">
    <img id="beforeImg" alt=""><div class="aw" id="aw"><img id="afterImg" alt=""></div>
    <div class="handle" id="handle"></div><span class="tag b">Before</span><span class="tag a">After</span>
   </div>
   <div class="readout"><div>Dimensions <b id="outDims">—</b></div><div style="margin-left:auto;color:var(--faint)" id="prevNote"></div></div>
  </div>
  <aside class="panel glass">
   <h2>Resize</h2>
   <div class="set">
    <select id="mode">
     <option value="fit">Fit inside (keep aspect)</option><option value="fill">Fill / crop to size</option>
     <option value="exact">Exact size</option><option value="scale">Scale by percent</option>
     <option value="max">Max longest side</option><option value="none">No resize</option></select>
    <div class="dims" id="dimWH" style="margin-top:9px">
     <div><label class="row">Width</label><input type="number" id="w" value="1280"></div>
     <div><label class="row">Height</label><input type="number" id="h" value="900"></div></div>
    <div id="dimScale" class="hidden" style="margin-top:9px"><label class="row">Scale <span class="val"><span id="scaleV">50</span>%</span></label><input type="range" id="scale" min="5" max="100" value="50"></div>
    <div id="dimMax" class="hidden" style="margin-top:9px"><label class="row">Longest side <span class="val"><span id="maxV">1600</span>px</span></label><input type="range" id="maxSide" min="200" max="4000" step="50" value="1600"></div>
   </div>
   <h2>Output</h2>
   <div class="set">
    <div class="seg" id="fmtSeg"><button data-f="jpeg" class="on">JPG</button><button data-f="png">PNG</button><button data-f="webp">WebP</button><button data-f="keep">Keep</button></div>
    <label class="row" style="margin-top:12px">Quality <span class="val" id="qv">88</span></label><input type="range" id="quality" min="40" max="100" value="88">
    <label class="chk"><input type="checkbox" id="renameOn"> Rename to <input type="text" id="rename" value="photo_###" style="flex:1"></label>
    <div class="note">Re-encoding strips EXIF/metadata. HEIC (incl. files renamed to .jpg) is decoded automatically.</div>
   </div>
   <h2>Watermark</h2>
   <div class="set">
    <div class="seg" id="wmSeg"><button data-w="off" class="on">Off</button><button data-w="logo">Logo</button><button data-w="text">Text</button></div>
    <div id="wmLogoBox" class="hidden" style="margin-top:9px"><button class="gbtn" style="width:100%" onclick="pickLogo()">Choose logo…</button><div class="note" id="logoName">No logo chosen.</div></div>
    <input type="text" id="wmText" class="hidden" placeholder="Your business name" style="margin-top:9px">
    <div id="wmOpts" class="hidden">
     <label class="row" style="margin-top:10px">Position</label>
     <select id="wmPos"><option value="bottom-right">Bottom right</option><option value="bottom-left">Bottom left</option><option value="top-right">Top right</option><option value="top-left">Top left</option><option value="center">Center</option></select>
     <label class="row" style="margin-top:10px">Opacity <span class="val"><span id="wmOpV">60</span>%</span></label><input type="range" id="wmOp" min="10" max="100" value="60">
     <label class="row" style="margin-top:6px">Size <span class="val"><span id="wmSzV">18</span>%</span></label><input type="range" id="wmSz" min="5" max="50" value="18">
    </div>
   </div>
  </aside>
 </div>
</main>
<div class="actionbar glass"><div class="count" id="count">Pick an input & output folder to begin.</div>
 <div class="progress"><span id="progFill"></span></div>
 <button class="cta" id="runBtn" onclick="run()" disabled>Process folder</button></div>
<script>
const $=s=>document.querySelector(s); let sample=null, wmLogoPath=null, prevTimer=null;
function opts(){return{mode:$('#mode').value,w:+$('#w').value||1280,h:+$('#h').value||900,scale:+$('#scale').value,maxSide:+$('#maxSide').value,
 fmt:$('#fmtSeg .on').dataset.f,quality:+$('#quality').value,strip:true,
 rename:$('#renameOn').checked?$('#rename').value.trim():null,
 wm:$('#wmSeg .on').dataset.w,wmText:$('#wmText').value.trim(),wmLogo:wmLogoPath,
 wmPos:$('#wmPos').value,wmOp:+$('#wmOp').value,wmSz:+$('#wmSz').value};}
async function api(path,body){const r=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return r.json();}
async function browse(id,title){const {path}=await api('/api/browse',{title});if(path){$('#'+id).value=path;if(id==='inPath')await doScan();maybeEnable();}}
async function pickLogo(){const {path}=await api('/api/browse',{title:'Choose a logo',file:true});if(path){wmLogoPath=path;$('#logoName').textContent=path.split(/[\\/]/).pop();schedulePreview();}}
async function doScan(){const s=await api('/api/scan',{path:$('#inPath').value});const el=$('#scan');
 if(!s.ok){el.innerHTML='<span style="color:#ff8a8a">'+s.error+'</span>';return;}
 el.innerHTML=`<div><b>${s.images}</b> photos</div>`+(s.heic?`<div class="hi"><b>${s.heic}</b> HEIC (handled)</div>`:'')+(s.videos?`<div><b>${s.videos}</b> videos (skipped)</div>`:'');
 sample=s.sample; $('#count').innerHTML=`Ready — <b>${s.images}</b> photos`;
 if(sample){$('#beforeImg').src='/api/thumb?path='+encodeURIComponent(sample)+'&w=800';schedulePreview();}}
function schedulePreview(){clearTimeout(prevTimer);prevTimer=setTimeout(doPreview,180);}
async function doPreview(){if(!sample)return;const r=await api('/api/preview',{sample,options:opts()});
 if(r.after){$('#afterImg').src=r.after;$('#outDims').textContent=r.dims;}}
function maybeEnable(){$('#runBtn').disabled=!($('#inPath').value&&$('#outPath').value);}
function run(){const job={inPath:$('#inPath').value,outPath:$('#outPath').value,options:opts(),perSub:$('#perSub').checked,recursive:$('#recursive').checked};
 $('#runBtn').disabled=true;$('#count').textContent='Working…';
 const es=new EventSource('/api/process?job='+encodeURIComponent(JSON.stringify(job)));
 es.addEventListener('progress',e=>{const d=JSON.parse(e.data);$('#progFill').style.width=(d.total?d.done/d.total*100:0)+'%';$('#count').innerHTML=`Processing <b>${d.done}/${d.total}</b>`;});
 es.addEventListener('done',e=>{const s=JSON.parse(e.data);es.close();$('#progFill').style.width='100%';
  $('#count').innerHTML=`Done — <b>${s.ok}</b> processed`+(s.skipped?`, ${s.skipped} skipped`:'')+(s.videos?`, ${s.videos} videos ignored`:'')+` → ${s.out}`;
  $('#runBtn').disabled=false;});
 es.addEventListener('error',()=>{es.close();$('#count').textContent='Error — check the folders and try again.';$('#runBtn').disabled=false;});}
// controls
['mode','w','h','scale','maxSide','quality','renameOn','rename','wmText','wmPos','wmOp','wmSz'].forEach(id=>$('#'+id).addEventListener('input',()=>{labels();vis();schedulePreview();}));
$('#outPath').addEventListener('input',maybeEnable);$('#inPath').addEventListener('input',maybeEnable);
function labels(){$('#scaleV').textContent=$('#scale').value;$('#maxV').textContent=$('#maxSide').value;$('#qv').textContent=$('#quality').value;$('#wmOpV').textContent=$('#wmOp').value;$('#wmSzV').textContent=$('#wmSz').value;}
function vis(){const m=$('#mode').value;$('#dimWH').classList.toggle('hidden',!['fit','fill','exact'].includes(m));$('#dimScale').classList.toggle('hidden',m!=='scale');$('#dimMax').classList.toggle('hidden',m!=='max');}
$('#fmtSeg').onclick=e=>{if(e.target.dataset.f){[...e.currentTarget.children].forEach(b=>b.classList.remove('on'));e.target.classList.add('on');schedulePreview();}};
$('#wmSeg').onclick=e=>{const w=e.target.dataset.w;if(!w)return;[...e.currentTarget.children].forEach(b=>b.classList.remove('on'));e.target.classList.add('on');
 $('#wmLogoBox').classList.toggle('hidden',w!=='logo');$('#wmText').classList.toggle('hidden',w!=='text');$('#wmOpts').classList.toggle('hidden',w==='off');schedulePreview();};
$('#themeBtn').onclick=()=>{const c=document.documentElement.getAttribute('data-theme')||(matchMedia('(prefers-color-scheme: dark)').matches?'dark':'light');document.documentElement.setAttribute('data-theme',c==='dark'?'light':'dark');};
// before/after slider
(function(){const c=$('#compare'),aw=$('#aw'),h=$('#handle');let d=false;function mv(x){const r=c.getBoundingClientRect();let p=Math.max(0,Math.min(1,(x-r.left)/r.width));aw.style.width=p*100+'%';h.style.left=p*100+'%';aw.querySelector('img').style.width=(100/p)+'%';}
c.addEventListener('pointerdown',e=>{d=true;mv(e.clientX);});window.addEventListener('pointermove',e=>{if(d)mv(e.clientX);});window.addEventListener('pointerup',()=>d=false);})();
// custom dropdown — native <select> popup is un-stylable (white bg) on Windows Chrome
function closeAllSel(){document.querySelectorAll('.csel.open').forEach(o=>{o.classList.remove('open');o.querySelector('.csel-menu').classList.add('hidden');});}
(function(){const CHEV='<svg class="chev" viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M2.5 4.5 6 8l3.5-3.5"/></svg>';
 document.querySelectorAll('select:not([data-enh])').forEach(sel=>{sel.setAttribute('data-enh','1');sel.style.display='none';
  const wrap=document.createElement('div');wrap.className='csel';const trig=document.createElement('button');trig.type='button';trig.className='csel-trigger';
  const menu=document.createElement('div');menu.className='csel-menu hidden';const lab=document.createElement('span');trig.appendChild(lab);trig.insertAdjacentHTML('beforeend',CHEV);
  const opts=[...sel.options];opts.forEach((o,i)=>{const it=document.createElement('div');it.className='csel-opt';it.textContent=o.textContent;
   it.addEventListener('click',()=>{sel.selectedIndex=i;sync();closeAllSel();sel.dispatchEvent(new Event('input',{bubbles:true}));sel.dispatchEvent(new Event('change',{bubbles:true}));});menu.appendChild(it);});
  function sync(){lab.textContent=opts[sel.selectedIndex]?.textContent||'';[...menu.children].forEach((c,i)=>c.classList.toggle('sel',i===sel.selectedIndex));}
  trig.addEventListener('click',e=>{e.stopPropagation();const open=wrap.classList.contains('open');closeAllSel();if(!open){wrap.classList.add('open');menu.classList.remove('hidden');}});
  menu.addEventListener('click',e=>e.stopPropagation());
  sel.parentNode.insertBefore(wrap,sel);wrap.appendChild(sel);wrap.appendChild(trig);wrap.appendChild(menu);sync();});
 document.addEventListener('click',closeAllSel);document.addEventListener('keydown',e=>{if(e.key==='Escape')closeAllSel();});})();
labels();vis();
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser(description="Aperture local server")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://localhost:{args.port}"
    print(f"Aperture server running at {url}   (Ctrl+C to stop)")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
