# -*- coding: utf-8 -*-
"""按画面特征挑选「精彩特写」时间点（纯 PIL，不依赖外部模型）。

策略 v2（精彩特写）：
  1. 全片每 5 秒抽一帧，逐帧打分（中心肤色 / 整体肤色 / 纹理, 过暗惩罚）
  2. 相邻候选帧之间算「动作强度」（中心区域的灰度差）——代表该时段有没有动作
  3. 精彩分 = 特写分 + 0.9 × 动作强度（按 P90 归一化）
  4. 按精彩分从高到低全局挑，任意两张至少间隔 min_gap 秒（默认 20 秒）
     —— 不再按时间段平均分配：精彩镜头扎堆的「重点区域」会选多张，
        平淡时段可能一张都不选
  5. 支持 exclude_times（「重新生成一批」：避开上一批选过的点附近 ±20 秒）

analyze() 只做全片分析，返回全部候选；pick_highlight() 从候选里挑；
find_times() = analyze + pick。
候选元组：(t, hl, q, skin, center, tex, motion)
"""
import os
import shutil
import subprocess
import tempfile

# 可移植化：环境变量 LTX_FFMPEG / LTX_FFPROBE 优先（actions 运行时按配置设置），否则回退本机默认
FFMPEG = os.environ.get("LTX_FFMPEG") or r"C:\\ffmpeg\\bin\\ffmpeg.exe"
FFPROBE = os.environ.get("LTX_FFPROBE") or r"C:\\ffmpeg\\bin\\ffprobe.exe"

def set_ffmpeg(ffmpeg=None, ffprobe=None):
    """运行时按配置覆盖 ffmpeg/ffprobe 路径（可移植：不依赖 C:\ffmpeg）"""
    global FFMPEG, FFPROBE
    if ffmpeg: FFMPEG = ffmpeg
    if ffprobe: FFPROBE = ffprobe

MOTION_WEIGHT = 0.9       # 动作强度加成权重
MOTION_SIZE = (48, 27)    # 算动作强度时缩到的灰度尺寸


def _duration(video):
    try:
        out = subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", video],
            capture_output=True, text=True, timeout=60,
            creationflags=0x08000000,
        ).stdout.strip()
        return float(out)
    except Exception:
        return 0.0


def _score(img):
    """返回 (score, skin_ratio, center_ratio, texture, dark_ratio)"""
    from PIL import ImageFilter

    w, h = img.size
    ycbcr = img.convert("YCbCr")
    px = list(ycbcr.getdata())
    x0, x1 = int(w * 0.25), int(w * 0.75)
    y0, y1 = int(h * 0.20), int(h * 0.80)
    skin = 0
    c_skin = 0
    c_n = 0
    dark = 0
    for i, (y, cb, cr) in enumerate(px):
        x = i % w
        yy = i // w
        is_skin = (77 <= cb <= 127) and (133 <= cr <= 173) and (50 <= y <= 245)
        if is_skin:
            skin += 1
        if y < 35:
            dark += 1
        if x0 <= x <= x1 and y0 <= yy <= y1:
            c_n += 1
            if is_skin:
                c_skin += 1
    n = max(1, w * h)
    skin_ratio = skin / n
    center_ratio = c_skin / max(1, c_n)
    dark_ratio = dark / n

    # 纹理：边缘强度均值（纯色背景接近 0，真实特写有皮肤/毛发细节）
    edge = img.convert("L").filter(ImageFilter.FIND_EDGES)
    ew, eh = edge.size
    ed = list(edge.getdata())
    cx0, cx1 = int(ew * 0.25), int(ew * 0.75)
    cy0, cy1 = int(eh * 0.20), int(eh * 0.80)
    tot = 0
    cnt = 0
    for i, v in enumerate(ed):
        x = i % ew
        yy = i // ew
        if cx0 <= x <= cx1 and cy0 <= yy <= cy1:
            tot += v
            cnt += 1
    texture = (tot / max(1, cnt)) / 255.0

    # 更偏"大面积皮肤"的下半身特写：中心/整体肤色权重提高；
    # 肤色占比不足的帧（多为人像/上半身/场景）大幅降分。
    score = center_ratio * 1.6 + skin_ratio * 1.2 + min(texture * 3.0, 1.0) * 0.3 - dark_ratio * 1.2
    if center_ratio < 0.85 or skin_ratio < 0.75:
        score -= 1.2
    if texture < 0.04:
        score -= 0.8
    return score, skin_ratio, center_ratio, texture, dark_ratio


