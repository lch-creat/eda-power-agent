// 内存模拟 EDA：只读 act/widen.js，不连接任何真实工程。
// 运行：node tests/test_widen.js
'use strict';
const fs = require('fs');
const path = require('path');
const assert = require('assert');

const src = fs.readFileSync(path.join(__dirname, '..', 'act', 'widen.js'), 'utf8');
const AsyncFunction = Object.getPrototypeOf(async () => {}).constructor;
const makeFn = () => new AsyncFunction('eda', '__CLI__', src);

function line(id, net, lineWidth, layer = 1) {
  return { primitiveId: id, net, layer, lineWidth, startX: 0, startY: 0, endX: 100, endY: 0 };
}

// opts: { lines, args, pcbs?, modify?(id, o, store), getAll?(store), ready? }
async function runCase(opts) {
  const store = {};
  for (const l of opts.lines) store[l.primitiveId] = { ...l };
  const pcbs = opts.pcbs || [{ uuid: 'sim' }];
  const opened = [];
  const calls = [];
  const modify = opts.modify || ((id, o, st) => {
    if (!st[id]) return false;
    st[id].lineWidth = o.lineWidth;
    return true;
  });
  const eda = {
    dmt_Project: { getReadyState: typeof opts.ready === 'function' ? opts.ready : () => (opts.ready || 'ready') },
    dmt_Pcb: { getAllPcbsInfo: () => pcbs },
    dmt_EditorControl: {
      openDocument: (uuid) => { opened.push(uuid); return uuid; },
      waitForDocumentReady: () => true,
    },
    pcb_PrimitiveLine: {
      getAll: () => {
        if (opts.getAll) return opts.getAll(store);
        return Object.values(store).map(x => ({ ...x }));
      },
      modify: async (id, o) => {
        calls.push(o.lineWidth);
        return modify(id, o, store);
      },
    },
  };
  let ret = null, thrown = null;
  try {
    ret = await makeFn()(eda, { args: opts.args });
  } catch (e) {
    thrown = String((e && e.message) || e);
  }
  return { ret, thrown, calls, opened, store };
}

const cases = [];
const test = (name, fn) => cases.push([name, fn]);

test('50→60 且上限 40：整批拒绝，零写入（外部验收同款）', async () => {
  const r = await runCase({ lines: [line('1', 'A', 50)], args: { targets: { A: 60 }, maxWidth: 40 } });
  assert.strictEqual(r.thrown, null);
  assert.deepStrictEqual(r.calls, []);
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.written, 0);
  assert.ok(r.ret.errors.some(e => e.code === 'OVER_MAX_WIDTH' && e.field === 'targets.A'));
  assert.strictEqual(r.store['1'].lineWidth, 50);
});

test('10→12 合法：只改窄线，返回 undo', async () => {
  const r = await runCase({ lines: [line('1', 'A', 10)], args: { targets: { A: 12 }, maxWidth: 40 } });
  assert.strictEqual(r.thrown, null);
  assert.deepStrictEqual(r.calls, [12]);
  assert.strictEqual(r.ret.ok, true);
  assert.strictEqual(r.ret.completed, true);
  assert.strictEqual(r.ret.written, 1);
  assert.strictEqual(r.ret.undo[0].was, 10);
  assert.strictEqual(r.ret.undo[0].now, 12);
  assert.strictEqual(r.store['1'].lineWidth, 12);
});

test('宽窄混合：已有更宽的线不动，绝不缩窄', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 8), line('2', 'A', 10), line('3', 'A', 25), line('4', 'B', 12)],
    args: { targets: { A: 12 }, maxWidth: 40 },
  });
  assert.strictEqual(r.ret.ok, true);
  assert.deepStrictEqual(r.calls, [12, 12]);
  assert.strictEqual(r.store['1'].lineWidth, 12);
  assert.strictEqual(r.store['2'].lineWidth, 12);
  assert.strictEqual(r.store['3'].lineWidth, 25);
  assert.strictEqual(r.store['4'].lineWidth, 12);
  assert.strictEqual(r.ret.planned, 2);
  assert.strictEqual(r.ret.skippedNotNarrowCount, 1);
});

