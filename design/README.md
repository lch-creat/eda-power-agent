# VoltReach Buck 电源计算与核验（V0.2）

本目录放**芯片参数库与设计输入示例**；计算程序在 `verify/buck.py`（命令行入口 + 可复用 Python 函数）。
设计原则：**计算代码与芯片参数库分离**——`verify/buck.py` 不含任何具体芯片的数值常数或型号，
换芯片只新增/替换 `design/chips/*.json`；所有输入内部统一 SI 单位（V / A / ohm / F / H / Hz）。
本模块只做解析计算与数据手册限值核对，不调用 EDA / SPICE / 模型，不承诺环路稳定性、EMI、瞬态或实物性能。

```
design/
  chips/tps54302.json                  TI TPS54302 参数库（SLVSDG6C，含来源页、测试条件、MIN/TYP/MAX）
  examples/tps54302_5v_feedback_12v.json        反馈基准（VIN=12V 条件点，±0.1%）
  examples/tps54302_5v_feedback_tol1pct.json    误差反例（±1%，两侧风险）
  examples/tps54302_5v_reference.json           9–16V→5V 两路负载综合示例（反馈+电感+电容）
  examples/tps54302_5v_ccm_point.json           CCM 数学点（只验证公式）
  README.md                           本文件
```

> 示例里的无源器件数值（电阻/电感/电容的容差、饱和电流、温升电流等）都是**数学测试输入，不表示推荐备料**；
> 未使用任何编造的厂商料号数据。电容示例故意不带直流偏压曲线，用来展示“缺曲线 → 该项未定”。

## 1. 运行命令

在仓库根目录（`eda-power-agent`）：

```bash
# 反馈基准（VIN = 12V，±0.1%）→ PASS，退出 0
python verify/buck.py design/examples/tps54302_5v_feedback_12v.json

# 误差反例（±1%）→ FAIL，退出 1，标出上下两侧风险
python verify/buck.py design/examples/tps54302_5v_feedback_tol1pct.json

# 综合示例（VIN 9–16V，两路负载 0.5A / 1.5A，走线压降 10 mV）→ UNDETERMINED，退出 2
python verify/buck.py design/examples/tps54302_5v_reference.json --json "$TEMP/ref.json"

# CCM 数学点示例（VIN=16V, Vout=5V, L=8µH, fSW=290kHz, Iout=2A）→ PASS，退出 0
python verify/buck.py design/examples/tps54302_5v_ccm_point.json

# 同一数学点的单点公式模式（不读参数库、不做限值判定）
python verify/buck.py --point --vin 16 --vout 5 --l 8e-6 --fs 290e3 --iout 2

# 参数：--json OUT 写机器可读结果（未舍入）；--quiet 不打印摘要；--help 用法
```

退出码（与 V0.1.1 `report.py` 同口径）：`0` 请求范围内全 PASS；`1` 仅 FAIL；`2` 输入错误（ERROR）、
UNDETERMINED（含模型不适用 NOT_APPLICABLE）、或 FAIL 与未定项混合（此时 `mixed=true`、退出 2，
已知 FAIL 明细保留在 `known_failures`，不会丢失）。

## 2. 输入 JSON（schema `voltreach.buck.design.v1`）

顶层拆五段：`spec`（用户规格）、`chip`（芯片数据引用）、`passives`（无源器件）、`cases`（工况）、`sources`（来源）；
可选 `meta`。`spec` / `chip` / `passives` 必须是对象；`cases`、`sources` 可省略（见下）。

