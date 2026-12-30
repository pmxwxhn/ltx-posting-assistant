# -*- coding: utf-8 -*-
"""LTX 发帖助手 · 命令行版（供 AI / 批处理 / 懒人一键流程调用）

用法:
  ltx-cli.exe status
  ltx-cli.exe init [--root 目录]
  ltx-cli.exe all                 # 全流程：草稿→封面→水印→GIF→归位→发帖内容
  ltx-cli.exe drafts [--force]    # 只做某一步
  ...
每个子命令都支持番号参数（如: ltx-cli.exe final SNIS-291 FSDSS-092）；
不传番号时默认 = 「代发帖」文件夹里现存视频对应的番号。

退出码: 0 = 全部成功; 1 = 有步骤失败（看输出里的 RESULT / FAIL 行）
加 --report 路径 可额外写出 JSON 结果，便于程序读取。
"""
import argparse
import json
import os
import sys
import threading
import time

# 让 stdout 在管道/重定向下也用 UTF-8，避免 GBK 乱码
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import actions  # noqa: E402
import config as _config  # noqa: E402
from config import Config  # noqa: E402

_LOCK = threading.Lock()
_LOG_FILE = [None]


def log(msg):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), str(msg).rstrip())
    with _LOCK:
        try:
            print(line, flush=True)
        except Exception:
            pass
        try:
            if _LOG_FILE[0]:
                with open(_LOG_FILE[0], "a", encoding="utf-8") as f:
                    f.write(line + "\n")
        except Exception:
            pass


class _Waiter:
    def __init__(self):
        self.ev = threading.Event()
        self.result = (False, -1)

    def cb(self, ok, rc):
        self.result = (bool(ok), rc)
        self.ev.set()


def _codes_arg(cfg, raw_list):
    """把位置参数/逗号串解析成番号列表；空则取代发帖文件夹现存视频番号。"""
    codes = []
    for item in (raw_list or []):
        for c in str(item).replace("，", ",").split(","):
            c = c.strip().upper()
            if c and c not in codes:
                codes.append(c)
    if codes:
        return codes
    todo = cfg.get("folders", "todo")
    if todo and os.path.isdir(todo):
        for fn in sorted(os.listdir(todo)):
            if actions.is_video_file(fn):
                c = actions.extract_code(fn)
                if c and c not in codes:
                    codes.append(c)
    return codes


def _port_open(host, port, timeout=1.0):
    import socket
    try:
        s = socket.create_connection((host, port), timeout=timeout)
        s.close()
        return True
    except Exception:
        return False


def _find_115_exe():
    """找 115 浏览器的 exe：环境变量 LTX_115_EXE > 常见位置。"""
    cands = [os.environ.get("LTX_115_EXE", "")]
    try:
        la = os.environ.get("LOCALAPPDATA", "")
        if la:
            cands.append(os.path.join(la, "115Chrome", "Application", "115chrome.exe"))
    except Exception:
        pass
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def _find_115_udata():
    la = os.environ.get("LOCALAPPDATA", "")
    if la:
        p = os.path.join(la, "115Chrome", "User Data")
        if os.path.isdir(p):
            return p
    p = os.path.join(la, "115Chrome", "User Data")
    return p if os.path.isdir(p) else None