test('目标小于现有线宽：不写入、不缩窄', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10), line('2', 'A', 14)],
    args: { targets: { A: 8 }, maxWidth: 40 },
  });
  assert.strictEqual(r.thrown, null);
  assert.deepStrictEqual(r.calls, []);
  assert.strictEqual(r.ret.planned, 0);
  assert.strictEqual(r.ret.written, 0);
  assert.ok(r.ret.ok);
  assert.strictEqual(r.store['1'].lineWidth, 10);
  assert.strictEqual(r.store['2'].lineWidth, 14);
});

test('目标等于现有线宽：不写入', async () => {
  const r = await runCase({ lines: [line('1', 'A', 12)], args: { targets: { A: 12 }, maxWidth: 40 } });
  assert.deepStrictEqual(r.calls, []);
  assert.strictEqual(r.ret.planned, 0);
  assert.ok(r.ret.ok);
});

test('多个目标中一个超限：整批预检失败，合法目标也不写', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10), line('2', 'B', 50)],
    args: { targets: { A: 12, B: 60 }, maxWidth: 40 },
  });
  assert.deepStrictEqual(r.calls, []);
  assert.strictEqual(r.ret.ok, false);
  assert.ok(r.ret.errors.some(e => e.code === 'OVER_MAX_WIDTH' && e.field === 'targets.B'));
  assert.strictEqual(r.store['1'].lineWidth, 10);
});

test('非法目标值：0 / 负数 / 非数值 / NaN / Infinity / null，零写入', async () => {
  for (const bad of [0, -5, 'abc', NaN, Infinity, null]) {
    const r = await runCase({ lines: [line('1', 'A', 10)], args: { targets: { A: bad }, maxWidth: 40 } });
    assert.strictEqual(r.thrown, null, 'bad=' + String(bad));
    assert.deepStrictEqual(r.calls, [], 'bad=' + String(bad));
    assert.strictEqual(r.ret.ok, false);
    assert.ok(r.ret.errors.some(e => e.code === 'INVALID_TARGET' && e.field === 'targets.A'), 'bad=' + String(bad));
  }
});

test('非法上限：0 / 负数 / 非数值 / NaN / Infinity，零写入', async () => {
  for (const bad of [0, -1, 'x', NaN, Infinity]) {
    const r = await runCase({ lines: [line('1', 'A', 10)], args: { targets: { A: 12 }, maxWidth: bad } });
    assert.deepStrictEqual(r.calls, [], 'bad=' + String(bad));
    assert.strictEqual(r.ret.ok, false);
    assert.ok(r.ret.errors.some(e => e.code === 'INVALID_MAX_WIDTH'), 'bad=' + String(bad));
  }
});

test('targets 缺失或为空：零写入', async () => {
  for (const args of [{}, { targets: {} }, { targets: [] }]) {
    const r = await runCase({ lines: [line('1', 'A', 10)], args });
    assert.deepStrictEqual(r.calls, []);
    assert.strictEqual(r.ret.ok, false);
    assert.ok(r.ret.errors.some(e => e.code === 'EMPTY_TARGETS'));
  }
});

test('目标网络不存在：零写入', async () => {
  const r = await runCase({ lines: [line('1', 'A', 10)], args: { targets: { NOPE: 12 }, maxWidth: 40 } });
  assert.deepStrictEqual(r.calls, []);
  assert.strictEqual(r.ret.ok, false);
  assert.ok(r.ret.errors.some(e => e.code === 'NET_NOT_FOUND' && e.field === 'targets.NOPE'));
});

test('多板未指定目标板：零写入', async () => {
  const pcbs = [{ uuid: 'p1' }, { uuid: 'p2' }];
  const r = await runCase({
    lines: [line('1', 'A', 10)], pcbs, args: { targets: { A: 12 }, maxWidth: 40 },
  });
  assert.deepStrictEqual(r.calls, []);
  assert.deepStrictEqual(r.opened, []);
  assert.strictEqual(r.ret.ok, false);
  assert.ok(r.ret.errors.some(e => e.code === 'MULTI_PCB_UNSPECIFIED'));
});

test('多板按 pcbUuid 指定：只打开目标板并写入', async () => {
  const pcbs = [{ uuid: 'p1' }, { uuid: 'p2' }];
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    pcbs,
    args: { targets: { A: 12 }, maxWidth: 40, pcbUuid: 'p2' },
  });
  assert.deepStrictEqual(r.opened, ['p2']);
  assert.deepStrictEqual(r.calls, [12]);
  assert.strictEqual(r.ret.ok, true);
});