```jsonc
{
  "schema": "voltreach.buck.design.v1",
  "meta": { "name": "…", "notes": ["…"] },          // 可选
  "spec": {
    "input":  { "v_min": 9.0, "v_max": 16.0 },      // 必填，>0，v_min ≤ v_max
    "output": { "v_nominal": 5.0 },                  // 可选*（电感/输出电容核对需要）
    "loads": [                                       // 必填，非空；id 唯一
      { "id": "A", "current_a": 0.5, "v_min": 4.85, "v_max": 5.15, "peak_current_a": 0.7 }
    ],
    "trace": { "drop_v": 0.01, "note": "…" },        // 可选：实际走线压降（≥0）
    "checks": ["feedback", "inductor", "capacitors"] // 可选；省略 = 三项全部
  },
  "chip": { "library": "../chips/tps54302.json", "model": "TPS54302" },
  "passives": {
    "resistors": {
      "r_top":    { "value_ohm": 73900.0, "tolerance": 0.001 },
      "r_bottom": { "value_ohm": 10000.0, "tolerance": 0.001 }
    },
    "inductor": {
      "value_h": 1.0e-5, "tolerance": 0.2,
      "saturation_current_a": 4.5,        // 可选；缺 → 饱和电流核对未定
      "temp_rise_current_a": 4.2,         // 可选；缺 → 额定温升电流核对未定
      "part": "…"
    },
    "input_capacitors": [
      { "capacitance_f": 1.0e-5, "voltage_rating_v": 35.0, "count": 1,
        "effective_capacitance_f": null } // 可选：工作电压下有效容量（含直流偏压等折减）
    ],
    "output_capacitors": [
      { "capacitance_f": 2.2e-5, "voltage_rating_v": 25.0, "count": 2 }
    ]
  },
  "cases": [                                          // 可选；省略 = 自动生成全部非空负载组合
    { "id": "both", "loads": ["A", "B"], "vin_v": 16.0, "fsw_hz": 290000.0 }
  ],
  "sources": [ { "item": "…", "document": "…", "url": "…", "locator": "…" } ]
}
```

要点：

- `tolerance` 为相对公差（`0.001` = ±0.1%），允许范围 `[0, 0.5]`；`tolerance` 缺省（未填）按“数据缺失”处理，不默认 0。
- `chip.library` 相对**设计文件所在目录**解析，其次相对**仓库根目录**，也可写绝对路径；库内数值与计算代码无关。
- 负载 `current_a` 允许 0（零负载合法，但不会套用满载 CCM 模型）；`peak_current_a` 可选，须 ≥ `current_a`，
  峰值**另列**，不参与稳态 CCM 公式。
- `cases[].vin_v` / `cases[].fsw_hz` 可选：把该工况的输入电压 / 开关频率固定到单点（须分别落在
  `spec.input` 范围与芯片手册 fSW 范围内，否则输入错误 B10）；不写则扫描全范围。
- 只请求某一项（如 `"checks": ["feedback"]`）时**按请求范围判定**，其它项缺资料不影响结论；
  默认三项全查时，整机缺资料只给 UNDETERMINED，不给达标结论。
- 输入校验拒绝：负值（B05）、必须 >0 却为 0（如 `value_h: 0`，B06）、布尔冒充数值（B03）、
  NaN/Infinity（B04，文件里写 `NaN` 字面量也会被拒）、颠倒区间（B07）、不合理公差（B08，<0 或 >0.5）、
  结构/引用/未知检查项错误（B02）、芯片库错误或型号不一致（B09）、工况固定值越界（B10）、命令行错误（B11）。

## 3. 芯片参数库与来源（`design/chips/tps54302.json`）

- 型号：**TI TPS54302**（4.5–28 V 输入、3 A 同步降压，SOT-23-THIN 6 脚 DDC）
- 手册：**SLVSDG6C – MAY 2016 – REVISED MARCH 2026**，<https://www.ti.com/lit/ds/symlink/tps54302.pdf>（2026-12-16 下载核对）
- 每个参数都带 `min/typ/max`、单位、`section`、`page`、`test_conditions`、`notes`；**判定只用 MIN/MAX，
  TYP 只用于标称或提示**（例如 VFB 典型 0.596 V 只用于标称输出，不用作保证限值）。

