# LTX 发帖助手（LTX Posting Assistant）

面向 Windows 的桌面端素材整理与发帖内容生成工具：扫描待发视频 → 生成草稿 → 一键产出全套素材（封面、LOGO 水印、12 张 GIF、工程图/日志/查重图归位）→ 生成最终帖子文本与售价建议。

> ⚠️ 仅限 18 岁以上成年人使用。本项目仅提供本地素材整理与文本生成能力，不包含任何站点账号、Cookie 或破解功能；请遵守你所在地区的法律法规及目标站点的版规，由使用者自行承担发布内容的责任。

## 功能特性

- **草稿生成**：扫描 `代发帖` 目录中的视频，按番号从 JavDB 拉取标题/演员等元数据并渲染草稿（`generate-drafts-ltx.js`）
- **封面下载**：按番号获取横版 / 竖版封面，低分辨率封面自动放大增强
- **LOGO 水印**：调用 `watermark-logo.ps1` 使用 ffmpeg (NVENC / CUDA) 批量压制水印
- **GIF 抽帧**：调用 `extract-gifs.ps1` 批量截取精彩片段生成 GIF，支持 NudeNet 画面打分选帧
- **素材归整**：按 `0-文宣图 / 1-封面 / 2-缩略图 / 3-查重图 / 4-水印添加图 / 5-工程图 / 6-上传截图 / 7-GIF / 8-程序日志` 编号归位并做完整性检查
- **帖子生成**：自动生成标题标签、正文、售价建议、预告与发帖检查清单
- **双形态**：`main.py` 启动图形界面（CustomTkinter），`cli.py` 提供命令行批处理

## 目录结构

```
.
├── main.py                  # GUI 入口
├── app.py                   # CustomTkinter 界面与流程编排
├── actions.py               # 核心动作：调用 node / PowerShell / ffmpeg 脚本
├── cli.py                   # 命令行入口
├── config.py                # 配置读写（config-ltx.json）
├── closeup.py               # 精彩片段选帧（含 NudeNet 打分）
├── nude_runner.py           # NudeNet 检测子进程脚本
├── javdb-lite.js            # 轻量 JavDB 元数据客户端（纯 HTTP）
├── generate-drafts-ltx.js   # 草稿生成（Node.js，需要 node:sqlite / Node 22+）
├── watermark-logo.ps1       # LOGO 水印压制（ffmpeg）
├── extract-gifs.ps1         # GIF 抽帧压制（ffmpeg）
├── collect-thumbs.ps1       # 缩略图归集
├── deploy.py / build.bat    # PyInstaller 打包脚本
├── PostingAssistantLTX.spec
├── assets/                  # 图标与界面图片
└── config.example.json      # 配置示例
```

## 快速开始

### 1. 环境要求

- Windows 10/11
- Python 3.12+（源码运行）；打包需 `pip install -r requirements.txt`
- Node.js 22+（草稿生成脚本使用内置 `node:sqlite`）
- ffmpeg / ffprobe（建议带 NVENC 的构建）
- 可选：NudeNet 虚拟环境（用于 GIF 选帧打分）

### 2. 源码运行

```bat
pip install -r requirements.txt
python main.py
```

首次启动会在程序目录生成 `config-ltx.json`，在「设置」页核对各目录路径后保存即可。

### 3. 打包为单文件 exe

```bat
build.bat
```

产物位于 `dist\PostingAssistantLTX.exe`。

### 4. 配置说明

复制 `config.example.json` 为 `config-ltx.json` 后按本机路径修改：

| 字段 | 说明 |
|---|---|
| `folders.*` | 待发帖、素材、工程图、日志、查重图、水印成品等目录 |
| `tools.scripts` | 辅助脚本目录（默认程序目录） |
| `tools.ffmpeg` / `ffprobe` | ffmpeg 可执行文件路径 |
| `tools.node` | Node.js 可执行文件（`node` 表示自动探测） |
| `tools.logo` / `promo_img` | 水印 LOGO 与文宣图 |
| `post.*` | 版块、模板版本、GIF 数量、并发数、码率等 |

草稿生成需要本机浏览器开启 CDP 调试端口（默认 `9222`），也可设置环境变量 `LTX_JAVDB_MODE=lite` 走纯 HTTP 模式（`javdb-lite.js`）。

## 免责声明

- 本项目仅供学习与个人效率用途，不提供、不托管任何受版权保护的内容。
- 使用者应确保发布的内容拥有合法授权，并自行承担因使用本工具产生的一切后果。
- 本项目与任何站点、JavDB、DMM 均无关联。

## License

[MIT](LICENSE)
