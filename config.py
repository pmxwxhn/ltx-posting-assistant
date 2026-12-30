# -*- coding: utf-8 -*-
"""配置管理：各步骤素材文件夹路径，持久化到 JSON"""
import json
import os
import sys

APP_NAME = "自动发帖助手"

def app_dir():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))

# ---- LTX 素材文件夹结构（一键配置用）----
LTX_SUBDIRS = [
    ("todo", "代发帖"),
    ("material", "素材文件夹"),
    ("engine_shot", "工程图"),
    ("log_dir", "日志"),
    ("dup_shot", "查重图"),
    ("water_finish", "水印压制"),
    ("upload_shot", "上传截图"),
    ("out", "out"),
    ("work", "work"),
]

def default_ltx_root():
    """默认数据根目录：程序所在目录下的 LTX 文件夹"""
    return os.path.join(app_dir(), "LTX")

def apply_ltx_root(cfg, base_dir):
    """在 base_dir 下创建 LTX 文件夹（若 base_dir 本身就叫 LTX 则直接用），
    里面再建 代发帖/素材文件夹/工程图/... 并把路径写入配置。返回创建的列表。"""
    base_dir = os.path.abspath(base_dir)
    if os.path.basename(base_dir.rstrip("\\/")).upper() == "LTX":
        root = base_dir
    else:
        root = os.path.join(base_dir, "LTX")
    created = []
    for key, name in LTX_SUBDIRS:
        d = os.path.join(root, name)
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
        cfg.set("folders", key, d)
        created.append(d)
    cfg.data["ltx_root"] = root
    return created

def _pick_bin(name, fallback):
    """程序同目录下有该文件就用它（发布版随包携带），否则退回 fallback。"""
    cand = os.path.join(app_dir(), name)
    if os.path.isfile(cand):
        return cand
    return fallback


def default_config():
    root = default_ltx_root()
    return {
        "appearance": "dark",
        "ltx_root": root,
        "folders": {k: os.path.join(root, name) for k, name in LTX_SUBDIRS},
        "tools": {
            "scripts": app_dir(),
            "potplayer": _pick_bin("PotPlayerMini64.exe", r"C:\Program Files\PotPlayer\PotPlayerMini64.exe"),
            "ffmpeg": _pick_bin("ffmpeg.exe", r"C:\ffmpeg\bin\ffmpeg.exe"),
            "ffprobe": _pick_bin("ffprobe.exe", r"C:\ffmpeg\bin\ffprobe.exe"),
            # 留 "node" = 自动探测（actions.resolve_node 会依次找随包 node / DSH 内置 node / PATH）
            "node": "node",
            "promo_img": _pick_bin("98堂文宣.png", ""),
            "logo": _pick_bin("98堂 logo.png", ""),
        },
        "post": {
            "board": "AI专区（LTX）",
            "ltx_version": "13.2",
            "gif_count": 12,
            "quality": "v1_high",
            "concurrent": 2,
            "bitrate": 8000,
            "upscale1080": False,
            "title_actress": False,
            "magnet_links": "",
        },
    }

class Config:
    def __init__(self, path=None):
        if path is None:
            # 与 Jasna 版区分：同一目录下 Jasna 用 config.json，LTX 用 config-ltx.json
            path = os.path.join(app_dir(), "config-ltx.json")
        self.path = path
        self.data = default_config()
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8-sig") as f:  # utf-8-sig：兼容 PowerShell 写出的带 BOM 配置
                    saved = json.load(f)
                d = default_config()
                for k in ("appearance",):
                    if k in saved: d[k] = saved[k]
                if "folders" in saved:
                    for k, v in saved["folders"].items(): d["folders"][k] = v
                if "tools" in saved:
                    for k, v in saved["tools"].items(): d["tools"][k] = v
                if "post" in saved:
                    for k, v in saved["post"].items(): d["post"][k] = v
                if saved.get("ltx_root"):
                    d["ltx_root"] = saved["ltx_root"]
                self.data = d
        except Exception:
            self.data = default_config()

    def save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.data, f, ensure_ascii=False, indent=2)
            return True
        except Exception:
            return False

    def get(self, group, key, default=None):
        return self.data.get(group, {}).get(key, default)

    def set(self, group, key, value):
        self.data.setdefault(group, {})[key] = value