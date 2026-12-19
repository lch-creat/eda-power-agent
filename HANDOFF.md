# HANDOFF —— 给接手的 AI / 评审

> 这份文件不依赖任何聊天记录。只看它 + 仓库就能知道项目到哪一步、诺言兑现了什么、哪里还没兑现。
> 最后更新：2026-12-17（V0.3 原理图自动生成开发与自测完成，等待独立验收；代码提交 `234909b`；见 §0.10，未 push）。

## 0. 一句话定位（已冻结，不要再改方向）

> **把网表里抽象的网络，变成板上有长度、有宽度、有电流、有余量的实体，摆在眼前。**

`GND` 三个字母本身没有物理量。这个工具把它变成：一条 591 mil 长、10 mil 宽的铜，
1 A 流过升到 13.2 °C，离 10 °C 准则差 3.2 °C，这一段自己吃掉 29 mV。

在实体化之上回答两件事，缺一不可：
1. **够不够** —— 按 IPC-2221 逐段算温升
2. **改不改得动** —— 在嘉立创工艺约束（间距 / 铜厚）里能不能做出来，必要时直接在 EDA 里改、复检、撤销

**边界**：不做通用 DRC、不做 SPICE / 纹波 / 环路、不做原理图拓扑对错。
不作「一块 555 板的检查器」—— 那是官方练习题，不是作品。作品是这套能力，案例只是验证对象。

## 0.5 V0.1 开发与自测（2026-12-16，等待技术负责人独立验收）

**范围**：只修复旧原型可靠性并补测试；未做 Buck 生成、铜面网格或复杂分流求解；未改外部
`audit_checks.py`、未在真实 EDA 工程写入、未改原始快照/历史运行输出、未 push。

| 项 | 结果 |
|---|---|
| 基线 | `ad9fd31`；外部 `audit_checks.py` 复测 2/11 |
| 结束提交（代码/测试） | `7ed3ac1`（A）、`15a6d25`（B）、`ca35728`（C）、`eb0c5d4`（测试）；文档收尾为之后一个提交 |
| 外部验收 | `python <桌面>/audit_checks.py .` → **11/11 PASS，退出 0** |
| 仓库测试 | `python -m unittest discover -s tests` → **31 项 OK**；`node tests/test_widen.js` → **19/19** |
| 改动文件 | 新增 `verify/verr.py`、`tests/test_v01.py`、`tests/test_widen.js`、`docs/ERRATA-V0.1.md`；修改 `verify/{ampacity,entity,chain,report,connectivity,overlay}.py`、`act/widen.js`、README/SKILL/HANDOFF/LIVE-EDIT-LOG |

### 做了什么

- **A 输入与状态**：四入口统一 `ERROR [Vxx] 字段：原因` + 建议、退出 2（未知网络、有效与未知混合、
  空值、NaN/inf、负电流、非正 `--dt`/`--oz`、缺参/未知参数）；0 A 明示无负载（`entity` 新增 `NO_LOAD` 档）；
  `report.py` 四态 `PASS/FAIL/UNDETERMINED/ERROR`，混合情况保留已知 FAIL 并退出 2；
  `entity.py` 的 MARGINAL 计为超目标（case1 退出 1）；`chain.py` 明确「给定路径试载」，7 条路径 5 条
  MARGINAL、汇总退出 1，只做上限反查时退出 2（反查成功不代表合格）。
- **B 禁止错误连通**：`connectivity.py` 删除无证据的 `gnd_root` 假设；只有 `pourData.complete=true`
  且 `kind=fill`、几何校验通过（≥3 顶点、坐标有效、不出板框、非 abnormal）的填充才可作导通证据；
  仅边框（含 kind 缺省）、异常填充或完整性未知 → `UNDETERMINED` 退出 2；完整且无铜仍断开 → `FAIL` 退出 1；
  异网铜物理接触单列 `SUSPECT_SHORT`（按 RECT/OVAL/ELLIPSE 真实形状，修掉了椭圆焊盘外接矩形误报）。
- **C 防止加宽变缩窄**：`widen.js` 整批预检（非法目标/超 `maxWidth`/网络不存在/多板未指定目标板）
  全部零写入；移除 `Math.min` 截断；只改严格窄于目标的线、已有更宽线不动；modify 抛错/返回 false/
  回读未变宽/反而变窄/回读失败均如实报告 `failedDetail`、`notCompleted`，不伪报成功。
- **D 回归与勘误**：`docs/ERRATA-V0.1.md` 汇总撤销的旧结论（95 mV/路、7.7 倍、48 mV、各 0.5 A、
  11.64 mil 几何极限、2 oz 唯一解、铺铜上下界等）；历史运行输出未改，仅在文档内加勘误段。

### 5 个历史案例回归差异（connectivity，旧 → 新）

| 案例 | 旧基线 | 新 V0.1 | 原因 |
|---|---|---|---|
| case1 geo.json / geo-live.json | PASS 25 网，rc0（含 gnd_root 回退） | **PASS 25 网，rc0（仍 PASS）** | 25 个网络已由显式同网铜连通；不再依赖 GND 假设，结果不变 |
| case2-newpower | FAIL，rc1（$1N6703/BAT/GND 等分裂） | **UNDETERMINED 3 网（$1N6703/BAT/GND），CONNECTED 20，rc2** | 旧 `pourData` 缺失/仅有边框，且仍断开；不再误判为可确认断开，也不能证明连通 |
| case3-zhiwei | FAIL，rc1（含 +3.3V 等） | **UNDETERMINED 22，CONNECTED 9，SUSPECT_SHORT 2 对（$1N3207/$1N3208 ↔ GND），rc2** | 37 条铺铜无完整性字段且仅 border；短路检测按真实几何 |
| case4-mppt | PASS 99 网，rc0 | **UNDETERMINED 12，CONNECTED 87，SUSPECT_SHORT 6 对，rc2** | 38 条铺铜仅 border / 无 `pourData`；焊盘几何重叠（如 U7 相邻脚）告警待人工核 |
| case5-bms | PASS 142 网，rc0 | **UNDETERMINED 12，CONNECTED 130，SUSPECT_SHORT 4 对，rc2** | 117 条铺铜仅 border / 无 `pourData`；Q5/Q8 等焊盘几何重叠告警待人工核 |

注：case1 两份快照的逐段 1 A 试载筛查为 **153 段（geo.json）/ 154 段（geo-live.json）**，
不是真实过载数；`chain.py` 在 case1 上为 7 条给定路径 5 条 MARGINAL，rc1。
未验证项：真实 `act/widen.js` 写板未在本轮执行（沙箱限制，仅 Node 内存模拟与外部 11 项）；
case4/case5 的 `SUSPECT_SHORT` 是几何告警，未对照原工程判断设计意图；铺铜真实载流/网格未建模。

## 0.6 V0.1.1 补修与自测（2026-12-16，等待技术负责人独立复核）

**范围**：只按 11 号补修单处理 A–D 四组 13 项；未改两份外部验收脚本、未改原始样例/历史运行输出、
未操作真实 EDA / 真实 PCB、未 push、未进入 V0.2。

| 项 | 结果 |
|---|---|
| 基线 | `bcd8eb7`（V0.1 收尾） |
| 提交 | `0b475ee`（B 连通性）、`e881610`（C 混合判定 + report）、`b10552b`（D chain）、`92fd85d`（A 加宽）、`7202d5b`（测试）、文档收尾另计 |
| 外部原验收 `audit_checks.py .` | **11/11 PASS，退出 0** |
| 外部边界 `11-extra_checks.py .` | **15/15 PASS（对照 2 + 修复 13），Issues: 0，退出 0** |
| 仓库测试 | `unittest discover -s tests` → **45 项 OK**；`node tests/test_widen.js` → **27/27** |

### 修了什么（对应 11 号单）

- **A `act/widen.js`**：`modify` 前冻结每段原始标量（id / 网络 / 层 / 原宽 / 目标 / 端点）；按「尝试
  `attempted` / 接受 `written` / 实际改变 `changed` / 确认达标 `confirmed` / 无法确认 `unverified`」
  分开记账并输出逐段 `records`；回读逐个核对 ID、网络、层、有效宽度。ID 消失、同 ID 多个（拆分）、
  网络/层不符、缺 `lineWidth` 一律不判成功且不进 `undo`（不凭几何猜、不对错误对象撤销）；部分写入
  （如 10 → 目标 12、回读 11）保留 `undo`（`was=10`、`readBack=11`、`now=12`、`verified=false`）并计入
  `written`。新增「返回对象被原地修改」模拟：冻结后仍判对且原值不丢。
- **B `verify/connectivity.py`**：先读 `pourData.complete` 再决定铺铜是否参与并组（只有 `complete is True`
  且 `kind=fill` 几何可用才并组；显式同网铜已连通不受无关铺铜缺失影响）；候选搜索 `TOL=0.6` 与
  导通证据 `EPS=1e-6` 分离，间隙落在 `(EPS, PRECISION=1e-3]` 记未定；同层走线-走线改用线段距离
  （含跨立相交），同层 X 形可连；走线-焊盘改用中心线到真实形状最短距离（`track_pad_gap`，先
  bbox 初筛），焊盘-过孔用 `pad_point_gap`；不支持形状/带旋转/字段不足的焊盘不参与并组且其网络
  标 `UNDETERMINED`，不误报 PASS。异网短路检测的焊盘 bbox 顺序修正为 `(x0,y0,x1,y1)`。
- **C `verify/ampacity.py` + `verify/report.py`**：先分类（有走线可评估 / 无走线未定），再算可评估
  部分；可评估超限照常打印 `FAIL:` 明细，同时打印未定网络的 `UNDETERMINED [U02]`，整体退出 2
  （已知超限不因未定项丢失）。`report.py --json` 每项结果新增 `known_fail` 布尔、顶层新增
  `known_failures`，命令行在混合时打印「混合结果：已保留已知 FAIL/超限明细…整体退出 2」；
  `summary` 四态口径不变。
- **D `verify/chain.py`**：读 geo 改用 `load_json_file`（损坏 JSON → `ERROR [V01]` 退出 2 无堆栈）；
  起点=终点或路径无任何走线铜段时返回明确原因（`未通过: 起点与终点相同…` → `UNDETERMINED` 退出 2
  无堆栈）；0 A 链路记 `NO_LOAD`，显示「无负载（0 A）：仅列几何，未进行载流核算」，纯 0 A 任务
  退出 0，混合时汇总说明保留「未进行带载核算」；反查口径不变（仍退出 2）。

### 5 个历史案例（connectivity，V0.1 → V0.1.1）

| 案例 | V0.1 | V0.1.1 | 变化说明 |
|---|---|---|---|
| case1 geo.json / geo-live.json | CONNECTED 25 / 未定 0 / 短路对 0，rc0 | 同左 | 无变化 |
| case2-newpower | CONNECTED 20 / 未定 3 / 短路对 0，rc2 | 20 / 3 / **4**，rc2 | 新增 4 对均为同封装相邻焊盘矩形几何重叠（如 U2、U5），是 bbox 顺序修复后不再漏检的 pad-pad 接触 |
| case3-zhiwei | 9 / 22 / 2，rc2 | 9 / 22 / **4**，rc2 | 新增 2 对同源焊盘重叠（U2、U5） |
| case4-mppt | 87 / 12 / 6，rc2 | 87 / 12 / **23**，rc2 | 新增 17 对同源焊盘重叠（U6 等密排脚） |
| case5-bms | 130 / 12 / 4，rc2 | 130 / 12 / **61**，rc2 | 新增 57 对同源焊盘重叠（L2、Q8、U5 等） |

