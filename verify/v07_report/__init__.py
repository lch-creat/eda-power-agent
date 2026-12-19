# -*- coding: utf-8 -*-
"""V0.7 交互式 HTML 报告（通用生成器，复用 39A 界面模板）。"""
from .generator import (SCHEMA, TEMPLATE_PATH, build_html, build_payload, encode_payload,  # noqa: F401
                        write_report)

__all__ = ["SCHEMA", "TEMPLATE_PATH", "build_html", "build_payload", "encode_payload", "write_report"]
