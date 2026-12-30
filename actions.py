# -*- coding: utf-8 -*-
"""核心动作：调用已验证的 Node/PowerShell/ffmpeg 脚本，输出实时回调
编码约定：node 输出 UTF-8；PowerShell 5.1（中文系统）输出 GBK"""
import json
import glob
import os
import re
import shutil
import subprocess
import sys
import threading
import time

# ---------- 工具 ----------

def run_cmd(cmd, cwd=None, log=None, shell=False, encoding="utf-8", env=None):
    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding=encoding, errors="replace", shell=shell, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for line in iter(proc.stdout.readline, ""):
            if log: log(line.rstrip())
        proc.wait()
        return proc.returncode == 0, proc.returncode
    except Exception as e:
        if log: log("执行异常: " + str(e))
        return False, -1

def run_cmd_bg(cmd, cwd=None, log=None, done_cb=None, shell=False, encoding="utf-8", env=None):
    def worker():
        ok, rc = run_cmd(cmd, cwd, log, shell, encoding, env=env)
        if done_cb: done_cb(ok, rc)
    t = threading.Thread(target=worker, daemon=True)
    t.start()
    return t

# ---------- 番号提取 ----------

CODE_RE = re.compile(r"([A-Z]{2,8}-[0-9]{2,6})", re.I)  # 允许番号不在开头（如 www.98T.la@SNIS-976_JasnaLTX-U.mp4）

def extract_code(filename):
    m = CODE_RE.search(filename)
    return m.group(1).upper() if m else None

def is_video_file(name):
    return name.lower().endswith((".mp4", ".mkv", ".avi", ".wmv", ".ts", ".m2ts"))

def scan_todo(folder, log=None):
    items = []
    if not os.path.isdir(folder):
        if log: log("文件夹不存在: " + folder)
        return items
    for name in sorted(os.listdir(folder)):
        full = os.path.join(folder, name)
        if os.path.isfile(full) and is_video_file(name):
            code = extract_code(name)
            size = os.path.getsize(full) / 1e9
            items.append({"file": name, "code": code, "size_gb": round(size, 2)})
    if log: log("扫描到 %d 个视频" % len(items))
    return items

# ---------- 视频信息（ffprobe） ----------

def probe_video(ffprobe, path, log=None):
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries",
             "stream=width,height,r_frame_rate,codec_name",
             "-show_entries", "format=duration,size,bit_rate",
             "-of", "json", path],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        j = json.loads(out)
        s = (j.get("streams") or [{}])[0]
        f = j.get("format") or {}
        fps = None
        if s.get("r_frame_rate"):
            try:
                n, d = s["r_frame_rate"].split("/")
                n, d = int(n), int(d)
                fps = round(n / d, 2) if d else n
            except Exception:
                fps = None
        return {
            "width": s.get("width"), "height": s.get("height"),
            "fps": fps, "codec": s.get("codec_name"),
            "duration": float(f.get("duration", 0)),
            "size": int(f.get("size", 0)),
        }
    except Exception as e:
        if log: log("probe 失败: " + str(e))
        return None

# ---------- node 路径 ----------

# DSH 自带 node 的目录布局会随 DSH 升级变化：
#   resources\app\  →  resources\app.asar.unpacked\  →  resources\runtime\primary-runtime\dependencies\node\bin\ （当前）
# 所以除了写死路径外还要做通配/递归探测；否则 DSH 一升级，配置里那条绝对路径失效，
# subprocess 直接报 [WinError 2] 系统找不到指定的文件（且报错信息里看不出是 node 的问题）。
DSH_ROOTS = [
    r"C:/Program Files/DSH Desktop",
    r"C:/DSH",
    os.path.expandvars(r"%LOCALAPPDATA%/Programs/DSH Desktop"),
    os.path.expandvars(r"%LOCALAPPDATA%/DSH"),
]

NODE_CANDIDATES = [
    # 随程序打包的 node（发布版）
    os.path.join(os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "node", "node.exe"),
    os.path.join(os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "node.exe"),
    r"C:/Program Files/DSH Desktop/resources/app.asar.unpacked/node_modules/node/bin/node.exe",
    r"C:/Program Files/DSH Desktop/resources/*/node_modules/node/bin/node.exe",
    r"C:/Program Files/DSH Desktop/resources/runtime/*/dependencies/node/bin/node.exe",
    r"C:/DSH/resources/*/node_modules/node/bin/node.exe",
    r"C:/DSH/resources/runtime/*/dependencies/node/bin/node.exe",
    r"C:/nodejs/node.exe",
    r"C:/Program Files/nodejs/node.exe",
]


def _scan_node_under(root):
    """在 DSH 安装目录里按已知布局找 node.exe（本轮升级的布局再变也不会失效）。"""
    for rel in (
        "resources/runtime/*/dependencies/node/bin/node.exe",
        "resources/*/node_modules/node/bin/node.exe",
        "resources/*/*/node_modules/node/bin/node.exe",
        "resources/*/bin/node.exe",
    ):
        for hit in sorted(glob.glob(os.path.join(root, rel))):
            if os.path.isfile(hit):
                return hit.replace("\\", "/")
    return None

def resolve_node(configured):
    """返回一个确实存在的 node 可执行文件。

    配置值是存在的路径 → 直接用；否则按候选表探测（含 DSH 内置 node 的通配路径）；
    再在 DSH 安装目录里扫描；再不行取 PATH 上的 node.exe；全都找不到才原样返回配置值
    （让报错里能看到配的是什么）。
    """
    if configured and configured.lower() != "node" and os.path.isfile(configured):
        return configured
    for c in NODE_CANDIDATES:
        for hit in sorted(glob.glob(c)):
            if os.path.isfile(hit):
                return hit.replace("\\", "/")
    for root in DSH_ROOTS:
        if root and os.path.isdir(root):
            hit = _scan_node_under(root)
            if hit:
                return hit
    p = shutil.which("node")
    if p and p.lower().endswith(".exe"):   # PATH 上可能是 node.cmd 之类的壳，CreateProcess 起不来
        return p
    return configured or "node"

# ---------- 磁力/ed2k 链接解析 ----------

CODE_RE = re.compile(r'([A-Za-z]{2,8}-\d{2,6})')
LINK_TOKEN_RE = re.compile(r'(ed2k://\S*?\|/|magnet:\?\S+)')
_TRAILING_CJK = re.compile(r'[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]+$')

def parse_magnet_links(text, log=None):
    """解析粘贴的磁力/ed2k 链接文本。

    每行一个或多个链接；从链接内文件名中的番号（如 WWW.98T.LA@JUR-023_...）匹配。
    返回 (code->link 字典, 未识别行列表)。同一番号多个链接时保留第一个。
    支持 ed2k:// 与 magnet:? 两种格式，其余行忽略并提示。
    """
    links = {}
    unmatched = []
    if not text:
        return links, unmatched
    for raw in text.replace('\r\n', '\n').replace('\r', '\n').split('\n'):
        line = raw.strip().rstrip('，。、；;,.')
        if not line:
            continue
        tokens = LINK_TOKEN_RE.findall(line)
        if not tokens:
            unmatched.append(line)
            if log: log("提示: 未识别到磁力/ed2k 链接，已忽略: " + line[:60])
            continue
        for tok in tokens:
            tok = _TRAILING_CJK.sub('', tok)   # 去掉链接尾部混入的中文/全角备注
            m = CODE_RE.search(tok)
            if m:
                code = m.group(1).upper()
                if code not in links:
                    links[code] = tok
                elif log:
                    log("提示: %s 已有链接，忽略重复" % code)
            else:
                unmatched.append(tok)
                if log: log("提示: 链接中未识别到番号，已忽略: " + tok[:60])
    return links, unmatched

# ---------- 草稿生成（node，UTF-8） ----------