网络级 CONNECTED/UNDETERMINED 与退出码完全未变；`SUSPECT_SHORT` 增多只因旧 `find_short_contacts`
的焊盘 bbox 顺序写反（`(x0,x1,y0,y1)` 当 `(x0,y0,x1,y1)` 用）把大部分 pad–pad 接触在初筛阶段漏掉。
这些告警仍只是「导出几何上焊盘矩形重叠，疑似短路」，未核对原工程封装，不能宣称真实短路。
（历史对照数见 11 号单表；V0.1.1 复跑命令与完整证据见桌面 `12-V0.1.1补修与自测报告.md`。）

## 0.7 V0.2 开发与自测（2026-12-16，等待技术负责人独立复核）

**范围**：按 14 号开工单只开发 Buck 计算与核验模块（首款 TI TPS54302）；未写真实板、未改历史快照、
未改外部验收脚本、未 push、未进入 V0.3；**K01（KiCad 焊盘形状/方向采集）单列待办，未混入本轮计算模块**。

| 项 | 结果 |
|---|---|
| 基线 | `d959489`（V0.1.1 已验收） |
| 提交 | `ba232e8`（芯片库）、`948bef3`（引擎）、`7543300`（示例与 README）、`01be6d2`（测试）；文档收尾为之后一个提交 |
| 外部回归 | `audit_checks.py .` → **11/11 PASS，退出 0**；`11-extra_checks.py .` → **15/15 PASS，Issues: 0，退出 0** |
| 仓库回归 | `unittest discover -s tests` → **97 项 OK**（V0.1/V0.1.1 45 + V0.2 52）；`node tests/test_widen.js` → **27/27** |
| 新增文件 | `design/chips/tps54302.json`、`design/examples/*.json`（4 个）、`design/README.md`、`verify/buck.py`、`tests/test_v02.py` |

### 交付内容

- **参数库与代码分离**：`design/chips/tps54302.json`（schema `voltreach.buck.chip.v1`）逐项记录 TI TPS54302
  SLVSDG6C（MAY 2016 – REVISED MARCH 2026）的 min/typ/max、单位、测试条件、页码；`verify/buck.py` 内**不含**
  任何芯片型号或数值字面量（`tests/test_v02.py` 有守卫测试）。判定只用 MIN/MAX；不编造缺失参数。
- **输入**：设计 JSON 分 `spec / chip / passives / cases / sources` 五段；内部 SI 单位；拒绝负值、零电感、
  非有限数（含文件中的 NaN/Infinity 字面量）、布尔冒充数值、颠倒区间、不合理公差（>0.5 或 <0）、
  越界工况、库型号不一致；错误输出 `ERROR [Bxx] 字段：原因` + 建议，退出 2，`--json` 同时写 ERROR JSON。
- **反馈分压**：标称 + VFB/电阻极限组合；下限余量 = 源端最低 − 要求下限，上限余量 = 允许最高 − 源端最高；
  负余量标出下限/上限/两侧风险并说明“不能靠加宽 PCB 走线解决”；走线预算与源端误差分开记账
  （`剩余 = 下限余量 − spec.trace.drop_v`，只减一次，不重复扣容差）；上限侧不扣压降。
  **VFB 限值只在 VIN = 12 V 条件下有效**：输入范围未覆盖 12–12 V 时数值照算但标 UNDETERMINED，
  摘要明示“参考外推、不作全范围保证”。
- **电感与电流**：工况汇总持续电流、峰值另列（未给不编造）；理想 CCM 的 D/ΔIL/峰值/谷值/RMS；
  包络角点：最大纹波角（VIN 上限、fSW 下限、L 下限）给峰值最大/谷值最低/RMS 最大，
  最小纹波角（VIN 下限、fSW 上限、L 上限）给**谷值最高**（不用最大纹波推最高谷值，低侧限流用它）；
  分别对照饱和电流、额定温升电流、I(LIM_HS) min 4.0 A、I(LIM_LS) min 3.1 A（严格小于才 PASS）；
  零负载 / 谷值 ≤ 0（DCM）/ 输入 ≤ 输出 → NOT_APPLICABLE；峰值最小 < I(SKIP) 典型 0.5 A → 轻载提示未定；
  缺饱和/温升额定 → 对应项未定。未覆盖：展频调制、瞬态、温度降额。
- **电容**：输入耐压 > VINmax（注明未计 ΔVIN/2）、有效容量 vs 手册 >10 µF；输出耐压 > 输出标称、
  有效容量 vs Table 7-2（5 V → 44 µF；表外输出不推定）；缺 `effective_capacitance_f` 时标称已不足 → FAIL，
  否则该项 UNDETERMINED（不虚构降额比例）；BOOT 电容/ΔVIN/纹波电流/ESR/环路未核对。
- **状态**：`PASS`(rc0) / `FAIL`(rc1) / `UNDETERMINED`(rc2) / `ERROR`(rc2)；子项另有 `NOT_APPLICABLE`；
  与 V0.1.1 `report.py` 同口径：FAIL 与未定项混合时整体 `UNDETERMINED`、rc2、`mixed=true`、
  `known_failures` 保留已知 FAIL；只请求某项时按请求范围判定，默认三项全查时整机缺资料不作达标结论。
- **CLI**：`python verify/buck.py DESIGN.json [--json OUT.json] [--quiet]`；单点公式模式
  `python verify/buck.py --point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2`。
  可复用 Python 函数：`feedback_voltage / voltage_budget / ccm_point / inductor_envelope / analyze /
  analyze_file / load_chip_library / format_summary`。

### 验收基准自测（未舍入值比较，误差 < 1e-9 V / 1e-9 A）

| 测试 | 输入 | 实测 |
|---|---|---|
| 工况 | A 0.5 A、B 1.5 A | 单开 0.5 / 1.5 A，同时 2.0 A（省略 cases 时自动生成 A、B、A+B） |
| 反馈 | VIN 12–12 V，VFB 0.581/0.596/0.611 V，73.9 kΩ/10 kΩ 各 ±0.1% | 标称 5.000440 V；4.866011~5.135330 V；下限余量 +16.011 mV，上限余量 +14.670 mV（PASS，rc0） |
| 误差反例 | 两电阻各 ±1% | 4.789568~5.217508 V；下限 −60.432 mV、上限 −67.508 mV；两侧风险（FAIL，rc1） |
| CCM 数学点 | VIN 16 V、Vout 5 V、L 8 µH、fSW 290 kHz、Iout 2 A | D 0.3125；ΔIL 1.481681034 A；峰值 2.740840517 A；谷值 1.259159483 A；RMS 2.045225715 A |
| 异常 | L=0 / 缺电容有效容量 / 空载 / 超推荐输入 | 分别：ERROR [B06] rc2 / UNDETERMINED（保留其它检查）/ NOT_APPLICABLE / FAIL |
| 独立组合 | R_top 48.7 kΩ / R_bottom 10 kΩ 各 ±0.5%，Vout 3.5 V 窗口 3.3–3.7 V，负载 0.8 + 1.2 A | 期望用 `fractions.Fraction` 独立计算，全部吻合（PASS，rc0） |

> 细则与完整字段说明见 `design/README.md`；实际输出、逐条测试清单见桌面 `15-V0.2开发与自测报告.md`。

### K01（独立缺陷，不在 V0.2 范围）

KiCad 焊盘形状/方向采集丢失（`collect/kicad2geo.py` 的 `add_pad` 把 `pad[2]` 当形状实为 smd 类型，形状在
`pad[3]`，角度存 0；case4 440 枚、case5 1344 枚全部为 RECT）。**本轮未改采集器、未动旧快照、未做生产补丁**；
待单独排期：独立修采集器 → 新导出存独立样例 → 复跑敏感性与回归；不阻塞 Buck 计算模块。

## 0.8 V0.2.1 补修与自测（2026-12-16，等待技术负责人独立复核）

范围：只按桌面 `16-V0.2独立验收与补修单.md` 修 A–E 五组工程判定问题，保持 V0.2 公式与模块结构（`feedback_voltage`/`voltage_budget`/`ccm_point`/`inductor_envelope` 未改）；未改外部脚本、未写真实板、未篡改历史快照、未推远端、未进入 V0.3、未处理 K01。

| 项 | 结果 |
|---|---|
| 基线 | `ee6e42c`（V0.2 阶段完成） |
| 本轮提交 | `6504347`（芯片库+引擎+示例+测试）、`382f982`（design/README）、本文件收尾提交 |
| 外部 16 验收 | `16-buck-checks.py .` → **Review: 0**（原 Review: 5）；100 组分压 / 100 组 CCM 仍 OK（最大差 4.44e-16） |
| 外部回归 | `audit_checks.py .` **11/11 PASS**；`11-extra_checks.py .` **15/15，Issues: 0** |
| 仓库回归 | `unittest discover -s tests` → **128 项 OK**（原 97 + 新 31；`-W error::ResourceWarning` 下无告警）；`node tests/test_widen.js` → **27/27** |
| 四示例 rc | ccm_point 0 / feedback_12v 0 / feedback_tol1pct 1 / reference 2（reference 为混合 UNDETERMINED：含参考建议 FAIL 项，非器件额定超限） |
| 改动文件 | `verify/buck.py`、`design/chips/tps54302.json`、`design/examples/tps54302_5v_reference.json`、`design/README.md`、`tests/test_v02.py`、新增 `tests/test_v02_1.py`、`HANDOFF.md` |

### 修了什么（对应 16 单 A–E）