def analyze(video, log=None, sample_sec=5.0, work_dir=None):
    """全片抽候选帧并打分。返回 [(t, hl, q, skin, center, tex, motion), ...] 按时间升序。"""
    dur = _duration(video)
    if dur <= 0:
        if log: log("特写选帧: 读不到时长，退回均匀分布")
        return []
    tmp = work_dir or tempfile.mkdtemp(prefix="ltxclose_")
    os.makedirs(tmp, exist_ok=True)
    try:
        cmd = [FFMPEG, "-y", "-v", "error", "-an", "-i", video,
               "-vf", "fps=1/%g,scale=128:-2" % sample_sec,
               "-q:v", "6", os.path.join(tmp, "%06d.jpg")]
        subprocess.run(cmd, capture_output=True, timeout=3600, creationflags=0x08000000)
        files = sorted(f for f in os.listdir(tmp) if f.endswith(".jpg"))
        if log: log("精彩选帧: 候选 %d 张（每 %.0f 秒一张）" % (len(files), sample_sec))
        from PIL import Image
        scored = []
        total = len(files)
        last_pct = -1
        t0 = time.time() if 'time' in globals() else 0
        smalls = []
        for idx, fn in enumerate(files):
            pct = int((idx + 1) * 100 / max(1, total))
            if log and (pct >= last_pct + 10 or pct == 100 or idx == 0):
                last_pct = pct
                log("精彩选帧分析进度: %d/%d (%d%%)" % (idx + 1, total, pct))
            try:
                with Image.open(os.path.join(tmp, fn)) as im:
                    im2 = im.convert("RGB")
                    s, skin, center, tex, dark = _score(im2)
                    g = im2.convert("L").resize(MOTION_SIZE)
                    smalls.append(list(g.getdata()))
                t = (idx + 1) * sample_sec - sample_sec / 2.0
                if t < dur:
                    scored.append((t, s, skin, center, tex))
            except Exception:
                continue
        if not scored:
            return []

        # ---- 动作强度：相邻候选帧中心区域的灰度差 ----
        n = min(len(smalls), len(scored))
        motion = [0.0] * n
        for i in range(1, n):
            a, b = smalls[i - 1], smalls[i]
            d = sum(abs(x - y) for x, y in zip(a, b)) / max(1, len(a)) / 255.0
            if d > motion[i - 1]: motion[i - 1] = d
            if d > motion[i]: motion[i] = d
        ms = sorted(motion)
        p90 = ms[int(len(ms) * 0.90)] if ms else 0.0
        norm = [(min(1.0, m / p90) if p90 > 0 else 0.0) for m in motion]
        hl = [scored[i][1] + MOTION_WEIGHT * norm[i] for i in range(n)]
        return [(scored[i][0], hl[i], scored[i][1], scored[i][2], scored[i][3], scored[i][4], norm[i])
                for i in range(n)]
    finally:
        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass


