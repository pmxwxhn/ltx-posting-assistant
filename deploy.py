# -*- coding: utf-8 -*-
"""把构建产物部署到普通目录（Medium 完整性），否则程序会以 Low 权限运行、无法写入目标目录。"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "dist", "PostingAssistantLTX.exe")
DST_DIR = os.environ.get("LTX_DEPLOY_DIR", os.path.join(HERE, "deploy"))
DST = os.path.join(DST_DIR, "PostingAssistant-LTX.exe")

os.makedirs(DST_DIR, exist_ok=True)
if not os.path.exists(SRC):
    raise SystemExit("missing " + SRC)
# 先删旧文件再复制：确保新文件继承目标目录的 Medium 标签
if os.path.exists(DST):
    try:
        os.remove(DST)
    except Exception as e:
        print("remove old failed:", e)
shutil.copy2(SRC, DST)
print("DEPLOYED:", DST, os.path.getsize(DST))