- **A 持续电流与保护阈值分开**：库新增 `parameters.iout_continuous_a` = 3.0 A（来源 6.1 Overview p.8、1 Features p.1、7.2.2 Table 7-1 p.14，含适用说明与 4 条 notes）；`_check_operating` 按单工况持续负载之和核对，必须**严格小于** 3 A（2.99 PASS，3.00 / 3.01 FAIL），超限项记录 `case_id/value_a/limit_a/margin_a`；缺额定值 UNDETERMINED 并记 `chip.parameters.iout_continuous_a.value`，不默认合格；互斥工况不相加；低于额定不代表温升/热设计通过；纯数学函数 `ccm_point`/`inductor_envelope` 允许超额定试算。
- **B 电容工作电压用正确节点**：输出电容在反馈条件覆盖时用可证实源端最高电压 `feedback_source_max` = 5.135330 V，不扣负载走线压降（5.10 V 耐压 FAIL，5.20 V PASS）；只有标称时仅 `nominal_screening`（5.05 V → UNDETERMINED；5.0 V → 已知耐压不足 FAIL）。输入电容：给 `vin_peak_v` 直接采用（不叠加）；给 `delta_vin_pp_v` 用 `vin_max + ΔVIN/2`；两者皆无只做直流 `vin_max` 初筛（12.1 V 耐压 → UNDETERMINED 注明峰值未验证；12.0 V → 已知欠压额定 FAIL）。新增字段校验 `delta_vin_pp_v`(B05/B03)、`vin_peak_v`(B07)、`dielectric`(B02)。
- **C 推荐值与硬性超限分开**：输入去耦建议改为 `comparator:"gt"`、`requires_ceramic:true`（严格大于 10 µF，10 µF 不满足）；按 `dielectric` 分陶瓷/其他/未确认，只统计已确认陶瓷的有效容量，未确认介质 → UNDETERMINED；非陶瓷不满足建议标 `reference_recommendation` FAIL 并写明不等同器件额定超限/电路失效。Table 7-2 输出容量对照标 `limit_kind:"reference_recommendation"`、`screening.strategy:"effective_capacitance_vs_table_7_2"`（43.9 µF FAIL，44 µF PASS），器件耐压项标 `limit_kind:"device_rating"`；顶层新增 `recommendation_failures` 单列，摘要单独提示。
- **D 模块内保留混合状态**：新增 `_verdict(statuses)→(status, mixed)`，各 check 带 `mixed`；`analyze` 用 `_leaf_verdict_statuses` 按最底层必需子项汇总 `_overall`。12 V 输入 + 10 V 耐压电容 + 缺输出有效容量 → 电容模块与整体 `UNDETERMINED`、rc2、mixed=true、`known_failures` 保留 `checks.capacitors.items[0]:input_voltage_rating`；纯 FAIL 仍 rc1；未给走线预算的 `trace_budget` 标 `participates_in_verdict:false`，仅请求 feedback 时未请求项不计入。
- **E 外推不写入确定失败项**：`_check_feedback` 区分 `covered`（完全覆盖）/`intersects`（与 12 V 相交）/`extrapolated_only`（完全不相交）。15–16 V ±1% 全部负余量项改 `UNDETERMINED`、`evidence:"extrapolation_only"`，保留数值与 `risk_note`“外推风险提示…不记作已证实失败”，`known_failures` 为空、整体 rc2 mixed=false；10–16 V（含 12 V）时交集内负余量仍 FAIL（`evidence:"guaranteed_vfb_test_condition"`），覆盖项未定，其余未覆盖单列，整体 mixed UNDETERMINED rc2；12–12 V ±1% 仍 FAIL rc1。`risk` 增 `negative_margin_present/evidence_confirmed/extrapolated_only` 与 `vfb_condition_evidence`。

### 测试与口径变更

- `tests/test_v02_1.py` 新增 31 项：A–E 各语义边界 + `Random(20261216)` 12 组随机额定电流、`Random(5432)` 10 组随机分压输出耐压、`Random(777)` 10 组随机输入纹波耐压的变参数核对（期望按公式/库值实时计算，不硬编码验收答案）；芯片库 8 种变异校验 B09。
- `tests/test_v02.py` 原 52 项保留并修正 8 处旧边界预期（均按 16 单口径，逐项记于桌面 17 号报告 §4）：电容用例补陶瓷介质与有效容量、输出耐压未覆盖改 UNDETERMINED、reference 示例改 mixed UNDETERMINED + `recommendation_failures`、超推荐范围用例改用仅电感检查验证 operating FAIL。
- 消除测试 `ResourceWarning`：全部改 `with open` / `Path.read_text`。
- 兼容性：schema 版本未变（`voltreach.buck.*.v1`）；旧输入 JSON 不写新可选字段仍可运行，按缺数据原因降级为未定/初筛，不默认合格。引擎仍不含芯片型号/数值字面量（守卫测试通过）。

> 逐项旧/新行为、依据页与改动清单见桌面 `17-V0.2.1补修与自测报告.md`。

### K01（未处理）

仍单列待办；本轮未改 `collect/kicad2geo.py`、未动旧快照。

## 0.9 V0.2.2 定向补修与自测（2026-12-16，等待技术负责人独立复核）

范围：只按桌面 `18-V0.2.1独立验收与补修单.md` 修 A–D 四组问题；未扩大算法/芯片型号，未改外部脚本、未写真实板、未推远端、未进入 V0.3、未处理 K01。基线 `97d1cbb`。

| 项 | 结果 |
|---|---|
| 本轮提交 | `df35a4e`（引擎 + 芯片库 + 测试）、`352fe41`（design/README）、本文件收尾提交 |
| 外部 18 验收 | `18-check.py .` → **Review: 0**（原 Review: 5） |
| 外部 16 回归 | `16-buck-checks.py .` → **Review: 0**；100 组分压 / 100 组 CCM 仍 OK |
| 外部 V0.1 回归 | `audit_checks.py .` **11/11**；`11-extra_checks.py .` **15/15，Issues: 0** |
| 仓库回归 | `unittest discover -s tests` → **135 项 OK**（原 128 + 新 7；`-W error::ResourceWarning` 无告警）；`node tests/test_widen.js` → **27/27** |
| 四示例 rc | ccm_point 0 / feedback_12v 0 / feedback_tol1pct 1 / reference 2 |

### 修了什么（对应 18 单 A–D）

- **A 输入峰值 vs 芯片绝对最大（31 V 漏判，阻断）**：`_check_operating` 新增独立子项 `input_voltage_peak`，复用 `_input_max_voltage` 峰值来源（显式 `vin_peak_v` 优先，其次 `VINmax + ΔVIN/2`），适用于所有检查组合（含未请求电容）。超过绝对最大额定 30 V（5.1 p.4）→ FAIL，`severity:"hard_failure"`，写明峰值/来源/限值与“可能永久损坏”，写入 `known_failures`（不被未定项抹去）；峰值在推荐上限 28 V 与绝对最大 30 V 之间 → FAIL（`severity:"recommended_exceeded"`，未超绝对最大但不保证正常工作）；未给峰值/纹波 → 子项 UNDETERMINED 且 `participates_in_verdict:false`，仅说明直流筛查范围，不凭空制造瞬态值。直流推荐范围 `input_voltage_range` 与绝对最大额定分开记录。
- **B 3.00 A 是额定边界（纠正 V0.2.1 解释）**：额定连续输出电流改按 **≤ 额定值** 判定：2.99 A 余 0.01 A PASS；3.00 A 余 0 PASS 并提示“已达额定上限，零余量，热设计待验证”（不标为超出芯片能力）；3.01 A FAIL。`continuous_output_current_limit.comparator` 改为 `less_or_equal`；芯片库 `iout_continuous_a.notes`、`design/README.md`、边界测试与随机比较规则同步更新；高侧峰值/低侧谷值限流判据未改。
- **C 部分覆盖保留已知输出耐压风险**：`_feedback_output_bounds` 增加 `intersects_guarantee_range` 与 `point_max_v`。输入范围包含 12 V 但未完全覆盖（如 9–16 V）：按 12 V 点最坏组合源端上界 5.135330 V 核对；耐压 ≤ 该上界 → `output_voltage_rating` FAIL（注明“最坏组合风险，不代表实物必然出现此电压”，不扣走线压降），另加 `output_voltage_rating_coverage` UNDETERMINED 表示其余范围未定 → 模块/整体混合 UNDETERMINED、rc2、mixed=true、`known_failures` 含 `output_voltage_rating`；耐压 > 该上界 → 只标 UNDETERMINED（局部点通过不等于全范围保证）。完全不含 12 V（15–16 V）仍仅参考外推、无已知失败；缺分压数据仍标称初筛。
- **D 介质识别否定/冲突**：`_classify_dielectric` 改规范化词元匹配（不再子串命中）：`non-ceramic` / `nonceramic` / `not ceramic` / `non ceramic` / `ceramic-free` / `ceramic free` / `without ceramic` 归为非陶瓷且不作为陶瓷正例；`unknown`/`unspecified`/`unconfirmed`/`n/a`、陶瓷与非陶瓷冲突（`X7R/electrolytic`、`ceramic or electrolytic`、`X7R (non-ceramic)`）、否定非陶瓷（`not electrolytic`）→ None（未定）；保留 X7R/MLCC/陶瓷正例与电解/钽/薄膜负例；陶瓷去耦 >10 µF 仍属参考建议，不混同额定超限。

### 测试变更

- `tests/test_v02_1.py` 由 31 项增至 38 项：新增 `TestInputPeakVsAbsoluteMax`（5 项：显式 31 V 硬性失败且仅查反馈、纹波推算 30.2 V、显式峰值优先、29 V 推荐超限、未给峰值不制造且不参与判定）与 `TestDielectricClassification`（2 项：词表正/负/否定/冲突/unknown + 集成语义）；更新 3 处旧预期：3.00 A 由 FAIL 改 PASS 零余量边界（`test_boundary_3p00_pass_zero_margin`）、9–16 V 5.05 V 输出耐压由纯未定改“12 V 点风险 FAIL + coverage 未定 → 混合 rc2”、芯片库 notes 断言由“严格小于”改“不超过/零余量”；随机连续电流比较改 `≤`。
- `tests/test_v02.py` 52 项未改。

> 逐项旧/新预期、依据页与四组验证详见桌面 `19-V0.2.2补修与自测报告.md`。

### K01（未处理）

仍单列待办；本轮未改 `collect/kicad2geo.py`、未动旧快照。

## 0.10 V0.3 原理图自动生成开发与自测（2026-12-17，等待技术负责人独立验收）

> 本地提交 `234909b`（代码 + 测试）；本文档随后单独提交。不改动 V0.2.2 计算引擎判定口径，
> 不 push、不进 V0.4、不做 PCB、不操作既有用户工程 `555锂电池呼吸灯(Type-C充电)`、不上传云端。

### 做了什么

- 新增 `verify/{sch_spec,sch_plan,sch_compare,sch_gen}.py` 与 `verify/sch_js/{write_page,capture_page,project_state,create_project}.js`。
- 结构化数据驱动：请求文本 → 规格 → V0.2.2 计算闸门 → 确定性布局/折线 → 官方 Source API 放置器件、
  `getGeometry` 回读实际引脚坐标后连线、保存前采集、`save()`、重开采集、网表比较/属性/ERC。
  核心流程不使用图片识别/视觉模型；PNG 仅用于展示与人工美观复核。
- 受控拓扑：11 器件 / 26 脚 / 6 网络 / U1.5 EN 有意悬空（NoConnect + 文字）；16 条网络折线
  完整覆盖 46 段导线（`wire_trails`，网络名落在直段，减少逐段标签）。
- **会话管理三种模式**（`--run-mode`）：
  - `acceptance`（默认）：保存 → 关闭本程序自建会话 → 重开 → 采集复验；`--keep-open` 保持重开窗口。
  - `visible`：复用/新建可见会话，同一会话保存后经 `waitForPersistReady` + `waitForAllDocsConsistent`
    读取并保持窗口打开（调试/查看用；验收仍以 `acceptance`/`background` 重开为准）。
  - `background`：`open --headless true` 隐藏窗口运行，保存后关闭重开复验并关闭。
- **归属管理**（`.tmp/v03_session_registry.json`，`SessionRegistry`）：仅登记为本程序（owner=`voltreach-v0.3`）
  的会话允许自动关闭；外部会话只借用不关闭；`acceptance` 遇外部存活会话拒绝（退出 8），
  `background` 遇非 headless 会话拒绝；写入前核对工程 UUID 与空页，非空页拒绝覆盖。