| 参数 | 符号 | MIN / TYP / MAX | 测试条件 | 手册位置 | 用途 |
|---|---|---|---|---|---|
| 推荐输入范围 | VIN | 4.5 / – / 28 V | 全温度范围 | 5.3 p.4；5.5 p.5 | 源端工况核对 |
| 绝对最大输入 | VIN | −0.3 / – / 30 V | 超出可能永久损坏（脚注 1） | 5.1 p.4 | 仅用于超限时的严重性说明 |
| 反馈电压 | VFB | 0.581 / 0.596 / 0.611 V | **VIN = 12 V** | 5.5 p.5（6.3.7 p.11） | 反馈分压极限；**只在 12 V 条件有效** |
| 开关频率 | fSW | 290 / 400 / 510 kHz | 5.5 表头条件（TJ −40~125 °C，VIN 4.5–28 V） | 5.5 p.5 | 电感纹波包络（下限 290 k、上限 510 k） |
| 高侧峰值限流 | I(LIM_HS) | 4 / 5 / 6 A | 最大电感峰值电流 | 5.5 p.5 | 峰值最大 vs **4.0 A**（min） |
| 低侧谷值限流 | I(LIM_LS) | 3.1 / 4 / 5.5 A | 最大电感谷值电流 | 5.5 p.5；6.3.11.2 p.12 | 谷值最高 vs **3.1 A**（min） |
| 脉冲跳跃阈值 | I(SKIP) | – / 0.5 / – A | VIN=12V, VOUT=5V, L=10µH，脚注 Not production tested | 5.5 p.5；6.3.2 p.9-10 | 仅轻载提示，不作保证判定 |
| 输入去耦建议 | CIN | 陶瓷 > 10 µF | 7.2 典型应用；另要求耐压 > 最大输入电压（实际最大值为 VINmax + ΔVIN/2） | 7.2.3.1 p.15 | 输入电容有效容量 / 耐压核对 |
| 输出电容推荐表 | COUT | 5 V 输出：44 µF（1.8/2.5/3.3/5/12 V 五行） | 7.2 典型应用（8–28 V 输入；推荐起点，需另计 aging/温度/DC bias 降额） | Table 7-2 p.18；7.2.3.5.2 p.17 | 输出电容有效容量核对 |
| 自举电容 | CBOOT | 0.1 µF 陶瓷 | 必须接 BOOT–SW | 7.2.3.2 p.15 | 记录在库；**本引擎未核对** |

**明确不做的外推**：手册只在 VIN = 12 V 给出 VFB 行，没有 9–16 V 全范围的 VFB 保证限值。
因此当 `spec.input` 不是 12–12 V（例如 9–16 V）时，反馈分压的极限数值照算并展示，
但条件覆盖项标 UNDETERMINED，摘要明确写“仅为参考外推，不作全范围保证”；反馈检查也不会判 PASS。

## 4. 计算模型与判定规则

### 4.1 反馈分压（`feedback_voltage` / `voltage_budget`）

- `VOUT = VFB × (1 + R_top / R_bottom)`（手册 Equation 3，6.3.8 p.11）
- 标称：`VFB_typ × (1 + R_top/R_bottom)`；下限：`VFB_min × (1 + R_top(1−tol_top) / (R_bottom(1+tol_bottom)))`；
  上限：`VFB_max × (1 + R_top(1+tol_top) / (R_bottom(1−tol_bottom)))`。
- **下限余量 = 源端最低 − 负载要求下限**；**上限余量 = 允许最高 − 源端最高**（多负载取最紧窗口：
  要求下限 = max(v_min)，允许最高 = min(v_max)，并逐负载给出明细）。
- 余量为负 → 该项 FAIL，并标明是下限侧、上限侧还是**两侧**：属于源端误差超标，**不能靠加宽 PCB 走线解决**。
- **走线预算与走线损耗分开**：上下限余量本身就是“还剩多少走线压降预算”；提供 `spec.trace.drop_v` 时
  `剩余 = 下限余量 − 实际压降`（只在走线项里相减一次，源端误差已含在余量里，**不重复扣除**）；
  上限侧不扣走线压降（压降只会降低负载端电压）。未给 `drop_v` 时只报预算，不参与整体判定。
- 运行示例（VIN 12–12 V，±0.1%）：标称 5.000440 V，极限 4.866011~5.135330 V，下限余量 +16.011 mV，上限余量 +14.670 mV。
  ±1%：4.789568~5.217508 V，下限余量 −60.432 mV、上限余量 −67.508 mV，两侧均标风险。

