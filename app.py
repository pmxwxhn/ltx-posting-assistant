# -*- coding: utf-8 -*-
"""自动发帖助手 - 主窗口"""
import os
import subprocess
import sys
import threading

import customtkinter as ctk

from config import Config, app_dir
import actions

ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

# ============================================================
#  Obsidian Jade 主题（2026-12-23 全新配色）
#  近黑曜石底 + 深玉青卡片 + 亮玉色主按钮（深墨字，高对比）
#  所有正文/次要文字对比度 ≥ 6.5:1，主按钮文字对比 ≥ 7:1
# ============================================================
ACCENT = "#35D6B5"           # 主色·亮玉 JADE
ACCENT_HOVER = "#2AC2A3"
INK = "#03211D"              # 亮色按钮/徽标上的深墨字
BG_SIDE = "#0C191B"          # 侧栏·深玉黑
BG_MAIN = "#0A1015"          # 主区·曜石黑
FG_CARD = "#122024"          # 卡片·深玉灰
FG_CARD2 = "#182B30"         # 卡片内层/子面板
FG_INPUT = "#070C0F"         # 输入框·近黑
FG_BTN = "#1A2E33"           # 次要按钮·深玉
FG_BTN_HOVER = "#223C42"
FG_HOVER = "#16302F"         # 侧栏导航 hover
FG_NAV_ON = "#35D6B5"        # 侧栏导航选中（亮玉块）
NAV_ON_TEXT = "#03211D"
TEXT_MAIN = "#F2FAF8"        # 正文·近白
TEXT_DIM = "#A9C6C1"         # 次要文字·浅玉灰
TEXT_MUTED = "#8BAAA5"       # 提示/占位文字
TEXT_LOG = "#DDF2EE"         # 控制台文字
CONSOLE_BG = "#050A0C"       # 控制台底
SIDE_TEXT = "#EFFAF7"
SIDE_DIM = "#9AC0BA"
BORDER = "#28464A"           # 卡片边框
BORDER_SOFT = "#1C3337"
BORDER_STRONG = "#3B5F63"    # 输入框/复选框边框
BTN_GREEN = "#4ADE9B"        # 薄荷绿
BTN_GREEN_H = "#3BCB8A"
BTN_TEAL = "#6FD3FF"         # 天青
BTN_TEAL_H = "#54C3F5"
BTN_VIOLET = "#B39BFF"       # 薰衣草紫
BTN_VIOLET_H = "#A183FB"
BTN_AMBER = "#FFC857"        # 琥珀金
BTN_AMBER_H = "#F5B73A"
BTN_ROSE = "#FF8FA3"         # 玫粉
BTN_ROSE_H = "#F97C92"
FONT = ("Microsoft YaHei UI", 14)
FONT_BOLD = ("Microsoft YaHei UI", 13, "bold")
FONT_TITLE = ("Microsoft YaHei UI", 24, "bold")
FONT_SMALL = ("Microsoft YaHei UI", 12)


# ---- 把自定义配色写入 CustomTkinter 主题（下拉菜单 / 滚动条 / 对话框等用默认色的控件）----
def _register_theme():
    try:
        th = ctk.ThemeManager.theme
        def put(name, **kv):
            if name in th:
                for k, v in kv.items():
                    th[name][k] = [v, v]
        put("CTk", fg_color=BG_MAIN)
        put("CTkToplevel", fg_color=BG_MAIN)
        put("CTkFrame", fg_color=FG_CARD, top_fg_color=FG_CARD2, border_color=BORDER)
        put("CTkButton", fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER, text_color=INK, text_color_disabled=TEXT_MUTED)
        put("CTkLabel", text_color=TEXT_MAIN, border_color=BORDER)
        put("CTkEntry", fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED)
        put("CTkCheckBox", fg_color=ACCENT, border_color=BORDER_STRONG, hover_color=ACCENT_HOVER, checkmark_color=INK, text_color=TEXT_MAIN, text_color_disabled=TEXT_MUTED)
        put("CTkOptionMenu", fg_color=FG_BTN, button_color=ACCENT, button_hover_color=ACCENT_HOVER, text_color=TEXT_MAIN, text_color_disabled=TEXT_MUTED)
        put("CTkScrollbar", fg_color="transparent", button_color="#2A4A4E", button_hover_color="#3A6266")
        put("CTkTextbox", fg_color=CONSOLE_BG, border_color=BORDER, text_color=TEXT_LOG, scrollbar_button_color="#2A4A4E", scrollbar_button_hover_color="#3A6266")
        put("CTkScrollableFrame", label_fg_color=FG_CARD2)
        put("DropdownMenu", fg_color=FG_CARD2, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN)
    except Exception:
        pass