- 变更用例：`extract --r-top-tol 0.002` → R1 `73.9kΩ ±0.2%`，草稿生成回读一致；31 V 峰值
  → BLOCK（退出 3、零 EDA 调用、零写入）；反例：FB/SW 互换、C2 单端断开、VIN/VOUT 误合并均检出，
  仅改网络名正例通过。

### 实测结果（均在本机嘉立创 EDA 4.1.123 + 官方 CLI 下）

| 项 | 结果 |
|---|---|
| `acceptance`（默认，新空隔离工程） | 总体 PASS：11 器件、16 折线/46 段、2 文字、1 NC；Protel2/JLCEDA 6 网络分组一致；属性/几何 PASS；ERC 0 条；`verification_basis=reopen`；会话自动关闭 |
| `acceptance --keep-open` | 总体 PASS；重开会话 `kept_open=true` 保持打开供查看 |
| `background` | 总体 PASS；写/重开会话均 `headless=true`，复验后自动关闭 |
| `visible` | 总体 PASS（`same_session_after_save`）；窗口保持打开；再次写入非空页被 `not_empty` 拒绝且不影响已有内容 |
| 外部会话保护 | 外部可见会话存在时：`acceptance` 拒绝（退出 8）、`background` 拒绝（退出 8），会话保持 alive；`visible` 借用完成写入且 `owned_by_tool=false`、`closed_by_us=false`、未登记、未关闭 |
| 历史回归 | `unittest discover` 161 项 OK（含新增 `tests/test_v03.py` 26 项）；`node tests/test_widen.js` 27/27；桌面 4 个外部脚本退出 0（待检查 0 / Issues 0） |

本机保留了一个由本程序创建且登记为 owned 的 `kept_open` 验收窗口（工程
`VoltReach V0.3 TPS54302 验收模式自测`）供查看；其它自建测试会话均已按归属关闭。

### 已知限制 / 剩余事项

- 仅 TPS54302 12 V→5 V 双负载受控拓扑；只允许写入新建隔离空工程。
- 无源器件为数学输入，属性「参数待选型」，非可生产 BOM；EN 悬空按手册允许条件处理。
- `visible` 模式为调试/展示口径；最终验收请用 `acceptance`（或 `background`）。
- 生成过程测试用的隔离工程位于 `C:/嘉立创/工程路径/VoltReach V0.3 ...`，均为本任务新建，不涉及既有用户工程。

## 0.11 V0.3.1 补修与自测（2026-12-17，等待技术负责人独立复核）

> 依据桌面 `23-V0.3独立复核与V0.3.1补修单.md`。代码提交 `be9c7fb`、测试提交 `7f3b080`。
> 不 push、不改外部验收脚本、不改 22 号报告与旧证据、不动 K01、不进入 PCB/V0.4、不操作既有用户工程。

### 三项修复

1. **会话归属保护**
   - 新增 `_session_choice_error(mode, sess, registry)`：显式 `--session` 与自动选择共用同一写前校验。
     `acceptance` 仅 owned；`background` 仅 owned 且 `headless=true`；`visible` 仅可见（可借用外部可见，
     `ownership_note` 明确「将写入目标隔离工程；不登记、不关闭」）；未知模式拒绝。
   - `acquire_session`：指定 ID 不在存活/工程不符/归属或模式不匹配均直接拒绝；自动选择遇外部会话或
     模式不匹配同样拒绝（`visible` 遇仅存隐藏会话也拒绝，不另开第二窗口）；合格才探测状态并返回。
   - 记录 `opened_this_run` 区分「本轮新建」与「历史登记复用」；`cmd_generate` 仅对本轮新建且 owned
     的会话允许关闭/异常清理；`acceptance`/`background` 复用历史 `kept_open` 窗口在写前直接拒绝（退出 8，
     零写入/零保存/零关闭）；异常清理记录 `opened_this_run` 与 `closed_by_us=false` 原因。
   - `23-session-check.py` 6 行全 OK（退出 0）；`tests/test_v03.py` 新增主流程模拟计数测试：外部会话
     显式/自动拒绝、模式不匹配、错误工程、`kept_open` 复用写前拒绝、复用历史窗口异常不关闭、
     本轮新建异常可清理，拒绝时写入/保存/关闭调用均为 0。
2. **原理图专业排版**：C2 改为竖放（270°，标注在右不压线），BOOT–C2–SW 短支路保留；R1/R2 值文本
   不再被竖线穿过、FB 标签离开结点、J1 文字离开地线；J2/J3 分别标注「J2 负载 A 0.5 A」「J3 负载 B 1.5 A」
   （由 spec 负载生成）；共 46 导线段 / 17 条网络折线 / 3 处预期交叉，21 号引脚集合与 6 网络不变。
3. **输出误差口径**：统一为 **5 V ±3%（4.85–5.15 V）**，与 `spec.json`/`sch_spec.py` 一致；分压与基准
   极限 4.866011–5.135330 V 在 ±3% 内、超出 ±2% 的 4.90–5.10 V；`SKILL.md` 已改 ±3%，22 号报告末段
   「±2%」笔误在 24 号报告勘误，22 号原始记录不改。无源器件仍为「参数待选型」，不称可生产 BOM。

### 实测与回归

- 新隔离工程 `VoltReach V0.3.1 排版定稿可见自测`：`visible` PASS（`same_session_after_save`，ERC 0，
  窗口保持打开，输出 `schematic_full.png` 与局部图见桌面 `V0.3.1-证据/`）。
- 新隔离工程 `VoltReach V0.3.1 排版定稿验收自测`：`acceptance` PASS（`verification_basis=reopen`，
  写会话/重开会话均由本程序保存后关闭，ERC 0，属性/几何/网表比较全 PASS）。
- 回归：`unittest discover` 172 项 OK；`node tests/test_widen.js` 27/27；桌面 `18-check.py`、
  `16-buck-checks.py`、`audit_checks.py`、`11-extra_checks.py`、`23-session-check.py` 均退出 0。
- 环境说明：进入本轮时 EDA 客户端已断开（旧展示窗口 `f0156f99` 不在存活列表）；重启客户端后恢复，
  客户端曾出现 GPU 子进程崩溃，清理残留进程并以后台任务方式重启后正常。本轮新建的定稿可见窗口
  `0172bebd…` 保持打开；中间版面测试窗口 `056c41c8…` 已按 owned 归属关闭。

### 已知限制

- 同上：仅 TPS54302 受控拓扑；无源器件参数待选型；不构成可生产 BOM；不做 PCB、不进 V0.4。
- 错误/拒绝场景的零写入计数来自主流程模拟（替身 CLI），真实 EDA 实测覆盖 visible 连续保存与
  acceptance 保存关闭重开复验，未对外部真实窗口试写。

## 1. 在哪里

| 项 | 值 |
|---|---|
| 项目根 | `../eda-power-agent` |
| 赛事目录 | `../contest\报名立项文案.md`（v3，**内容已落后于实现**，见 §6） |
| GitHub | https://github.com/lch-creat/eda-power-agent （MIT） |
| 本地 / 远程 | **44 个提交，34 个未推**（`origin/main` 停在 `7a1969a`；含 V0.1.1 全部提交、V0.2 的 `ba232e8`/`948bef3`/`7543300`/`01be6d2`/`ee6e42c`、V0.2.1 的 `6504347`/`382f982`/`97d1cbb`、V0.2.2 的 `df35a4e`/`352fe41` 与本文件收尾提交） |
| 比赛 | 嘉立创 EDA AI 生态热身赛 · AI Agent 赛道 |
| 周期 | 2026-12-03 ~ 2027-02-12 |
| 依赖 | Python 3.8+ 无第三方库；改板路径需 嘉立创EDA 专业版 ≥ 4.1.123 + `lceda-pro` CLI |

## 2. 到哪一步了

### 已完成并实测

| 能力 | 证据 |
|---|---|
| 采集三条路线：`.epro` 离线解析 / KiCad `.kicad_pcb` / EDA 会话实时取数 | `collect/`，五案例来源各异 |
| 三项检查：连通性、载流、几何合规（越界 / 断头）+ 分支级路径审计 | `verify/`，`expected.txt` 逐行比对 |
| **实体化**：每个网络 → 段级实体表 + 板上按档位着色 + 每段可悬停查 + 吃压降最多的 8 段可点定位 | `verify/entity.py`、`verify/overlay.py --entity`、`cases/case1-555-lipo/entity.html` |
| **写路径**：在 EDA 里真实改板 → DRC 复检 → 可完整回退 | `act/`，`cases/case1-555-lipo/LIVE-EDIT-LOG.md` |
| 五块板跑通 | case1/2 自有、case3 盲跑陌生板、case4/5 两块开源板换格式换工具链 |
| Buck 计算与核验（V0.2 + V0.2.1/0.2.2 补修） | `verify/buck.py` + `design/chips/tps54302.json`：反馈分压/走线预算/CCM 包络/电容核对；额定持续电流（≤ 额定边界）、输入峰值绝对最大、工作电压节点/部分覆盖、推荐值与额定分离、混合状态、外推证据等级、介质词表（见 §0.7/§0.8/§0.9） |
| 踩坑记录 21 条（含复现代价） | `docs/pitfalls.md` |

### 关键实测数字（都可复现）

- case1（555 锂电，1 A）：**153 段（geo.json）/ 154 段（geo-live.json）** 按 case.json 四网各 1 A
  逐段试载时线宽不足（需 11.83 mil，现有 10 mil → ΔT=13.2 °C，档位 **MARGINAL**）。
  **这是逐段试载筛查数，不是真实过载数，不能当修改清单。**
- 加宽试验：把 153 段统一改到 12 mil → DRC 从 **2 处变 60 处**（新增 58 条 Track↔Track 间距）；
  回退后 DRC 精确回到 2 处（Track-Track 规则 4.02 mil，10 mil 时间距 5.66 mil）。
  旧版由此推出的「单向最多 11.64 mil / 13.2 °C 是几何极限 / 2 oz 是唯一解」**均已撤销**；
  只保留「统一加到 12 mil 这个方案不可行」这一实测事实。
- case2（多路输出，1 A）：**四路里 1 路 MARGINAL（10 mil → 13.2 °C）、3 路 OK（2.9~4.2 °C）**
  → 证明不是"全红报警器"。
- 三层口径（**最容易犯的错**）：**电流走「段」，不走「网络」**。
  段→温升/该段压降可算；路径→串联相加才是压降（`chain.py`，且属给定路径试载）；网络→只是索引，**不能相加**。
  case1 的 GND 全网 80 段相加 370 mV 无物理意义；两条选定路径按 1 A 试载约 81 / 95 mV，
  共享约 1558 mil 铜段，**不能据此推真实分流或总压降**（旧版「并联 48 mV / 各 0.5 A / 高估 7.7 倍」已撤销）。

### 还没做（诚实清单）