test('多板按 pcbIndex 越界：零写入', async () => {
  const pcbs = [{ uuid: 'p1' }, { uuid: 'p2' }];
  const r = await runCase({
    lines: [line('1', 'A', 10)], pcbs, args: { targets: { A: 12 }, maxWidth: 40, pcbIndex: 5 },
  });
  assert.deepStrictEqual(r.calls, []);
  assert.ok(r.ret.errors.some(e => e.code === 'BOARD_NOT_FOUND'));
});

test('modify 抛错：报告已改对象与未完成项，不伪报成功', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10), line('2', 'A', 9)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => {
      if (id === '1') throw new Error('boom');
      st[id].lineWidth = o.lineWidth;
      return true;
    },
  });
  assert.strictEqual(r.thrown, null);
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.failed, 1);
  assert.strictEqual(r.ret.widened, 1);
  assert.strictEqual(r.ret.undo.length, 1);
  assert.strictEqual(r.ret.undo[0].id, '2');
  assert.ok(r.ret.failedDetail.some(x => x.id === '1' && /boom/.test(x.err)));
  assert.ok(r.ret.notCompleted.some(x => x.id === '1' && x.task === 'modify'));
  assert.strictEqual(r.store['1'].lineWidth, 10);
  assert.strictEqual(r.store['2'].lineWidth, 12);
});

test('modify 返回 false：记失败，不写入 undo', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: () => false,
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.widened, 0);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.strictEqual(r.ret.failed, 1);
  assert.ok(r.ret.failedDetail[0].err.includes('false'));
});

test('modify 返回成功但回读未变宽：不伪报成功', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: () => true,  // 什么都不改
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.widened, 0);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.strictEqual(r.ret.stillNarrow, 1);
  assert.ok(r.ret.notCompleted.some(x => x.task === 'verify'));
});

test('modify 反而把线改窄：shrunk 报出且 ok=false', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => {
      st[id].lineWidth = 5;   // 模拟接口异常：写入值反被改窄
      return true;
    },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.shrunk.length, 1);
  assert.strictEqual(r.ret.shrunk[0].was, 10);
  assert.strictEqual(r.ret.shrunk[0].now, 5);
  assert.ok(r.ret.notCompleted.some(x => x.task === 'shrunk'));
  assert.strictEqual(r.store['1'].lineWidth, 5);
});

test('写入后回读 getAll 抛错：报告回读失败，ok=false', async () => {
  let reads = 0;
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    getAll: (st) => {
      reads++;
      if (reads > 1) throw new Error('readback boom');
      return Object.values(st).map(x => ({ ...x }));
    },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.written, 1);
  assert.ok(r.ret.notCompleted.some(x => x.task === 'verify'));
  assert.ok(/readback boom/.test(r.ret.verifyError || ''));
});

test('就绪状态首次读取抛错：重试后继续，不误改板', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    ready: (() => { let n = 0; return () => { n++; if (n === 1) throw new Error('x'); return 'ready'; }; })(),
  });
  assert.deepStrictEqual(r.calls, [12]);
  assert.strictEqual(r.ret.ok, true);
});

test('V0.1.1 回读 ID 消失（lost）：不伪报成功，undo 为空，记未验证', async () => {
  let n = 0;
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    getAll: (st) => { n++; return n === 1 ? Object.values(st).map(x => ({ ...x })) : []; },
    modify: (id, o, st) => { st[id].lineWidth = o.lineWidth; return true; },
  });
  assert.strictEqual(r.thrown, null);
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.written, 1);      // modify 被接受过
  assert.strictEqual(r.ret.confirmed, 0);
  assert.strictEqual(r.ret.unverified, 1);
  assert.strictEqual(r.ret.undo.length, 0);  // 找不到对象，不进回滚清单
  assert.ok(r.ret.notCompleted.some(x => x.id === '1' && /ID/.test(x.err)));
});

test('V0.1.1 回读网络变成 B（wrongNet）：身份冲突，不确认完成', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => { st[id].lineWidth = o.lineWidth; st[id].net = 'B'; return true; },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.confirmed, 0);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.ok(r.ret.notCompleted.some(x => x.task === 'identity' && /网络不一致/.test(x.err)));
});