def _ensure_cdp(cfg, log=None):
    """等价 GUI 的 _ensure_cdp：确保 3457 cdp-proxy + 9222 CDP 就绪。
    - cdp-proxy 没开 → 用随包 node + cdp-proxy.mjs 拉起
    - 115 浏览器没开 → 用原 profile 带 --remote-debugging-port=9222 启动（保留登录态）
    - 115 浏览器在跑但没 9222 → 提示用户关闭后重试，不杀进程
    返回 True/False。
    """
    import time as _t
    scripts = cfg.get("tools", "scripts") or ""
    node = actions.resolve_node(cfg.get("tools", "node", "node"))
    if not _port_open("127.0.0.1", 3457):
        proxy = None
        for c in (os.path.join(scripts, "cdp-proxy.mjs"),
                  os.path.join(os.path.dirname(scripts), "cdp-proxy.mjs"),
                  os.environ.get("LTX_CDP_PROXY", "")):
            if c and os.path.isfile(c):
                proxy = c
                break
        if proxy:
            try:
                import subprocess as _sp
                pe = os.environ.copy()
                pe["CDP_HOST"] = "127.0.0.1"; pe["CDP_PORT"] = "9222"; pe["CDP_PROXY_PORT"] = "3457"
                _sp.Popen([node, proxy], env=pe, creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
                for _ in range(12):
                    _t.sleep(1)
                    if _port_open("127.0.0.1", 3457):
                        break
            except Exception as e:
                log("拉起 cdp-proxy 失败: " + str(e))
    if _port_open("127.0.0.1", 9222) or _port_open("::1", 9222):
        log("CDP 9222 已就绪（JavDB 元数据可用）")
        return True
    running = False
    try:
        import subprocess as _sp
        out = _sp.run(["tasklist", "/FI", "IMAGENAME eq 115chrome.exe"], capture_output=True, text=True, timeout=10,
                      creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0)).stdout
        running = "115chrome.exe" in out
    except Exception:
        pass
    if running:
        log("115 浏览器在运行，但没开调试端口 9222 → 中文标题/演员抓不到")
        log("请先手动关闭 115 浏览器，再重新运行本命令（CLI 会用原 profile 自动带 9222 启动，登录态不丢）")
        return False
    exe = _find_115_exe()
    if not exe:
        log("未找到 115 浏览器（可用环境变量 LTX_115_EXE 指定 115chrome.exe 路径），JavDB 元数据将走 HTTP")
        return False
    udata = _find_115_udata()
    if not udata:
        log("未找到 115 浏览器用户数据目录（原 profile）")
        return False
    log("115 浏览器未运行，以调试模式启动（端口 9222，原 profile 保留登录态）...")
    try:
        import subprocess as _sp
        args = ('start "" /min "%s" --remote-debugging-port=9222 --user-data-dir="%s" '
                '--disable-background-timer-throttling --disable-backgrounding-occluded-windows '
                '--disable-renderer-backgrounding --no-first-run --no-default-browser-check' % (exe, udata))
        _sp.Popen(["cmd", "/c", args], creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        log("启动 115 浏览器失败: " + str(e))
        return False
    for _ in range(30):
        _t.sleep(1)
        if _port_open("127.0.0.1", 9222) or _port_open("::1", 9222):
            log("CDP 9222 已就绪（JavDB 元数据可用）")
            return True
    log("CDP 9222 启动超时；中文标题/演员可能抓不到（可用 javdb-lite HTTP 兜底）")
    return False


def _cfg(args):
    """加载配置；若不存在则像 GUI 首次启动一样自动在程序目录建 LTX 并写配置。"""
    default_path = os.path.join(_config.app_dir(), "config-ltx.json")
    path = args.config or default_path
    first = not os.path.exists(path)
    cfg = Config(path=path)
    if first:
        # 自定义配置文件 → 数据根默认放在该配置同目录的 LTX；默认配置 → 程序目录下 LTX
        root = _config.default_ltx_root() if os.path.abspath(path) == os.path.abspath(default_path) else os.path.join(os.path.dirname(os.path.abspath(path)), "LTX")
        _config.apply_ltx_root(cfg, root)
        cfg.set("tools", "scripts", _config.app_dir())
        cfg.save()
        log("首次运行已自动创建素材文件夹: " + root)
    return cfg


def _init_logfile(cfg):
    try:
        out = cfg.get("folders", "out")
        os.makedirs(out, exist_ok=True)
        _LOG_FILE[0] = os.path.join(out, "_cli.log")
    except Exception:
        pass


def _fmt_table(rows, headers):
    if not rows:
        return "(无)"
    widths = [len(str(h)) for h in headers]
    for r in rows:
        for i, c in enumerate(r):
            widths[i] = max(widths[i], len(str(c)))
    lines = ["  ".join(str(h).ljust(widths[i]) for i, h in enumerate(headers))]
    lines.append("  ".join("-" * widths[i] for i in range(len(headers))))
    for r in rows:
        lines.append("  ".join(str(c).ljust(widths[i]) for i, c in enumerate(r)))
    return "\n".join(lines)


class Runner:
    def __init__(self, cfg, upscale1080=None):
        self.cfg = cfg
        self._upscale_1080 = bool(cfg.get("post", "upscale1080", False)) if upscale1080 is None else bool(upscale1080)
        self.steps = []   # [{name, ok, rc, codes}]
        self.out = cfg.get("folders", "out")
        self.scripts = cfg.get("tools", "scripts")
        self.material = cfg.get("folders", "material")

    def record(self, name, ok, rc=0, **extra):
        d = {"name": name, "ok": bool(ok), "rc": rc}
        d.update(extra)
        self.steps.append(d)
        return d

    # ---------- 小工具 ----------
    def _data_path(self):
        p = os.path.join(self.out, "drafts-data.json")
        if not os.path.exists(p):
            p2 = os.path.join(self.scripts, "drafts-data.json")
            if os.path.exists(p2):
                return p2
        return p

    # ---------- status ----------
    def status(self):
        cfg = self.cfg
        log("配置文件: " + cfg.path)
        _raw = {}
        try:
            if os.path.exists(cfg.path):
                with open(cfg.path, "r", encoding="utf-8-sig") as _f:
                    _raw = json.load(_f) or {}
        except Exception:
            _raw = {}
        log("数据根目录 (ltx_root): " + str(_raw.get("ltx_root") or "(未单独设置，以各文件夹路径为准)"))
        # 提示：文件夹是否都在同一个根下
        _fs = [cfg.get("folders", k, "") for k in ("todo", "material", "water_finish", "engine_shot", "log_dir", "dup_shot", "upload_shot", "out", "work")]
        _parents = {os.path.dirname(os.path.normpath(x)) for x in _fs if x}
        if len(_parents) > 1:
            log("提示: 各文件夹不在同一根目录下（当前为自定义路径，属正常；如需统一可执行 init --root <父目录>）")
        rows = []
        for k, label in (("todo", "待发帖视频"), ("material", "素材文件夹"), ("water_finish", "水印压制"),
                         ("engine_shot", "工程图"), ("log_dir", "日志"), ("dup_shot", "查重图"),
                         ("upload_shot", "上传截图"), ("out", "输出 out"), ("work", "工作目录")):
            p = cfg.get("folders", k, "")
            rows.append((label, p, "存在" if p and os.path.isdir(p) else "缺失"))
        log("文件夹:\n" + _fmt_table(rows, ["名称", "路径", "状态"]))
        tools = []
        for k, label in (("scripts", "脚本目录"), ("ffmpeg", "ffmpeg"), ("ffprobe", "ffprobe"),
                         ("logo", "LOGO 水印图"), ("promo_img", "文宣图")):
            p = cfg.get("tools", k, "")
            tools.append((label, p or "(未配置)", "OK" if p and os.path.exists(p) else "缺失"))
        node = actions.resolve_node(cfg.get("tools", "node", "node"))
        tools.append(("node", node, "OK" if node and os.path.isfile(node) else "缺失"))
        log("依赖:\n" + _fmt_table(tools, ["工具", "路径/值", "状态"]))
        # 视频
        codes = _codes_arg(cfg, [])
        vids = []
        todo = cfg.get("folders", "todo")
        if todo and os.path.isdir(todo):
            for fn in sorted(os.listdir(todo)):
                if actions.is_video_file(fn):
                    full = os.path.join(todo, fn)
                    vids.append((actions.extract_code(fn) or "?", fn[:52], "%.2fGB" % (os.path.getsize(full) / 1e9)))
        log("待发帖视频 (%d):\n%s" % (len(vids), _fmt_table(vids, ["番号", "文件名", "大小"])))
        # 草稿
        dp = self._data_path()
        drafts = []
        if os.path.exists(dp):
            try:
                with open(dp, "r", encoding="utf-8") as f:
                    drafts = json.load(f)
            except Exception:
                drafts = []
        dm = {d.get("code"): d for d in drafts if d.get("code") and not d.get("error")}
        drow = []
        for c in (codes or sorted(dm)):
            d = dm.get(c)
            if not d:
                drow.append((c, "无草稿", "-", "-", "-"))
            else:
                drow.append((c, "OK", d.get("cnTitleFinal", "")[:34], str(d.get("durMin", "?")), str(d.get("price", "?"))))
        log("草稿 (%d 条, 本次相关 %d):\n%s" % (len(dm), len(drow), _fmt_table(drow, ["番号", "状态", "中文标题", "时长", "售价"])))
        # 素材状态
        mrows = []
        for c in codes:
            base = os.path.join(self.material, c)
            if not os.path.isdir(base):
                mrows.append((c, "无素材目录"))
                continue
            have = []
            for prefix, tag in (("0-文宣图", "0文宣"), ("1-作品官方封面", "1封面"), ("2-PotPlayer缩略图", "2缩略图"),
                                ("3-搜索查重图", "3查重"), ("4-水印添加图", "4水印图"), ("5-工程图", "5工程图"),
                                ("6-资源上传截图", "6上传"), ("8-程序日志", "8日志")):
                if any(f.startswith(prefix) for f in os.listdir(base)):
                    have.append(tag)
            gd = os.path.join(base, "7-展示图")
            ng = len([f for f in os.listdir(gd) if f.lower().endswith(".gif")]) if os.path.isdir(gd) else 0
            have.append("7GIF×%d" % ng if ng else "7GIF×0")
            mrows.append((c, " ".join(have)))
        if mrows:
            log("素材状态:\n" + _fmt_table(mrows, ["番号", "已有素材"]))
        wm = []
        wf = cfg.get("folders", "water_finish")
        if wf and os.path.isdir(wf):
            for fn in sorted(os.listdir(wf)):
                if fn.lower().startswith("www.98t.la@") and fn.lower().endswith(".mp4"):
                    wm.append((actions.extract_code(fn) or "?", fn[:56], "%.1fMB" % (os.path.getsize(os.path.join(wf, fn)) / 1e6)))
        log("水印成品 (%d):\n%s" % (len(wm), _fmt_table(wm, ["番号", "文件", "大小"])))
        ok = True
        self.record("status", ok)
        return ok

    # ---------- init ----------
    def init(self, root):
        if root:
            created = _config.apply_ltx_root(self.cfg, root)
        else:
            created = _config.apply_ltx_root(self.cfg, _config.default_ltx_root())
        self.cfg.set("tools", "scripts", _config.app_dir())
        self.cfg.save()
        log("已创建/确认 %d 个文件夹，根目录: %s" % (len(created), self.cfg.data.get("ltx_root")))
        for d in created:
            log("  " + d)
        self.record("init", True)
        return True

    # ---------- scan ----------
    def scan(self, codes):
        todo = self.cfg.get("folders", "todo")
        items = actions.scan_todo(todo, log=log)
        rows = [(it["code"] or "?", it["file"][:60], "%.2fGB" % it["size_gb"]) for it in items]
        log("扫描 %s:\n%s" % (todo, _fmt_table(rows, ["番号", "文件名", "大小"])))
        ok = bool(items) if not codes else all(c in [it["code"] for it in items] for c in codes)
        if not items:
            log("待发帖文件夹没有视频（支持 mp4/mkv/avi/wmv/ts/m2ts），请把视频放进: " + str(todo))
        self.record("scan", ok, codes=[it["code"] for it in items if it.get("code")])
        return ok

    # ---------- drafts ----------
    def drafts(self, codes, force=False):
        w = _Waiter()
        try:
            _ensure_cdp(self.cfg, log=log)
        except Exception as e:
            log("CDP 检查异常（继续走 HTTP 兜底）: " + str(e))
        log("开始生成 LTX 草稿（JavDB 中文译名/演员/时长/售价）" + ("，强制重新查询" if force else ""))
        ret = actions.gen_drafts(
            self.scripts, os.path.dirname(self.out), self.out, self.cfg.get("tools", "node"),
            log=log, done_cb=w.cb, force=bool(force),
            data_src=os.path.join(os.path.dirname(self.out.rstrip("\\/")), "drafts-data.json"),
            todo_dir=self.cfg.get("folders", "todo"),
            wm_dir=self.cfg.get("folders", "water_finish"),
            ffprobe=self.cfg.get("tools", "ffprobe"),
            promo_img=self.cfg.get("tools", "promo_img"),
            ltx_version=self.cfg.get("post", "ltx_version", "13.2"),
            base_dir=os.path.dirname(self.out.rstrip("\\/")),
        )
        if ret is None:
            log("草稿生成失败：缺少 generate-drafts-ltx.js 或 node（脚本目录: %s）" % self.scripts)
            self.record("drafts", False, -1)
            return False
        if not w.ev.wait(600):
            log("草稿生成超时（600 秒）")
            self.record("drafts", False, -2)
            return False
        ok, rc = w.result
        # 报草稿结果 + 检查 error 条目（JS 退出码 0 也可能个别番号失败/报错）
        dp = os.path.join(self.out, "drafts-data.json")
        draft_failed = []
        try:
            with open(dp, "r", encoding="utf-8") as f:
                data = json.load(f)
            target_codes = codes or _codes_arg(self.cfg, [])
            rows = []
            for d in data:
                if target_codes and d.get("code") not in target_codes:
                    continue
                rows.append((d.get("code", "?"),
                             "ERROR: " + str(d.get("error", ""))[:40] if d.get("error") else (d.get("cnTitleFinal", "")[:36]),
                             str(d.get("durMin", "?")), str(d.get("price", "?")), "%.2f" % (d.get("video", {}).get("sizeBytes", 0) / 1e9)))
            log("草稿结果:\n" + _fmt_table(rows, ["番号", "中文译名", "时长", "售价", "大小GB"]))
            draft_failed = [d.get("code") for d in data if d.get("error") and (not target_codes or d.get("code") in target_codes)]
            warn = [d.get("code") for d in data if d.get("code") in (target_codes or [x.get("code") for x in data]) and "中文译名待补充" in (d.get("cnTitleFinal") or "")]
            if draft_failed:
                log("失败番号（可看上面的 ERROR）: " + ", ".join(str(x) for x in draft_failed))
                log("建议: 加 --force 重跑；若错误含 CDP/浏览器，请先关闭已开的 115 浏览器让 CLI 自动带 9222 启动，或确认系统代理可用")
            if warn:
                log("注意: 以下番号中文译名待补充（JavDB 未查到或未翻译，可加 --force 重试/换网络）: " + ", ".join(warn))
        except Exception as e:
            log("读取草稿结果失败: " + str(e))
        if draft_failed:
            ok = False
        self.record("drafts", ok, rc, codes=codes, failed=draft_failed)
        return ok

    # ---------- covers ----------
    def covers(self, codes):
        w = _Waiter()
        ret = actions.download_covers(
            self.scripts, self.material, self._data_path(), log=log, done_cb=w.cb,
            promo_img=self.cfg.get("tools", "promo_img"), codes=codes or None,
            todo_dir=self.cfg.get("folders", "todo"))
        if ret is False:
            self.record("covers", False, -1)
            return False
        w.ev.wait(1800)
        ok, rc = w.result
        log("封面下载结束: " + ("成功" if ok else "失败/无封面"))
        self.record("covers", ok, rc)
        return ok

    # ---------- watermark ----------
    def watermark(self, codes):
        todo = self.cfg.get("folders", "todo")
        vids = []
        if todo and os.path.isdir(todo):
            for fn in sorted(os.listdir(todo)):
                if not actions.is_video_file(fn):
                    continue
                c = actions.extract_code(fn)
                if c and (not codes or c in codes):
                    vids.append((c, os.path.join(todo, fn)))
        if not vids:
            log("没有可加水印的视频（待发帖文件夹为空或番号不匹配）")
            self.record("watermark", False, -1)
            return False
        n = max(1, int(self.cfg.get("post", "concurrent", 2) or 2))
        n = min(n, len(vids))
        log("开始加水印: %d 部，并发 %d（每部约 10-15 分钟）%s..." % (len(vids), n, "，720P 拉伸至 1080P" if self._upscale_1080 else ""))
        lock = threading.Lock()
        state = {"idx": 0, "done": 0, "ok": 0}
        failed = []
        all_done = threading.Event()

        def launch():
            with lock:
                j = state["idx"]
                state["idx"] += 1
            if j >= len(vids):
                return
            code, v = vids[j]

            def _cb(ok, rc):
                with lock:
                    state["done"] += 1
                    if ok:
                        state["ok"] += 1
                    else:
                        failed.append(code)
                    fin = state["done"] >= len(vids)
                launch()
                if fin:
                    all_done.set()
            log(">>> 加水印: " + code + " (" + os.path.basename(v) + ")")
            actions.watermark_video(self.scripts, v, log=log, done_cb=_cb,
                                    output_dir=self.cfg.get("folders", "water_finish"),
                                    logo=self.cfg.get("tools", "logo"),
                                    bitrate=self.cfg.get("post", "bitrate", 8000),
                                    work_dir=self.cfg.get("folders", "work"),
                                    ffmpeg=self.cfg.get("tools", "ffmpeg"),
                                    upscale1080=self._upscale_1080)
        for _ in range(n):
            launch()
        if not all_done.wait(3600 * 3):
            log("水印任务超时（3 小时）")
            self.record("watermark", False, -2)
            return False
        ok = state["ok"] == len(vids)
        log("水印完成: %d/%d%s" % (state["ok"], len(vids), ("，失败: " + ", ".join(failed)) if failed else ""))
        self.record("watermark", ok, 0, ok_count=state["ok"], total=len(vids))
        return ok

    # ---------- gifs ----------
    def gifs(self, codes, mode="closeup", renew=False):
        wf = self.cfg.get("folders", "water_finish")
        targets = []
        if wf and os.path.isdir(wf):
            for fn in sorted(os.listdir(wf)):
                if fn.lower().startswith("www.98t.la@") and fn.lower().endswith(".mp4"):
                    c = actions.extract_code(fn)
                    if c and (not codes or c in codes):
                        targets.append((c, os.path.join(wf, fn)))
        if not targets:
            log("水印压制 中没有可抽帧的成品视频（先跑 watermark）")
            self.record("gifs", False, -1)
            return False
        count = int(self.cfg.get("post", "gif_count", 12) or 12)
        log("开始生成 GIF: %d 部，每部 %d 张，模式=%s%s" % (
            len(targets), count, "精彩特写(NudeNet)" if mode == "closeup" else "均匀抽帧",
            "，换一批" if renew else ""))
        all_ok = True
        for i, (c, src) in enumerate(targets):
            w = _Waiter()
            dst = os.path.join(self.material, c, "7-展示图")
            log(">>> 抽帧 %d/%d: %s -> %s" % (i + 1, len(targets), c, dst))
            actions.extract_gifs(self.scripts, src, count, dst, log=log, done_cb=w.cb,
                                 mode=mode, renew=bool(renew),
                                 work_dir=self.cfg.get("folders", "work"),
                                 ffmpeg=self.cfg.get("tools", "ffmpeg"))
            if not w.ev.wait(3600 * 2):
                log("抽帧超时: " + c)
                all_ok = False
                continue
            ok, rc = w.result
            all_ok = all_ok and ok
            ng = 0
            try:
                ng = len([f for f in os.listdir(dst) if f.lower().endswith(".gif") and os.path.isfile(os.path.join(dst, f))])
            except Exception:
                pass
            log("抽帧完成: %s %s (GIF %d 张)" % (c, "OK" if ok else "FAIL", ng))
        self.record("gifs", all_ok, 0, count=count, renew=bool(renew))
        return all_ok

    # ---------- collect ----------
    def collect(self, what, codes):
        """what: all/dup/engine/upload/log/thumbs"""
        what = (what or "all").lower()
        jobs = ["dup", "engine", "upload", "log", "thumbs"] if what == "all" else [x.strip() for x in what.split(",") if x.strip()]
        all_ok = True
        cfg = self.cfg
        for job in jobs:
            w = _Waiter()
            if job == "dup":
                log("查重图归位: 查重图 -> 素材/<番号>/3-搜索查重图（移动）")
                ret = actions.collect_dup_shots(cfg.get("folders", "dup_shot"), self.material, codes or None,
                                                log=log, done_cb=w.cb, move=True)
            elif job == "engine":
                log("工程图归位: 工程图 -> 素材/<番号>/5-工程图（移动）")
                ret = actions.collect_jasna_shots(cfg.get("folders", "engine_shot"), self.material, codes or None,
                                                  log=log, done_cb=w.cb, prefix="5-工程图", move=True)
            elif job == "upload":
                log("上传截图归位: 上传截图 -> 素材/<番号>/6-资源上传截图（移动）")
                ret = actions.collect_upload_shots(cfg.get("folders", "upload_shot"), self.material, codes or None,
                                                   log=log, done_cb=w.cb, move=True)
            elif job == "log":
                log("程序日志归位: 日志 -> 素材/<番号>/8-程序日志.txt（移动）")
                ret = actions.collect_logs(cfg.get("folders", "log_dir"), self.material, codes or None,
                                           log=log, done_cb=w.cb, move=True)
            elif job == "thumbs":
                log("PotPlayer 缩略图归位: 水印压制里的 *.jpg -> 素材/<番号>/2-PotPlayer缩略图.jpg")
                ret = actions.collect_thumbs(self.scripts, self.material, cfg.get("folders", "water_finish"), log=log)
                # collect_thumbs 是 run_cmd_bg；没有 done_cb 参数，等线程结束
                if isinstance(ret, threading.Thread):
                    ret.join(timeout=600)
                w.cb(True, 0)
                ret = True
            else:
                log("未知归位类型: " + job)
                ret = False
            if ret is False or ret is None:
                ok, rc = False, -1
            else:
                if not w.ev.wait(1200):
                    ok, rc = False, -2
                else:
                    ok, rc = w.result
            log("归位 %s: %s" % (job, "OK" if ok else "失败/无匹配（缺源文件时属正常）"))
            self.record("collect:" + job, ok, rc)
            all_ok = all_ok and ok
        return all_ok

    # ---------- final ----------
    def final(self, codes, flags_d=False, flags_r=False, flags_interp=False, actress=None, quality=None,
              version=None, links_text=None):
        cfg = self.cfg
        material = self.material
        out = self.out
        codes = codes or None
        links = None
        if links_text is None:
            raw_links = cfg.get("post", "magnet_links", "") or ""
        else:
            raw_links = links_text
        links, unmatched = actions.parse_magnet_links(raw_links, log=log)
        if links:
            log("链接匹配: " + ", ".join("%s=%d条" % (c, len(v)) for c, v in links.items()))
        if actress is None:
            actress = bool(cfg.get("post", "title_actress", False))
        q = quality or cfg.get("post", "quality", actions.LTX_QUALITY_DEFAULT)
        ver = str(version or cfg.get("post", "ltx_version", "13.2"))
        # 解析实际范围
        dp = os.path.join(out, "drafts-data.json")
        all_codes = []
        try:
            with open(dp, "r", encoding="utf-8") as f:
                all_codes = [d.get("code") for d in json.load(f) if d.get("code") and not d.get("error")]
        except Exception:
            pass
        scope = codes or _codes_arg(cfg, [])
        flags = {}
        for c in (scope or all_codes):
            flags[c] = {"D": bool(flags_d), "R": bool(flags_r), "interp": bool(flags_interp)}
        w = _Waiter()
        log("生成 LTX 发帖内容: 范围=%s 标记位 D=%s R=%s 补帧=%s 女优名=%s 画质=%s 版本=%s" % (
            ", ".join(scope or all_codes) or "(全部草稿)", "开" if flags_d else "关", "开" if flags_r else "关",
            "开" if flags_interp else "关", "开" if actress else "关", q, ver))
        ret = actions.gen_final_posts_ltx(
            self.scripts, material, out, cfg.get("folders", "engine_shot"), log=log, done_cb=w.cb,
            upload_shot_dir=cfg.get("folders", "upload_shot"),
            promo_img=cfg.get("tools", "promo_img"),
            water_finish_dir=cfg.get("folders", "water_finish"),
            ffprobe=cfg.get("tools", "ffprobe"), codes=codes,
            todo_dir=cfg.get("folders", "todo"), links=links,
            dup_shot_dir=cfg.get("folders", "dup_shot"),
            log_dir=cfg.get("folders", "log_dir"),
            ltx_version=ver, flags=flags, title_actress=bool(actress),
            quality=q)
        ok, rc = w.result if w.ev.is_set() else ((False, -1) if ret is False else (True, 0))
        log("发帖内容生成" + ("完成" if ok else "失败"))
        # 输出结果摘要
        try:
            written = []
            for c in (scope or all_codes):
                md = os.path.join(material, c, c + "-发帖内容.md")
                if os.path.exists(md):
                    txt = open(md, "r", encoding="utf-8").read()
                    title = ""
                    m = txt.split("**标题**：")
                    if len(m) > 1:
                        title = m[1].strip().split("\n")[0].strip()
                    ms = ""
                    m2 = txt.split("**素材状态**：")
                    if len(m2) > 1:
                        ms = m2[1].split("\n")[0].strip()
                    written.append((c, title[:90], ms))
            if written:
                log("生成的发帖内容 (%d):\n%s" % (len(written), _fmt_table(written, ["番号", "标题", "素材状态"])))
                log("每份完整 md: <素材文件夹>\\<番号>\\<番号>-发帖内容.md")
                log("索引: " + os.path.join(out, "final", "README-最终帖子.md"))
        except Exception as e:
            log("结果摘要读取失败: " + str(e))
        self.record("final", ok, rc)
        return ok

    # ---------- preannounce ----------
    def preannounce(self, codes, new_flag=False):
        if not codes:
            log("预告需要指定番号，例如: preannounce SNIS-291")
            self.record("preannounce", False, -1)
            return False
        w = _Waiter()
        actions.gen_pre_announcements(self.out, codes, None, new_flag=bool(new_flag), log=log, done_cb=w.cb)
        ok, rc = w.result
        self.record("preannounce", ok, rc)
        return ok

    # ---------- material (一键素材) ----------
    def material_all(self, codes):
        """covers -> watermark -> gifs（与 GUI「一键素材」一致）"""
        ok1 = self.covers(codes)
        ok2 = self.watermark(codes)
        ok3 = self.gifs(codes)
        return ok1 and ok2 and ok3

    # ---------- all (全流程) ----------
    def all(self, codes, force=False, flags_d=False, flags_r=False, flags_interp=False, actress=None,
            quality=None, version=None, links_text=None, skip_drafts=False):
        scope = codes
        ok = True
        if not skip_drafts:
            ok = self.drafts(scope, force=force) and ok
        # 之后范围为空则取草稿全部
        if not scope:
            try:
                with open(os.path.join(self.out, "drafts-data.json"), "r", encoding="utf-8") as f:
                    scope = [d.get("code") for d in json.load(f) if d.get("code") and not d.get("error")]
            except Exception:
                scope = _codes_arg(self.cfg, [])
        ok = self.covers(scope) and ok
        ok = self.watermark(scope) and ok
        ok = self.gifs(scope) and ok
        # 归位（缺源文件时 ok=False 属正常，不计入最终失败，单独记录）
        n_before = len(self.steps)
        self.collect("all", scope)
        for s in self.steps[n_before:]:
            s["optional"] = True
        ok = self.final(scope, flags_d=flags_d, flags_r=flags_r, flags_interp=flags_interp,
                        actress=actress, quality=quality, version=version, links_text=links_text) and ok
        return ok


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", default=None, help="配置文件路径（默认: 程序同目录 config-ltx.json）")
    common.add_argument("--report", default=None, help="把执行结果写成 JSON 文件（供程序读取）")
    p = argparse.ArgumentParser(
        prog="ltx-cli",
        description="LTX 发帖助手 · 命令行版（供 AI/批处理调用）。不带参数或 help 查看用法。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例:\n  ltx-cli status\n  ltx-cli all\n  ltx-cli all SNIS-291 --D --R\n  ltx-cli final SNIS-291 --links-file links.txt\n  ltx-cli gifs --renew\n")
    sub = p.add_subparsers(dest="cmd", metavar="命令")
    sub.add_parser("help", aliases=["-h"], help="显示本帮助")
    sub.add_parser("guide", help="打印 AI 使用说明", parents=[common])
    sub.add_parser("status", help="查看路径/依赖/视频/草稿/素材状态", parents=[common])
    s = sub.add_parser("init", help="一键配置：创建 LTX 素材文件夹结构", parents=[common])
    s.add_argument("--root", default=None, help="数据根目录的父文件夹（默认=程序所在文件夹）")
    s = sub.add_parser("scan", help="扫描待发帖文件夹视频", parents=[common])
    s.add_argument("codes", nargs="*", help="只关心这些番号（可留空）")
    s = sub.add_parser("drafts", help="生成草稿（JavDB 中文译名/演员/时长/售价）", parents=[common])
    s.add_argument("codes", nargs="*", help="番号（留空=全部当前视频）")
    s.add_argument("--force", action="store_true", help="强制重新查询 JavDB（不复用旧草稿）")
    s = sub.add_parser("covers", help="下载作品官方封面 + 复制文宣图", parents=[common])
    s.add_argument("codes", nargs="*")
    s = sub.add_parser("watermark", help="LOGO 水印压制（NVENC，耗时长）", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--upscale-1080", dest="upscale1080", action="store_true", default=None, help="720P 底板直接拉伸到 1920x1080 再叠加 LOGO")
    s.add_argument("--no-upscale-1080", dest="upscale1080", action="store_false", help="不拉伸（覆盖设置页开关）")
    s = sub.add_parser("gifs", help="从水印成品抽展示 GIF", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--count", type=int, default=None, help="每部 GIF 张数（默认取配置 12）")
    s.add_argument("--renew", action="store_true", help="换一批：避开历史选过的时间点")
    s.add_argument("--even", action="store_true", help="均匀抽帧（不用精彩特写模式）")
    s = sub.add_parser("collect", help="素材归位（查重图/工程图/上传截图/日志/缩略图）", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--only", default="all", help="all 或逗号分隔: dup,engine,upload,log,thumbs")
    s = sub.add_parser("thumbs", help="仅归位 PotPlayer 缩略图（先在水印压制里用 PotPlayer 生成）", parents=[common])
    s.add_argument("codes", nargs="*")
    s = sub.add_parser("final", help="生成 LTX 发帖内容（标题/正文/售价/合规检查）", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--D", dest="flags_d", action="store_true", help="大马赛克 (/D)")
    s.add_argument("--R", dest="flags_r", action="store_true", help="RealPLKSR 放大 (/R)")
    s.add_argument("--interp", action="store_true", help="补帧")
    s.add_argument("--actress", dest="actress", action="store_true", default=None, help="标题带女优名")
    s.add_argument("--no-actress", dest="actress", action="store_false", help="标题不带女优名")
    s.add_argument("--quality", default=None, choices=list(actions.LTX_QUALITY_ORDER), help="画质档（默认取配置 v1_high）")
    s.add_argument("--version", default=None, help="Jasna 版本号（默认取配置 13.2）")
    s.add_argument("--links-file", default=None, help="从文件读取 ed2k/磁力链接（每行一个）")
    s = sub.add_parser("preannounce", help="生成【预告】文本", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--new", action="store_true", help="新片（24h）")
    s = sub.add_parser("material", help="一键素材 = covers + watermark + gifs", parents=[common])
    s.add_argument("codes", nargs="*")
    s = sub.add_parser("all", help="全流程：草稿→封面→水印→GIF→归位→发帖内容", parents=[common])
    s.add_argument("codes", nargs="*")
    s.add_argument("--force", action="store_true", help="草稿强制重新查询 JavDB")
    s.add_argument("--D", dest="flags_d", action="store_true")
    s.add_argument("--R", dest="flags_r", action="store_true")
    s.add_argument("--interp", action="store_true")
    s.add_argument("--actress", dest="actress", action="store_true", default=None)
    s.add_argument("--no-actress", dest="actress", action="store_false")
    s.add_argument("--quality", default=None, choices=list(actions.LTX_QUALITY_ORDER))
    s.add_argument("--version", default=None)
    s.add_argument("--links-file", default=None)
    s.add_argument("--skip-drafts", action="store_true", help="草稿已生成过，跳过 JavDB 查询")
    s.add_argument("--upscale-1080", dest="upscale1080", action="store_true", default=None, help="720P 底板拉伸到 1080P")
    s.add_argument("--no-upscale-1080", dest="upscale1080", action="store_false")
    return p


GUIDE_TEXT = """LTX 发帖助手 · 命令行版（ltx-cli.exe）—— AI 阅读 `使用说明-AI版.md` 后可全流程自动处理。

常用命令（在 ltx-cli.exe 所在目录执行；番号可留空=自动取「代发帖」里当前视频）:
  ltx-cli.exe status                 # 先看：路径/依赖/视频/草稿/素材/水印 当前状态
  ltx-cli.exe all                    # 全流程：草稿→封面→水印→GIF→归位→发帖内容
  ltx-cli.exe all SNIS-291 --D --R   # 只做指定番号，并带 /D /R 标记
  ltx-cli.exe drafts [--force]       # 只生成草稿
  ltx-cli.exe covers                 # 只下封面
  ltx-cli.exe watermark              # 只压水印
  ltx-cli.exe gifs [--count 12] [--renew] [--even]
  ltx-cli.exe collect [--only dup,engine,upload,log,thumbs]
  ltx-cli.exe final [codes] [--D] [--R] [--interp] [--actress] [--quality v1_high] [--links-file 链接.txt]
  ltx-cli.exe preannounce SNIS-291 [--new]
  ltx-cli.exe init [--root 父文件夹]
每步输出 [HH:MM:SS] 日志；结尾给出 RESULT / 失败项；退出码 0=全成功，1=有失败。
--report result.json 可写出结构化结果。详细规则与人工确认项见 使用说明-AI版.md。
"""


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(GUIDE_TEXT)
        return 0
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.cmd or "help"
    if cmd == "guide":
        # 打印同目录的 AI 说明（若存在），否则简短帮助
        for cand in (os.path.join(_config.app_dir(), "使用说明-AI版.md"),
                     os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "使用说明-AI版.md")):
            if os.path.isfile(cand):
                try:
                    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
                    with open(cand, "r", encoding="utf-8") as f:
                        print(f.read())
                    return 0
                except Exception:
                    pass
        print(GUIDE_TEXT)
        return 0
    if args.report:
        try:
            args.report = os.path.abspath(args.report)
        except Exception:
            pass
    cfg = _cfg(args)
    _init_logfile(cfg)
    _up = getattr(args, "upscale1080", None)
    if _up is not None:
        cfg.set("post", "upscale1080", bool(_up))
        cfg.save()
    r = Runner(cfg, upscale1080=_up)
    if args.config:
        cfg.path = os.path.abspath(args.config)
    cmd = args.cmd
    codes = _codes_arg(cfg, getattr(args, "codes", []) or [])
    links_text = None
    if getattr(args, "links_file", None):
        try:
            with open(args.links_file, "r", encoding="utf-8-sig") as f:
                links_text = f.read()
            log("从文件读取链接: " + args.links_file)
        except Exception as e:
            log("读取链接文件失败: " + str(e))
            return 1
    if cmd == "status":
        r.status()
    elif cmd == "init":
        r.init(getattr(args, "root", None))
    elif cmd == "scan":
        r.scan(getattr(args, "codes", []) or [])
    elif cmd == "drafts":
        r.drafts(codes, force=bool(getattr(args, "force", False)))
    elif cmd == "covers":
        r.covers(codes)
    elif cmd == "watermark":
        r.watermark(codes)
    elif cmd == "gifs":
        if getattr(args, "count", None):
            try:
                cfg.set("post", "gif_count", int(args.count))
                cfg.save()
            except Exception:
                pass
        r.gifs(codes, mode=("even" if getattr(args, "even", False) else "closeup"), renew=bool(getattr(args, "renew", False)))
    elif cmd == "collect":
        r.collect(getattr(args, "only", "all"), codes)
    elif cmd == "thumbs":
        r.collect("thumbs", codes)
    elif cmd == "final":
        r.final(codes, flags_d=bool(getattr(args, "flags_d", False)), flags_r=bool(getattr(args, "flags_r", False)),
                flags_interp=bool(getattr(args, "interp", False)), actress=getattr(args, "actress", None),
                quality=getattr(args, "quality", None), version=getattr(args, "version", None), links_text=links_text)
    elif cmd == "preannounce":
        r.preannounce(codes, new_flag=bool(getattr(args, "new", False)))
    elif cmd == "material":
        r.material_all(codes)
    elif cmd == "all":
        r.all(codes, force=bool(getattr(args, "force", False)),
              flags_d=bool(getattr(args, "flags_d", False)), flags_r=bool(getattr(args, "flags_r", False)),
              flags_interp=bool(getattr(args, "interp", False)), actress=getattr(args, "actress", None),
              quality=getattr(args, "quality", None), version=getattr(args, "version", None),
              links_text=links_text, skip_drafts=bool(getattr(args, "skip_drafts", False)))
    # 汇总
    core = [s for s in r.steps if not s.get("optional")]
    failed_core = [s["name"] for s in core if not s["ok"]]
    optional_fail = [s["name"] for s in r.steps if s.get("optional") and not s["ok"]]
    print("")
    print("RESULT: " + ("OK" if not failed_core else "FAIL") +
          " | steps=%d | failed=%s" % (len(core), ",".join(failed_core) or "无"))
    if optional_fail:
        print("可选归位未命中（缺源文件时正常）: " + ", ".join(optional_fail))
    if args.report:
        try:
            with open(args.report, "w", encoding="utf-8") as f:
                json.dump({"cmd": cmd, "codes": codes, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "ok": not failed_core, "steps": r.steps}, f, ensure_ascii=False, indent=2)
            print("报告已写入: " + args.report)
        except Exception as e:
            print("写报告失败: " + str(e))
    return 0 if not failed_core else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("已中断")
        sys.exit(130)
    except SystemExit:
        raise
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(1)
