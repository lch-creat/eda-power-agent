# case1 实跑记录（二）：在嘉立创 EDA 里改板、被 DRC 打回、再回退

第一轮（`RUN-LOG.md`）只做了「读」：把板子的真实几何从 EDA 会话里取出来，跑三个检查。
这一轮做「写」—— 在活着的工程里真的改铜、真的保存、真的复检、真的回退。

> 为什么必须做这一步：一个只在 EDA 外面读归档、出清单的工具，本质上是场外评审。
> 电源 Agent 的价值在于它能动手，而且能在动手之后说清楚「这刀该不该下」。

## 1. 环境

| 项 | 值 |
|---|---|
| EDA | 嘉立创EDA 专业版 V4.1.123 |
| 会话 | `eef7d904-939c-4e23-8d87-2a6cbfe40f93`（CLI 打开，`origin: cli`，`status: alive`） |
| 工程 | `C:/嘉立创/工程路径/555锂电池呼吸灯(Type-C充电)/555锂电池呼吸灯(Type-C充电).eprj3` |
| 就绪态 | `eda.dmt_Project.getReadyState()` → `ready` |
| 工程副本 | `%USERPROFILE%/.workbuddy/tmp/eprj3-backup-20261214-205121`（9 文件 / 1,645,876 B） |

## 2. 动手前：看板子

在 EDA 窗口内高亮 GND 并定位到断头端点：

```javascript
out.nets.push([n, await eda.pcb_Net.highlightNet(n)]);
out.navigated = await eda.pcb_Document.navigateToCoordinates(a.x, a.y);
```

```json
{"nets":[["GND",true]],"navigated":true,"target":[1604.3,965]}
```

截屏可见：板子 `LIPO BREATHING LED` 在编辑器里，GND 焊盘被框出、画面定位到断头处。

![EDA 会话内的整板视图](eda-live-board.png)

> 上图由 `eda.pcb_Document.zoomToBoardOutline()` 拉回整板（60.7%）后截取，红色为顶层铜、蓝色为底层铜、黄色为丝印。
> 注意：`highlightNet` 在缩小视图下会盖一层半透明高亮，取消高亮后即消失。

## 3. 尝试改板：把 153 段 10 mil 加宽到 12 mil

`act/widen.js`：按 IPC-2221 算出的需宽 11.83 mil 向上取整到 12 mil，只动「线宽 < 目标」的走线。

```javascript
for (const w of wanted) {
  await eda.pcb_PrimitiveLine.modify(w.primitiveId, { lineWidth: target });
  undo.push({ id: w.primitiveId, net: w.net, was: w.lineWidth, now: target });
}
// 不信自己传进去的数：modify 之后重新 getAll 复核画布真值
const after = norm(await eda.pcb_PrimitiveLine.getAll());
```

结果（`0 failed`，改完复核 `stillNarrow: 0`）：

| 网络 | 段数 | 10 → 12 mil |
|---|---|---|
| GND | 79 | ✔ |
| VBUS | 38 | ✔ |
| VBAT | 21 | ✔ |
| B_NEG | 15 | ✔ |
| 合计 | **153** | 与 `ampacity.py` 报的 153 段逐段对上 |

## 4. 复检：DRC 从 2 处变成 60 处

| 阶段 | DRC `totalCount` |
|---|---|
| 改动前 | **2** |
| 加宽后 | **60** |
| 回退后 | **2**（obj id / 坐标 / 间距与改动前完全一致） |

新增 58 条全是 `Track ↔ Track` 的 `Safe Spacing`。**加宽挤掉了走线间距** ——
如果只看载流就提交，这块板会被送进打样，然后在电测/量产里以短路的形式回来。

## 5. 单位陷阱：`minDistance` / `clearance` 不是毫米

先看到 `minDistance: 0.3658, clearance: 0.40157`，而规则表里 Track-Track 只要求 0.102 mm。
两个数差了 3.937 倍，靠抽查两条对上：

| 违规记录 | 记录值 | 规则表真值 | 比值 |
|---|---|---|---|
| SMD Pad ↔ Slot Region | 0.6 | 0.1524 mm | 3.937 |
| Track ↔ Track | 0.40157 | 0.10199878 mm | 3.937 |

**DRC 违规里的距离单位是 0.254 mm（10 mil）**，不是 mm。换算后一切自洽：

| 量 | 值 |
|---|---|
| Track-Track 规则（嘉立创双层工艺能力） | 0.102 mm = **4.02 mil** |
| 12 mil 时实测最紧间距 | 0.0929 mm = **3.66 mil** ✗ |
| 还原 10 mil 时推算间距 | 0.1437 mm = **5.66 mil** ✓ |
| 到规则下限的余量 | **1.64 mil**（一对线合计） |

> 这个坑很贵：把 0.3658 当成 0.37 mm 读，会得出「间距还有 0.37 mm、宽得很」的相反结论。

## 6. 回退：改动必须能撤销

`act/gen_revert.py` 从 undo 清单生成回退脚本（153 条 × 约 90 字符已贴近 Windows
命令行 32 KB 上限，走 `--args` 会 `ENAMETOOLONG` 且没有 JSON 信封）。

```
{"reverted":152,"failed":1,
 "failedDetail":[["c766738033e642f7","GND","Cannot read properties of undefined (reading 'isAsync')"]]}
```