test('V0.1.1 回读层不一致（identity）：身份冲突，不确认完成且不撤销', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => { st[id].lineWidth = o.lineWidth; st[id].layer = 2; return true; },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.ok(r.ret.notCompleted.some(x => x.task === 'identity' && /层不一致/.test(x.err)));
});

test('V0.1.1 回读缺 lineWidth（noWidth）：字段不完整，拒绝判成功', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => { st[id].lineWidth = o.lineWidth; delete st[id].lineWidth; return true; },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.confirmed, 0);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.ok(r.ret.notCompleted.some(x => /lineWidth/.test(x.err)));
});

test('V0.1.1 回读出现多个同 ID（拆分）：无法唯一确认，安全停止不猜几何', async () => {
  let n = 0;
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    getAll: (st) => {
      n++;
      if (n === 1) return Object.values(st).map(x => ({ ...x }));
      const o = st['1'];
      return [{ ...o, lineWidth: 12 }, { ...o, lineWidth: 12 }];
    },
    modify: (id, o, st) => { st[id].lineWidth = o.lineWidth; return true; },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.undo.length, 0);
  assert.ok(r.ret.notCompleted.some(x => /同 ID|拆分/.test(x.err)));
});

test('V0.1.1 部分写入（回读 11 < 目标 12）：保留实际变更、原值 10 与回读值 11', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    modify: (id, o, st) => { st[id].lineWidth = 11; return true; },  // 只改到 11
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.completed, false);
  assert.strictEqual(r.ret.attempted, 1);
  assert.strictEqual(r.ret.written, 1);      // 不能算成零写入
  assert.strictEqual(r.ret.changed, 1);
  assert.strictEqual(r.ret.confirmed, 0);
  assert.strictEqual(r.ret.unverified, 1);
  assert.strictEqual(r.ret.undo.length, 1);
  assert.strictEqual(r.ret.undo[0].was, 10);
  assert.strictEqual(r.ret.undo[0].now, 12);
  assert.strictEqual(r.ret.undo[0].readBack, 11);
  assert.strictEqual(r.ret.undo[0].verified, false);
  assert.strictEqual(r.ret.stillNarrow, 1);
  assert.ok(r.ret.notCompleted.some(x => x.id === '1' && x.task === 'verify' && /部分写入/.test(x.err)));
});

test('V0.1.1 返回对象被原地修改：冻结原值后仍准确判定与生成 undo', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    // 初始 getAll 与回读返回同一批对象引用；modify 直接原地改写对象字段
    getAll: (st) => Object.values(st),
    modify: (id, o, st) => { Object.assign(st[id], { lineWidth: o.lineWidth }); return true; },
  });
  assert.strictEqual(r.thrown, null);
  assert.strictEqual(r.ret.ok, true);
  assert.strictEqual(r.ret.completed, true);
  assert.strictEqual(r.ret.written, 1);
  assert.strictEqual(r.ret.undo.length, 1);
  assert.strictEqual(r.ret.undo[0].was, 10);   // 冻结的原值，不受原地改写影响
  assert.strictEqual(r.ret.undo[0].now, 12);
  assert.strictEqual(r.ret.undo[0].readBack, 12);
  assert.strictEqual(r.ret.records[0].was, 10);
});

test('V0.1.1 原地修改且回读未达标：原值仍保留为冻结值', async () => {
  const r = await runCase({
    lines: [line('1', 'A', 10)],
    args: { targets: { A: 12 }, maxWidth: 40 },
    getAll: (st) => Object.values(st),
    modify: (id, o, st) => { Object.assign(st[id], { lineWidth: 11 }); return true; },
  });
  assert.strictEqual(r.ret.ok, false);
  assert.strictEqual(r.ret.undo.length, 1);
  assert.strictEqual(r.ret.undo[0].was, 10);
  assert.strictEqual(r.ret.undo[0].readBack, 11);
});

(async () => {
  let pass = 0, fail = 0;
  for (const [name, fn] of cases) {
    try {
      await fn();
      console.log('PASS ' + name);
      pass++;
    } catch (e) {
      console.log('FAIL ' + name + ' :: ' + (e && e.stack ? e.stack.split('\n')[0] : e));
      fail++;
    }
  }
  console.log(`共 ${pass + fail} 项，通过 ${pass}，失败 ${fail}`);
  process.exit(fail ? 1 : 0);
})();
