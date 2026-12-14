"""Tyan S8030 IPMI Host 桌面端入口脚本."""

from __future__ import annotations

import os
import sys

_SRC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
if os.path.isdir(_SRC_DIR) and _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from tyan_s8030_host.app import run

if __name__ == "__main__":
    run()