| # | 缺口 | 说明 |
|---|---|---|
| 1 | **铺铜载流不核算** | 最大缺口。case4（20 A）/case5（100 A）电流基本在铺铜里，`chain.py` 只能拒绝。这是已知边界，不是 bug |
| 2 | 过孔载流、`bounds.py` 断头判定不认铺铜 | 已知 |
| 3 | case3/4/5 无 `case.json`（电流清单）与 `expected.txt` | 只有 `geo.json` + `RUN-LOG.md`；案例完备度不齐 |
| 4 | 实体图只做了 case1/case2 | case3/4/5 未出图（case4 的图应是"我看不见铺铜里的大电流"的边界证据） |
| 5 | 异常处理证据 | 公告点名要"遇到不支持的情况如何处理"；V0.1 已补输入校验/证据不足/预检拒绝的自动化测试，但面向评审的现场复现证据仍待整理 |
| 6 | 视频 | 无 |
| 7 | 报名/中期文案 v3 与实现脱节 | 见 §6 |
| 8 | 档位口径 | `entity.py` 四档（OK/MARGINAL/FAIL/NO_CURRENT/NO_LOAD）；`chain.py` 三档（PASS/MARGINAL/FAIL）+ 反查；`ampacity.py` 仍为二档（PASS/FAIL，退出码 0/1/2 已统一） |

## 3. 文件地图（V0.1 后）

```
README.md              项目说明（开头第一句就是定位；含 V0.1 勘误提示）
SKILL.md               给大模型的判断规则（作品核心之一：判断而不是转述脚本）
HANDOFF.md             本文件
LICENSE                MIT
docs/pitfalls.md       21 条一手踩坑
docs/ERRATA-V0.1.md    V0.1 勘误汇总（撤销的旧结论与依据）
tests/test_v01.py      V0.1.1 仓库回归（unittest，45 项：A 输入/状态、B 连通性反例、C 混合结果、
                       D 历史口径与 chain 校验、V0.1.1 B/C/D 新增边界）
tests/test_widen.js    Node 内存模拟 EDA 写操作（27 项，含 lost/wrongNet/noWidth/partial/拆分/原地修改）
tests/test_v02.py      V0.2 Buck 计算引擎回归（unittest，52 项：纯函数、设计流程、状态组合、输入校验、CLI）
tests/test_v02_1.py    V0.2.1/V0.2.2 补修回归（unittest，38 项：额定持续电流 ≤ 边界、输入峰值绝对最大、电容节点/推荐值/部分覆盖、介质词表、混合状态、外推证据、随机变参数）

design/                V0.2 芯片参数库与示例（与 verify/buck.py 计算代码分离）
  chips/tps54302.json  TI TPS54302 参数库（SLVSDG6C；min/typ/max、页码、测试条件、应用推荐与推荐表）
  examples/            tps54302_5v_{feedback_12v,feedback_tol1pct,reference,ccm_point}.json（数学测试输入）
  README.md            Buck 引擎中文说明：schema、公式、状态/错误码、示例与未覆盖项

collect/               采集（三条路线）
  eproj2geo.py           .epro / 工程备份 zip → geo.json（纯 Python）
  kicad2geo.py           .kicad_pcb → geo.json（mm→mil、y 翻转、多层、zone 回退）
  dump_geo_live.js       在活着的 EDA 会话里取真实几何
  dump_geo.js            旧版（保留）

verify/                测量
  report.py              总入口（四态 PASS/FAIL/UNDETERMINED/ERROR；输入统一校验；支持案例目录）
  connectivity.py        并查集判连通（同网铜；pourData.complete/kind=fill 口径；SUSPECT_SHORT）
  ampacity.py            IPC-2221 逐段温升（--dt / --oz / --inner；0 A 明示无负载）
  bounds.py              越界 / 断头（判定阈值 0.6 mil）
  chain.py               按引脚走给定路径试载（PASS/MARGINAL/FAIL；反查只报上限、退出 2）
  netlist.py             Protel 网表 → 引脚归属
  geom.py                几何工具
  verr.py                统一错误（ERROR [Vxx] 字段+原因）与 UNDETERMINED 输出
  entity.py              网络 → 段级实体档案（OK / MARGINAL / FAIL / NO_CURRENT / NO_LOAD）
  overlay.py             几何图 / 实体图（--entity 着色、悬停、最差 8 段定位）
  buck.py                V0.2 Buck 计算与核验（反馈分压/走线预算/CCM 包络/电容核对；CLI + 可复用函数）

act/                   写路径（在 EDA 里改板）
  drc.js                 取 DRC 基线（checkDetailed().totalCount）
  widen.js               整批预检后按目标线宽改板（拒绝超限/缩窄；回传 undo 与失败项）
  gen_revert.py          从 undo 清单生成回退脚本

cases/                 五个案例（详见各目录 RUN-LOG / expected）
  case1-555-lipo        真实板，1 A；含 geo.json + geo-live.json + case.json + chain.json
                        + expected.txt + entity.html/json + LIVE-EDIT-LOG.md + eda-live-board.png
  case2-newpower        DC-DC 多路输出；含 case.json + chain.json + expected.txt
  case3-zhiwei          志伟电源「电源模块」盲跑；只含 geo.json + RUN-LOG.md + overlay.html
  case4-mppt            LibreSolar MPPT 2420 HC（开源，KiCad 5，20 A）；geo.json + RUN-LOG.md
  case5-bms             LibreSolar BMS C1（开源，KiCad 9，100 A）；geo.json + README.md
```

## 4. 怎么独立验证（不用问人）

```bash
cd eda-power-agent

# 0. V0.2.2 验收（Buck 计算与核验；不连 EDA、不调模型）
python verify/buck.py design/examples/tps54302_5v_feedback_12v.json      # PASS, rc0：5.000440 V；4.866011~5.135330 V；下限余量 +16.011 mV
python verify/buck.py design/examples/tps54302_5v_feedback_tol1pct.json  # FAIL, rc1：4.789568~5.217508 V，两侧余量 −60.432 / −67.508 mV
python verify/buck.py design/examples/tps54302_5v_reference.json         # UNDETERMINED, rc2（混合）：反馈 9–16V 部分覆盖 VFB、A 单开 DCM、电容缺有效容量/介质，含参考建议 FAIL 项
python verify/buck.py design/examples/tps54302_5v_ccm_point.json         # PASS, rc0：ΔIL 1.481681 / 峰值 2.740841 / 谷值 1.259159 A
python verify/buck.py --point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2   # 单点公式模式
python "%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/18-check.py" .
#   预期: Review: 0，退出 0
python "%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/16-buck-checks.py" .
#   预期: Review: 0，退出 0；100 组分压 / 100 组 CCM 仍 OK
python -m unittest tests.test_v02 tests.test_v02_1                       # 52 + 38 项 OK

# 0b. V0.1.1 验收（不连 EDA、不写工程）
python "%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/audit_checks.py" .
#   预期: 11 项全 PASS，退出 0
python "%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/11-extra_checks.py" .
#   预期: 15 项全 PASS，Issues: 0，退出 0
python -m unittest discover -s tests -v          # 135 项 OK（V0.1/V0.1.1 45 + V0.2 52 + V0.2.1/0.2.2 38）
node tests/test_widen.js                         # 27 项通过

# A. 核心结论：三项检查（case1，1 A 锂电，四网各 1 A 试载）
python verify/report.py cases/case1-555-lipo/geo-live.json
#   预期: connectivity PASS / ampacity FAIL(154 段, 13.2°C) / bounds FAIL；退出 1
#   geo.json 为 ampacity FAIL(153 段)；153/154 是试载筛查数，不是真实过载数

# B. 实体化：段级表 + 图（entity 在 case1 上 MARGINAL 计超目标，退出 1）
python verify/entity.py cases/case1-555-lipo/geo-live.json --json "$TEMP/e.json"
python verify/overlay.py cases/case1-555-lipo/geo-live.json -o "$TEMP/e.html" --entity "$TEMP/e.json"
#   用浏览器打开 e.html：悬停任意铜段出卡；点「吃压降最多的 8 段」定位

# C. 多案例分辨力 / 给定路径试载
python verify/chain.py cases/case1-555-lipo/geo.json --chain cases/case1-555-lipo/chain.json
#   预期: 7 条中 5 条 MARGINAL，退出 1；不代表真实 GND 分流
python verify/connectivity.py cases/case2-newpower/geo.json
#   预期: UNDETERMINED 3 网（pourData 缺失/仅边框），退出 2；不判 PASS

# D. 只在有 EDA 时：写路径（会真的改工程，务必先备份工程目录！）
lceda-pro open --path "<工程>.eprj3"          # 记下 sessionId
lceda-pro invoke --session <id> --code-file act/drc.js
lceda-pro invoke --session <id> --code-file act/widen.js \
   --args '{"targets":{"GND":12,"VBUS":12,"VBAT":12,"B_NEG":12},"maxWidth":40}'
#   多块 PCB 时必须再给 "pcbUuid" 或 "pcbIndex"，否则整批拒绝、零写入
lceda-pro invoke --session <id> --code-file act/drc.js
python act/gen_revert.py && lceda-pro invoke --session <id> --code-file act/_revert_gen.js
lceda-pro session close --session <id> --destroy        # 必须，否则泄漏窗口
```

## 5. 给审查者：请重点质疑这几条（我自己最不确定的地方）

1. **10 °C 是自定门限，不是 IPC-2221 原文**。IPC 给的是设计者可选的 ΔT。项目里用 10 °C 判"达标"、
   20 °C 判"临界"。若评委认为 20 °C 才该是主门限，case1 应判 PASS。**这是最该被挑战的一条。**
2. **模型是一阶的**：IPC-2221 解析式，平板铜、无相邻铜互热、无真实对流系数、无热过孔。
   不是有限元。10~13 °C 量级可信，绝对值不该报成"实测温度"。
3. **电流假设**：case1 四个 1 A 网络是按"整网络 1 A"给的最坏值；GND 是网状汇聚，实际分支电流更小，
   所以 GND 的 13.2 °C 是偏保守的高估（`case.json` 已写明此限制）。
4. **`chain.py` 不做并联分流**：每条路径都按给定电流试载，所以两路 GND 各自按 1 A 报 81 / 95 mV；
   它们共享铜段，**真实分流未知**，不能写成「各 0.5 A、并联后 48 mV、高估 7.7 倍」（已撤销，见 ERRATA）。
   同时它只是给定路径试载，不代表真实 GND 分流。
5. **铺铜不核算**（§2 缺口 1）—— 这是边界，但也会让 case4/5 类板（大电流走铺铜）的结论归零，必须主动说明。
6. **DRC 违规里的距离单位是 0.254 mm 不是 mm**（`docs/pitfalls.md` 第 17 条）——
   这是我从规则表反推并抽查对上的，EDA 文档没写；若有人复现发现单位不是这个，请指出。
7. 回退"可逆"按语义验证（线宽分布 370 段全 10 mil + DRC 回到 2 处 + 检查结论一致），
   **不是字节级**：EDA 的 `modify` 会把被改的线段拆成两段，`.epcb2` 字节必变。

## 6. 与赛方文案的偏差（必须修）

`contest/报名立项文案.md`（v3）目前写着：

- 「case3 由官方 eprj3 工具链生成的注入缺陷板」→ **错**：实际 case3 是志伟电源的板子，盲跑；
  case4/5 是两块开源板。案例表要重写。