### 4.2 工况与电感电流（`ccm_point` / `inductor_envelope`）

- 工况持续电流 = 工况内负载 `current_a` 之和（基准：A 单开 0.5 A、B 单开 1.5 A、同时 2.0 A）；峰值另列。
- 理想 CCM 单点：`D = VOUT/VIN`，`ΔIL = VOUT(VIN−VOUT)/(VIN·L·fSW)`，`IL_peak = IOUT + ΔIL/2`，
  `IL_valley = IOUT − ΔIL/2`，`IL_rms = sqrt(IOUT² + ΔIL²/12)`。
- 包络角点（ΔIL 对 VIN 单调增、对 fSW 与 L 单调减）：
  - **最大纹波角** = (VIN 上限, fSW 下限, L 下限) → 峰值最大、**谷值最低**、RMS 最大；
  - **最小纹波角** = (VIN 下限, fSW 上限, L 上限) → 峰值最小、**谷值最高**。
  - **最高谷值取最小纹波角**（低侧限流对照用），**不用最大纹波去推最高谷值**。
  - 每个工况可选 `vin_v` / `fsw_hz` 固定单点（例如 CCM 数学点）。
- 限制：零负载（`IOUT = 0`）不套用 CCM 模型；最大纹波角谷值 ≤ 0（DCM/边界）→ 该工况 **NOT_APPLICABLE**，
  数值仅说明边界、不做限值判定；输入下限 ≤ 输出标称同样不适用；峰值最小 < I(SKIP) 典型 0.5 A → 轻载提示 UNDETERMINED。
- 限值对照（**严格小于**才 PASS，等于限值按不满足处理，给出余量）：
  饱和电流（峰值最大）、额定温升电流（RMS 最大）、高侧限流 min 4.0 A（峰值最大）、
  低侧限流 min 3.1 A（谷值最高）。缺少电感饱和/温升额定 → 对应子项 UNDETERMINED，不用典型值顶替。

### 4.3 输入/输出电容（`capacitors`）

- 输入电容：耐压必须**大于**最大输入电压（按 VINmax 核对；手册注明实际最大值为 VINmax + ΔVIN/2，
  本引擎未算 ΔVIN，在条目 note 里明示）；有效容量合计 vs 手册建议 ≥ 10 µF（陶瓷去耦）。
- 输出电容：耐压 > 输出标称；有效容量合计 vs 手册 Table 7-2 对相应输出电压的推荐 COUT（5 V → 44 µF；
  表只覆盖 1.8/2.5/3.3/5/12 V，其它输出不推定 → 未定）。
- 缺 `effective_capacitance_f`（料号直流偏压曲线/工作电压下有效容量）：若标称合计已低于推荐值 → 确定 FAIL；
  否则该项 **UNDETERMINED**，**不虚构降额比例**；其它子项（耐压等）照常给出。
- 只核对输入/输出电容；BOOT 电容、ΔVIN、输入 RMS 纹波电流、Eq 11–13 输出纹波/ESR、环路与 EMI 未覆盖。

### 4.4 源端工况

- 输入范围须在芯片推荐工作条件（4.5–28 V）内，否则 FAIL（超出绝对最大 30 V 时提示可能永久损坏）。
- 有输出标称时核对降压拓扑余量：输入下限 > 输出标称，否则 FAIL（压差/100% 占空比区未建模）。

## 5. 输出

- 可读摘要（stdout）：源端工况、负载工况（持续电流 + 峰值另列）、反馈分压（标称/极限/余量/走线预算/
  条件覆盖/风险）、电感（包络角点、各工况限值对照、不适用原因）、电容（各项核对）、缺失数据、结论。
  展示值舍入（V 6 位小数、mV 3 位小数、A 6 位小数）；**机器 JSON 保留未舍入值**。
- 机器 JSON（`--json OUT`，schema `voltreach.buck.result.v1`）主要字段：
  `status / exit_code / mixed / known_fail / known_failures / chip / scope / inputs / cases / checks /
  missing_data / not_covered / notes / sources`；输入错误时为 `status: "ERROR"` + `errors[]`（`code/field/reason/hint`）。
