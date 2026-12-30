# -*- coding: utf-8 -*-
"""LTX 自动发帖助手 - 入口"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import main

if __name__ == "__main__":
    main()