- 「计划补齐 case2 与 case3 工程」→ 早已跑通，该删。
- 没提 KiCad 路线；没提 `act/` 写路径；没提"实体化"（现在它是作品的第一句）。
- 「153 段超 10 °C 准则」的叙事会被问「那你改啊」—— 只能补实测事实：统一加宽到 12 mil 会让
  DRC 从 2 处变 60 处（回退恢复 2 处）。旧稿「几何上限 11.64 mil、唯一解是 2 oz」已撤销
  （`docs/ERRATA-V0.1.md`）；不能说成唯一解。

## 7. 待办（按阻断程度）

1. **等待技术负责人独立复核 V0.2.2**（18 号单 A–D 定向补修；复核通过后转原理图阶段，之前不启动 V0.3 绘图）
2. **K01（独立缺陷，待单独排期）**：KiCad 焊盘形状/方向采集丢失（见 §0.7）。独立修 `collect/kicad2geo.py`
   的形状/角度采集，新导出存独立样例、旧快照不动，禁止用交换宽高做生产补丁；不得混入 Buck 计算模块
3. **推 34 个提交**（需要用户点头；`git push origin main`；不自行推送）
4. V0.2/V0.2.1/0.2.2 已知限制：DCM、瞬态、展频调制、温度/老化降额未建模；电容只核对耐压与有效容量（BOOT/ΔVIN/纹波电流/ESR/环路未核对）；
   VFB 仅 12 V 条件（9–16 V 等部分覆盖时只保留 12 V 点证据，其余未定）；输入峰值未给出时仅直流筛查，不推测瞬态尖峰；
   额定持续电流按 ≤ 额定值判定（3.00 A 为零余量边界），不保证温升/热设计；
   示例中无源器件额定值为数学测试输入，不是选型结论
5. V0.1.1 未验证项：真实 `act/widen.js` 写板仍未执行（沙箱限制，仅内存模拟 + 外部 15 项）；
   `SUSPECT_SHORT` 仍为导出几何告警（V0.1.1 修复焊盘 bbox 顺序后 pad–pad 重叠全部报出，
   case2/3/4/5 分别 4/4/23/61 对），需对照原工程判断；旋转/不支持形状焊盘的网络现判未定；
   真实副本恢复流程（含部分写入回滚）留 V0.8；铺铜真实载流未建模
6. case3/4/5 的边界与拒绝证据 + 实体图（尤其 case4：证明"铺铜里的大电流我看不见"）
7. 异常处理证据 4 条（四种拒绝场景各跑一次，留原始输出）
8. 文案 v4（按 §6 改）
9. 视频（≤2 分钟）：五个镜头见下
10. 目标验收表（四要素：输入 / EDA 操作 / 输出 / 验收方法）

视频五个镜头：① DRC 全绿但不回答"铜够不够" ② 一条命令 → 实体表 + 图（悬停、点最差段）
③ EDA 里改 153 段 → DRC 2→60 → 回退 → 回到 2 ④ 结论按实测：统一加宽不可行，其它方案待验证（不写唯一解）
⑤ 换一块 20 A 开源板 → 它直接说"电流在铺铜里，我不核算"。

## 8. 纪律（接手者请遵守）

- **不要在声明里写"已验证"而实际没跑**。本仓库每条结论都附命令与输出。
- **不要为了凑数把 case3/4/5 硬填电流**。硬给 case4 整板 20 A 会得出"所有走线欠宽"的荒谬结论；
  它们的价值是证明工具知道自己在哪儿不适用。
- **改板工具必须能回退**；动用户工程前先复制目录；`open` 过的会话必须 `close --destroy`。
- **压降不能取网络相加**（见 §2 三层口径）；`chain.py` 结果是给定路径试载，不代表真实分流。
- 不修改外部 `audit_checks.py`、不篡改历史运行输出/原始快照；不为了通过测试降低判定标准。
- 不主动推 GitHub，需用户确认。
- 不要改 `.workbuddy/` 目录。

## 9. V0.4 原理图转 PCB 与供电/回流布线（2026-12-17 追加；不改上文 V0.1–V0.3.1 记录）

- **状态**：V0.4 已开发并自测完成，等待技术负责人独立验收；未 push，不进入 V0.5。
- **代码提交**：`6b8e313`（`verify/pcb_plan.py`、`verify/pcb_compare.py`、`verify/pcb_gen.py`、`verify/pcb_verify.py`、`verify/pcb_render.py`、`verify/pcb_js/*`）、`6da6163`（`tests/test_v04.py`，14 项）；文档提交见 `git log --oneline -3`。
- **交付物**：桌面 `27-V0.4开发与自测报告.md` 与 `V0.4-证据/`（含同步/布局/走线/过孔/映射/板图/验收工程副本/回归输出）。
- **复测命令**（均在 `eda-power-agent` 目录）：
  - 离线计划：`python verify/pcb_plan.py --out-dir DIR`
  - 正式验收流程（需自建隔离空工程，先 `sch_gen.py generate --run-mode acceptance`）：`python verify/pcb_gen.py generate --project <.eprj3> --out-dir DIR --run-mode acceptance`
  - 离线复核：`python verify/pcb_verify.py --snapshot <snapshot_03_after_reopen.json> --presave <snapshot_02_presave.json> --out-dir DIR`
  - 渲染：`python verify/pcb_render.py --snapshot <snapshot> --out-dir DIR`
  - 离线回归：`python -m unittest discover -s tests`（186 项）、`node tests/test_widen.js`（27 项）
- **实测要点**：隔离验收工程 `VoltReach V0.4 TPS54302 验收默认自测`（`f4821ffd…`）：先原理图 acceptance PASS（ERC 0）→ PCB 同步 11 器件/26 焊盘 → 51 段铜（顶 33/底 18）+ 7 通孔 + 板框层 11 → 保存关闭重开后 DRC passed/0、飞线 0、6 条必做路径全通；保存前/重开 51 段同 ID 几何一致。
- **实测坑**：同一会话 DRC/飞线缓存不刷新 → 必须保存→关闭自建会话→重开；预保存快照 `skipDrc=true` 明确记录未运行 DRC；`clean_zero_violations` 要求 executed/passed/0/0 四项同时成立。
- **未完成/限制**：占位封装非真实选型；线宽/间距/过孔/板框/铜厚为草稿假设；无铺铜平面；未做电流、压降、热签核；不做 V0.5 分流/压降反查/K01；`background` 模式未单独实测（流程继承 V0.3.1 会话管理，仅 `acceptance` 与 `visible` 实测）。

## 10. V0.4.1 补修记录（2026-12-18，追加；不改上文 V0.1–V0.4 记录）

- **依据**：桌面 `28-V0.4独立验收与V0.4.1补修单.md`、`28-pcb-checks.py`；基线 `8e3c3fc`（V0.4，全部保留）。
- **代码改动**：
  - `verify/pcb_gen.py`：会话/模式写入前保护（10/11）、`--reset` 停用（12）、`target_precheck` 同步前只读门禁（13）、全部调用固定 `projectUuid+pcbUuid`、`--isolated-debug-target`、可见/预保存 summary 的 DRC 未检查口径。
  - `verify/pcb_js/{apply_plan,sync_pcb,save_pcb,readback_pcb}.js`：去掉回退首板；拒绝 reset/删除旧板框/非空/多板/身份不符；写入前只读检查；返回并校验 projectUuid/pcbUuid。
  - `verify/pcb_compare.py`：采集完整性、ratlinesError、DRC 分组一致性（verdict=inconsistent）、板框闭合/角点/四边/线宽、建图前几何合法性、比较前身份/几何/板框校验、verify_sync 同步前全空与采集完整性。
  - `verify/pcb_verify.py`：打印与退出码/字段明确化（0/1/2）。
- **测试**：新增 `tests/test_v041.py`（33 项）；`tests/test_v04.py` 仅收紧一条旧断言（预保存 `drc_clean` 由 True 改为 False，符合“未执行 DRC 不得显示已检查且干净”）；全套 `unittest discover` 219 项 OK，node 27，18/16/audit/11/23 与 28 全部退出 0（`28-pcb-checks.py` Review 0）。
- **真实 EDA 实测（仅新建隔离工程）**：
  - `VoltReach V0.4.1 补修验收 隔离工程`（uuid `e48731fc…`，PCB `6fc63453fed23962`）：原理图 acceptance PASS → PCB acceptance PASS（51 段/7 通孔/飞线 0/DRC passed 0/必做路径全通；保存前与重开 51 段同 ID）；同工程二次运行被 `target_precheck` 拒绝（退出 13，工程文件未变）；`--reset` 退出 12。
  - `VoltReach V0.4.1 补修验收 可见调试 隔离工程`（uuid `e8febb1c…`，PCB `148bcbba7524eea1`）：`visible --isolated-debug-target` 正常写入并保存，报告 DRC 未检查（drc_required=false）、同会话飞线 7 条缓存 → 总体 FAIL（退出 7）；会话 `b6142825…` 为自建 owned，检查后由本程序关闭并登记 `closed_after_visible_capture`。
  - 用户空白窗口 `5a8a3171…` 未触碰；未批量结束进程；未改动原 V0.4 工程/证据/外部脚本。
- **交付**：桌面 `29-V0.4.1补修与自测报告.md`、`V0.4.1-证据/`；本地提交（不 push），不进入 V0.5，不处理 K01。

## 11. V0.4.2 补修记录（2026-12-18，追加；不改上文记录）

- **依据**：桌面 `30-V0.4.1复核与V0.4.2补修单.md`、`30-sync-checks.js`、`30-evidence-checks.py`；基线 `2e1e1c6`（V0.4.1）。
- **代码改动**：
  - `verify/pcb_js/sync_pcb.js`：严格列表（去 `norm` 兜底）、import 非 true/抛错立即结构化失败不保存、等待超时、save 非真失败、保存后回读失败、`import_attempted/write_attempted/save_attempted/saved/partial_write_possible/rollback_performed/stage`。
  - `verify/pcb_js/readback_pcb.js`：严格列表（null 即错误）；飞线 `items`/`hasMore`/`nextCursor`/30 页完整性校验。
  - `verify/pcb_js/apply_plan.js`、`save_pcb.js`：列表严格化，读取失败零修改拒绝。
  - `verify/pcb_gen.py`：同步/保存失败即停并记 `step_failure`/`refusal`，不再继续布局/保存/重开。
  - `verify/pcb_compare.py`：`validate_empty_target` 严格 `docReady===true`、`errors=[]` 存在；`drc_summary` 严格布尔 `executed`、`violations` 明细与总数矛盾、`error`→`execution_error`；`verify_snapshot`/`compare_snapshots` 采集字段同步严格。
- **测试**：新增 `tests/test_v042.py`（13 项）、`tests/test_v042_js.js`（25 项模拟计数与失败路径）；`tests/test_v04.py` 仅给合成快照补上真实采集字段 `errors=[]`、`docReady=true`；全套 unittest 232 项、node 27 + 25、28/30 两脚本、外部 5 脚本全部通过。
- **真实 EDA 冒烟（新建隔离工程 `VoltReach V0.4.2 补修验收 隔离工程`，uuid `6132c413…`，PCB `d0b542c9d9c433e0`）**：原理图 acceptance PASS → PCB acceptance PASS（0/0/0/0/0 门禁 → 11 器件/26 焊盘 → 51 段/7 孔 → 重开 DRC passed/0、飞线 0；写会话 `87ef2862…`、重开会话 `8a98a74f…` 均本轮新建并关闭）。
- **交付**：桌面 `31-V0.4.2补修与自测报告.md`、`V0.4.2-证据/`；不 push，不处理 K01，暂不进入 V0.5。