- 结果状态：`PASS`、`FAIL`、`UNDETERMINED`、`ERROR`；子项另有 `NOT_APPLICABLE`。
- 可复用 Python 函数：`feedback_voltage`、`voltage_budget`、`ccm_point`、`inductor_envelope`、
  `load_chip_library`、`validate_chip`、`analyze`、`analyze_file`、`format_summary`、`format_point_summary`。

## 6. 错误编号

| 编号 | 含义 |
|---|---|
| B01 | 输入文件读取 / JSON 解析失败 |
| B02 | 结构或类型错误（缺字段、类型不符、未知检查项、引用不存在的负载、重复 id、数据自相矛盾等） |
| B03 | 布尔值冒充数值 |
| B04 | 非有限数（NaN / Infinity，含 JSON 字面量） |
| B05 | 不允许的负值 |
| B06 | 必须大于 0 却 ≤ 0（如 L = 0、R = 0） |
| B07 | 区间颠倒 / 大小关系不成立（v_min > v_max、峰值 < 持续电流等） |
| B08 | 不合理公差（< 0 或 > 0.5） |
| B09 | 芯片参数库加载 / 校验失败、型号不一致 |
| B10 | 工况固定 `vin_v` / `fsw_hz` 超出规格或芯片手册范围 |
| B11 | 命令行参数错误 |

## 7. 示例输入与预期

| 文件（相对仓库根） | 请求范围 | 结果 | 说明 |
|---|---|---|---|
| `design/examples/tps54302_5v_feedback_12v.json` | feedback | PASS，退出 0 | 12 V 条件点 ±0.1%：5.000440 V，4.866011~5.135330 V，下限余量 +16.011 mV |
| `design/examples/tps54302_5v_feedback_tol1pct.json` | feedback | FAIL，退出 1 | ±1%：4.789568~5.217508 V，两侧余量均负，标“不能靠加宽走线解决” |
| `design/examples/tps54302_5v_reference.json` | 全部三项 | UNDETERMINED，退出 2 | 反馈：数值在窗口内但 VFB 仅 12 V 条件 → 未定；走线 10 mV 后剩 +6.011 mV。电感：A 单开 0.5 A 在最大纹波角谷值 −0.240841 A → NOT_APPLICABLE；B 单开、同时 2 A PASS。电容：耐压 PASS，缺有效容量 → 未定 |
| `design/examples/tps54302_5v_ccm_point.json` | inductor | PASS，退出 0 | 固定 VIN 16 V、fSW 290 kHz、L 8 µH（容差 0）、Iout 2 A：ΔIL 1.481681 A，峰值 2.740841 A，谷值 1.259159 A，RMS 2.045226 A |

## 8. 未覆盖 / 不承诺

展频调制（手册未给参数）；环路稳定性、瞬态、EMI、效率、热；温度/老化降额外推（只采用输入给出的有效值）；
BOOT 电容、ΔVIN、输入电容 RMS 纹波电流；DCM 模型（仅明确“不适用”）；实测/EDA 数据。
工具只给出解析结果与数据手册限值对照，不替代原厂确认与实测。

## 9. 新增一款芯片

1. 复制 `design/chips/tps54302.json` 为新文件，按数据手册填 `parameters`（`vfb`、`vin_recommended`、`fsw_hz`、
   `ilimit_high_peak_a`、`ilimit_low_valley_a`，可选 `vin_abs_max`、`pulse_skip_peak_threshold_a`）与
   `application_recommendations`（`input_decoupling`、`output_table` 等）；每项写明 `min/typ/max`、单位、页码、测试条件；
   手册没给的值写 `null` 并在 `notes` 说明，不得编造。
2. 设计 JSON 的 `chip.library` / `chip.model` 指向新库即可，**不改 `verify/buck.py`**。
3. `vfb.test_conditions.applies_over_vin_range_v` 必须如实填写（只在单点测试就写 `[12, 12]` 之类）。