_register_theme()


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        first_run = not os.path.exists(Config().path)
        self.cfg = Config()
        if first_run:
            # 首次运行：自动在程序所在文件夹下创建 LTX 素材结构（相当于默认一键配置）
            try:
                import config as _config
                _config.apply_ltx_root(self.cfg, _config.default_ltx_root())
                self.cfg.set("tools", "scripts", _config.app_dir())
                self.cfg.save()
            except Exception:
                pass
        self.title("LTX 发帖助手 - 色花堂 AI 区")
        self.geometry("1320x840")
        self.minsize(1100, 700)

        # 状态
        self.scan_items = []
        self.selected_code = None

        self._build_ui()

    # ---------------- UI 构建 ----------------
    def _build_ui(self):
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # 左侧导航
        self.side = ctk.CTkFrame(self, width=210, fg_color=BG_SIDE, corner_radius=0)
        self.side.grid(row=0, column=0, sticky="nsw")
        self.side.grid_propagate(False)

        brand = ctk.CTkFrame(self.side, fg_color="transparent")
        brand.pack(fill="x", padx=14, pady=(22, 2))
        try:
            from PIL import Image
            _lp = None
            for _c in (os.path.join(app_dir(), "gui", "assets", "logo_sidebar.png"),
                       os.path.join(app_dir(), "logo_sidebar.png")):
                if os.path.isfile(_c):
                    _lp = _c
                    break
            if _lp:
                _im = Image.open(_lp)
                self._side_logo = ctk.CTkImage(light_image=_im, dark_image=_im, size=(44, 44))
                ctk.CTkLabel(brand, image=self._side_logo, text="").pack(side="left", padx=(0, 8))
        except Exception:
            pass
        _txt = ctk.CTkFrame(brand, fg_color="transparent")
        _txt.pack(side="left")
        ctk.CTkLabel(_txt, text="LTX 发帖助手", font=("Microsoft YaHei UI", 20, "bold"),
                     text_color=SIDE_TEXT).pack(anchor="w")
        ctk.CTkLabel(_txt, text="LTX POSTING ASSISTANT", font=("Microsoft YaHei UI", 10),
                     text_color=SIDE_DIM).pack(anchor="w")
        ctk.CTkFrame(self.side, height=1, fg_color=BORDER).pack(fill="x", padx=16, pady=(14, 6))

        self.nav_btns = {}
        nav_items = [
            ("flow", "①  扫描与素材"),
            ("help", "②  发帖"),
            ("settings", "⚙  设置"),
        ]
        for key, label in nav_items:
            b = ctk.CTkButton(self.side, text=label, anchor="w", height=44,
                              fg_color="transparent", hover_color=FG_HOVER,
                              text_color=SIDE_TEXT, font=FONT,
                              corner_radius=10, command=lambda k=key: self._nav(k))
            b.pack(fill="x", padx=12, pady=4)
            self.nav_btns[key] = b

        ctk.CTkLabel(self.side, text="v1.0  ·  JASNA " + str(self.cfg.get("post", "ltx_version", "13.2")), font=FONT_SMALL,
                     text_color=SIDE_DIM).pack(side="bottom", pady=14)

        # 右侧主区
        self.main = ctk.CTkFrame(self, fg_color=BG_MAIN, corner_radius=0)
        self.main.grid(row=0, column=1, sticky="nsew")
        self.main.grid_columnconfigure(0, weight=1)
        self.main.grid_rowconfigure(0, weight=1)

        # 内容容器
        self.content = ctk.CTkFrame(self.main, fg_color="transparent")
        self.content.grid(row=0, column=0, sticky="nsew", padx=18, pady=(14, 8))
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        # 底部日志
        self.log_frame = ctk.CTkFrame(self.main, fg_color=CONSOLE_BG, corner_radius=12, border_width=1, border_color=BORDER)
        self.log_frame.grid(row=1, column=0, sticky="ew", padx=18, pady=(0, 12))
        self.log_frame.grid_columnconfigure(0, weight=1)
        bar = ctk.CTkFrame(self.log_frame, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 2))
        ctk.CTkLabel(bar, text="▍运行日志", font=("Microsoft YaHei UI", 12, "bold"), text_color=ACCENT).pack(side="left")
        ctk.CTkButton(bar, text="清空", width=60, height=24, font=FONT_SMALL,
                      fg_color=FG_BTN, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN,
                      command=self._clear_log).pack(side="right")
        self.log_box = ctk.CTkTextbox(self.log_frame, height=150, fg_color=CONSOLE_BG,
                                      text_color=TEXT_LOG, font=("Consolas", 13), wrap="word",
                                      scrollbar_button_color="#2A4A4E", scrollbar_button_hover_color="#3A6266")
        self.log_box.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))

        # 页面
        self.pages = {}
        for key in ("settings", "flow", "help"):
            page = ctk.CTkFrame(self.content, fg_color="transparent")
            page.grid(row=0, column=0, sticky="nsew")
            self.pages[key] = page
        self._build_settings()
        self._build_flow()
        self._build_help()

        self._nav("flow")
        self.after(200, lambda: self.log("程序就绪。请先到 [设置] 确认各文件夹路径。"))

    def _nav(self, key):
        for k, p in self.pages.items():
            if k == key:
                p.tkraise()
                self.nav_btns[k].configure(fg_color=FG_NAV_ON, text_color=NAV_ON_TEXT, hover_color=ACCENT_HOVER)
            else:
                self.nav_btns[k].configure(fg_color="transparent", text_color=SIDE_TEXT, hover_color=FG_HOVER)
        self._title = key

    # ---------------- 日志 ----------------
    def log(self, msg):
        # 同时落盘到 ltx/run.log，方便关掉窗口后排查问题
        try:
            import time as _t
            # PyInstaller 冻结时 __file__ 指向临时解压目录，必须用 exe 所在目录
            fp = os.path.join(os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, "frozen", False)
                              else os.path.dirname(os.path.abspath(__file__)), "run.log")
            with open(fp, "a", encoding="utf-8") as f:
                f.write(_t.strftime("[%Y-%m-%d %H:%M:%S] ") + str(msg) + "\n")
        except Exception:
            pass
        def _do():
            self.log_box.insert("end", msg + "\n")
            self.log_box.see("end")
        self.after(0, _do)

    def _clear_log(self):
        self.log_box.delete("1.0", "end")

    # ---------------- 设置页 ----------------
    def _build_settings(self):
        p = self.pages["settings"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(1, weight=1)
        self._page_title(p, "设置", "LTX 版：各步骤文件夹、LOGO 水印与软件版本（自动保存）")

        scroll = ctk.CTkScrollableFrame(p, fg_color="transparent",
                                         scrollbar_fg_color="transparent",
                                         scrollbar_button_color="#2A4A4E",
                                         scrollbar_button_hover_color="#3A6266")
        scroll.grid(row=1, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        # ---- 一键配置（生成 LTX 素材文件夹结构）----
        oc = ctk.CTkFrame(scroll, fg_color=FG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        oc.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        oc.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(oc, text="一键配置素材文件夹", font=("Microsoft YaHei UI", 16, "bold"), text_color=ACCENT).grid(
            row=0, column=0, sticky="w", padx=(16, 8), pady=(12, 2))
        ctk.CTkLabel(oc, text="选择文件夹后，会在其中创建 LTX 文件夹（内含 代发帖/素材文件夹/工程图/日志/查重图/水印压制/上传截图 等子文件夹）。留空 = 程序所在文件夹\\LTX。",
                     font=FONT_SMALL, text_color=TEXT_DIM, justify="left", anchor="w", wraplength=980).grid(
            row=1, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 4))
        self.oc_root_entry = ctk.CTkEntry(oc, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED,
                                          font=("Microsoft YaHei UI", 12), height=32,
                                          placeholder_text="选择父文件夹（留空 = 程序所在文件夹）")
        self.oc_root_entry.grid(row=2, column=0, columnspan=2, sticky="ew", padx=14, pady=(0, 6))
        root_now = self.cfg.data.get("ltx_root") or self.cfg.get("folders", "todo")
        try:
            self.oc_root_entry.insert(0, str(self.cfg.data.get("ltx_root") or ""))
        except Exception:
            pass
        ocbtns = ctk.CTkFrame(oc, fg_color="transparent")
        ocbtns.grid(row=3, column=0, columnspan=2, sticky="w", padx=14, pady=(0, 10))
        self._oc_browse = ctk.CTkButton(ocbtns, text="选择文件夹…", width=110, height=32, font=FONT_SMALL,
                                        fg_color=FG_BTN, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN, command=self._oc_browse_dir)
        self._oc_browse.pack(side="left", padx=(0, 8))
        ctk.CTkButton(ocbtns, text="一键创建并应用", width=140, height=32, font=FONT,
                      fg_color=ACCENT, text_color=INK, hover_color=ACCENT_HOVER, command=self._one_click_config).pack(side="left", padx=(0, 8))
        ctk.CTkButton(ocbtns, text="全部用默认路径（程序目录下 LTX）", width=220, height=32, font=FONT_SMALL,
                      fg_color=FG_BTN, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN, command=self._one_click_default).pack(side="left")

        card = ctk.CTkFrame(scroll, fg_color=FG_CARD, corner_radius=12, border_width=1, border_color=BORDER)
        card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(1, weight=1)
        self._path_field(card, 0, "待发帖文件夹（LTX 视频）", "folders", "todo")
        self._path_field(card, 1, "素材文件夹", "folders", "material")
        self._path_field(card, 2, "工程图文件夹（LTX 工程图）", "folders", "engine_shot")
        self._path_field(card, 3, "程序日志文件夹（软件导出 .txt）", "folders", "log_dir")
        self._path_field(card, 4, "查重图文件夹（按番号匹配）", "folders", "dup_shot")
        self._path_field(card, 5, "视频水印压制输出目录", "folders", "water_finish")
        self._path_field(card, 6, "上传截图文件夹（按番号匹配）", "folders", "upload_shot")
        self._path_field(card, 7, "脚本目录（auto-poster）", "tools", "scripts")
        self._path_field(card, 8, "LOGO 水印图片", "tools", "logo")
        self._path_field(card, 9, "文宣图路径", "tools", "promo_img")
        self._path_field(card, 10, "PotPlayer 路径", "tools", "potplayer")
        self._path_field(card, 11, "ffmpeg 路径", "tools", "ffmpeg")
        self._path_field(card, 12, "ffprobe 路径", "tools", "ffprobe")

        # Jasna 版本（标题标签 Jasna<x>-LTX，自定义输入）
        ctk.CTkLabel(card, text="Jasna 版本（标题标签）", font=FONT, text_color=TEXT_MAIN,
                     width=200, anchor="w").grid(row=13, column=0, sticky="w", padx=(14, 8), pady=6)
        self._pf_ltx_version = ctk.CTkEntry(card, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED, font=("Microsoft YaHei UI", 12), height=34, width=120,
                                            placeholder_text="13.2")
        self._pf_ltx_version.insert(0, str(self.cfg.get("post", "ltx_version", "13.2")))
        self._pf_ltx_version.grid(row=13, column=1, sticky="w", padx=(0, 8), pady=6)
        ctk.CTkLabel(card, text="帖子标题生成【破解/ED2K/Jasna<此值>-LTX】",
                     font=FONT_SMALL, text_color=TEXT_DIM).grid(
            row=13, column=2, sticky="w", padx=(0, 12), pady=6)

        # 水印码率（版规 LOGO 水印批处理工具为 8000k）
        ctk.CTkLabel(card, text="水印码率 kbps", font=FONT, text_color=TEXT_MAIN,
                     width=200, anchor="w").grid(row=14, column=0, sticky="w", padx=(14, 8), pady=6)
        self._pf_bitrate = ctk.CTkEntry(card, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED, font=("Microsoft YaHei UI", 12), height=34, width=120)
        self._pf_bitrate.insert(0, str(self.cfg.get("post", "bitrate", 8000)))
        self._pf_bitrate.grid(row=14, column=1, sticky="w", padx=(0, 8), pady=6)

        # 水印压制并发数（NVENC 引擎并行路数；建议 2）
        ctk.CTkLabel(card, text="水印压制并发数", font=FONT, text_color=TEXT_MAIN,
                     width=200, anchor="w").grid(row=15, column=0, sticky="w", padx=(14, 8), pady=6)
        self._pf_concurrent = ctk.CTkEntry(card, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED, font=("Microsoft YaHei UI", 12), height=34, width=120)
        self._pf_concurrent.insert(0, str(self.cfg.get("post", "concurrent", 2)))
        self._pf_concurrent.grid(row=15, column=1, sticky="w", padx=(0, 8), pady=6)

        btns = ctk.CTkFrame(scroll, fg_color="transparent")
        btns.grid(row=2, column=0, sticky="w", pady=(8, 0))
        ctk.CTkButton(btns, text="保存设置", width=120, height=36, font=FONT,
                      fg_color=ACCENT, text_color=INK, command=self._save_settings).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(btns, text="配置文件: " + self.cfg.path, font=FONT_SMALL,
                     text_color=TEXT_DIM).pack(side="left")

    def _page_title(self, parent, title, sub):
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.grid(row=0, column=0, sticky="w", pady=(4, 12))
        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(anchor="w")
        ctk.CTkFrame(row, width=5, height=28, fg_color=ACCENT, corner_radius=3).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(row, text=title, font=FONT_TITLE, text_color=TEXT_MAIN).pack(side="left")
        ctk.CTkLabel(box, text=sub, font=FONT_SMALL, text_color=TEXT_DIM).pack(anchor="w", pady=(3, 0))

    def _card(self, parent, row=1):
        card = ctk.CTkFrame(parent, fg_color=FG_CARD, corner_radius=12)
        card.grid(row=row, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(1, weight=1)
        return card

    def _path_field(self, card, row, label, group, key):
        ctk.CTkLabel(card, text=label, font=FONT, text_color=TEXT_MAIN,
                     width=200, anchor="w").grid(row=row, column=0, sticky="w", padx=(16, 8), pady=7)
        entry = ctk.CTkEntry(card, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN,
                             placeholder_text_color=TEXT_MUTED, font=("Microsoft YaHei UI", 12), height=36)
        entry.insert(0, self.cfg.get(group, key, ""))
        entry.grid(row=row, column=1, sticky="ew", padx=(0, 8), pady=7)
        btn = ctk.CTkButton(card, text="浏览", width=64, height=32, font=FONT_SMALL,
                            fg_color=FG_BTN, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN,
                            command=lambda e=entry: self._browse(e))
        btn.grid(row=row, column=2, sticky="e", padx=(0, 14), pady=7)
        setattr(self, "_pf_" + key, entry)

    def _browse(self, entry):
        from tkinter import filedialog
        path = filedialog.askdirectory()
        if path:
            entry.delete(0, "end")
            entry.insert(0, path)

    def _oc_browse_dir(self):
        from tkinter import filedialog
        d = filedialog.askdirectory()
        if d:
            self.oc_root_entry.delete(0, "end")
            self.oc_root_entry.insert(0, d)

    def _one_click_config(self):
        """一键配置：在指定文件夹（留空=程序目录下 LTX）创建素材文件夹并写入配置。"""
        import config as _config
        root = self.oc_root_entry.get().strip()
        if not root:
            root = _config.default_ltx_root()
        try:
            created = _config.apply_ltx_root(self.cfg, root)
            self.cfg.save()
            # 刷新设置页各路径输入框
            for key in ("todo", "material", "engine_shot", "log_dir", "water_finish", "dup_shot", "upload_shot", "out", "work"):
                e = getattr(self, "_pf_" + key, None)
                if e is not None:
                    try:
                        e.delete(0, "end")
                        e.insert(0, self.cfg.get("folders", key, ""))
                    except Exception:
                        pass
            self.log("一键配置完成：%s" % root)
            self.log("已创建: " + ", ".join(os.path.basename(d) for d in created))
        except Exception as e:
            self.log("一键配置失败: " + str(e))

    def _one_click_default(self):
        self.oc_root_entry.delete(0, "end")
        self._one_click_config()

    def _save_settings(self):
        for key in ("todo", "material", "engine_shot", "log_dir", "water_finish", "dup_shot", "upload_shot"):
            e = getattr(self, "_pf_" + key, None)
            if e is not None:
                self.cfg.set("folders", key, e.get().strip())
        for key in ("scripts", "logo", "promo_img", "potplayer", "ffmpeg", "ffprobe"):
            e = getattr(self, "_pf_" + key, None)
            if e is not None:
                self.cfg.set("tools", key, e.get().strip())
        # 数据根目录也保存下来（out / work 是相对它的）
        try:
            root_txt = self.oc_root_entry.get().strip()
            if root_txt:
                self.cfg.data["ltx_root"] = root_txt
        except Exception:
            pass
        self.cfg.set("post", "ltx_version", self._pf_ltx_version.get().strip() or "13.2")
        try:
            self.cfg.set("post", "bitrate", max(1000, int(self._pf_bitrate.get().strip() or 8000)))
        except Exception:
            pass
        try:
            self.cfg.set("post", "concurrent", max(1, int(self._pf_concurrent.get().strip() or 2)))
        except Exception:
            pass
        if self.cfg.save():
            self.log("设置已保存 -> " + self.cfg.path)
        else:
            self.log("设置保存失败！")

    # ---------------- 扫描与素材页（三合一） ----------------
    def _build_flow(self):
        p = self.pages["flow"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(1, weight=1)
        self._page_title(p, "① 扫描与素材", "按步骤：扫描草稿 → 封面 → 查重图 → 水印 → GIF → 缩略图 → 归位")

        scroll = ctk.CTkScrollableFrame(p, fg_color="transparent",
                                         scrollbar_fg_color="transparent",
                                         scrollbar_button_color="#2A4A4E",
                                         scrollbar_button_hover_color="#3A6266")
        scroll.grid(row=1, column=0, sticky="nsew")
        scroll.grid_columnconfigure((0, 1), weight=1, uniform="flowcol")

        def step_card(row, col, title, hint=None, span=1):
            card = ctk.CTkFrame(scroll, fg_color=FG_CARD, corner_radius=14, border_width=1, border_color=BORDER)
            px = 0 if span > 1 else ((0, 5) if col == 0 else (5, 0))
            card.grid(row=row, column=col, columnspan=span, sticky="nsew", padx=px, pady=(0, 10))
            card.grid_columnconfigure(0, weight=1)
            head = ctk.CTkFrame(card, fg_color="transparent")
            head.grid(row=0, column=0, sticky="ew", padx=12, pady=(8, 2))
            ctk.CTkLabel(head, text=title, font=("Microsoft YaHei UI", 14, "bold"), text_color=ACCENT).pack(side="left")
            if hint:
                ctk.CTkLabel(head, text=hint, font=FONT_SMALL, text_color=TEXT_DIM).pack(
                    side="left", padx=(10, 0))
            body = ctk.CTkFrame(card, fg_color="transparent")
            body.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 10))
            return card, body

        def row_btn(parent, text, color, cmd, hover=None, width=150, h=30):
            return ctk.CTkButton(parent, text=text, width=width, height=h, font=FONT,
                                 fg_color=color, hover_color=hover or color,
                                 text_color=INK, corner_radius=9, command=cmd)

        # ============ 1. 扫描与草稿（通栏） ============
        card1, b1 = step_card(0, 0, "1. 扫描与草稿", "扫描待发帖视频 → 生成 JavDB 草稿（中文标题/演员）", span=2)
        b1.grid_columnconfigure(0, weight=1)
        top = ctk.CTkFrame(b1, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        row_btn(top, "扫描视频", ACCENT, self._do_scan, ACCENT_HOVER, width=110).pack(side="left", padx=(0, 8))
        row_btn(top, "生成草稿 (JavDB)", BTN_GREEN, self._do_drafts, BTN_GREEN_H, width=160).pack(side="left")
        self.force_refresh = ctk.CTkCheckBox(top, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="强制重新查询", font=FONT_SMALL,
                                             checkbox_width=18, checkbox_height=18)
        self.force_refresh.pack(side="left", padx=(12, 0))
        self.scan_box = ctk.CTkTextbox(b1, height=56, fg_color=CONSOLE_BG, text_color=TEXT_LOG,
                                       font=("Consolas", 11), wrap="none")
        self.scan_box.grid(row=1, column=0, sticky="ew", pady=(0, 1))
        self.scan_box.insert("end", "点击 [扫描视频] 开始\n")

        # ============ 2. 下载封面 | 3. 查重图（同一行） ============
        card2, b2 = step_card(1, 0, "2. 下载封面", "DMM→JavDB 自动回退")
        b2.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(b2, text="番号", font=FONT_SMALL, text_color=TEXT_DIM).grid(
            row=0, column=0, padx=(0, 4), sticky="w")
        self.code_entry = ctk.CTkEntry(b2, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED,
                                       font=FONT, height=30,
                                       placeholder_text="留空=全部，可逗号分隔多个")
        self.code_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        row_btn(b2, "下载封面", BTN_GREEN, self._do_covers, BTN_GREEN_H, width=110).grid(row=0, column=2)

        card3, b3 = step_card(1, 1, "3. 查重图", "查重图 文件夹 → 3-搜索查重图（移动）")
        row_btn(b3, "查重图归位", ACCENT, self._do_dup_collect, ACCENT_HOVER, width=130).pack(side="left")

        # ============ 4. LOGO 水印 | 5. 视频 GIF（同一行） ============
        card4, b4 = step_card(2, 0, "4. LOGO 水印", "20% 宽 · 每30分钟交替 · 约10-15分钟")
        row_btn(b4, "LOGO水印 (CUDA)", BTN_VIOLET, self._do_watermark, BTN_VIOLET_H, width=170).pack(side="left", padx=(0, 10))
        self.upscale_1080 = ctk.CTkCheckBox(b4, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG,
                                            text="拉伸至 1080P（720P 底板）", font=FONT_SMALL,
                                            checkbox_width=18, checkbox_height=18,
                                            command=self._on_upscale_1080)
        if self.cfg.get("post", "upscale1080", False):
            self.upscale_1080.select()
        self.upscale_1080.pack(side="left")

        card5, b5 = step_card(2, 1, "5. 视频 GIF", "私密部位特写优先（NudeNet）")
        b5.grid_columnconfigure(0, weight=1)
        g1 = ctk.CTkFrame(b5, fg_color="transparent")
        g1.grid(row=0, column=0, sticky="ew", pady=(0, 3))
        ctk.CTkLabel(g1, text="GIF 张数", font=FONT_SMALL, text_color=TEXT_DIM).pack(side="left")
        self.gif_count_menu = ctk.CTkOptionMenu(g1, values=["6", "8", "10", "12", "15", "18", "20", "24"],
                                                width=60, height=28, font=FONT_SMALL,
                                                fg_color=FG_BTN, button_color=ACCENT, text_color=TEXT_MAIN,
                                                button_hover_color=ACCENT_HOVER,
                                                dropdown_fg_color=FG_CARD2, dropdown_hover_color=FG_BTN_HOVER,
                                                dropdown_text_color=TEXT_MAIN,
                                                command=self._on_gif_count)
        self.gif_count_menu.set(str(self.cfg.get("post", "gif_count", 12)))
        self.gif_count_menu.pack(side="left", padx=(4, 10))
        self.gif_closeup = ctk.CTkCheckBox(g1, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="GIF 精彩特写", font=FONT_SMALL,
                                           checkbox_width=18, checkbox_height=18)
        self.gif_closeup.select()
        self.gif_closeup.pack(side="left")
        g2 = ctk.CTkFrame(b5, fg_color="transparent")
        g2.grid(row=1, column=0, sticky="ew")
        row_btn(g2, "生成视频GIF", BTN_TEAL, self._do_extract, BTN_TEAL_H, width=120).pack(side="left", padx=(0, 6))
        ctk.CTkButton(g2, text="重新生成一批（不一样的图片）", height=30, font=FONT_SMALL,
                      fg_color=FG_BTN, hover_color=FG_BTN_HOVER, corner_radius=8, text_color=TEXT_MAIN,
                      command=self._do_extract_renew).pack(side="left")

        # ============ 6. PotPlayer 缩略图 | 7. 其余素材归位（同一行） ============
        card6, b6 = step_card(3, 0, "6. PotPlayer 缩略图", "全选 → 创建缩略图 → 归位")
        row_btn(b6, "打开播放列表", ACCENT, self._do_open_pl, ACCENT_HOVER, width=120).pack(side="left", padx=(0, 6))
        row_btn(b6, "缩略图归位", BTN_GREEN, self._do_collect, BTN_GREEN_H, width=110).pack(side="left")

        card7, b7 = step_card(3, 1, "7. 其余素材归位", "工程图 / 日志 / 上传截图")
        b7.grid_columnconfigure((0, 1, 2), weight=1)
        row_btn(b7, "工程图归位", BTN_VIOLET, self._do_engine_collect, BTN_VIOLET_H, width=100).grid(
            row=0, column=0, sticky="ew", padx=(0, 4))
        row_btn(b7, "日志归位", BTN_GREEN, self._do_log_collect, BTN_GREEN_H, width=100).grid(
            row=0, column=1, sticky="ew", padx=4)
        row_btn(b7, "上传截图归位", ACCENT, self._do_upload_collect, ACCENT_HOVER, width=110).grid(
            row=0, column=2, sticky="ew", padx=(4, 0))

        # ============ 一键素材（通栏，矮） ============
        card8, b8 = step_card(4, 0, "一键素材", "封面 → 水印 → GIF 连续执行（长时间任务）", span=2)
        row_btn(b8, "一键素材", BTN_ROSE, self._do_all_material, BTN_ROSE_H, width=130).pack(side="left")

    def _do_scan(self):
        self.scan_box.delete("1.0", "end")
        todo = self.cfg.get("folders", "todo")
        self.log("扫描: " + todo)
        items = actions.scan_todo(todo, log=self.log)
        self.scan_items = items
        self.scan_box.insert("end", "%-14s %-40s %8s\n" % ("番号", "文件名", "大小"))
        self.scan_box.insert("end", "-" * 70 + "\n")
        for it in items:
            self.scan_box.insert("end", "%-14s %-40s %6.2fG\n" % (
                it["code"] or "?",
                it["file"][:40],
                it["size_gb"]))
        self.scan_box.insert("end", "\n共 %d 个视频" % len(items))
        self.log("扫描完成: %d 个" % len(items))

    def _ensure_cdp(self):
        """生成中文标题/抓演员需要 JavDB 登录态（在 115 浏览器里），必须开 CDP 9222。
        - 浏览器未运行 → 用原 profile 自动启动（登录态保留在 cookie 里，不会丢）
        - 浏览器在跑但没端口 → 提示用户手动重启，不强制关闭（避免打断用户操作）"""
        import socket, time as _t
        def port_open(host, port, timeout=1):
            try:
                s = socket.create_connection((host, port), timeout=timeout); s.close(); return True
            except Exception:
                return False
        # 3457 cdp-proxy：fetchDetail(中文译名/演员)走它，必须先起来
        if not port_open("127.0.0.1", 3457):
            self.log("cdp-proxy(3457) 未启动，正在拉起...")
            try:
                import subprocess as _sp
                _scripts = self.cfg.get("tools", "scripts", "")
                proxy_js = ""
                # 可移植：优先随包的 cdp-proxy.mjs；其次环境变量；最后旧路径
                for _cand in (
                    os.path.join(_scripts, "cdp-proxy.mjs"),
                    os.path.join(os.path.dirname(_scripts), "cdp-proxy.mjs"),
                    os.environ.get("LTX_CDP_PROXY", ""),
                ):
                    if _cand and os.path.isfile(_cand):
                        proxy_js = _cand
                        break
                if os.path.isfile(proxy_js):
                    pe = os.environ.copy()
                    pe["CDP_HOST"] = "127.0.0.1"; pe["CDP_PORT"] = "9222"; pe["CDP_PROXY_PORT"] = "3457"
                    _sp.Popen([self.cfg.get("tools", "node", "node"), proxy_js], env=pe,
                              creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
                    for _ in range(10):
                        _t.sleep(1)
                        if port_open("127.0.0.1", 3457):
                            self.log("cdp-proxy(3457) 已就绪"); break
                    else:
                        self.log("cdp-proxy(3457) 启动失败；请用平台的 start-all.cmd 启动")
                else:
                    self.log("未找到 cdp-proxy 脚本；请用平台的 start-all.cmd 启动")
            except Exception as e:
                self.log("拉起 cdp-proxy 失败: " + str(e))
        if port_open("127.0.0.1", 9222) or port_open("::1", 9222):
            self.log("CDP 9222 已就绪（JavDB 元数据可用）")
            return True
        running = False
        try:
            import subprocess as _sp
            out = _sp.run(["tasklist", "/FI", "IMAGENAME eq 115chrome.exe"],
                          capture_output=True, text=True, timeout=10,
                          creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0)).stdout
            running = "115chrome.exe" in out
        except Exception:
            pass
        _la = os.environ.get("LOCALAPPDATA", "")
        exe = os.path.join(_la, "115Chrome", "Application", "115chrome.exe")
        udata = os.path.join(_la, "115Chrome", "User Data")
        if running:
            self.log("【重要】115 浏览器在运行，但没开调试端口 9222 → 中文标题/演员抓不到")
            self.log("  为了不丢失你的登录状态，程序不会强制关闭它。请二选一：")
            self.log("  ① 先手动关闭 115 浏览器，再点一次『生成草稿』（程序会用原 profile 自动带 9222 启动）")
            self.log("  ② 或手动结束 115chrome.exe 进程后重新点『生成草稿』（会关掉当前窗口）")
            self.log("  另外确认 cdp-proxy(3457) 已启动：start-all.cmd 会一并拉起")
            return False
        if not os.path.isfile(exe):
            self.log("未找到 115 浏览器，无法抓取 JavDB 元数据")
            return False
        self.log("115 浏览器未运行，自动以调试模式启动（端口 9222，原 profile 保留登录态/油猴脚本）...")
        try:
            import subprocess as _sp
            # 与平台 start-all.cmd 完全一致的启动方式：
            #   - 不加 --proxy-server（用系统代理，油猴脚本依赖系统代理工作）
            #   - 禁用后台节流（否则油猴的异步翻译会被 Chrome 限流，标题翻译很慢）
            #   - start /min 最小化窗口（不是隐藏，保证扩展脚本正常执行）
            args = ('start "" /min "%s" --remote-debugging-port=9222 --user-data-dir="%s" '
                    '--disable-background-timer-throttling --disable-backgrounding-occluded-windows '
                    '--disable-renderer-backgrounding --no-first-run --no-default-browser-check'
                    % (exe, udata))
            _sp.Popen(['cmd', '/c', args],
                      creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
        except Exception as e:
            self.log("自动启动 115 浏览器失败: " + str(e))
            return False
        for _ in range(25):
            _t.sleep(1)
            if port_open("127.0.0.1", 9222) or port_open("::1", 9222):
                self.log("CDP 9222 已就绪（JavDB 元数据可用）")
                return True
        self.log("CDP 9222 启动超时；中文标题/演员可能抓不到")
        return False

    def _do_drafts(self):
        scripts = self.cfg.get("tools", "scripts")
        out = self.cfg.get("folders", "out")
        os.makedirs(out, exist_ok=True)
        # 关键：_ensure_cdp 会等待浏览器/代理就绪（最多 30+ 秒），不能在 GUI 主线程跑，
        # 否则窗口会假死。放到后台线程，就绪后再启动草稿生成。
        self.log("检查浏览器/CDP/代理环境（后台进行，界面不会卡）...")

        def worker():
            try:
                ready = self._ensure_cdp()
            except Exception as e:
                self.log("环境检查异常: " + str(e))
                ready = False
            self.log("开始生成 LTX 草稿（JavDB 抓中文译名/演员" + ("）..." if ready else "；CDP 未就绪，可能抓不到）..."))
            data_src = os.path.join(os.path.dirname(out.rstrip("\\/")), "drafts-data.json")
            actions.gen_drafts(scripts, out, out, self.cfg.get("tools", "node"), log=self.log,
                               data_src=data_src, force=bool(self.force_refresh.get()),
                               todo_dir=self.cfg.get("folders", "todo"),
                               wm_dir=self.cfg.get("folders", "water_finish"),
                               ffprobe=self.cfg.get("tools", "ffprobe"),
                               promo_img=self.cfg.get("tools", "promo_img"),
                               ltx_version=self.cfg.get("post", "ltx_version", "13.2"),
                               base_dir=os.path.dirname(self.cfg.get("folders", "out").rstrip("\\/")),
                               done_cb=lambda ok, rc: self.log("LTX 草稿生成" + ("完成" if ok else "失败(rc=%s)" % rc)))

        import threading as _th
        _th.Thread(target=worker, daemon=True).start()

    # ---------------- 素材准备（已合并进 _build_flow 的「2. 素材准备」区块） ----------------
    def _selected_codes(self):
        raw = self.code_entry.get().strip()
        if raw:
            return [c.strip().upper() for c in raw.replace("，", ",").split(",") if c.strip()]
        # 不依赖内存扫描结果（程序重开后 scan_items 为空）；实时从待发帖文件夹提取
        codes = []
        todo = self.cfg.get("folders", "todo")
        if todo and os.path.isdir(todo):
            for fn in sorted(os.listdir(todo)):
                if actions.is_video_file(fn):
                    c = actions.extract_code(fn)
                    if c and c not in codes:
                        codes.append(c)
        if codes:
            return codes
        return [it["code"] for it in self.scan_items if it.get("code")] or None

    def _do_covers(self):
        scripts = self.cfg.get("tools", "scripts")
        material = self.cfg.get("folders", "material")
        out = self.cfg.get("folders", "out")
        data = os.path.join(out, "drafts-data.json")
        if not os.path.exists(data):
            data = os.path.join(scripts, "drafts-data.json")
        codes = self._selected_codes()
        if not codes:
            self.log("请先扫描视频或输入番号（封面只下载当前待发帖的视频）")
            return
        self.log("下载封面: " + ", ".join(codes))
        actions.download_covers(scripts, material, data, log=self.log,
                                promo_img=self.cfg.get("tools", "promo_img"),
                                codes=codes, todo_dir=self.cfg.get("folders", "todo"))



    # ---------------- 素材准备动作 ----------------
    # 生成查重图已停用（2026-09 v1.8）：查重图改从 查重图文件夹 按番号匹配获取（见 _do_dup_collect）
    # def _do_searchshots(self):
    #     scripts = self.cfg.get("tools", "scripts")
    #     material = self.cfg.get("folders", "material")
    #     codes = self._selected_codes()
    #     if not codes:
    #         self.log("请先扫描视频或输入番号")
    #         return
    #     self.log("生成查重图: " + ", ".join(codes))
    #     for code in codes:
    #         actions.search_dup(scripts, material, code, log=self.log)

    def _do_dup_collect(self):
        """查重图归位：把 查重图文件夹 里的 <番号>.jpg|png 移动 → 素材 <番号>/3-搜索查重图（同 jasna 截图，移动不保留源）"""
        dup_dir = self.cfg.get("folders", "dup_shot")
        material = self.cfg.get("folders", "material")
        codes = self._selected_codes()
        self.log("查重图归位（移动，从 " + str(dup_dir) + " 按番号匹配 3-搜索查重图）...")
        actions.collect_dup_shots(dup_dir, material, codes, log=self.log,
                                  done_cb=lambda ok, rc: self.log("查重图归位完成" if ok else "归位失败（检查 查重图 文件夹）"))

    def _concurrent_count(self):
        """水印压制并发数（NVENC 引擎并行路数；RTX 4070 有 2 个引擎，建议 2，过高无收益且显存吃紧）"""
        try:
            n = int(self.cfg.get("post", "concurrent", 2) or 2)
        except Exception:
            n = 2
        return max(1, n)

    def _run_watermark_pool(self, scripts, videos, output_dir=None, on_done=None):
        """并发加水印任务池：最多 _concurrent_count 路并行，全部完成后再走 on_done"""
        import threading as _th
        videos = list(videos)
        if not videos:
            return
        n = max(1, min(self._concurrent_count(), len(videos)))
        self.log("开始加水印（%d 部，并发 %d，每部约 10-15 分钟）..." % (len(videos), n))
        idx = [0]
        finished = [0]
        lock = _th.Lock()
        def launch():
            with lock:
                j = idx[0]; idx[0] += 1
            if j >= len(videos):
                return
            v = videos[j]
            self.log(">>> 加水印 %d/%d: %s" % (j + 1, len(videos), os.path.basename(v)))
            def _cb(ok, rc):
                launch()
                with lock:
                    finished[0] += 1
                    if finished[0] >= len(videos):
                        self.log("全部水印完成！")
                        if on_done: on_done()
            actions.watermark_video(scripts, v, log=self.log, done_cb=_cb, output_dir=output_dir,
                                    logo=self.cfg.get("tools", "logo"),
                                    bitrate=self.cfg.get("post", "bitrate", 8000),
                                    work_dir=self.cfg.get("folders", "work"),
                                    ffmpeg=self.cfg.get("tools", "ffmpeg"),
                                    upscale1080=bool(self.cfg.get("post", "upscale1080", False)))
        for _ in range(n):
            launch()

    def _do_watermark(self):
        scripts = self.cfg.get("tools", "scripts")
        todo = self.cfg.get("folders", "todo")
        codes = self._selected_codes()
        # 实时扫描待发帖文件夹，不依赖内存 scan_items（程序重开后为空）
        videos = []
        if todo and os.path.isdir(todo):
            for fn in sorted(os.listdir(todo)):
                if not actions.is_video_file(fn):
                    continue
                c = actions.extract_code(fn)
                if c and (not codes or c in codes):
                    videos.append(os.path.join(todo, fn))
        if not videos:
            self.log("未找到要处理的视频（待发帖文件夹为空或番号不匹配），请检查文件夹和番号框")
            return
        # 必须传入设置页配置的输出目录：不传则脚本用自身默认值，
        # 一旦默认值被编码问题破坏就会静默写到错误（乱码）的文件夹
        self._run_watermark_pool(scripts, videos,
                                 output_dir=self.cfg.get("folders", "water_finish"))

    def _do_extract(self):
        self._do_extract_impl(False)

    def _do_extract_renew(self):
        if not self.gif_closeup.get():
            self.log("重新生成一批需要先勾选「GIF 精彩特写」")
            return
        self._do_extract_impl(True)

    def _on_upscale_1080(self):
        on = bool(self.upscale_1080.get())
        self.cfg.set("post", "upscale1080", on)
        try:
            self.cfg.save()
        except Exception:
            pass
        self.log("720P 拉伸至 1080P: " + ("开（水印压制时先拉伸到 1920x1080，再叠加 LOGO）" if on else "关"))

    def _on_gif_count(self, value):
        try:
            self.cfg.set("post", "gif_count", int(value))
            self.cfg.save()
            self.log("GIF 张数已设为 %s" % value)
        except Exception as e:
            self.log("设置 GIF 张数失败: " + str(e))

    def _do_extract_impl(self, renew=False):
        scripts = self.cfg.get("tools", "scripts")
        material = self.cfg.get("folders", "material")
        wf = self.cfg.get("folders", "water_finish")
        codes = self._selected_codes()
        videos = [f for f in os.listdir(wf) if f.lower().startswith("www.98t.la@") and f.lower().endswith(".mp4")]
        targets = []
        for f in videos:
            code = actions.extract_code(f[11:])
            if not codes or code in codes:
                targets.append((f, code))
        if not targets:
            self.log("水印压制 中没有可抽帧的视频（先加水印）")
            return
        count = int(self.cfg.get("post", "gif_count", 12) or 12)
        self.log("开始抽帧（%d 部，每部 %d 张动图%s）..." % (len(targets), count, "，换一批" if renew else ""))
        def next_one(i):
            if i >= len(targets):
                self.log("抽帧全部完成！")
                return
            f, code = targets[i]
            src = os.path.join(wf, f)
            dst = os.path.join(material, code, "7-展示图")
            self.log(">>> 抽帧 %d/%d: %s" % (i + 1, len(targets), code))
            gmode = "closeup" if self.gif_closeup.get() else "even"
            actions.extract_gifs(scripts, src, count, dst,
                                 log=self.log, done_cb=lambda ok, rc, i=i: next_one(i + 1),
                                 mode=gmode, renew=renew,
                                 work_dir=self.cfg.get("folders", "work"),
                                 ffmpeg=self.cfg.get("tools", "ffmpeg"))
        next_one(0)

    def _do_all_material(self):
        self.log("=== 一键素材：封面 → 水印 → 抽帧（查重图已停用生成，改为从查重图文件夹获取）===")
        scripts = self.cfg.get("tools", "scripts")
        material = self.cfg.get("folders", "material")
        out = self.cfg.get("folders", "out")
        data = os.path.join(out, "drafts-data.json")
        if not os.path.exists(data):
            data = os.path.join(scripts, "drafts-data.json")
        codes = self._selected_codes()
        if not codes:
            self.log("请先扫描视频或输入番号（一键素材只处理当前待发帖的视频）")
            return

        def step_covers(ok, rc):
            # 查重图生成已停用（2026-09 v1.8），封面后直接进入水印
            self.after(1000, step_watermark)

        def step_watermark():
            todo = self.cfg.get("folders", "todo")
            videos = [os.path.join(todo, it["file"]) for it in self.scan_items
                      if (not codes or it.get("code") in codes)]
            if not videos:
                self.log("未找到要加水印的视频，跳过")
                return
            self._run_watermark_pool(scripts, videos,
                                     output_dir=self.cfg.get("folders", "water_finish"),
                                     on_done=lambda: self.after(1000, step_extract))

        def step_extract():
            wf = self.cfg.get("folders", "water_finish")
            videos = [f for f in os.listdir(wf) if f.lower().startswith("www.98t.la@") and f.lower().endswith(".mp4")]
            targets = []
            for f in videos:
                code = actions.extract_code(f[11:])
                if not codes or code in codes:
                    targets.append((f, code))
            if not targets:
                self.log("没有可抽帧的视频，跳过")
                return
            self.log("开始抽帧（%d 部，每部 %d 张动图）..." % (len(targets), int(self.cfg.get("post", "gif_count", 12) or 12)))
            def ex_next(i):
                if i >= len(targets):
                    self.log("一键素材全部完成！")
                    return
                f, code = targets[i]
                src = os.path.join(wf, f)
                dst = os.path.join(material, code, "7-展示图")
                self.log(">>> 抽帧 %d/%d: %s" % (i + 1, len(targets), code))
                actions.extract_gifs(scripts, src, self.cfg.get("post", "gif_count", 12), dst,
                                     log=self.log, done_cb=lambda ok, rc, i=i: ex_next(i + 1),
                                     work_dir=self.cfg.get("folders", "work"),
                                     ffmpeg=self.cfg.get("tools", "ffmpeg"))
            ex_next(0)

        self.log("下载封面: " + ", ".join(codes))
        actions.download_covers(scripts, material, data, log=self.log, done_cb=step_covers,
                                promo_img=self.cfg.get("tools", "promo_img"),
                                codes=codes, todo_dir=self.cfg.get("folders", "todo"))

    # 115 上传截图功能已注释（2026-08）：如需恢复，取消本方法 + 素材页按钮 + 设置页字段的注释
    # def _do_upload_shot(self):
    #     scripts = self.cfg.get("tools", "scripts")
    #     shot_dir = self.cfg.get("folders", "upload_shot")
    #     self.log("截取 115 传输管理窗口...")
    #     actions.capture_upload_shot(scripts, shot_dir, log=self.log,
    #                                 material_dir=self.cfg.get("folders", "material"),
    #                                 done_cb=lambda ok, rc: self.log("上传截图处理完成" if ok else "截图失败"))

    def _do_engine_collect(self):
        engine = self.cfg.get("folders", "engine_shot")
        material = self.cfg.get("folders", "material")
        codes = self._selected_codes()
        self.log("LTX 工程图归位（按番号匹配 5-工程图）...")
        actions.collect_jasna_shots(engine, material, codes, log=self.log, prefix="5-工程图",
                                    done_cb=lambda ok, rc: self.log("工程图归位完成" if ok else "归位失败（检查 工程图 文件夹）"))

    def _do_upload_collect(self):
        """上传截图归位：上传截图 文件夹按番号匹配 → 素材 <番号>/6-资源上传截图（移动）"""
        upload_dir = self.cfg.get("folders", "upload_shot")
        material = self.cfg.get("folders", "material")
        codes = self._selected_codes()
        self.log("上传截图归位（移动，从 " + str(upload_dir) + " 按番号匹配 6-资源上传截图）...")
        actions.collect_upload_shots(upload_dir, material, codes, log=self.log,
                                     done_cb=lambda ok, rc: self.log(
                                         "上传截图归位完成" if ok else "归位失败（检查 上传截图 文件夹）"))

    def _do_log_collect(self):
        log_dir = self.cfg.get("folders", "log_dir")
        material = self.cfg.get("folders", "material")
        codes = self._selected_codes()
        self.log("程序日志归位（按番号匹配 8-程序日志.txt）...")
        actions.collect_logs(log_dir, material, codes, log=self.log,
                             done_cb=lambda ok, rc: self.log("日志归位完成" if ok else "归位失败（检查 日志 文件夹）"))

    # ---------------- 缩略图（已合并进 _build_flow 的「3. PotPlayer 缩略图」区块） ----------------
    def _do_open_pl(self):
        pp = self.cfg.get("tools", "potplayer")
        wf = self.cfg.get("folders", "water_finish")
        self.log("打开 PotPlayer 播放列表...")
        actions.open_potplayer_playlist(pp, wf, log=self.log)

    def _do_collect(self):
        scripts = self.cfg.get("tools", "scripts")
        material = self.cfg.get("folders", "material")
        wf = self.cfg.get("folders", "water_finish")
        self.log("缩略图归位中...")
        actions.collect_thumbs(scripts, material, wf, log=self.log)

    # ---------------- 辅助页 ----------------
    def _build_help(self):
        p = self.pages["help"]
        p.grid_columnconfigure(0, weight=1)
        self._page_title(p, "② 发帖", "生成 LTX 发帖内容（素材齐后）+ 标记位 + ed2k 链接 + 预告")

        p.grid_rowconfigure(1, weight=1)
        scroll = ctk.CTkScrollableFrame(p, fg_color="transparent",
                                         scrollbar_fg_color="transparent",
                                         scrollbar_button_color="#2A4A4E",
                                         scrollbar_button_hover_color="#3A6266")
        scroll.grid(row=1, column=0, sticky="nsew")
        scroll.grid_columnconfigure(0, weight=1)

        card = ctk.CTkFrame(scroll, fg_color=FG_CARD, corner_radius=14, border_width=1, border_color=BORDER)
        card.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="常用入口", font=("Microsoft YaHei UI", 17, "bold"), text_color=ACCENT).grid(
            row=0, column=0, sticky="w", padx=16, pady=(14, 8))
        sel_row = ctk.CTkFrame(card, fg_color="transparent")
        sel_row.grid(row=1, column=0, sticky="ew", padx=14, pady=(6, 2))
        sel_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(sel_row, text="生成帖子的番号（可多选，留空=待发帖文件夹现存视频对应的草稿）",
                     font=FONT, text_color=TEXT_MAIN, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkButton(sel_row, text="从素材文件夹选择…", width=160, height=30, font=FONT_SMALL,
                      fg_color=ACCENT, text_color=INK, command=self._pick_final_codes).grid(row=0, column=1, sticky="e")
        self.final_codes_entry = ctk.CTkEntry(card, fg_color=FG_INPUT, border_color=BORDER_STRONG, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED, font=("Microsoft YaHei UI", 12), height=34,
                                              placeholder_text="SSIS-105,SSIS-125（也可点上方按钮勾选）")
        self.final_codes_entry.grid(row=2, column=0, sticky="ew", padx=14, pady=(0, 6))

        # 标记位：LTX 标题格式 /D=大马赛克 /R=RealPLKSR 放大
        flag_row = ctk.CTkFrame(card, fg_color="transparent")
        flag_row.grid(row=3, column=0, sticky="ew", padx=14, pady=(2, 6))
        self.flag_d = ctk.CTkCheckBox(flag_row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="大马赛克 (/D)", font=FONT_SMALL,
                                      checkbox_width=20, checkbox_height=20)
        self.flag_d.grid(row=0, column=0, padx=(0, 18))
        self.flag_r = ctk.CTkCheckBox(flag_row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="RealPLKSR 放大 (/R)", font=FONT_SMALL,
                                      checkbox_width=20, checkbox_height=20)
        self.flag_r.grid(row=0, column=1, padx=(0, 18))
        self.flag_interp = ctk.CTkCheckBox(flag_row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="补帧（帖内需写明）", font=FONT_SMALL,
                                           checkbox_width=20, checkbox_height=20)
        self.flag_interp.grid(row=0, column=2, padx=(0, 18))
        self.flag_actress = ctk.CTkCheckBox(flag_row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="标题带女优名", font=FONT_SMALL,
                                            checkbox_width=20, checkbox_height=20)
        if self.cfg.get("post", "title_actress", False):
            self.flag_actress.select()
        self.flag_actress.grid(row=0, column=3, padx=(0, 18))
        self.ann_new = ctk.CTkCheckBox(flag_row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text="预告按新片（24h）", font=FONT_SMALL,
                                       checkbox_width=20, checkbox_height=20)
        self.ann_new.grid(row=0, column=4)
        ctk.CTkLabel(flag_row, text="画质档", font=FONT_SMALL, text_color=TEXT_DIM).grid(
            row=0, column=5, padx=(18, 6))
        self.quality_var = ctk.StringVar(value=self._quality_label(
            self.cfg.get("post", "quality", actions.LTX_QUALITY_DEFAULT)))
        ctk.CTkOptionMenu(flag_row, values=self._quality_labels(),
                          variable=self.quality_var, width=210, height=28, font=FONT_SMALL,
                          fg_color=FG_BTN, button_color=ACCENT, button_hover_color=ACCENT_HOVER, text_color=TEXT_MAIN,
                          dropdown_fg_color=FG_CARD2, dropdown_hover_color=FG_BTN_HOVER,
                          dropdown_text_color=TEXT_MAIN,
                          command=self._on_quality).grid(row=0, column=6)

        # 磁力/ed2k 链接（按番号填入【下载链接】）
        links_row = ctk.CTkFrame(card, fg_color="transparent")
        links_row.grid(row=4, column=0, sticky="ew", padx=14, pady=(6, 2))
        links_row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(links_row, text="磁力/ed2k 链接（每行一个，自动按番号匹配填入【下载链接】）",
                     font=FONT, text_color=TEXT_MAIN, anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkButton(links_row, text="清空", width=70, height=26, font=FONT_SMALL,
                      fg_color=FG_BTN, hover_color=FG_BTN_HOVER, text_color=TEXT_MAIN,
                      command=lambda: self.links_box.delete("1.0", "end")).grid(row=0, column=1, sticky="e")
        self.links_box = ctk.CTkTextbox(card, height=110, fg_color=CONSOLE_BG, text_color=TEXT_LOG,
                                        font=("Consolas", 11), wrap="none")
        self.links_box.grid(row=5, column=0, sticky="ew", padx=14, pady=(0, 2))
        try:
            self.links_box.insert("1.0", self.cfg.get("post", "magnet_links", ""))
        except Exception:
            pass
        ctk.CTkLabel(card, text="示例：ed2k://|file|www.98T.la@SSIS-105_jasna-LTX-U_wm.mp4|5999798129|1061DDF1EEF77C28546F573376A9E8CD|/",
                     font=FONT_SMALL, text_color=TEXT_DIM, anchor="w").grid(row=6, column=0, sticky="w", padx=18, pady=(0, 4))

        ctk.CTkButton(card, text="生成 LTX 发帖内容（素材齐后）", height=44, font=FONT,
                      fg_color=ACCENT, text_color=INK, anchor="w", command=self._do_final_posts).grid(
            row=7, column=0, sticky="ew", padx=14, pady=5)
        ctk.CTkButton(card, text="生成【预告】文本", height=40, font=FONT,
                      fg_color=ACCENT, text_color=INK, hover_color=ACCENT_HOVER, anchor="w",
                      command=self._do_pre_announce).grid(row=8, column=0, sticky="ew", padx=14, pady=5)

        ctk.CTkLabel(card, text="LTX 发帖要点", font=("Microsoft YaHei UI", 17, "bold"),
                     text_color=ACCENT).grid(row=9, column=0, sticky="w", padx=16, pady=(16, 6))
        notes = [
            "标题：【破解/ED2K/Jasna<版本>-LTX(/D)(/R)】番号+片名【1V/大小/时长分钟/1K】；除番号片名外禁止宣传词",
            "售价（LTX 独立定价）：40-55=6金 / 55-90=8金 / 90-140=10金 / 140-180=12金 / 180+=14金",
            "工程图：专家模式 + LTX 编/解码器「完整模式」+ LTX 重叠≥33 + 显示激活 + 已选 LTX 模型 + 文件名带 www.98T.la@（缺失删帖）",
            "程序日志：软件导出的 .txt 必须随帖上传（缺失罚 100 金并删帖；伪造永久封禁）",
            "水印：新版 LOGO，宽度约 20%，左上/右下每 30 分钟交替；作者 ID 不强制",
            "合规：输出必须 1K；禁止 AV1、CQ>28、降帧、锐化、暂停；补帧/放大/大马赛克须在帖内写明",
            "查重：LTX 与「破解」独立查重，可对同番号重做一次；发帖前建议先发【预告】番号（同时最多 2 条）",
        ]
        for i, n in enumerate(notes):
            ctk.CTkLabel(card, text="• " + n, font=FONT_SMALL, text_color=TEXT_DIM, anchor="w",
                         justify="left", wraplength=900).grid(row=10 + i, column=0, sticky="w", padx=18, pady=3)

    def _pick_final_codes(self):
        """弹窗：列出素材文件夹所有番号文件夹，勾选后回填到 final_codes_entry"""
        import re as _re
        material = self.cfg.get("folders", "material")
        dirs = []
        if os.path.isdir(material):
            for fn in sorted(os.listdir(material)):
                full = os.path.join(material, fn)
                if os.path.isdir(full) and _re.match(r"^[A-Z]{2,8}-[0-9]{2,6}$", fn):
                    dirs.append(fn)
        if not dirs:
            self.log("素材文件夹下没有番号目录: " + str(material))
            return
        # 当前已选（用于预勾选）
        cur = set(c.strip().upper() for c in self.final_codes_entry.get().replace("，", ",").split(",") if c.strip())

        win = ctk.CTkToplevel(self)
        win.title("选择生成帖子的番号")
        win.geometry("460x520")
        win.configure(fg_color=BG_MAIN)
        win.transient(self)
        win.grab_set()
        win.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(win, text="素材文件夹中的番号（勾选要生成帖子的，可多选）",
                     font=FONT_SMALL, text_color=TEXT_DIM).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))

        # 滚动区
        box = ctk.CTkScrollableFrame(win, width=430, height=360, fg_color=FG_CARD,
                                      scrollbar_fg_color="transparent",
                                      scrollbar_button_color="#2A4A4E",
                                      scrollbar_button_hover_color="#3A6266")
        box.grid(row=1, column=0, sticky="nsew", padx=14, pady=(0, 8))
        win.grid_rowconfigure(1, weight=1)

        def material_status(code):
            """简略显示素材齐缺：1/2/3/4/5/6 + 展示GIF数"""
            base = os.path.join(material, code)
            parts = []
            for prefix, tag in (("0-", "文宣"), ("1-", "封面"), ("2-", "缩略图"), ("3-", "查重"),
                                ("4-", "水印图"), ("5-", "工程图"), ("6-", "上传截图"), ("8-", "日志")):
                found = [f for f in os.listdir(base) if f.startswith(prefix)] if os.path.isdir(base) else []
                parts.append(tag + ("✓" if found else "·"))
            gif_dir = os.path.join(base, "7-展示图")
            gifs = len([f for f in os.listdir(gif_dir) if f.lower().endswith(".gif")]) if os.path.isdir(gif_dir) else 0
            return " ".join(parts) + (" 展示图%d张" % gifs if gifs else " 展示图·")

        checkboxes = {}
        for code in dirs:
            row = ctk.CTkFrame(box, fg_color="transparent")
            row.pack(fill="x", padx=4, pady=2)
            row.grid_columnconfigure(1, weight=1)
            cb = ctk.CTkCheckBox(row, fg_color=ACCENT, hover_color=ACCENT_HOVER, border_color=BORDER_STRONG, text=code, font=FONT, width=120)
            cb.grid(row=0, column=0, sticky="w")
            cb.select() if code in cur else None
            ctk.CTkLabel(row, text=material_status(code), font=FONT_SMALL,
                         text_color=TEXT_DIM).grid(row=0, column=1, sticky="e")
            checkboxes[code] = cb

        def on_ok():
            sel = [c for c, cb in checkboxes.items() if cb.get()]
            self.final_codes_entry.delete(0, "end")
            self.final_codes_entry.insert(0, ",".join(sel))
            self.log("已选择番号: " + (", ".join(sel) if sel else "（空=草稿全部）"))
            win.destroy()

        ctk.CTkButton(win, text="确定", width=120, height=36, font=FONT,
                      fg_color=ACCENT, text_color=INK, command=on_ok).grid(row=2, column=0, pady=(0, 12))

    def _do_final_posts(self):
        scripts = self.cfg.get("tools", "scripts")
        material = self.cfg.get("folders", "material")
        out = self.cfg.get("folders", "out")
        engine = self.cfg.get("folders", "engine_shot")
        log_dir = self.cfg.get("folders", "log_dir")
        upload_shot = self.cfg.get("folders", "upload_shot")
        promo = self.cfg.get("tools", "promo_img")
        wf = self.cfg.get("folders", "water_finish")
        ffp = self.cfg.get("tools", "ffprobe")
        raw = self.final_codes_entry.get().strip()
        codes = None
        if raw:
            codes = [c.strip().upper() for c in raw.replace("，", ",").split(",") if c.strip()]
            self.log("生成 LTX 帖子，指定番号: " + ", ".join(codes))
        else:
            self.log("生成 LTX 帖子（默认=待发帖文件夹现存视频对应的草稿）...")
        # 磁力/ed2k 链接：解析按番号匹配，并持久化到配置
        raw_links = self.links_box.get("1.0", "end")
        self.cfg.set("post", "magnet_links", raw_links.strip())
        self.cfg.set("post", "title_actress", bool(self.flag_actress.get()))
        self.cfg.save()
        links, unmatched = actions.parse_magnet_links(raw_links, log=self.log)
        if links:
            self.log("链接匹配: " + ", ".join("%s=%d条" % (c, 1) for c in sorted(links)))
        # 标记位：本次应用到所有生成的番号
        flag_names = {"D": bool(self.flag_d.get()), "R": bool(self.flag_r.get()),
                      "interp": bool(self.flag_interp.get())}
        self.log("标记位: 大马赛克=%s / RealPLKSR=%s / 补帧=%s" % (
            "开" if flag_names["D"] else "关",
            "开" if flag_names["R"] else "关",
            "开" if flag_names["interp"] else "关"))
        flags = {}
        try:
            import json as _json
            dp = os.path.join(out, "drafts-data.json")
            with open(dp, "r", encoding="utf-8") as f:
                all_codes = [d.get("code") for d in _json.load(f) if d.get("code")]
            for c in (codes or all_codes):
                flags[c] = dict(flag_names)
        except Exception:
            for c in (codes or []):
                flags[c] = dict(flag_names)
        actions.gen_final_posts_ltx(scripts, material, out, engine, log=self.log,
                                    done_cb=lambda ok, rc: self.log("LTX 帖子生成完成" if ok else "生成失败"),
                                    upload_shot_dir=upload_shot, promo_img=promo,
                                    water_finish_dir=wf, ffprobe=ffp, codes=codes,
                                    todo_dir=self.cfg.get("folders", "todo"),
                                    dup_shot_dir=self.cfg.get("folders", "dup_shot"),
                                    log_dir=log_dir,
                                    ltx_version=self.cfg.get("post", "ltx_version", "13.2"),
                                    flags=flags,
                                    title_actress=bool(self.flag_actress.get()),
                                    quality=self.flag_quality(),
                                    links=links)

    def _quality_labels(self):
        return [actions.LTX_QUALITY_ZH[k] for k in actions.LTX_QUALITY_ORDER]

    def _quality_label(self, key):
        return actions.LTX_QUALITY_ZH.get(key, actions.LTX_QUALITY_ZH[actions.LTX_QUALITY_DEFAULT])

    def _on_quality(self, label):
        """下拉选中 → 存 post.quality"""
        for k, v in actions.LTX_QUALITY_ZH.items():
            if v == label:
                self.cfg.set("post", "quality", k)
                try:
                    self.cfg.save()
                except Exception:
                    pass
                self.log("画质档已设为 " + label)
                return

    def flag_quality(self):
        """下拉显示文案 → 画质档 key"""
        label = self.quality_var.get()
        for k, v in actions.LTX_QUALITY_ZH.items():
            if v == label:
                return k
        return actions.LTX_QUALITY_DEFAULT

    def _do_pre_announce(self):
        out = self.cfg.get("folders", "out")
        raw = self.final_codes_entry.get().strip()
        if not raw:
            self.log("预告只发番号：请先在上方填写番号（如 SSIS-105）")
            return
        codes = [c.strip().upper() for c in raw.replace("，", ",").split(",") if c.strip()]
        new_flag = bool(self.ann_new.get())
        self.log("生成预告: " + ", ".join(codes) + ("（新片 24h）" if new_flag else "（普通 48h）"))
        actions.gen_pre_announcements(out, codes, None, new_flag=new_flag, log=self.log,
                                      done_cb=lambda ok, rc: self.log("预告生成完成" if ok else "预告生成失败"))

def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()