## 12. V0.5 双负载供电与回流开发记录（2026-12-19，追加；不改上文记录）

- **依据**：桌面 `32-V0.4.2独立验收.md`、`33-V0.5双负载供电与回流开工单.md`、`33-案例B手算对照.csv`；执行中技术负责人追加 `33A-电之所至计算模块.zip`（radial_dc 径向求解模块）并要求实际建工程、采集真实几何、转成模块节点/边、集成求解与报告。
- **基线**：`9b23b77`（V0.4.2 全部保留）。
- **代码提交**：
  - `e8cd465` V0.5 代码：新增 `verify/power_tree.py`（真实快照→双负载树形网络：焊盘/过孔金属化区零阻节点合并、走线几何边、过孔孔壁未知边、断路/环/异网冲突/铺铜/多源/缺参等状态）、`verify/radial_adapter.py`（物理图→33A radial_dc 模型 + 逐边/逐负载/逐工况交叉核对）、`verify/power_tree_cli.py`（CLI + JSON/CSV/清单/只读前后清单）、`verify/v05_case_matrix.py`（31 案例离线自检矩阵）、`verify/vendor/radial_dc/`（33A 原字节副本 + `PROVENANCE.md`）。
  - `0fbba92` V0.5 测试：`tests/test_v05.py`（42 项：真实案例 B 18 行手算对照、三工况、radial_dc 集成/被篡改可检出、正例变异、反例、V0.4.2 兼容性、CLI 退出码/只读清单、纯离线）；`tests/fixtures/`（案例 B 回读快照/配置/手算 CSV 副本、V0.4.2 归档快照/兼容配置）。
- **真实隔离工程（本轮新建，仅用官方 CLI Extension API）**：`C:/嘉立创/工程路径/VoltReach V0.5 案例B 最终验收工程/`（uuid `ff87f8e7ad17cde4af3d0c386706d4ab8ec21eed338a802476cc3a03c4535b82`，PCB `b39c5fa9eb444517`）：先写匹配原理图（3× A2541WV-2P，J1/J2/J3，VIN/GND 网络导线）→ 新会话 `importChanges` 同步到 PCB → 修改器件坐标/旋转 90° → 画层 11 板框 2000×1600 mil → 10 条显式走线（顶层 VIN 5 段、底层 GND 5 段）→ 保存 → 重开会话回读：3 器件 / 6 金属化通孔焊盘 / 10 走线 / 0 过孔 / 1 板框 / DRC passed 0 / 飞线 0 / `errors=[]` / `docReady=true`。中间探测工程 `VoltReach V0.5 案例B 双负载 隔离工程`、`VoltReach V0.5 案例B 双负载 验收工程`（曾因无原理图出现 Netlist Error 1）留在工程路径，未选作交付。
- **实测结果**：`python -B verify/power_tree_cli.py --snapshot tests/fixtures/v05_case_b_snapshot.json --config tests/fixtures/v05_case_b_config.json --project-dir <最终工程> --out-dir …` → `ok` 退出 0；正/负树各 5 边、6 分支段（R 10/30/24/10/35/28 mΩ）；环路压降 仅A A 42.5 mV、仅B B 108.0 mV、双开 A 72.5 / B 118.0 mV；双开平面铜损耗 213.25 mW；18 行与手算 CSV 一致；radial_dc 独立结果 OK、交叉核对 0 差异；只读清单前后一致（5 文件）。
- **自检矩阵**：`verify/v05_case_matrix.py` 31/31 通过（案例 B 30 个：9 正例/不变量 + 21 反例/边界；V0.4.2 兼容性 1 个）：线宽/电流改变按手算变化；拆段/反向/换 ID/改位号/平移/打乱顺序结论不变；跨层无过孔 open、回线断开 open、端点误配/未知/无网络 input_error、并联环路/多源/铜层铺铜 unsupported、缺厚度/电阻率/过孔孔壁未知/过孔几何缺失 partial（且 radial PARTIAL 交叉核对通过）、非通孔过孔 open、异网线-线/线-焊盘/焊盘-焊盘/线-过孔冲突 conflict、快照采集不完整 input_error。
- **V0.4.2 兼容性**：归档快照 `snapshot_03_after_reopen.json` + 显式参考点（正 L1.2=VOUT、负 J1.2=GND、负载 J2/J3）→ `partial` 退出 5：VOUT 9 平面铜边、GND 27 边（含 5 条零电流过孔孔壁支路，未知电阻不计压降）；三工况环路压降可算且与手算一致（双开 A 139.1867 / B 143.52 mV），radial_dc PARTIAL 交叉核对通过。归档工程/证据未改。
- **回归**：`unittest discover` 274 项 OK；node `test_widen` 27/27、`test_v042_js` 25/25；`30-sync-checks.js`、`30-evidence-checks.py`、`28-pcb-checks.py` 均 `Review: 0`；18/16/audit/11/23 退出 0；vendored radial_dc 自带 10 项 OK。
- **会话/进程**：全程只新建自建 headless 会话并在用后关闭；未触碰用户窗口 `7460ca2b…`；`session list` 显示仅用户会话 alive，其余均为本轮自建且 closed；未批量结束 `lceda-pro.exe`（后台客户端由本轮启动，未强杀）。
- **交付**：桌面 `34-V0.5开发与自测报告.md`、`V0.5-证据/`；不 push，不处理 K01，不进入 V0.6。
- **边界**：见 README/SKILL V0.5 节（单源/恒流/树/平面铜；焊盘与过孔金属化区零阻节点合并；过孔孔壁未知；铺铜/并联/多源不支持；完整电压判定/反求留 V0.6）。

## 13. V0.5 联调补丁记录（33B 拓扑联调，2026-12-19 追加）

- **来源**：桌面 `33B-拓扑联调.zip`（使用说明、`centerline.py` 独立参考实现、`compare_tree.py` 111 合成用例、`power_tree.patch`、`radial_dc.py`）；zip SHA256 `1c31e06587a6e135afa7c04f7de11a6aeacb0ca038fa96f4dfd4d1c1cf35b2fc`。补丁基线为未提交时期的 `power_tree.py`（SHA 前 12 `86611772c54c`）；本仓 `power_tree.py` 已因焊盘零阻节点并查集重构而 SHA 不同，**未直接 `git apply`，按语义等价合并**。
- **合并前对照**：`python -B <33B解压目录>/compare_tree.py --compare verify` → `Reference 111 OK. Compared: True Review: 2 [('duplicate','ok'), ('near_pad','ok')]`（与说明一致）。
- **合并内容（提交 `cf883cc`）**：
  - `analyze_snapshot` 增加图元 ID 校验：`lines`/`vias` 的 `id` 必须非空、非空白且全局（跨两类）唯一字符串，否则 `input_error` 退出 2；
  - 焊盘接触：圆焊盘（`ELLIPSE/OVAL/ROUND` 且 `w==h`）按真实半径；轴向 `RECT` 用精确外接矩形；取消 `+TOUCH`；其他形状/非 90° 倍旋转记 `pad_shape_contact_unverified` → `partial`（单列未定）；
  - 过孔接触：`reach = r + width/2`（`r=0` 仅认中心点），取消 `+TOUCH`。
- **合并后验证**：33B 独立对照 `Review: 0`（111/111）；33B 独立 `centerline.py` 直接分析真实案例 B 快照 → `status=OK`，paths 图元 ID 与本地一致，三工况启用负载环路压降（42.5 / 108.0 / 72.5 / 118.0 mV）与已知损耗（21.25 / 162.0 / 213.25 mW）逐项一致（最大差 7.1e-15 mV）。
- **测试（提交 `0fe70c0`）**：`tests/test_v05.py` 增加 `TopoPatch33BTests` 4 项（重复/缺失/空白/非字符串/跨类型 ID；圆焊盘 0.02 mil 间隙断路与正切接通；过孔盘 0.01 mil 间隙断开与相切跨层 partial；非圆椭圆焊盘 partial 未定），V0.5 共 **46 项**；全套 `unittest discover` **278 项 OK**；node 27/25；30/28 脚本 `Review: 0`；18/16/audit/11/23 退出 0；案例 B 真实结果与手算 18 行不变。
- **文档与证据**：README/SKILL/HANDOFF 追加本节/补丁说明（随文档提交）；桌面 `V0.5-证据/11_33B拓扑联调/` 收录 33B 原始包文件、合并前后对照输出、`centerline` 真实快照对比、语义合并差异说明；`V0.5-证据/` 其他输出已用合并后代码重跑刷新；`34-V0.5开发与自测报告.md` 已同步更新。
- **未变**：未 push，不处理 K01，不进入 V0.6；`verify/vendor/radial_dc/` 仍为 33A 原字节（33B 包内 `radial_dc.py` 与 33A 字节相同，未替换）。

## 14. V0.6 负载端电压与单变量电流反求记录（2026-12-19，追加；不改上文记录）

- **依据**：桌面 `35-V0.5独立验收.md`（基线 `be22411` 通过）、`36-V0.6负载电压与反求开工单.md`、`36A-负载电压与电流反求.zip`（zip SHA256 `7ba43d6697737bde4f5368d97d9057401c7dbd5d1cf64d212db7d1ad82199b69`）；白皮书 `01` §5 与 `02` 里程碑。
- **提交**：
  - `220957b` V0.6 代码：`verify/volt_assess.py`（36A 集成层：校验/门禁/绑定/解释/工程汇总/CSV+文本）、`verify/power_tree_cli.py`（`--load-spec`、V0.6 退出码 0/1/2、voltage_* 产物）、`verify/v06_whitepaper.py`（白皮书五组解析工况合成基准）、`verify/vendor/voltage36a/`（36A 原字节：voltage.py/spec.json/test_voltage.py/README_36A.md/PROVENANCE.md；未复制 radial_dc，沿用既有 `verify/vendor/radial_dc/`）。
  - `58fa62e` V0.6 测试：`tests/test_v06.py` 28 项 + `tests/fixtures/v06_case_b_load_spec.json`（演示 spec：源 4.950 V，A/B 4.850–5.150 V，vary=B，含 provenance）。
  - 本文档提交（HEAD）。