def pick_highlight(cands, count, min_gap=20.0, exclude_times=None, exclude_radius=20.0, log=None):
    """从候选里挑 count 张。

    cands 每条: (t, hl, q, skin, center, tex, motion, female, female_area, anus, anus_area, male, male_area)
    优先按「女性生殖器/肛门 EXPOSED」检测分数 × 面积 排序；不够再用男性生殖器；再不够才回到原精彩分。
    """
    if not cands:
        return []
    qmax = max(c[2] for c in cands)
    qfloor = max(1.8, 0.75 * qmax)

    pool = cands
    if exclude_times:
        pool = [c for c in cands if all(abs(c[0] - e) > exclude_radius for e in exclude_times)]
        if log: log("  换一批：排除上批点 ±%.0f 秒内候选，剩 %d/%d 张" % (exclude_radius, len(pool), len(cands)))
        if not pool:
            return []

    def _G(c, i):
        return (c[i] if len(c) > i and c[i] else 0.0)

    def _vf(c):
        # 女性生殖器 / 肛门，取分数高的那个（面积随对应）
        fs, fa = _G(c, 7), _G(c, 8)
        as_, aa = _G(c, 9), _G(c, 10)
        return (as_, aa) if as_ > fs else (fs, fa)

    def _vm(c):
        return _G(c, 11), _G(c, 12)

    def _pick(items, gap, picked):
        for c in items:
            if len(picked) >= count:
                break
            if all(abs(c[0] - g[0]) >= gap for g in picked):
                picked.append(c)

    picked = []
    # 1) 女性私密部位（生殖器/肛门）
    vpool = [c for c in pool if _vf(c)[0] >= NN_MIN_SCORE]
    if vpool:
        vpool.sort(key=lambda c: _vf(c)[0] * (0.5 + min(1.0, _vf(c)[1] * 10.0)), reverse=True)
        _pick(vpool, min_gap, picked)
        if len(picked) < count:
            for gap in (min_gap * 0.6, min_gap * 0.3, 5.0):
                got = []
                _pick(vpool, gap, got)
                if len(got) > len(picked):
                    picked = got
                if len(picked) >= count:
                    break
    # 2) 男性生殖器（也是私密部位，但优先级低）
    if len(picked) < count:
        mpool = [c for c in pool if _vm(c)[0] >= NN_MIN_SCORE and c not in picked]
        mpool.sort(key=lambda c: _vm(c)[0] * (0.5 + min(1.0, _vm(c)[1] * 10.0)), reverse=True)
        _pick(mpool, min_gap, picked)
        if len(picked) < count:
            for gap in (min_gap * 0.6, min_gap * 0.3, 5.0):
                got = list(picked)
                _pick(mpool, gap, got)
                if len(got) > len(picked):
                    picked = got
                if len(picked) >= count:
                    break
    # 3) 回到原精彩分（特写+动作）
    if len(picked) < count:
        order = sorted(pool, key=lambda c: c[1], reverse=True)
        qualified = [c for c in order if c[2] >= qfloor]
        for gap in (min_gap, min_gap * 0.6, min_gap * 0.3, 5.0):
            _pick(qualified, gap, picked)
            if len(picked) >= count:
                break
    if len(picked) < count:
        order = sorted(pool, key=lambda c: c[1], reverse=True)
        for gap in (min_gap, min_gap * 0.5, 5.0):
            _pick(order, gap, picked)
            if len(picked) >= count:
                break

    picked = picked[:count]
    picked.sort(key=lambda c: c[0])
    if log:
        nf = sum(1 for c in pool if _vf(c)[0] >= NN_MIN_SCORE)
        nm = sum(1 for c in pool if _vm(c)[0] >= NN_MIN_SCORE and _vf(c)[0] < NN_MIN_SCORE)
        log("  女性私密部位检出 %d 张 / 男性 %d 张（NudeNet≥%.2f）" % (nf, nm, NN_MIN_SCORE))
        for c in picked:
            f, fa = _vf(c)
            m, ma = _vm(c)
            log("  选中 %s  女阴=%.2f(%.1f%%) 男器=%.2f 精彩=%.2f 特写=%.2f 动作=%.0f%%" % (
                _fmt(c[0]), f, fa * 100, m, c[1], c[2], c[6] * 100))
    return picked


def find_times(video, count, log=None, sample_sec=5.0, min_gap=20.0, work_dir=None, exclude_times=None):
    cands = analyze(video, log=log, sample_sec=sample_sec, work_dir=work_dir)
    if not cands:
        return []
    cands = ensure_vision(video, cands, log=log)
    return pick_highlight(cands, count, min_gap=min_gap, exclude_times=exclude_times, log=log)


def _fmt(sec):
    sec = int(sec)
    return "%02d:%02d:%02d" % (sec // 3600, (sec % 3600) // 60, sec % 60)


# ---------------- NudeNet 私密部位检测（vision-venv 子进程） ----------------
# vision venv：优先环境变量 LTX_VISION_PY，其次程序目录旁 vision-venv，最后回退本机旧路径
def _vision_py():
    import sys as _sys
    if os.environ.get("LTX_VISION_PY"):
        return os.environ["LTX_VISION_PY"]
    base = os.path.dirname(os.path.abspath(_sys.executable)) if getattr(_sys, "frozen", False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for cand in (os.path.join(base, "vision-venv", "Scripts", "python.exe"),
                 os.path.join(base, "ltx", "vision-venv", "Scripts", "python.exe"),
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "vision-venv", "Scripts", "python.exe")):
        if os.path.exists(cand):
            return cand
    return os.path.join(base, "vision-venv", "Scripts", "python.exe")

VISION_PY = _vision_py()
def _nude_runner_path():
    import sys as _sys
    cands = []
    try:
        cands.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), "nude_runner.py"))
    except Exception:
        pass
    # 冻结 exe 里 __file__ 在 _MEI 临时目录：先找 exe 所在目录（发布版），再找源码目录
    if getattr(_sys, "frozen", False):
        cands.append(os.path.join(os.path.dirname(_sys.executable), "nude_runner.py"))
    for p in cands:
        if os.path.exists(p):
            return p
    return cands[0]


