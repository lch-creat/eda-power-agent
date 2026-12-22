"""Render an offline two-output comparison panel from a dual_dc result."""
import json
from pathlib import Path


def render(result):
    folder=Path(__file__).resolve().parent
    payload=json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')
    return ((folder/'dual_panel.html').read_text(encoding='utf8')+'<script>\n'+
            (folder/'dual_panel.js').read_text(encoding='utf8')+'\nstartDual('+payload+');\n</script>')


def standalone(result):
    return ('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>电之所至 · 双路试算</title><style>body{margin:24px auto;padding:0 15px;max-width:1170px}</style>'+
            render(result)+'</html>')
