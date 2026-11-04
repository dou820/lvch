# -*- coding: utf-8 -*-
"""规则引擎断言测试。可直接运行：python tests/test_rules.py
（main.py --rules-test 调用的同一个 self_test）"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from assistant.rules import self_test

if __name__ == "__main__":
    self_test()