NUDE_RUNNER = _nude_runner_path()
NN_TOPK = 300          # 对精彩分 top K 的候选帧跑 NudeNet
NN_MIN_SCORE = 0.15    # 低于此置信度不算检出


def vision_available():
    return os.path.exists(VISION_PY) and os.path.exists(NUDE_RUNNER)


def vision_rerank(video, cands, log=None, top_k=None, work_dir=None):
    """对 cands 里精彩分 top_k 的候选抽 640 宽帧，喂 NudeNet，追加 gen / garea 两个字段。

    返回新的候选列表（每条 = 原有 7 字段 + [gen_score, gen_area_ratio]）。
    """
    import json
    top_k = top_k or NN_TOPK
    out = [list(x) for x in cands]
    for x in out:
        while len(x) < 15:
            x.append(0.0)
    if not vision_available():
        if log: log("  NudeNet 环境不可用，跳过私密部位检测")
        return out
    order = sorted(range(len(out)), key=lambda i: out[i][1], reverse=True)[:top_k]
    tmp = work_dir or tempfile.mkdtemp(prefix="ltxnn_")
    os.makedirs(tmp, exist_ok=True)
    try:
        import concurrent.futures

        def _extract(i):
            fp = os.path.join(tmp, "%05d.jpg" % i)
            try:
                subprocess.run(
                    [FFMPEG, "-y", "-v", "error", "-ss", str(out[i][0]), "-i", video,
                     "-frames:v", "1", "-vf", "scale=640:-2", "-q:v", "3", fp],
                    timeout=120, creationflags=0x08000000)
                if os.path.exists(fp):
                    return i, fp
            except Exception:
                pass
            return i, None

        got = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            for i, fp in ex.map(_extract, order):
                if fp:
                    got[i] = fp
        seq = [i for i in order if i in got]
        man = os.path.join(tmp, "manifest.json")
        with open(man, "w", encoding="utf-8") as f:
            json.dump([got[i] for i in seq], f)
        rr = subprocess.run([VISION_PY, NUDE_RUNNER, man], capture_output=True, text=True,
                            timeout=1800, creationflags=0x08000000)
        lines = [l for l in rr.stdout.strip().splitlines() if l.strip().startswith("[")]
        if not lines:
            if log: log("  NudeNet 没有输出（%s）" % (rr.stderr[-200:] if rr.stderr else ""))
            return out
        data = json.loads(lines[-1])
        for j, i in enumerate(seq):
            if j < len(data):
                d = data[j]
                # 7=female score,8=female area,9=anus score,10=anus area,11=male score,12=male area
                for k in range(min(6, len(d))):
                    out[i][7 + k] = float(d[k] or 0)
        nf = sum(1 for x in out if max(x[7], x[9]) >= NN_MIN_SCORE)
        nm = sum(1 for x in out if x[11] >= NN_MIN_SCORE and max(x[7], x[9]) < NN_MIN_SCORE)
        if log: log("  NudeNet: 女性私密部位检出 %d 张，仅男性生殖器 %d 张（≥%.2f）" % (nf, nm, NN_MIN_SCORE))
        return out
    except Exception as e:
        if log: log("  NudeNet 检测失败: %s" % e)
        return out
    finally:
        try:
            shutil.rmtree(tmp, ignore_errors=True)
        except Exception:
            pass


def ensure_vision(video, cands, log=None, top_k=None):
    """缓存里的候选没有分类型 gen 字段（len<15）时补跑一次 NudeNet。"""
    if not cands:
        return cands
    if all(len(x) >= 15 for x in cands):
        return cands
    return vision_rerank(video, cands, log=log, top_k=top_k)
