#!/usr/bin/env python3
"""从 undo 清单生成「在 EDA 内逐段回退」的脚本。

为什么要生成而不是把清单塞 --args：153 条 x 约 90 字符已经贴近 Windows
命令行 32 KB 上限，再加就会 ENAMETOOLONG 且没有 JSON 信封、报错看不懂。
生成 .js 走 --code-file 没有这个限制。
"""
import json
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def main(argv):
    undo_path = argv[1] if len(argv) > 1 else os.path.join(HERE, "..", ".cache", "widen_undo.json")
    out = argv[2] if len(argv) > 2 else os.path.join(HERE, "_revert_gen.js")
    with open(undo_path, encoding="utf-8") as f:
        undo = json.load(f)
    rows = [[u["id"], u["net"], u["was"]] for u in undo]
    src = """// 自动生成：把 act/widen.js 改过的每一段线，按原始线宽改回去。
const UNDO = __UNDO__;
if (typeof eda === 'undefined') throw new Error('eda 未注入');
const norm = x => (x && x.value) || x || [];

const pcbs = norm(await eda.dmt_Pcb.getAllPcbsInfo());
if (!pcbs.length) throw new Error('工程内没有 PCB');
const tabId = await eda.dmt_EditorControl.openDocument(pcbs[0].uuid || pcbs[0].pcbUuid);
if (!(await eda.dmt_EditorControl.waitForDocumentReady(tabId))) throw new Error('PCB 文档未就绪');

const ok = [], bad = [];
for (const [id, net, was] of UNDO) {
  try {
    await eda.pcb_PrimitiveLine.modify(id, { lineWidth: was });
    ok.push(id);
  } catch (e) {
    bad.push([id, net, (e && (e.code || e.message)) || String(e)]);
  }
}

// 复核：回退后画布上的真实线宽
const after = norm(await eda.pcb_PrimitiveLine.getAll());
const idx = new Map(after.map(l => [l.primitiveId, l]));
const wrong = UNDO.filter(([id, , was]) => {
  const l = idx.get(id);
  return !l || Math.abs(l.lineWidth - was) > 1e-6;
});

return { reverted: ok.length, failed: bad.length, failedDetail: bad.slice(0, 5),
         stillWrong: wrong.length, stillWrongSample: wrong.slice(0, 5) };
"""
    src = src.replace("__UNDO__", json.dumps(rows, ensure_ascii=False))
    with open(out, "w", encoding="utf-8") as f:
        f.write(src)
    print(f"wrote {out}  ({len(rows)} entries, {len(src)} bytes)")


if __name__ == "__main__":
    main(sys.argv)