- **集成要点**：只对**同一次 V0.5 结果**（status=ok、绑定快照/配置/工程/PCB/端点/工况/参数来源、radial executed/OK/cross_check.ok、按同一模型重算报告与存档一致、与 V0.5 环路压降互核）调用 36A `voltage.evaluate`；`partial/open/unsupported/conflict/unknown`、`remote_sense`、缺 `parameters.source`/快照绑定、模型/report 不一致一律 UNDETERMINED 并保留 `local_evidence`（V0.5 分支/环路），不得用 radial OK 覆盖主分析问题。`COMPUTED` 仅求解完成，工程汇总单列 PASS/FAIL/UNDETERMINED/INPUT_ERROR，CLI 退出码 0/1/2。
- **白皮书 §5 五组解析工况（合成几何→V0.5→radial_dc→36A，`v06_whitepaper.py` 5/5 PASS）**：仅A A=4.9125 PASS；仅B B=4.8750 PASS；双开 A=4.8450 欠 5 mV FAIL / B=4.8525 余 2.5 mV PASS；仅 B 支路降至 2 mΩ A 仍 4.8450 FAIL、B=4.8570 PASS；共享降至 25 mΩ A=4.8850、B=4.8925 均 PASS。反查 IA=0.5 A、IB=1.5 A：A 限制 25/18=1.388888… A 先触限，B 自身 1.55 A，IB 至少减 1/9≈0.111111 A。逐边模型电阻 22.5/15/2.5/… 与手算网络一致。
- **案例 B 真实快照 + 演示 spec**：`COMPUTED`、工程 FAIL 退出 1；仅A A=4.907500 PASS（正 20.000 + 回 22.500 mV，余量 +57.500/+242.500）；仅B B=4.842000 FAIL（低 8.000 mV；正 51.000 + 回 57.000）；双开 A=4.877500 PASS（正 35.000 + 回 37.500，余量 +27.500/+272.500；B 影响 30.000 mV）、B=4.832000 FAIL（低 18.000 mV；正 56.000 + 回 62.000；A 影响 10.000 mV）；反求 B：仅A 0→上限 1.25 A（A:min_v=2.875、B:min_v=1.25，B 先触限，可增 1.25）；仅B 1.5→上限 1.388889 A（需减 0.111111）；双开 1.5→上限 1.25 A（B:min_v 先触限，需减 **0.25 A** 到边界零余量）。仅电压约束 → 条件上限，不是安全载流值。共用段 PE0001/NE0001（图元 `93e1…`/`653a…`）被精准列出。
- **边界与反例（tests/test_v06.py 28 项）**：±1 mA（白皮书 A 界 25/18、B 自身 1.55、案例 B 1.25）；A/B 对调（vary=A 与负载端点互换）；共用电阻为零（NO_FEASIBLE_ON 仅固定支路已违规 / NO_FINITE_BOUND 不宣称无限）；上限约束形成最低电流（源窗口上限 5.20 V → 双开 min_a=0.555556、下限触限 B:max_v、仅A 需增至 0.555556）；`source_max_a`/`edge_max_a` 交集与当前违规计入工程 FAIL（含 `edge:NE0001`、固定支路 PE0004 过流 impossible）；关断负载 OFF 不判；未知孔壁（partial）与 V0.4.2 partial → UNDETERMINED 退出 2 并保留 local_evidence；非法 spec（缺失/类型/范围/负载集合/未知边/负值）与 provenance 缺失 → INPUT_ERROR；主分析被改为 conflict/unsupported/open/unknown、cross_check 失败、报告被篡改、模型多源/不完整、空来源 → 均 UNDETERMINED；远端采样 → UNDETERMINED、与配置不一致 → INPUT_ERROR。
- **回归**：`unittest discover` **306 项 OK**（V0.5 278 + V0.6 28）；node 27+25；`30-sync-checks.js`/`30-evidence-checks.py`/`28-pcb-checks.py` 均 `Review: 0`；18/16/audit/11/23 退出 0；36A 自带 8 项 OK（含 100 组随机边界）；33A 10 项 OK；33B 111 例对照 `Review: 0`；V0.5 无 `--load-spec` 输出与退出码保持不变。
- **交付**：桌面 `37-V0.6开发与自测报告.md`、`V0.6-证据/`（36A 原包副本、白皮书五工况输出、案例 B CLI 产物与摘要、边界/反例/门禁输出、回归与外部检查、提交记录、SHA256SUMS）；不 push，不处理 K01，不进入 V0.7；不重画/不修改任何 PCB 工程，会话只用离线计算（不启动 EDA）。
- **限制**：固定源端窗口、已知电阻、恒流树形模型；不建模远端采样、多源、并联/环网、铺铜、热/载流/瞬态；源窗口/负载窗口/已知电流上限均为外部输入；`COMPUTED` 非合格证明。

## 16. V0.7 交互式 HTML 报告记录（2026-12-19，依据桌面 39 号开工单 + 39A 界面）

- **范围**：基线 `7f7dcc6`；按 39 号开工单合入 `label.patch`，复用 39A 界面与交互逻辑，把模板/生成器收进仓库并接入 CLI `--html`，未重新设计界面；未 push、未进入 V0.8、未处理 K01；未修改 V0.5/V0.6 计算器、历史归档/快照/证据与外部验收脚本；未启动或操作 EDA（全程离线）。
- **label 修复**：`verify/volt_assess.py::_decode_constraint` 对 `:max_v` 改为 `tag[:-len(":max_v")]`；`load` 字段不再残留冒号（`A:`/`B:`→`A`/`B`，多字符 ID 同样精确），`:min_v` 一并回归；上限形成最低电流时可按 `load` 定位对应负载。
- **报告链**：`verify/v07_report/template.html`（由 39A layout 样式/结构数据驱动化）+ `generator.py`（白名单 payload、路径脱敏、base64 单块嵌入、SHA-256 数据摘要；`build_payload/encode_payload/build_html/write_report`）；`verify/power_tree_cli.py --html [PATH]`：`--html` 配 `--out-dir` 写 `voltreach_report.html`，或 `--html PATH` 指定路径；`manifest.json` 记 `html_report`；写出失败 stderr 报错并退出 2，不改变工程结论；`result.json` 的 V0.5 字段与退出码语义保持。
- **界面能力**：正式报告/交互试算/未核算三者分开；正式视图直接使用同次 assessment（总体/工况/负载/约束/当前电流上限）；工况切换同步更新无残留；点击负载显示正线/回流/共用段与其他负载影响；点击约束行按物理图元定位（边约束定位边，电压约束定位负载及路径并说明，源约束说明无单段）；逐段表加层/图元 ID/核对列；最大单段压降与最先触限分别标注；含已知电流上限或源端为区间窗口/UNDETERMINED/仅 V0.5 时禁用试算并保留静态结论与原因；未知电阻边/过孔灰显不按 0 计；改后对比须同工程/同 PCB/同端点/同负载/同参数/同规格否则拒绝；导入数据做原始快照 SHA-256 与身份校验；摘要篡改停止显示正式判定；模板/生成器无案例硬编码。
- **自测（待独立验收）**：`tests/test_v07.py` 19 项；全套 `unittest discover` 325 项；浏览器 `tests/test_v07_browser.cjs`（无头 Edge + playwright-core，离线）117 项断言（案例 B 仅A/仅B/双开/滑块恢复、目标 A、非默认窗口、源/边电流上限、多字符 ID、未知过孔/V0.4.2 partial、端点/图元变动、无 spec、错配拒绝、注入/摘要篡改/移动宽度）；原始输出与截图见桌面 `V0.7-证据/`。
- **限制**：交互试算不重算源窗区间、已知电流上限与热/载流；仅浏览器内展示，不改板/不改文件；EDA 定位仅坐标+图元 ID，未真实联动；报告只支持单源、矩形板框、树形、本地采样（none/local_pad）模型。

## V0.8 进展（2026-12-19）

- 已完成：42A 原字节 vendor（`verify/vendor/width42a/`，zip sha256 `a4509ff1…8c28`，自带 8 项检查通过）；真实约束 policy 导出、空间预检（锁定/禁改区/板框/间距/未知即拒）、隔离副本 `baseline/plan/apply/drill/report`、`pcb_js/widen_local.js` 按原始图元 ID 局部加宽；V0.7 页面新增 V0.8 改板对比区并修正 41 号文案（继续增流时先触限 / 已达边界 / 电压越限；电压余量与电流违规分示）。
- 真实验收证据（桌面 `V0.8-证据/`）：宽裕版 `98fadfac86941945`/`e4c7fd2d298189f4` 25→50 mil 后保存-关闭-重开：工程 FAIL→PASS，双开 B 118→94 mV、4.832→4.856 V，A 4.8775 V 不变，仅A PASS，仅B 4.866 V；DRC 0→0、飞线 0→0，其它图元/板框/锁定/端点不变。受阻版（真实锁定 PE0005 + 障碍线 + 禁改区覆盖 NE0005）：42A `NO_MATCH_IN_GRID`（599 组合），显式尝试被 `LOCKED/CLEARANCE_TRACK`、`PROTECTED/KEEPOUT` 拒绝，apply 实时预检拒绝、6 文件清单+实时回读零写入。回退演练：第一段合法保存（50 mil）→ 第二段注入模拟异常（零写入、不保存）→ 基线备份复制到新隔离目录，6 文件逐字节一致、PCB UUID 一致、重读核心与 DRC 一致。源工程 `VoltReach V0.5 案例B 最终验收工程` 6 文件哈希与开工前一致。
- 说明：EDA 会按打开路径重新分配工程容器 UUID（`project.uuid`、`footprint.libraryUuid`）；PCB UUID、图元、规则、DRC 与文件哈希不变，`widen_cli` 已按此记录 `identity_map` 并忽略容器 UUID 比几何。快照无铺铜对象字段 → 预检 `copper_pours_checked=false`；间距表只支持 35/70µm。未 push、未处理 K01、未进入 V0.9。

## V0.8.1 补修（2026-12-19，44 号）

- 合入 44-geometry.patch（widen_precheck：同批 future 宽度互检、禁改区铜边缘、显式未建模铜面/pourData 不完整拒绝）；外部 44-checks.py Review 5→0，原 22+19 项通过。
- 新增 `verify/pcb_js/readback_pours.js`（真实只读 getAll 覆铜边框/覆铜填充/填充/区域/板框，严格数组，不可读不当作空）与 `verify/widen_provenance.py`（derive_copy 派生登记/provenance_check/link_baseline）；`widen_cli.py` 新增 `derive` 与 `--prov-registry`，`baseline` 采集 `pour_evidence.json`，`plan` 增 `pour_verification`/`write_eligibility`，`apply/drill` 写入前必须通过派生来源 + 基线绑定 + 铺铜证据（基线 + 实时）门禁，否则 `REFUSED_PROVENANCE`/`REFUSED_POUR_UNVERIFIED` 零写入。
- 实测：全新登记副本 `VoltReach V0.8.1 案例C 定向验证 隔离副本`（PCB 88dea749f29110bd）铺铜只读均 readable=true count=0、板框 1；近边禁改区 apply 实际拒绝（modify=0/save=0/清单不变）；正常 apply 2 写 1 存，工程 PASS（B 118→94 mV、4.832→4.856 V、A 4.8775 V、DRC 0、飞线 0）；过期证据 apply 拒绝（0 写 0 存）；旧未登记“隔离副本”目标 REFUSED_PROVENANCE（未开会话）；新派生演练副本过门禁后第一段 1 写 1 存、第二段注入异常 0 写，恢复新隔离目录重读一致 `restored_verified=true`；源工程哈希未变。测试新增 `tests/test_v081.py` 15 项；全套 unittest 362 项。
- 未解决/限制：铺铜实时只读采集在案例 B 空板上验证“可读且空”；未在含真实铺铜的板上验证非空返回（离线显式 pours 字段已测拒绝）；派生登记为本地 JSON 清单（非签名，防误用/调包而非抗恶意同机篡改）；未 push、未处理 K01、未进入 V0.9。