**漏网的 1 段**：EDA 的 `modify` 在走线与图元相交处会原生分割线段，
那条线被拆成 2 段、`primitiveId` 变了，旧 id 失效。按记录的几何反向查回来：

```
matched:2  fixed:[["2886b48669819c38",…,12],["11ca3a943c07419a",…,12]]  remainingWide:0
```

回退后磁盘 + 画布状态：

| 项 | 结果 |
|---|---|
| 全部走线线宽 | 370 段全部 10 mil（原 369 段，多出的 1 段是编辑器把一条线拆成两条） |
| 板级 DRC | 2 处，与改动前 obj id 相同 |
| 三个检查脚本 | `connectivity PASS / ampacity FAIL 153 段 / bounds FAIL 266 mil` —— 与改动前一致 |

磁盘 `.epcb2` 与备份的 sha1 不同（差 12 个分块），但线宽分布与几何等价 ——
**两个字节级哈希不相等不代表板子变了**，要做语义比对（线宽分布 + 连通性复跑）。

## 7. 所以这刀该不该下：不该

| 方案 | ΔT @1 A | 可行性 |
|---|---|---|
| 现状 10 mil / 1 oz | **13.2 °C** | 几何上已到极限 |
| 单向加宽到 11.64 mil | 10.2 °C | 需要 153 段各自只朝空的一侧长，不可能统一 |
| 双向加宽到 12 mil（IPC 需宽） | 9.8 °C | ✗ 58 处 DRC 违规 |
| 铜厚 1 → 2 oz，宽度不变 | **4.2 °C** | ✔ 零几何改动、零 DRC 风险，成本↑ |
| 重布瓶颈路径让出 2 mil 间距 | ≈10 °C | ✔ 工程量最大 |

判据对照：1 oz / 10 mil 在 ΔT=20 °C 下可载 **1.20 A**，本板 1 A 有 **17% 余量**；
13.2 °C 也没到「发烫」的量级（手摸温热的门槛在 20 °C 以上）。

**结论：保持 10 mil。** 153 段「欠宽」是按 10 °C 的理想目标判的，
但不该把它和「不合规」划等号 —— 这块板受 4 mil 间距规则约束，
宽度上限 11.64 mil，离 10 °C 只差 0.19 mil。

## 8. 这一轮得到的产品教训

1. **只按载流加宽的自动修复是危险的**。间距是二阶约束，必须先过 DRC 再落盘。
2. **改板工具必须带 undo，且 undo 要能处理 id 失效**（EDA 会分割线段）。按几何兜底。
3. **DRC 违规的距离单位要实测校准**，文档没写，靠规则表反推。
4. **工具崩了不能报成「板子不合规」**。已修 `verify/report.py`：
   退出码 1 但零输出 → `ERROR` 而非 `FAIL`；并允许直接传案例目录。
5. **「不合规」要有档位**。ΔT=13.2 °C 和 ΔT=35 °C 都报 FAIL，等于没说。
   下一步把 `ampacity.py` 改成 PASS ≤10 / MARGINAL ≤20 / FAIL >20 三档，
   退出码仍由主门限决定，避免与 `expected.txt` 的既有约定冲突。

## 9. 复现

```bash
S=eef7d904-939c-4e23-8d87-2a6cbfe40f93
lceda-pro invoke --session $S --code-file act/drc.js          # 基线 DRC
lceda-pro invoke --session $S --code-file act/widen.js \
  --args '{"targets":{"GND":12,"VBUS":12,"VBAT":12,"B_NEG":12}}'
lceda-pro invoke --session $S --code-file act/drc.js          # 60 处
python act/gen_revert.py && lceda-pro invoke --session $S --code-file act/_revert_gen.js
lceda-pro invoke --session $S --code-file collect/dump_geo_live.js > geo.json
python verify/report.py cases/case1-555-lipo/geo-live.json --json
```

## 10. 勘误（V0.1，2026-12-16 追加；以上原始记录不改）

- 第 7 节「现状 10 mil：几何上已到极限」「单向最多 11.64 mil」「`--oz 2` 是唯一不动几何的解」
  等结论已撤销：11.64 mil 只是统一双向加宽试验的观测，不是几何极限；2 oz 也未被证明是唯一解。
  见 `docs/ERRATA-V0.1.md` 第 3 条。
- 第 8 节第 5 条「下一步把 ampacity.py 改成三档」：V0.1 实际把四档做在 `entity.py`，
  `ampacity.py` 仍是二档（退出码 0/1/2 已统一）。
- 第 9 节命令输出属历史记录：V0.1 起 `report.py` 在 `geo-live.json` 上为
  connectivity PASS / ampacity FAIL（154 段）/ bounds FAIL，退出 1；其中 154 段是
  case.json 四个网络各按 1 A 逐段试载的筛查数，不是真实过载数（153 段对应 `geo.json`）。
- V0.1 的 `act/widen.js` 改为整批预检、失败零写入；第 9 节的旧调用参数
  （未给 maxWidth，默认 40，目标 12 合法）仍适用，但新增 `maxWidth`、多板 `pcbUuid` 等约束，
  完整说明见 `HANDOFF.md` 与 `tests/test_widen.js`。