def sys_proxy_url():
    """读 Windows 系统代理（Internet Settings.ProxyServer），返回 http://host:port 或 None"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings") as k:
            enabled, _ = winreg.QueryValueEx(k, "ProxyEnable")
            if not enabled:
                return None
            server, _ = winreg.QueryValueEx(k, "ProxyServer")
            if not server:
                return None
            server = str(server).strip()
            if "://" not in server:
                server = "http://" + server
            return server
    except Exception:
        return None


def gen_drafts(scripts_dir, work_dir, out_dir, node, log=None, done_cb=None, data_src=None, force=False,
               todo_dir=None, wm_dir=None, ffprobe=None, promo_img=None, ltx_version=None,
               actress_db=None, base_dir=None):
    js = os.path.join(scripts_dir, "generate-drafts-ltx.js")
    if not os.path.exists(js):
        if log: log("找不到 generate-drafts.js: " + js)
        return None
    node_exe = resolve_node(node)
    if log:
        log("使用 node: " + node_exe)
        if not os.path.isfile(node_exe):
            log("警告: node 不存在（配置值: %s），草稿生成会失败。请在[设置]里把 node 改为 node 或实际 exe 路径" % node)
    cmd = [node_exe, js]
    if force:
        cmd.append("--force")  # 强制重新查 JavDB（默认复用已有草稿）
    # Node 24 的 fetch 默认不读系统代理，而 JavDB 必须走代理(127.0.0.1:7890)；
    # 不设置的话 queryJavdbHttp 会连接超时，导致中文译名/演员全部抓不到。
    env = os.environ.copy()
    env["NODE_USE_ENV_PROXY"] = "1"
    # 代理：优先用系统代理，否则回退 7890
    _sp = sys_proxy_url()
    if _sp:
        if not env.get("HTTPS_PROXY") and not env.get("https_proxy"):
            env["HTTPS_PROXY"] = _sp
        if not env.get("HTTP_PROXY") and not env.get("http_proxy"):
            env["HTTP_PROXY"] = _sp
    # 没有系统代理也不强制注入（用户可能直连或在其他代理环境中）
    # 可移植路径注入（generate-drafts-ltx.js 读这些 env）
    if todo_dir: env["LTX_TODO_DIR"] = todo_dir
    if wm_dir: env["LTX_WM_DIR"] = wm_dir
    if out_dir: env["LTX_OUT_DIR"] = out_dir
    if base_dir: env["LTX_BASE"] = base_dir
    if ffprobe: env["LTX_FFPROBE"] = ffprobe
    if promo_img: env["LTX_PROMO_IMG"] = promo_img
    if ltx_version: env["LTX_VERSION"] = str(ltx_version)
    if actress_db: env["LTX_ACTRESS_DB"] = actress_db
    def on_done(ok, rc):
        src = data_src or os.path.join(scripts_dir, "drafts-data.json")
        dst = os.path.join(out_dir, "drafts-data.json")
        try:
            if os.path.exists(src):
                import shutil
                shutil.copy2(src, dst)
                if log: log("数据已复制到 " + dst)
        except Exception as e:
            if log: log("复制失败: " + str(e))
        if done_cb: done_cb(ok, rc)
    return run_cmd_bg(cmd, cwd=scripts_dir, log=log, done_cb=on_done, encoding="utf-8", env=env)

# ---------- 封面下载 ----------

def download_covers(scripts_dir, material_dir, data_json_path, log=None, done_cb=None, promo_img=None,
                    codes=None, todo_dir=None):
    """下载封面到 素材文件夹/<番号>/1-作品官方封面.jpg
    codes: 指定番号列表（None 则取待发帖文件夹现存视频对应的草稿，避免处理已发帖旧番号）
    todo_dir: 待发帖文件夹，用于按 file 是否仍存在过滤旧草稿"""
    if not os.path.exists(data_json_path):
        if log: log("缺少 drafts-data.json，请先生成草稿")
        return False
    with open(data_json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    # 范围过滤：显式 codes > 待发帖文件夹现存视频的草稿 > 全部草稿
    # （drafts-data.json 会累积已发完贴的旧番号，不能全量处理）
    if codes:
        code_set = set(c.strip().upper() for c in codes if c and c.strip())
        data = [d for d in data if d.get("code") and d["code"].upper() in code_set]
    elif todo_dir and os.path.isdir(todo_dir):
        todo_codes = set()
        for fn in os.listdir(todo_dir):
            if is_video_file(fn):
                c = extract_code(fn)
                if c: todo_codes.add(c)
        data = [d for d in data if d.get("code") and d["code"].upper() in todo_codes]
    # 兜底：视频文件已不在待发帖文件夹的旧条目（已发帖/已移走）一律跳过
    if todo_dir and os.path.isdir(todo_dir):
        data = [d for d in data
                if d.get("file") and os.path.isfile(os.path.join(todo_dir, d["file"]))]
    # 允许 error 条目参与封面下载：DMM 封面 URL 由番号独立构造，无需 javdb 数据
    # （error 条目只有 file/code/error 三字段也能下载；回退 javdb 源时再判空）
    items = [d for d in data if d.get("code")]
    if not items:
        if log: log("没有需要下载封面的番号（待发帖文件夹无匹配草稿，请先扫描/生成草稿）")
        if done_cb: done_cb(False, 0)
        return True

    def worker():
        ok_count = 0
        for d in items:
            code = d["code"]
            fid = _dmm_fid(code)
            if not fid:
                if log: log(code + " 番号无法构造 DMM id，跳过")
                continue
            url = "https://awsimgsrc.dmm.co.jp/pics_dig/digital/video/%s/%spl.jpg" % (fid, fid)
            dest_dir = os.path.join(material_dir, code)
            os.makedirs(dest_dir, exist_ok=True)
            dest = os.path.join(dest_dir, "1-作品官方封面.jpg")
            _copy_promo(promo_img, dest_dir, log)
            if log: log("下载封面 " + code + " ...")
            # DMM 源与 JavDB 源都要尝试：任何一边失败都不能直接放弃
            ok = False
            try:
                ok = _download(url, dest, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0 Safari/537.36"}, log=log)
            except Exception as e:
                if log: log("  " + code + " DMM 源不可用: " + str(e))
            if ok and os.path.exists(dest) and os.path.getsize(dest) > 30000:
                ok_count += 1
                if log: log("  封面 OK " + code)
                _enhance_cover_if_low(dest, log, code)
            else:
                jd_url = d.get("cover")
                if jd_url:
                    if log: log("  " + code + " 回退 JavDB 源: " + jd_url)
                    try:
                        # JavDB 图片校验 UA/Referer，不带会被 403
                        jd_headers = {
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
                            "Referer": "https://javdb.com/",
                            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                        }
                        ok2 = _download(jd_url, dest, headers=jd_headers, log=log)
                    except Exception as e2:
                        ok2 = False
                        if log: log("  " + code + " JavDB 源也失败: " + str(e2))
                    if ok2 and os.path.exists(dest) and os.path.getsize(dest) > 30000:
                        ok_count += 1
                        if log: log("  回退 OK " + code)
                        _enhance_cover_if_low(dest, log, code)
                    else:
                        if log: log("  " + code + " 两个封面源都失败")
                else:
                    if log: log("  " + code + " 没有 JavDB 封面地址可用")
        if log: log("封面下载完成: %d/%d" % (ok_count, len(items)))
        if done_cb: done_cb(ok_count > 0, 0)
    threading.Thread(target=worker, daemon=True).start()
    return True

def _enhance_cover_if_low(path, log=None, code=""):
    """短边低于阈值时 2x 放大增强（复用 AV封面下载器算法）"""
    try:
        from PIL import Image, ImageFilter, ImageEnhance
        with Image.open(path) as im:
            w, h = im.size
            short = min(w, h)
            if short >= 900:
                return  # 已够清晰，不处理
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            else:
                im = im.copy()
            new_w, new_h = w * 2, h * 2
            im = im.resize((new_w, new_h), Image.LANCZOS)
            im = im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=130, threshold=3))
            im = im.filter(ImageFilter.SHARPEN)
            im = ImageEnhance.Contrast(im).enhance(1.15)
            im = ImageEnhance.Color(im).enhance(1.08)
            im.save(path, "JPEG", quality=95, subsampling=0)
            if log: log("  " + code + " 低分辨率封面已 2x 增强 (" + str(w) + "x" + str(h) + " -> " + str(new_w) + "x" + str(new_h) + ")")
    except Exception as e:
        if log: log("  " + code + " 封面增强失败: " + str(e))

def _dmm_fid(code):
    m = re.match(r"^([A-Z]+)-([0-9]+)$", code)
    if not m: return None
    return m.group(1).lower() + m.group(2).zfill(5)

def _download(url, dest, headers=None, log=None):
    """与 Jasna 版完全一致的下载逻辑（固定 .tmp + os.replace）。
    唯一增加：网络中断（IncompleteRead/连接重置）时整体重试 2 次。"""
    import urllib.request, urllib.error, time
    data = None
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
            break
        except urllib.error.HTTPError as e:
            # 403/404 是永久错误（该源没有这张图），重试无意义，立刻抛出
            if e.code in (403, 404):
                raise RuntimeError("下载失败: HTTP %d（该源无此图）" % e.code)
            last = e
            if log:
                log("  下载失败(第%d次): %s" % (attempt + 1, e))
            time.sleep(2)
        except Exception as e:
            last = e
            if log:
                log("  下载失败(第%d次): %s" % (attempt + 1, e))
            time.sleep(2)
    if data is None:
        raise RuntimeError("下载失败: " + str(last))
    tmp = dest + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dest)
    return True

def _copy_promo(promo_img, dest_dir, log=None):
    """把文宣图复制为 0-文宣图<扩展名>（发帖上传顺序 0；已存在则跳过）"""
    if not promo_img or not os.path.exists(promo_img):
        return
    ext = os.path.splitext(promo_img)[1].lower() or ".png"
    dst = os.path.join(dest_dir, "0-文宣图" + ext)
    if os.path.exists(dst):
        return
    try:
        shutil.copy2(promo_img, dst)
        if log: log("  文宣图已复制: " + dst)
    except Exception as e:
        if log: log("  文宣图复制失败: " + str(e))

# ---------- jasna 截图归位 ----------

def collect_jasna_shots(jasna_dir, material_dir, codes, log=None, done_cb=None, move=True, prefix="5-AI工程完成图"):
    """从 jasna截图 文件夹按番号匹配图片，归位为素材文件夹 <番号>/5-AI工程完成图.<ext>
    move=True（默认）为移动（源文件不再保留）；False 为复制
    codes: 指定番号列表；None 表示自动扫描 jasna截图 文件夹内所有 <番号>.<ext>"""
    import shutil
    if not os.path.isdir(jasna_dir):
        if log: log("jasna截图 文件夹不存在: " + str(jasna_dir))
        if done_cb: done_cb(False, -1)
        return False
    IMGS = (".jpg", ".jpeg", ".png")
    targets = []
    if codes:
        for code in codes:
            if not code: continue
            for ext in IMGS:
                q = os.path.join(jasna_dir, code + ext)
                if os.path.exists(q):
                    targets.append((code, q))
                    break
    else:
        for fn in sorted(os.listdir(jasna_dir)):
            base, ext = os.path.splitext(fn)
            if ext.lower() not in IMGS: continue
            m = re.match(r"^([A-Z]{2,8}-[0-9]{2,6})$", base)
            if m:
                targets.append((m.group(1), os.path.join(jasna_dir, fn)))

    def worker():
        ok_count = 0
        for code, src in targets:
            dest_dir = os.path.join(material_dir, code)
            if not os.path.isdir(dest_dir):
                if log: log("  " + code + " 素材文件夹不存在，跳过")
                continue
            ext = os.path.splitext(src)[1].lower() or ".png"
            # 已存在同序号文件则跳过
            found = None
            if os.path.isdir(dest_dir):
                for fn in os.listdir(dest_dir):
                    if fn.startswith(prefix) and fn.lower().endswith(IMGS):
                        found = fn
                        break
            if found:
                if log: log("  " + code + " " + prefix + "已存在（" + found + "），跳过")
                ok_count += 1
                continue
            dst = os.path.join(dest_dir, prefix + ext)
            try:
                if move:
                    shutil.move(src, dst)
                    if log: log("  " + code + " -> " + dst + "（已移动）")
                else:
                    shutil.copy2(src, dst)
                    if log: log("  " + code + " -> " + dst)
                ok_count += 1
            except Exception as e:
                if log: log("  " + code + " 归位失败: " + str(e))
        if log: log("jasna 截图归位完成: %d/%d" % (ok_count, len(targets)))
        if done_cb: done_cb(ok_count > 0, 0)
    threading.Thread(target=worker, daemon=True).start()
    return True

# ---------- 查重图（2026-09 v1.8 起停用“论坛搜索截图生成”，改从 查重图 文件夹按番号获取） ----------

# 原“生成查重图”功能已停用（capture-search.ps1 不再调用），如需恢复请取消下方整段注释：
# def search_dup(scripts_dir, material_dir, code, log=None, done_cb=None):
#     ps1 = os.path.join(scripts_dir, "capture-search.ps1")
#     out = os.path.join(material_dir, code, "3-搜索查重图.jpg")
#     os.makedirs(os.path.dirname(out), exist_ok=True)
#     cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, "-Code", code, "-OutFile", out]
#     def on_done(ok, rc):
#         if log: log("查重图 %s %s" % (code, "OK" if ok else "失败"))
#         if done_cb: done_cb(ok, rc)
#     run_cmd_bg(cmd, cwd=scripts_dir, log=log, done_cb=on_done, encoding="gbk")

# 查重图归位：从 查重图 文件夹按番号匹配 <番号>.<jpg|jpeg|png>，**移动**为素材 <番号>/3-搜索查重图.<ext>
# （与 jasna 截图归位 collect_jasna_shots 一致：默认 move=True 移动，源文件不再保留；move=False 才复制）
def collect_dup_shots(dup_dir, material_dir, codes, log=None, done_cb=None, move=True):
    """查重图归位：把 查重图 文件夹里的 <番号>.<jpg|jpeg|png> **移动**到素材 <番号>/3-搜索查重图.<ext>
    默认 move=True（移动，源文件不保留，同 jasna 归位）；False 为复制
    codes: 指定番号列表；None 表示自动扫描 查重图 文件夹内所有 <番号>.<ext>"""
    import shutil
    if not os.path.isdir(dup_dir):
        if log: log("查重图文件夹不存在: " + str(dup_dir))
        if done_cb: done_cb(False, -1)
        return False
    IMGS = (".jpg", ".jpeg", ".png")
    targets = []
    if codes:
        for code in codes:
            if not code: continue
            for ext in IMGS:
                q = os.path.join(dup_dir, code + ext)
                if os.path.exists(q):
                    targets.append((code, q))
                    break
    else:
        for fn in sorted(os.listdir(dup_dir)):
            base, ext = os.path.splitext(fn)
            if ext.lower() not in IMGS: continue
            m = re.match(r"^([A-Z]{2,8}-[0-9]{2,6})$", base)
            if m:
                targets.append((m.group(1), os.path.join(dup_dir, fn)))

    def worker():
        ok_count = 0
        for code, src in targets:
            dest_dir = os.path.join(material_dir, code)
            if not os.path.isdir(dest_dir):
                if log: log("  " + code + " 素材文件夹不存在，跳过")
                continue
            ext = os.path.splitext(src)[1].lower() or ".png"
            found = None
            if os.path.isdir(dest_dir):
                for fn in os.listdir(dest_dir):
                    if fn.startswith("3-搜索查重图") and fn.lower().endswith(IMGS):
                        found = fn
                        break
            if found:
                if log: log("  " + code + " 3-搜索查重图已存在（" + found + "），跳过")
                ok_count += 1
                continue
            dst = os.path.join(dest_dir, "3-搜索查重图" + ext)
            try:
                if move:
                    shutil.move(src, dst)
                    if log: log("  " + code + " -> " + dst + "（已移动）")
                else:
                    shutil.copy2(src, dst)
                    if log: log("  " + code + " -> " + dst)
                ok_count += 1
            except Exception as e:
                if log: log("  " + code + " 归位失败: " + str(e))
        if log: log("查重图归位完成: %d/%d" % (ok_count, len(targets)))
        if done_cb: done_cb(ok_count > 0, 0)
    threading.Thread(target=worker, daemon=True).start()
    return True

# ---------- 水印（PowerShell，GBK） ----------

# watermark-video.ps1 / collect-thumbs.ps1 必须保持纯 ASCII：
# PS 5.1 用 ANSI(GBK) 解码无 BOM 脚本，中文会让「注释吞掉下一行代码」（曾导致读源码率那行
# 被静默注释掉，压制码率永远退回 4 Mbps）。所以脚本输出英文，在这里翻译回中文给日志。
_WM_ZH = (
    ("ERROR video-not-found:", "错误：视频不存在"),
    ("ERROR font-missing:", "错误：水印字体缺失"),
    ("ERROR logo-missing:", "错误：LOGO 水印图片缺失"),
    ("Logo:", "LOGO："),
    ("Swap every:", "交替周期："),
    ("Processing:", "处理中："),
    ("Resolution:", "分辨率："),
    ("Source bitrate:", "源码率："),
    ("(from stream)", "（取自视频流）"),
    ("(from format)", "（取自容器）"),
    ("(from size/duration)", "（按体积/时长换算）"),
    ("(from resolution-fallback)", "（分辨率兜底估算，建议检查源文件）"),
    ("Target bitrate:", "目标码率："),
    ("Output dir:", "输出目录："),
    ("Output:", "输出："),
    ("OK ", "完成 "),
    ("FAILED", "失败"),
)

_THUMBS_ZH = (
    ("ERROR watermark-dir-missing:", "错误：水印压制目录不存在"),
    (" thumbnail(s) in ", " 张缩略图，位置 "),
    ("MOVED ", "已归位 "),
    ("SKIP dir-missing ", "跳过（素材目录不存在）："),
    ("SKIP code-not-found ", "跳过（无法提取番号）："),
    ("DONE moved=", "完成：已归位 "),
    ("skipped=", "，跳过 "),
    ("Found ", "发现 "),
)

def _zh_line(line, table):
    s = line
    for en, zh in table:
        if en in s:
            s = s.replace(en, zh)
    return s

def _b64_arg(s):
    """把含中文的参数编码成 base64（纯 ASCII），避免 PowerShell 5.1 命令行 GBK 解码乱码"""
    import base64
    return base64.b64encode(str(s).encode("utf-8")).decode("ascii")

def watermark_video(scripts_dir, video, log=None, done_cb=None, output_dir=None, logo=None, bitrate=8000,
                   work_dir=None, ffmpeg=None, upscale1080=False):
    """新版 LOGO 水印：先输出到纯 ASCII 工作目录，再由 Python 移动到目标目录。
    ffmpeg 完全不接触中文路径；目标目录被占用时由 Python 侧重试并给出明确日志。"""
    import shutil, time
    ps1 = os.path.join(scripts_dir, "watermark-logo.ps1")
    # 临时输出目录：程序数据目录下的 work\wm_out（ASCII 路径）
    ascii_out = os.path.join(work_dir, "wm_out") if work_dir else os.path.join(scripts_dir, "ltx", "work", "wm_out")
    os.makedirs(ascii_out, exist_ok=True)

    # 清理 ASCII 工作目录里的同名旧文件（ffmpeg -y 遇到被占用文件会失败）
    base = os.path.splitext(os.path.basename(video))[0]
    if base.lower().startswith("www.98t.la@"):
        base = base[11:]
    if base.lower().endswith("_wm"):
        base = base[:-3]
    fname = "www.98T.la@" + base + "_wm.mp4"
    stale = os.path.join(ascii_out, fname)
    if os.path.exists(stale):
        try:
            os.remove(stale)
        except Exception as e:
            if log: log("警告：ASCII 工作目录旧文件无法删除: " + str(e))

    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, "-Video", video]
    cmd += ["-OutputDirB64", _b64_arg(ascii_out)]
    if logo:
        cmd += ["-LogoB64", _b64_arg(logo)]
    if bitrate:
        cmd += ["-Bitrate", str(bitrate)]
    if upscale1080:
        cmd += ["-Upscale1080", "1"]

    def on_done(ok, rc):
        moved = False
        if ok and output_dir:
            src = os.path.join(ascii_out, fname)
            dst = os.path.join(output_dir, fname)
            for attempt in range(5):
                try:
                    shutil.move(src, dst)
                    moved = True
                    if log: log("水印已移动到: " + dst)
                    break
                except Exception as e:
                    if log:
                        log("  移动水印失败(第%d次): %s winerror=%s" % (attempt + 1, e, getattr(e, "winerror", None)))
                    time.sleep(2)
            if not moved and log:
                log("水印文件仍留在: " + src + "（请手动移动）")
        if done_cb: done_cb(ok, rc)

    if ffmpeg:
        cmd += ["-Ffmpeg", ffmpeg]
    tlog = (lambda s: log(_zh_line(s, _WM_ZH))) if log else None
    run_cmd_bg(cmd, cwd=scripts_dir, log=tlog, done_cb=on_done, encoding="gbk")

# ---------- 抽帧（PowerShell，GBK） ----------

def extract_gifs(scripts_dir, video, count, out_dir, log=None, done_cb=None, mode="closeup", renew=False,
                 work_dir=None, ffmpeg=None):
    """mode='closeup' 按画面特征挑精彩特写；'even' 为均匀抽帧。
    renew=True 时「重新生成一批」：避开上一批选过的时间点（±20 秒）重新挑。"""
    ps1 = os.path.join(scripts_dir, "extract-gifs.ps1")
    os.makedirs(out_dir, exist_ok=True)
    # 重新抽帧前把旧 GIF 挪到 _old，避免新旧叠加
    try:
        olds = [f for f in os.listdir(out_dir) if f.lower().endswith(".gif")]
        if olds:
            bak = os.path.join(out_dir, "_old")
            os.makedirs(bak, exist_ok=True)
            for f in olds:
                try:
                    shutil.move(os.path.join(out_dir, f), os.path.join(bak, f))
                except Exception:
                    pass
            if log: log("旧 GIF 已备份到 7-展示图\\_old（%d 个）" % len(olds))
    except Exception:
        pass
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1,
           "-Video", video, "-Count", str(count), "-OutDir", out_dir]
    if ffmpeg:
        cmd += ["-Ffmpeg", ffmpeg]
    if mode == "closeup":
        try:
            import closeup, json, tempfile
            if ffmpeg:
                closeup.set_ffmpeg(ffmpeg=ffmpeg, ffprobe=ffmpeg.replace("ffmpeg", "ffprobe"))
            # 缓存放在程序工作目录，不放在 7-展示图（那里只应有 GIF）
            cache_dir = os.path.join(work_dir or os.path.join(scripts_dir, "ltx", "work"), "closeup_cache")
            try:
                os.makedirs(cache_dir, exist_ok=True)
            except Exception:
                cache_dir = tempfile.gettempdir()
            cache = os.path.join(cache_dir, os.path.basename(os.path.dirname(out_dir.rstrip("\\/"))) + "_closeup_cache.json")
            vkey = None
            try:
                # 算法版本进 key；数量也进 key（改张数后重新挑）
                vkey = ["highlight-v1", os.path.basename(video), int(closeup._duration(video)), int(count)]
            except Exception:
                pass
            c = {}
            try:
                with open(cache, "r", encoding="utf-8") as f:
                    c = json.load(f)
            except Exception:
                c = {}
            if c.get("key") != vkey:
                c = {}
            cands = c.get("cands") or None
            times = c.get("times")
            history = c.get("history") or []

            def _split_times(s):
                out = []
                for x in str(s).split(","):
                    try: out.append(float(x))
                    except Exception: pass
                return out

            if renew:
                # 换一批：排除上一批 + 历史所有选过的时间点（±20 秒）
                used = []
                for h in history: used += _split_times(h)
                if times: used += _split_times(times)
                if not cands:
                    if log: log("换一批需要先分析全片（约 3-5 分钟）...")
                    cands = closeup.analyze(video, log=log)
                cands = closeup.ensure_vision(video, cands, log=log)
                picks = closeup.pick_highlight(cands, count, exclude_times=used, log=log)
                if picks:
                    if times: history.append(times)
                    times = ",".join("%.1f" % p[0] for p in picks)
                    if log: log("已换一批：%d 个新的精彩特写时间点" % len(picks))
                else:
                    if log: log("换一批：排除后没有可用候选，沿用上一批")
            if not times:
                if not cands:
                    if log: log("开始挑选精彩特写镜头（全片采样 + 动作强度分析，约需 3-5 分钟）...")
                    cands = closeup.analyze(video, log=log)
                cands = closeup.ensure_vision(video, cands, log=log)
                picks = closeup.pick_highlight(cands, count, log=log)
                if picks:
                    times = ",".join("%.1f" % p[0] for p in picks)
                    if log: log("已选定 %d 个精彩特写时间点（重点区域可多张）" % len(picks))
            if times:
                cmd += ["-Times", times]
                try:
                    with open(cache, "w", encoding="utf-8") as f:
                        json.dump({"key": vkey, "times": times,
                                   "cands": (cands if cands else None), "history": history}, f)
                except Exception:
                    pass
            else:
                if log: log("特写选帧无结果，退回均匀抽帧")
        except Exception as e:
            if log: log("特写选帧失败（%s），退回均匀抽帧" % e)
    def on_done(ok, rc):
        # 水印添加图归位：展示图目录内 *_watermark.* → 番号文件夹根目录 4-水印添加图.*
        # （extract-gifs.ps1 须保持 ASCII-only，中文命名只能在 Python 侧处理）
        if ok and os.path.isdir(out_dir):
            parent = os.path.dirname(out_dir.rstrip("\\/"))
            for f in os.listdir(out_dir):
                if "_watermark" in f.lower() and f.lower().endswith((".jpg", ".jpeg", ".png")):
                    dst = os.path.join(parent, "4-水印添加图" + os.path.splitext(f)[1].lower())
                    try:
                        shutil.move(os.path.join(out_dir, f), dst)
                        if log: log("水印添加图归位: " + dst)
                    except Exception as e:
                        if log: log("水印添加图归位失败: " + str(e))
                    break
        if done_cb: done_cb(ok, rc)
    run_cmd_bg(cmd, cwd=scripts_dir, log=log, done_cb=on_done, encoding="gbk")

# ---------- PotPlayer 缩略图 ----------

def open_potplayer_playlist(potplayer, water_finish, log=None):
    if not os.path.exists(potplayer):
        if log: log("PotPlayer 未找到: " + potplayer)
        return False
    pattern = os.path.join(water_finish, "www.98T.LA@*.mp4")
    cmd = [potplayer, pattern]
    return run_cmd(cmd, log=log, encoding="gbk")

def collect_thumbs(scripts_dir, material_dir, water_finish, log=None, done_cb=None):
    ps1 = os.path.join(scripts_dir, "collect-thumbs.ps1")
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, "-MaterialDir", material_dir]
    if water_finish:
        cmd += ["-WmDir", water_finish]
    tlog = (lambda s: log(_zh_line(s, _THUMBS_ZH))) if log else None
    run_cmd_bg(cmd, cwd=scripts_dir, log=tlog, done_cb=done_cb, encoding="gbk")

# ---------- LTX 发帖内容生成 ----------

LTX_VERSION_DEFAULT = "13.2"

# 画质档（Jasna 软件内实际档位；默认 V2 高画质）
LTX_QUALITY_ZH = {
    "v2_standard": "V2 标准画质（推荐）",
    "v2_good": "V2 良好画质（慢约1.5倍）",
    "v2_high": "V2 高画质",
    "v1_basic": "V1 基础画质（快约1.7倍）",
    "v1_standard": "V1 标准画质（速度相同）",
    "v1_good": "V1 良好画质（慢约1.5倍）",
    "v1_high": "V1 高画质（慢约2.5倍）",
    "v1_top": "V1 顶级画质（慢约5倍）",
}
LTX_QUALITY_ORDER = ["v2_standard", "v2_good", "v2_high", "v1_basic",
                     "v1_standard", "v1_good", "v1_high", "v1_top"]
LTX_QUALITY_DEFAULT = "v1_high"

def _ver_tuple(v):
    """'13.2' / '0.12.4' -> (13, 2) / (0, 12, 4)，解析失败返回 (0,)"""
    try:
        return tuple(int(x) for x in str(v).strip().lstrip("vV").split(".") if x != "")
    except Exception:
        return (0,)

def price_for_ltx(dur_min):
    """LTX 独立定价（LTX 版规第四节）：<55=6 / 55-90=8 / 90-140=10 / 140-180=12 / >=180=14 封顶"""
    try:
        m = float(dur_min)
    except Exception:
        return "?"
    if m < 55: return 6
    if m < 90: return 8
    if m < 140: return 10
    if m < 180: return 12
    return 14

def ltx_title_tag(version, big_mosaic=False, realplksr=False):
    """LTX 标题类型标签：【破解/ED2K/Jasna13.2-LTX[/D][/R]】"""
    tag = "【破解/ED2K/Jasna" + str(version) + "-LTX"
    if big_mosaic: tag += "/D"
    if realplksr: tag += "/R"
    return tag + "】"

def _actress_title(cn_final, cn, jp):
    """标题专用：把 cnTitleFinal 尾部的 "——中文名" 补成 "——中文名（日文原名）"。
    无论中文名与日文名是否相同都加括号；仅用于帖子标题。"""
    if not cn_final or not cn or not jp:
        return cn_final
    if cn_final.endswith("——" + cn):
        return cn_final[: -len(cn)] + cn + "（" + jp + "）"
    return cn_final

def _ltx_film_name(cn_final, lead_cn, lead_jp, with_actress=False):
    """标题里的片名：LTX 版规只要求「番号+片名」，默认去掉尾部 ——女优名；
    with_actress=True 时保留（并可带日文名括号）。"""
    if not cn_final:
        return ""
    if with_actress:
        return _actress_title(cn_final, lead_cn, lead_jp)
    s = cn_final
    if lead_cn:
        if lead_jp and s.endswith("——" + lead_cn + "（" + lead_jp + "）"):
            return s[: -len("——" + lead_cn + "（" + lead_jp + "）")]
        if s.endswith("——" + lead_cn):
            return s[: -len("——" + lead_cn)]
    return s

# ---------- 程序日志归位（LTX 版规强制：软件导出的 .txt 日志必须随帖上传） ----------

def collect_upload_shots(upload_dir, material_dir, codes, log=None, done_cb=None, move=True):
    """上传截图归位：把 上传截图 文件夹里的截图 **移动**到素材 <番号>/6-资源上传截图.<ext>
    支持文件名：<番号>_上传截图 / <番号>-上传截图 / <番号>_<任意>.png|jpg / <番号>.png|jpg
    codes: 指定番号列表；None 表示自动扫描文件夹内所有能提取番号的图片"""
    import shutil
    if not upload_dir or not os.path.isdir(upload_dir):
        if log: log("上传截图文件夹不存在: " + str(upload_dir))
        if done_cb: done_cb(False, -1)
        return False
    IMGS = (".jpg", ".jpeg", ".png")
    targets = []
    seen = set()

    def _add(code, path):
        if not code or code in seen:
            return
        seen.add(code)
        targets.append((code, path))

    if codes:
        for code in codes:
            if not code:
                continue
            for nm in (code + "_上传截图", code + "-上传截图", code,
                       code + "_资源上传截图", code + "_115上传截图"):
                for ext in IMGS:
                    q = os.path.join(upload_dir, nm + ext)
                    if os.path.exists(q):
                        _add(code, q)
                        break
                if code in seen:
                    break
    else:
        for fn in sorted(os.listdir(upload_dir)):
            base, ext = os.path.splitext(fn)
            if ext.lower() not in IMGS:
                continue
            c = extract_code(fn)
            if c:
                _add(c, os.path.join(upload_dir, fn))

    def worker():
        ok_count = 0
        for code, src in targets:
            dest_dir = os.path.join(material_dir, code)
            if not os.path.isdir(dest_dir):
                if log: log("  " + code + " 素材文件夹不存在，跳过")
                continue
            ext = os.path.splitext(src)[1].lower() or ".png"
            found = None
            for fn in os.listdir(dest_dir):
                if fn.startswith("6-资源上传截图") and fn.lower().endswith(IMGS):
                    found = fn
                    break
            if found:
                if log: log("  " + code + " 6-资源上传截图已存在（" + found + "），跳过")
                ok_count += 1
                continue
            dst = os.path.join(dest_dir, "6-资源上传截图" + ext)
            try:
                if move:
                    shutil.move(src, dst)
                    if log: log("  " + code + " -> " + dst + "（已移动）")
                else:
                    shutil.copy2(src, dst)
                    if log: log("  " + code + " -> " + dst)
                ok_count += 1
            except Exception as e:
                if log: log("  " + code + " 上传截图归位失败: " + str(e))
        if log: log("上传截图归位完成: %d/%d" % (ok_count, len(targets)))
        if done_cb: done_cb(ok_count > 0, 0)
    threading.Thread(target=worker, daemon=True).start()
    return True


def collect_logs(log_dir, material_dir, codes, log=None, done_cb=None, move=True):
    """从 日志 文件夹按番号匹配 <番号>.txt，归位为素材 <番号>/8-程序日志.txt（默认移动）"""
    import shutil
    if not log_dir or not os.path.isdir(log_dir):
        if log: log("日志文件夹不存在: " + str(log_dir))
        if done_cb: done_cb(False, -1)
        return False
    exts = (".txt", ".log")
    targets = []
    if codes:
        for code in codes:
            if not code: continue
            for ext in exts:
                q = os.path.join(log_dir, code + ext)
                if os.path.exists(q):
                    targets.append((code, q)); break
    else:
        for fn in sorted(os.listdir(log_dir)):
            base, ext = os.path.splitext(fn)
            if ext.lower() not in exts: continue
            m = re.match(r"^([A-Za-z]{2,8}-[0-9]{2,6})$", base)
            if m:
                targets.append((m.group(1).upper(), os.path.join(log_dir, fn)))
    def worker():
        ok_count = 0
        for code, src in targets:
            dest_dir = os.path.join(material_dir, code)
            if not os.path.isdir(dest_dir):
                if log: log("  " + code + " 素材文件夹不存在，跳过")
                continue
            dst = os.path.join(dest_dir, "8-程序日志.txt")
            if os.path.exists(dst):
                if log: log("  " + code + " 8-程序日志.txt 已存在，跳过")
                ok_count += 1
                continue
            try:
                if move: shutil.move(src, dst)
                else: shutil.copy2(src, dst)
                ok_count += 1
                if log: log("  " + code + " -> " + dst)
            except Exception as e:
                if log: log("  " + code + " 日志归位失败: " + str(e))
        if log: log("程序日志归位完成: %d/%d" % (ok_count, len(targets)))
        if done_cb: done_cb(ok_count > 0, 0)
    threading.Thread(target=worker, daemon=True).start()
    return True

# ---------- 预告（LTX 版规第六节） ----------

def gen_pre_announcements(out_dir, codes, drafts, new_flag=False, log=None, done_cb=None):
    """生成【预告】番号 文本（单账号最多同时 2 条；普通 48h / 新片 24h）"""
    final_dir = os.path.join(out_dir, "预告")
    os.makedirs(final_dir, exist_ok=True)
    rows = []
    for code in codes:
        name = code + ("（新片）" if new_flag else "")
        title = "【预告】" + name
        text = ("# LTX 预告 — " + code + "\n\n"
                "**标题**：\n\n" + title + "\n\n"
                "**发帖设置**：\n\n"
                "- 阅读权限：请设置仅高等级/登录可见，避免误买\n"
                "- 单账号同时最多 **2** 条预告\n"
                "- 普通片 **48 小时**、新片 **24 小时** 内发布；超时每帖罚 100 金\n"
                "- 预告发布后 3 小时内可自由更换内容；超过 3 小时需版主同意\n"
                "- 预告失效的番号需版主删帖后才能重新预告\n")
        fp = os.path.join(final_dir, "预告-" + code + ".md")
        with open(fp, "w", encoding="utf-8") as f:
            f.write(text)
        rows.append((code, title, fp))
        if log: log("已生成预告: " + fp)
    summary = os.path.join(final_dir, "README-预告.md")
    SL = ["# LTX 预告清单", "", "> 生成时间: " + time.strftime("%Y-%m-%d %H:%M"), "",
          "| 番号 | 标题 | 文件 |", "|---|---|---|"]
    for code, title, fp in rows:
        SL.append("| " + code + " | " + title + " | " + fp + " |")
    with open(summary, "w", encoding="utf-8") as f:
        f.write("\n".join(SL))
    if log: log("预告清单: " + summary + "（共 %d 条）" % len(rows))
    if done_cb: done_cb(len(rows) > 0, 0)
    return True

# ---------- 发帖内容（每番号一份 md + 索引） ----------

def gen_final_posts_ltx(scripts_dir, material_dir, out_dir, engine_dir, log=None, done_cb=None,
                        upload_shot_dir=None, promo_img=None, water_finish_dir=None, ffprobe=None,
                        codes=None, todo_dir=None, links=None, dup_shot_dir=None, log_dir=None,
                        ltx_version=LTX_VERSION_DEFAULT, flags=None, title_actress=False, quality=None):
    """LTX 发帖内容：素材归整（0-8 序号）+ 完整性检查 + LTX 标题/正文/售价/合规提示。
    flags: {code: {"D": bool, "R": bool, "interp": bool}}"""
    quality = quality or LTX_QUALITY_DEFAULT
    data_path = os.path.join(out_dir, "drafts-data.json")
    if not os.path.exists(data_path):
        data_path = os.path.join(scripts_dir, "drafts-data.json")
    data = []
    if os.path.exists(data_path):
        try:
            with open(data_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = []
    # 元数据兜底：LTX 草稿没有该番号时，借用 Jasna 版 drafts-data.json 的同番号元数据
    # （LTX 允许对已发过「破解」的同番号重做一次，中文译名/女优名可直接复用）
    fallback = {}
    try:
        fbp = os.path.join(scripts_dir, "drafts-data.json")
        if os.path.abspath(fbp) != os.path.abspath(data_path) and os.path.exists(fbp):
            with open(fbp, "r", encoding="utf-8") as f:
                for d in json.load(f):
                    if d.get("code") and not d.get("error"):
                        fallback[d["code"]] = d
    except Exception:
        fallback = {}
    if not data and not fallback:
        if log: log("缺少 drafts-data.json，请先生成 LTX 草稿")
        if done_cb: done_cb(False, -1)
        return False
    final_dir = os.path.join(out_dir, "final")
    os.makedirs(final_dir, exist_ok=True)
    IMGS = (".jpg", ".jpeg", ".png")

    def find_prefixed(folder, prefix):
        if not os.path.isdir(folder):
            return None
        for fn in os.listdir(folder):
            if fn.startswith(prefix) and fn.lower().endswith(IMGS):
                return os.path.join(folder, fn)
        return None

    def place(base, prefix, src, move=False):
        if not src or not os.path.exists(src):
            return None
        dst = os.path.join(base, prefix + os.path.splitext(src)[1].lower())
        try:
            if os.path.abspath(src) == os.path.abspath(dst):
                return dst
            if move:
                # 同目录用 os.replace（原子、快）；跨目录用 shutil.move（真正移动，不留源文件）
                if os.path.dirname(os.path.abspath(src)) == os.path.abspath(base):
                    os.replace(src, dst)
                else:
                    shutil.move(src, dst)
            else:
                shutil.copy2(src, dst)
            return dst
        except Exception:
            return src

    draft_map = {}
    for d in data:
        if d.get("code"):
            draft_map[d["code"]] = d
    if codes:
        codes = [c.strip().upper() for c in codes if c and c.strip()]
        codes = [c for c in codes if c in draft_map or c in fallback or os.path.isdir(os.path.join(material_dir, c))]
    elif todo_dir and os.path.isdir(todo_dir):
        codes = [d["code"] for d in data
                 if d.get("code") and d.get("file")
                 and os.path.isfile(os.path.join(todo_dir, d["file"]))]
        if log: log("默认范围=待发帖文件夹现存视频: " + ", ".join(codes) if codes else "默认范围: 待发帖文件夹无匹配草稿")
    else:
        codes = sorted(draft_map.keys())
    if not codes:
        if log: log("未找到任何番号（请先在番号框填写番号，或先生成 LTX 草稿）")
        if done_cb: done_cb(False, -1)
        return False
    if log: log("本次生成 LTX 帖子番号: " + ", ".join(codes))
    if links:
        miss = [c for c in codes if c not in links]
        if miss:
            if log: log("未匹配到 ed2k/磁力链接的番号（保留占位符）: " + ", ".join(miss))

    written = []
    summary_rows = []
    history_rows = []
    for code in codes:
        d = draft_map.get(code) or fallback.get(code) or {}
        base = os.path.join(material_dir, code)
        fl = (flags or {}).get(code) or {}
        big_mosaic = bool(fl.get("D"))
        realplksr = bool(fl.get("R"))
        interp = bool(fl.get("interp"))
        L = []
        def P(s): L.append(s)
        P("# LTX 发帖内容 — " + code)
        P("")
        P("> 生成时间: " + time.strftime("%Y-%m-%d %H:%M") + " · 素材文件夹: " + base)
        P("> 版规: JASNA LTX " + str(ltx_version) + " 版")
        P("")
        # ---- 素材归整 ----
        if os.path.isdir(base):
            if not find_prefixed(base, "0-文宣图"):
                place(base, "0-文宣图", promo_img)
            if not find_prefixed(base, "1-作品官方封面"):
                place(base, "1-作品官方封面", os.path.join(base, "封面.jpg"), move=True)
            if not find_prefixed(base, "2-PotPlayer缩略图"):
                place(base, "2-PotPlayer缩略图", os.path.join(base, "PotPlayer缩略图.jpg"), move=True)
            if not find_prefixed(base, "3-搜索查重图"):
                place(base, "3-搜索查重图", os.path.join(base, "查重图.jpg"), move=True)
            if not find_prefixed(base, "3-搜索查重图") and dup_shot_dir:
                for ext in IMGS:
                    q = os.path.join(dup_shot_dir, code + ext)
                    if os.path.exists(q):
                        place(base, "3-搜索查重图", q)
                        if log: log("  查重图来自文件夹: " + q)
                        break
            gif_dir = os.path.join(base, "7-展示图")
            if not os.path.isdir(gif_dir) and os.path.isdir(os.path.join(base, "展示图")):
                try:
                    os.replace(os.path.join(base, "展示图"), gif_dir)
                except Exception:
                    pass
            if not find_prefixed(base, "4-水印添加图"):
                gd = gif_dir if os.path.isdir(gif_dir) else os.path.join(base, "展示图")
                wm = None
                if os.path.isdir(gd):
                    for fn in os.listdir(gd):
                        if "_watermark" in fn.lower() and fn.lower().endswith(IMGS):
                            wm = os.path.join(gd, fn)
                            break
                place(base, "4-水印添加图", wm, move=True)
            if not find_prefixed(base, "5-工程图") and engine_dir:
                for ext in IMGS:
                    q = os.path.join(engine_dir, code + ext)
                    if os.path.exists(q):
                        # 移动而非复制：工程图文件夹不再残留
                        place(base, "5-工程图", q, move=True)
                        if log: log("  工程图已移入素材: " + os.path.basename(q))
                        break
            if not find_prefixed(base, "6-资源上传截图"):
                src = None
                for ext in IMGS:
                    cand = os.path.join(base, "资源上传截图" + ext)
                    if os.path.exists(cand):
                        src = cand
                        break
                if not src and upload_shot_dir:
                    # 上传截图文件夹：支持 <番号>_上传截图 / <番号>-上传截图 / <番号> / 上传截图.<ext>
                    names = [code + "_上传截图", code + "-上传截图", code,
                             code + "_资源上传截图", "上传截图"]
                    for nm in names:
                        for ext in (".png", ".jpg", ".jpeg"):
                            cand = os.path.join(upload_shot_dir, nm + ext)
                            if os.path.exists(cand):
                                src = cand
                                break
                        if src:
                            break
                place(base, "6-资源上传截图", src, move=True)
            if not os.path.exists(os.path.join(base, "8-程序日志.txt")) and log_dir:
                for ext in (".txt", ".log"):
                    q = os.path.join(log_dir, code + ext)
                    if os.path.exists(q):
                        try:
                            shutil.copy2(q, os.path.join(base, "8-程序日志.txt"))
                            if log: log("  程序日志来自: " + q)
                        except Exception:
                            pass
                        break
        # ---- 完整性 ----
        p0 = find_prefixed(base, "0-文宣图")
        p1 = find_prefixed(base, "1-作品官方封面")
        p2 = find_prefixed(base, "2-PotPlayer缩略图")
        p3 = find_prefixed(base, "3-搜索查重图")
        p4 = find_prefixed(base, "4-水印添加图")
        p5 = find_prefixed(base, "5-工程图")
        p6 = find_prefixed(base, "6-资源上传截图")
        p8 = os.path.join(base, "8-程序日志.txt")
        gif_dir = os.path.join(base, "7-展示图")
        if not os.path.isdir(gif_dir):
            gif_dir = os.path.join(base, "展示图")
        gifs = [f for f in os.listdir(gif_dir) if f.lower().endswith(".gif")] if os.path.isdir(gif_dir) else []
        status = {
            "文宣图": "OK" if p0 else "缺",
            "封面": "OK" if p1 else "缺",
            "缩略图": "OK" if p2 else "缺",
            "查重图": "OK" if p3 else "缺",
            "水印添加图": "OK" if p4 else "缺",
            "工程图": "OK" if p5 else "缺",
            "上传截图": "OK" if p6 else "缺",
            "展示GIF": ("%d张" % len(gifs)) if gifs else "缺",
            "程序日志": "OK" if os.path.exists(p8) else "缺",
        }
        missing = [k for k, v in status.items() if v == "缺"]
        lead = d.get("leadCn") or d.get("leadJp") or "待确认"
        cn_final = d.get("cnTitleFinal") or code
        res = d.get("res") or {}
        # ---- 视频参数（优先水印成品） ----
        src = {}
        wm_file = None
        if water_finish_dir and os.path.isdir(water_finish_dir):
            low = code.lower()
            for fn in sorted(os.listdir(water_finish_dir)):
                if fn.lower().startswith("www.98t.la@" + low + "_") and fn.lower().endswith(".mp4"):
                    wm_file = os.path.join(water_finish_dir, fn)
                    break
        if wm_file and ffprobe:
            src = probe_video(ffprobe, wm_file, log) or {}
        def _gb(b):
            if not b: return d.get("sizeText", "?")
            gib = b / (1024.0 * 1024 * 1024)
            if gib >= 100:
                return "%.1f" % gib
            import math
            return (("%.2f" % (math.floor(gib * 100) / 100.0)).rstrip("0").rstrip(".") or "0")
        # 体积：优先用 ffprobe 实测；实测异常小（卡片/预览片）时回落草稿记录值
        probe_size = src.get("size") or 0
        if probe_size and probe_size / (1024.0 * 1024 * 1024) >= 0.2:
            size_text = _gb(probe_size)
        else:
            size_text = d.get("sizeText") or _gb(probe_size)
        dur_sec = src.get("duration") or 0
        # 卡片/预览片可能只有几十秒：此时用草稿里的真实时长，避免售价与描述失真
        if dur_sec and dur_sec / 60 >= 5:
            dur_text = int(round(dur_sec / 60))
        elif d.get("durMin") not in (None, "", "?"):
            dur_text = d.get("durMin")
        elif dur_sec:
            dur_text = int(round(dur_sec / 60))
        else:
            dur_text = "?"
        wm_h = src.get("height")
        wm_w = src.get("width")
        wm_codec = (src.get("codec") or "").lower()
        fps = src.get("fps")
        is_1k = bool(wm_h and wm_h >= 1080)
        if wm_h:
            res_body = ("1K（1920*1080）" if is_1k else ("%dP（%s*%d）⚠ 非1K" % (wm_h, wm_w or "?", wm_h)))
        else:
            res_body = res.get("body") or "1K（1920*1080）"
        price = price_for_ltx(dur_text)
        compliance = []
        if wm_h and not is_1k:
            compliance.append("分辨率 %dP 不是 1K（版规要求 1080P）" % wm_h)
        if wm_codec and wm_codec not in ("hevc", "h264"):
            compliance.append("编码 %s 不是 H.264/H.265（版规禁止 AV1，CQ 最高 28）" % wm_codec)
        # 画质档：仅提示所选档位（V2 / V1 均为软件实际档位）
        if quality not in LTX_QUALITY_ZH:
            compliance.append("未知画质档「%s」" % quality)
        # 底板分辨率：720P 可不写拉伸方式，720P 以下必须写明放大方式
        if wm_h:
            if wm_h < 720:
                if not realplksr:
                    compliance.append("底板低于 720P，必须用增强软件/RealPLKSR 放大并在帖内写明使用方式")
            elif wm_h < 1080 and not realplksr:
                compliance.append("720P 底板（可直接拉伸到 1K，无需写明）")
            if wm_h < 1080 and realplksr and _ver_tuple(ltx_version) < _ver_tuple("0.12.4"):
                compliance.append("当前标注版本 %s 对 720P 使用放大功能有限制（0.12.4 及以上可用）" % ltx_version)
        # 补帧：0.12.3 及以上可用
        if interp and _ver_tuple(ltx_version) < _ver_tuple("0.12.3"):
            compliance.append("补帧需 0.12.3 及以上，当前标注版本 %s" % ltx_version)
        # 固定项（无法从成品判断，必须人工确认）
        manual = [
            "工程图要素：专家模式 + LTX 编码器「完整模式」+ LTX 解码器「完整模式」+ LTX 重叠 ≥ 33 + 显示激活 + 已选 LTX 模型 + 文件名带 www.98T.la@",
            "CQ ≤ 28；检测阈值 ≤ 0.35（建议 0.20）；未用暂停 / 锐化 / 调色磨皮 / 减少重叠 / 仅大马赛克用 LTX / 快速模式",
            "底板不是蓝光碟",
        ]
        # ---- 标题 ----
        film = _ltx_film_name(cn_final, d.get("leadCn"), d.get("leadJp"), with_actress=title_actress)
        title = (ltx_title_tag(ltx_version, big_mosaic, realplksr) + code + " " + film
                 + "【1V/" + str(size_text) + "G/" + str(dur_text) + "分钟/1K】")
        P("---")
        P("")
        P("### " + code + "  " + ("**素材齐，可发**" if not missing else "**素材未齐**"))
        P("")
        P("**标题**：")
        P("")
        P(title)
        P("")
        P("**正文**：")
        P("")
        P("[首图：" + (p0 or promo_img or "") + "]")
        P(""); P("")
        P("【资源名称】：" + code + " " + cn_final)
        P("【出演女优】：" + lead)
        P("【资源大小】：" + str(size_text) + "G")
        P("【资源数量】：1V")
        P("【分  辨 率】：" + (("%d*%d（1K）" % (wm_w, wm_h)) if wm_h else res_body))
        P("【影片时长】：" + str(dur_text) + "分钟")
        P("【下载方式】：ed2k（115网盘）")
        if big_mosaic: P("【大马赛克】：已使用")
        if realplksr: P("【放大】：RealPLKSR 放大（1080P 输出，强度按片源）")
        if interp: P("【补帧】：已使用 JASNA LTX " + str(ltx_version) + " 补帧功能")
        P("【作品官方封面】：")
        P(""); P("")
        P("【PotPlayer缩略图】：")
        P(""); P("")
        P("【搜索查重图】：")
        P(""); P("")
        P("【水印添加图】：")
        P(""); P("")
        P("【工程图】：")
        P(""); P("")
        P("【资源上传截图】：")
        P(""); P("")
        P("【作品展示图】：")
        P(""); P("")
        P("【程序日志】：见附件 8-程序日志.txt")
        P(""); P("")
        dl = (links or {}).get(code)
        if dl:
            P("【下载链接】：" + dl)
        else:
            P("【下载链接】：[ed2k + 115，付费 " + str(price) + "金]")
        P("（115 网盘，付费 " + str(price) + "金）")
        P("")
        P("**素材状态**：" + " / ".join((k + "=" + v) for k, v in status.items()))
        if missing:
            P("")
            P("**缺素材**：" + ", ".join(missing))
        P("")
        P("**LTX 合规检查**：")
        P("- 分辨率：" + ("1K ✓" if is_1k else "⚠ 非 1K"))
        P("- 编码：" + (("%s ✓" % wm_codec) if wm_codec in ("hevc", "h264") else ("%s ⚠ 需 H.264/H.265" % (wm_codec or "?"))))
        P("- 画质档：%s" % LTX_QUALITY_ZH.get(quality, quality))
        for m in manual:
            P("- 人工核对：" + m)
        if compliance:
            for c in compliance:
                P("- ⚠ " + c)
        P("")
        # ---- 写入每番号 md ----
        os.makedirs(base, exist_ok=True)
        per_file = os.path.join(base, code + "-发帖内容.md")
        with open(per_file, "w", encoding="utf-8") as f:
            f.write("\n".join(L))
        written.append(per_file)
        summary_rows.append((code, "素材齐" if not missing else ("缺: " + ", ".join(missing)), per_file))
        history_rows.append({"code": code, "title": title, "price": price, "quality": quality, "time": time.strftime("%Y-%m-%d %H:%M")})
        if log: log("已生成: " + per_file)
    # ---- 索引 ----
    summary = os.path.join(final_dir, "README-最终帖子.md")
    SL = ["# LTX 最终发帖内容（按番号文档索引）", "",
          "> 生成时间: " + time.strftime("%Y-%m-%d %H:%M"), "",
          "| 番号 | 状态 | 文档位置 |", "|---|---|---|"]
    for code, st, pf in summary_rows:
        SL.append("| " + code + " | " + st + " | " + pf + " |")
    SL.append("")
    SL.append("> 每个番号的完整发帖内容见对应素材文件夹下的 番号-发帖内容.md")
    with open(summary, "w", encoding="utf-8") as f:
        f.write("\n".join(SL))
    # ---- LTX 独立查重历史 ----
    try:
        hp = os.path.join(out_dir, "ltx-history.json")
        hist = []
        if os.path.exists(hp):
            with open(hp, "r", encoding="utf-8") as f:
                hist = json.load(f)
        for row in history_rows:
            hist = [h for h in hist if h.get("code") != row["code"]]
            hist.append(row)
        with open(hp, "w", encoding="utf-8") as f:
            json.dump(hist, f, ensure_ascii=False, indent=2)
    except Exception as e:
        if log: log("LTX 发帖历史写入失败: " + str(e))
    if log: log("索引已生成: " + summary + "（共 %d 个番号）" % len(written))
    if done_cb: done_cb(len(written) > 0, 0)
    return True

# ---------- 115 上传截图（已注释 2026-08：功能停用） ----------

# def capture_upload_shot(scripts_dir, shot_dir, log=None, done_cb=None, material_dir=None):
#     """截取 115 传输管理窗口 + 裁黑边 + 按番号命名保存"""
#     import shutil
#     import time
#     ps1 = os.path.join(scripts_dir, "capture-upload-shot.ps1")
#     os.makedirs(shot_dir, exist_ok=True)
#     tmp = os.path.join(shot_dir, "_tmp_shot.png")
#
#     def on_shot(ok, rc):
#         if not ok or not os.path.exists(tmp):
#             if log: log("截图失败（请先打开 115 传输管理窗口）")
#             if done_cb: done_cb(False, -1)
#             return
#         try:
#             from PIL import Image
#             im = Image.open(tmp).convert("RGB")
#             w, h = im.size
#             px = im.load()
#             def col_dark(x):
#                 dark = 0; total = 0
#                 for y in range(0, h, 2):
#                     total += 1
#                     c = px[x, y]
#                     if (c[0] + c[1] + c[2]) < 60: dark += 1
#                 return dark > total * 0.95
#             def row_dark(y):
#                 dark = 0; total = 0
#                 for x in range(0, w, 2):
#                     total += 1
#                     c = px[x, y]
#                     if (c[0] + c[1] + c[2]) < 60: dark += 1
#                 return dark > total * 0.95
#             left = 0
#             for x in range(w):
#                 if not col_dark(x): left = x; break
#             right = w - 1
#             for x in range(w - 1, -1, -1):
#                 if not col_dark(x): right = x; break
#             top = 0
#             for y in range(h):
#                 if not row_dark(y): top = y; break
#             bottom = h - 1
#             for y in range(h - 1, -1, -1):
#                 if not row_dark(y): bottom = y; break
#             if right > left and bottom > top:
#                 im.crop((left, top, right + 1, bottom + 1)).save(tmp)
#         except Exception as e:
#             if log: log("裁黑边失败: " + str(e))
#
#         # 提取上传番号（PowerShell ClientWebSocket 方案；node 版在 Python 子进程下会挂起）
#         codes = []
#         try:
#             ps_codes = os.path.join(scripts_dir, "get-upload-codes.ps1")
#             out = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps_codes],
#                                  capture_output=True, text=True, encoding="gbk", errors="replace", timeout=60,
#                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
#             codes = json.loads(out) if out else []
#         except Exception:
#             codes = []
#         if not codes:
#             codes = ["上传截图_" + time.strftime("%Y%m%d_%H%M%S")]
#         if log: log("识别到上传番号: " + ", ".join(codes))
#
#         # 按番号保存（多部则每部一张）；同时归位到素材文件夹 <番号>/6-资源上传截图.png
#         for code in codes:
#             dest = os.path.join(shot_dir, code + "_上传截图.png")
#             shutil.copy2(tmp, dest)
#             if log: log("已保存: " + dest)
#             if material_dir:
#                 base = os.path.join(material_dir, code)
#                 if os.path.isdir(base):
#                     try:
#                         shutil.copy2(tmp, os.path.join(base, "6-资源上传截图.png"))
#                         if log: log("已归位到素材文件夹: " + code + "/6-资源上传截图.png")
#                     except Exception as e:
#                         if log: log("上传截图归位失败: " + str(e))
#         try: os.remove(tmp)
#         except Exception: pass
#         if done_cb: done_cb(True, 0)
#
#     cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1, "-OutFile", tmp]
#     run_cmd_bg(cmd, cwd=scripts_dir, log=log, done_cb=on_shot, encoding="gbk")