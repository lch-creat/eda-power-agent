# VoltReach Buck 电源计算与核验（V0.2.2）

本目录放**芯片参数库与设计输入示例**；计算程序在 `verify/buck.py`（命令行入口 + 可复用 Python 函数）。
设计原则：**计算代码与芯片参数库分离**——`verify/buck.py` 不含任何具体芯片的数值常数或型号，
换芯片只新增/替换 `design/chips/*.json`；所有输入内部统一 SI 单位（V / A / ohm / F / H / Hz）。
本模块只做解析计算与数据手册限值核对，不调用 EDA / SPICE / 模型，不承诺环路稳定性、EMI、瞬态或实物性能。

```
design/
  chips/tps54302.json                  TI TPS54302 参数库（SLVSDG6C，含来源页、测试条件、MIN/TYP/MAX、额定连续电流）
  examples/tps54302_5v_feedback_12v.json        反馈基准（VIN=12V 条件点，±0.1%）
  examples/tps54302_5v_feedback_tol1pct.json    误差反例（±1%，两侧风险）
  examples/tps54302_5v_reference.json           9–16V→5V 两路负载综合示例（反馈+电感+电容）
  examples/tps54302_5v_ccm_point.json           CCM 数学点（只验证公式）
  README.md                           本文件
```

> 示例里的无源器件数值（电阻/电感/电容的容差、饱和电流、温升电流等）都是**数学测试输入，不表示推荐备料**；
> 未使用任何编造的厂商料号数据。电容示例故意不带介质与直流偏压曲线，用来展示“缺介质/缺曲线 → 该项未定或参考建议不满足”。
> 旧格式输入（没有 `dielectric`、`delta_vin_pp_v` 等新字段）仍然可用，但相关判定会按缺数据处理，不会默认达标。

## 1. 运行命令

在仓库根目录（`eda-power-agent`）：

```bash
# 反馈基准（VIN = 12V，±0.1%）→ PASS，退出 0
python verify/buck.py design/examples/tps54302_5v_feedback_12v.json

# 误差反例（±1%）→ FAIL，退出 1，标出上下两侧风险
python verify/buck.py design/examples/tps54302_5v_feedback_tol1pct.json

# 综合示例（VIN 9–16V，两路负载 0.5A / 1.5A，走线压降 10 mV）→ UNDETERMINED（混合），退出 2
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
**混合判定按最底层必需子项统计**：同一模块内 FAIL + 未定项并存时，模块状态也是 UNDETERMINED、`mixed=true`，
不会因为先按“FAIL 优先”折叠而丢掉未定项；纯 FAIL 仍退出 1。

## 2. 输入 JSON（schema `voltreach.buck.design.v1`）

顶层拆五段：`spec`（用户规格）、`chip`（芯片数据引用）、`passives`（无源器件）、`cases`（工况）、`sources`（来源）；
可选 `meta`。`spec` / `chip` / `passives` 必须是对象；`cases`、`sources` 可省略（见下）。

```jsonc
{
  "schema": "voltreach.buck.design.v1",
  "meta": { "name": "…", "notes": ["…"] },          // 可选
  "spec": {
    "input":  {
      "v_min": 9.0, "v_max": 16.0,                   // 必填，>0，v_min ≤ v_max
      "delta_vin_pp_v": 0.4,                         // 可选：输入峰峰纹波；峰值上界 = VINmax + ΔVIN/2
      "vin_peak_v": 16.2                              // 可选：已给实际输入峰值；直接采用，不重复叠加 ΔVIN/2
    },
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
      { "capacitance_f": 2.2e-5, "voltage_rating_v": 35.0, "count": 1,
        "effective_capacitance_f": 1.5e-5, // 可选：工作电压下有效容量（含直流偏压等折减）
        "dielectric": "ceramic" }          // 可选：介质；ceramic/X7R/X5R/C0G… 归为陶瓷，electrolytic/tantalum/film… 归为其他；
                                           // 否定(non-ceramic/not ceramic)、unknown、冲突标注不算陶瓷（未定/非陶瓷）
    ],
    "output_capacitors": [
      { "capacitance_f": 4.7e-5, "voltage_rating_v": 25.0, "count": 2,
        "effective_capacitance_f": 3.0e-5, "dielectric": "ceramic" }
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
  峰值**另列**，不参与稳态 CCM 公式，也不替代持续电流的额定连续输出电流核对。
- `cases[].vin_v` / `cases[].fsw_hz` 可选：把该工况的输入电压 / 开关频率固定到单点（须分别落在
  `spec.input` 范围与芯片手册 fSW 范围内，否则输入错误 B10）；不写则扫描全范围。
- `spec.input.delta_vin_pp_v`（≥0）与 `spec.input.vin_peak_v`（≥ `v_max`）同时用于输入电容耐压与芯片输入峰值核对：
  给定 ΔVIN 时按手册 p.15 取 `VINmax + ΔVIN/2`；给定实际峰值时直接采用、**不再重复叠加** ΔVIN/2；
  两者都未给时只做直流 `VINmax` 初筛，结果标 UNDETERMINED（完整含纹波峰值未验证）。二者同时给时以 `vin_peak_v` 为准。
  **V0.2.2**：同一峰值在源端工况中独立核对芯片绝对最大额定输入（30 V），超过即硬性失败（即使未请求电容检查）。
- 电容 `dielectric` 为可选字符串：按规范化词表分类（不是子串命中）。未声明、`unknown`/`unspecified`、
  陶瓷/非陶瓷冲突标注（如 `X7R/electrolytic`）或无法识别 → 未确认；`non-ceramic`/`not ceramic`/`ceramic-free`
  等否定描述归为非陶瓷，**不得当作陶瓷正例**；只有已确认陶瓷才计入陶瓷去耦。
- 只请求某一项（如 `"checks": ["feedback"]`）时**按请求范围判定**，其它项缺资料不影响结论；
  默认三项全查时，整机缺资料只给 UNDETERMINED，不给达标结论。未给 `spec.trace.drop_v` 时，
  走线预算项 `participates_in_verdict=false`，只是提示，不参与整体判定。
- 输入校验拒绝：负值（B05）、必须 >0 却为 0（如 `value_h: 0`，B06）、布尔冒充数值（B03）、
  NaN/Infinity（B04，文件里写 `NaN` 字面量也会被拒）、颠倒区间（B07，含 `vin_peak_v < v_max`）、
  不合理公差（B08，<0 或 >0.5）、结构/引用/未知检查项错误（B02）、芯片库错误或型号不一致（B09）、
  工况固定值越界（B10）、命令行错误（B11）。

## 3. 芯片参数库与来源（`design/chips/tps54302.json`）

- 型号：**TI TPS54302**（4.5–28 V 输入、3 A 同步降压，SOT-23-THIN 6 脚 DDC）
- 手册：**SLVSDG6C – MAY 2016 – REVISED MARCH 2026**，<https://www.ti.com/lit/ds/symlink/tps54302.pdf>（2026-12-16 下载核对）
- 每个参数都带单位、`section`、`page`、`test_conditions`、`notes`；电气限值带 `min/typ/max`，**判定只用 MIN/MAX，
  TYP 只用于标称或提示**（例如 VFB 典型 0.596 V 只用于标称输出，不用作保证限值）。

| 参数 | 符号 | 数值 / MIN–TYP–MAX | 测试条件 / 适用说明 | 手册位置 | 用途 |
|---|---|---|---|---|---|
| 推荐输入范围 | VIN | 4.5 / – / 28 V | 全温度范围 | 5.3 p.4；5.5 p.5 | 源端工况核对 |
| 绝对最大输入 | VIN | −0.3 / – / 30 V | 超出可能永久损坏（脚注 1） | 5.1 p.4 | **输入节点峰值**超过 30 V → 硬性失败（源端工况核对，所有检查组合都查）；直流推荐范围另列 |
| 反馈电压 | VFB | 0.581 / 0.596 / 0.611 V | **VIN = 12 V** | 5.5 p.5（6.3.7 p.11） | 反馈分压极限；**只在 12 V 条件有效** |
| 开关频率 | fSW | 290 / 400 / 510 kHz | 5.5 表头条件（TJ −40~125 °C，VIN 4.5–28 V） | 5.5 p.5 | 电感纹波包络（下限 290 k、上限 510 k） |
| 额定连续输出电流 | IOUT | **3 A** | 持续输出能力；按工况持续电流之和核对，**不超过（≤）3 A**；3.00 A 为零余量边界（PASS，提示热设计待验证） | 6.1 Overview p.8；1 Features p.1；Table 7-1 p.14 | 独立于高/低侧保护限流阈值；缺资料未定，不默认合格 |
| 高侧峰值限流 | I(LIM_HS) | 4 / 5 / 6 A | 最大电感峰值电流 | 5.5 p.5 | 峰值最大 vs **4.0 A**（min） |
| 低侧谷值限流 | I(LIM_LS) | 3.1 / 4 / 5.5 A | 最大电感谷值电流 | 5.5 p.5；6.3.11.2 p.12 | 谷值最高 vs **3.1 A**（min） |
| 脉冲跳跃阈值 | I(SKIP) | – / 0.5 / – A | VIN=12V, VOUT=5V, L=10µH，脚注 Not production tested | 5.5 p.5；6.3.2 p.9-10 | 仅轻载提示，不作保证判定 |
| 输入去耦建议 | CIN | 陶瓷 **> 10 µF**（严格大于） | 7.2 典型应用；介质须为陶瓷；另要求耐压 > 实际最大输入电压（VINmax + ΔVIN/2，p.15） | 7.2.3.1 p.15 | 输入陶瓷有效容量 / 耐压核对；参考建议 |
| 输出电容推荐表 | COUT | 5 V 输出：44 µF（1.8/2.5/3.3/5/12 V 五行） | 7.2 典型应用；典型推荐起点，不是器件规格保证；需另计 aging/温度/DC bias 降额 | Table 7-2 p.18；7.2.3.5.2 p.17 | 输出电容有效容量**项目筛查**；参考建议 |
| 自举电容 | CBOOT | 0.1 µF 陶瓷 | 必须接 BOOT–SW | 7.2.3.2 p.15 | 记录在库；**本引擎未核对** |

**明确不做的外推**：手册只在 VIN = 12 V 给出 VFB 行，没有 9–16 V 全范围的 VFB 保证限值。
反馈分压的极限数值照算并展示，但按输入范围与 VFB 测试条件范围的关系给出不同证据等级：

- 输入范围完全被覆盖（如 12–12 V）：条件覆盖项 PASS；负余量是确定 FAIL。
- 输入范围与测试条件范围**有交集但不完全覆盖**（如 10–16 V 或 9–16 V）：覆盖区间内的负余量可独立证明不满足，
  保留为 FAIL 证据；条件覆盖项 UNDETERMINED，其他未覆盖输入范围仍单列未定 → 模块与整体为混合（UNDETERMINED、退出 2、`mixed=true`）。
- 输入范围与测试条件范围**完全不相交**（如 15–16 V 或 9–11 V）：所有负余量只是外推风险提示，
  对应子项标 UNDETERMINED（保留数值与 `risk` 提示），**不计入 `known_failures`**、整体 UNDETERMINED、退出 2。

## 4. 计算模型与判定规则

### 4.1 反馈分压（`feedback_voltage` / `voltage_budget`）

- `VOUT = VFB × (1 + R_top / R_bottom)`（手册 Equation 3，6.3.8 p.11）
- 标称：`VFB_typ × (1 + R_top/R_bottom)`；下限：`VFB_min × (1 + R_top(1−tol_top) / (R_bottom(1+tol_bottom)))`；
  上限：`VFB_max × (1 + R_top(1+tol_top) / (R_bottom(1−tol_bottom)))`。
- **下限余量 = 源端最低 − 负载要求下限**；**上限余量 = 允许最高 − 源端最高**（多负载取最紧窗口：
  要求下限 = max(v_min)，允许最高 = min(v_max)，并逐负载给出明细）。
- 余量为负且在 VFB 测试条件覆盖/相交的输入点成立 → 该项 FAIL，并标明是下限侧、上限侧还是**两侧**：
  属于源端误差超标，**不能靠加宽 PCB 走线解决**。
- **走线预算与走线损耗分开**：上下限余量本身就是“还剩多少走线压降预算”；提供 `spec.trace.drop_v` 时
  `剩余 = 下限余量 − 实际压降`（只在走线项里相减一次，源端误差已含在余量里，**不重复扣除**）；
  上限侧不扣走线压降（压降只会降低负载端电压）。未给 `drop_v` 时只报预算、`participates_in_verdict=false`，
  不参与整体判定。
- 运行示例（VIN 12–12 V，±0.1%）：标称 5.000440 V，极限 4.866011~5.135330 V，下限余量 +16.011 mV，上限余量 +14.670 mV。
  ±1%：4.789568~5.217508 V，下限余量 −60.432 mV、上限余量 −67.508 mV，两侧均标风险（12–12 V 完全覆盖 → 确定 FAIL）。
- 每个反馈子项带 `evidence`：`guaranteed_vfb_test_condition`（确定证据）或 `extrapolation_only`（外推提示）。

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
- 纯数学函数 `ccm_point` / `inductor_envelope` 不读取芯片库，允许超额定连续电流试算；
  额定连续输出电流只在完整分析（`analyze`）的源端工况检查中核对。

### 4.3 输入/输出电容（`capacitors`）

- **输入电容耐压（器件额定，`limit_kind=device_rating`）**：额定电压必须**大于**实际最大输入电压（7.2.3.1 p.15）。
  - 给定 `spec.input.delta_vin_pp_v`（峰峰纹波）：按手册取 `VINmax + ΔVIN/2`；
  - 给定 `spec.input.vin_peak_v`（实际峰值）：直接采用，**不重复叠加** ΔVIN/2；
  - 两者都未给：只按直流 `VINmax` 做初筛。若最小耐压 ≤ VINmax，保留**已知欠压额定 FAIL**；
    否则标 UNDETERMINED，提示完整峰值未验证，不判 PASS。
- **输出电容耐压（器件额定，`limit_kind=device_rating`）**：
  - 输入范围覆盖 VFB 测试条件（如 12–12 V）且分压数据完整：采用可证实的**源端最高电压上界**
    `VFB_max × (1 + R_top(1+tol)/(R_bottom(1−tol)))`（例如 5.135330 V）；输出电容位于本地输出端，
    **不扣除负载走线压降**；耐压 ≤ 该上界 → FAIL（例：5.1 V 耐压 vs 5.135330 V → FAIL）。
  - **部分覆盖（V0.2.2）**：输入范围包含 VFB 测试条件点（12 V）但未完全覆盖（如 9–16 V）：按 12 V 点最坏组合
    源端上界核对；耐压 ≤ 该上界 → `output_voltage_rating` FAIL（标明是 12 V 条件点的最坏组合风险，
    不代表实物必然出现该电压），另加 `output_voltage_rating_coverage` UNDETERMINED（其余范围未定）→ 模块/整体
    混合（rc2、mixed=true、known_failures 含 output_voltage_rating）；耐压 > 该上界 → 只标 UNDETERMINED
    （不得把局部条件点通过当作全范围保证）。
  - 完全不含 12 V（如 15–16 V）或缺分压数据：只按标称 `v_nominal` 做初筛；耐压 ≤ 标称 → 保留已知欠压额定 FAIL；
    耐压 > 标称 → UNDETERMINED（不得把负载允许上限当作器件实际最高电压，也不判 PASS）；完全不含 12 V 时
    注明 12 V 点限值仅作参考外推。
- **输入陶瓷去耦建议（原厂参考建议，`limit_kind=reference_recommendation`）**：
  7.2.3.1 p.15 原文 “TI recommends a ceramic capacitor over 10uF” → **严格大于 10 µF**（等于 10 µF 不满足）。
  只统计已确认陶瓷介质（`dielectric` 按规范化词表识别 ceramic/X7R/X5R/X6S/X7T/X8R/C0G/NP0/Y5V/MLCC 等）的去耦电容有效容量；
  其他介质（电解/钽/薄膜等）不计入；**V0.2.2**：否定（non-ceramic/not ceramic/ceramic-free/without ceramic）
  归为非陶瓷、不算陶瓷正例；unknown/unspecified/冲突（如 X7R/electrolytic）/无法识别 → 未确认，不判达标（UNDETERMINED）；
  已确认陶瓷且有效容量满足才 PASS；标称已不可能超过 10 µF、或已确认陶瓷有效容量不足 → FAIL，
  note 明确写“参考建议不满足，不等同于器件额定超限或电路失效”。缺 `effective_capacitance_f` 时按标称判断能否确定失败，
  否则未定；**不虚构降额比例**。
- **输出电容容量（原厂推荐起点，`limit_kind=reference_recommendation`）**：
  按有效容量对照 Table 7-2（5 V → 44 µF；表只覆盖 1.8/2.5/3.3/5/12 V，其它输出不推定 → 未定）。
  该对照是**项目筛查策略**（`screening.strategy=effective_capacitance_vs_table_7_2`，来源 Table 7-2 p.18），
  达到 44 µF 即 PASS；低于则由有效容量/标称给出 FAIL，但 note 与字段明确区分：
  “参考建议不满足，不等同于器件额定超限，也不能据此直接声称电路失效；请按 Eq 11–13 与实测确认”。
  缺 `effective_capacitance_f`：标称 < 推荐值 → FAIL；否则 UNDETERMINED。
- 结果同时给出 `recommendation_failures` 列表（`limit_kind=reference_recommendation` 的 FAIL 路径），
  与器件额定超限（`device_rating`）分开；器件额定超限才意味着超出器件规格。
- 只核对输入/输出电容；BOOT 电容、ΔVIN 求解、输入 RMS 纹波电流、Eq 11–13 输出纹波/ESR、环路与 EMI 未覆盖。

### 4.4 源端工况（`operating_conditions`，始终核对）

- 输入范围须在芯片推荐工作条件（4.5–28 V）内，否则 FAIL（超出绝对最大 30 V 时提示可能永久损坏）。
- **输入节点峰值（V0.2.2 新增，所有检查组合均核对）**：复用峰值来源（显式 `vin_peak_v` 优先，其次
  `VINmax + ΔVIN/2`），在源端工况独立与芯片绝对最大额定输入（30 V，5.1 p.4）比较；超过绝对最大值 →
  子项 `input_voltage_peak` FAIL（`severity=hard_failure`，记录峰值、来源、限值，写入 known_failures，
  不能被其他未定项掩盖）；峰值在推荐上限 28 V 与绝对最大 30 V 之间 → FAIL（`severity=recommended_exceeded`，
  未超绝对最大但不保证正常工作）；未给峰值/纹波 → 仅说明直流筛查范围，`participates_in_verdict=false`，
  不凭空制造瞬态值。直流推荐区间（`input_voltage_range`）与绝对最大额定分开记录。
- 有输出标称时核对降压拓扑余量：输入下限 > 输出标称，否则 FAIL（压差/100% 占空比区未建模）。
- **额定连续输出电流**：从芯片库 `parameters.iout_continuous_a.value` 读取（TPS54302 为 3 A）。
  - 按**每个工况**对负载持续电流求和，与额定值比较，**不超过（≤）额定值**即 PASS（2.99 A 余 0.01 A；
    3.00 A 余 0 → PASS，提示“已达额定上限，零余量，热设计待验证”，不标为超出芯片能力；3.01 A 超限 → FAIL），
    记录 `case_id`、`value_a`、`limit_a`、`margin_a`。如需工程降额应另列独立策略，不改变手册规格。
  - 不同工况中互斥的负载不相加（只按工况内实际同时工作的负载求和）。
  - 芯片库缺少该参数或数值无效 → 子项 UNDETERMINED，记入 `missing_data`，**不默认合格**。
  - 低于或等于额定值只说明未超额定电流，**不代表通过温升、散热或热设计核查**（手册未给降额曲线）。
  - 高侧峰值限流 I(LIM_HS) 与低侧谷值限流 I(LIM_LS) 是另外两类保护限流约束，在电感检查中核对，
    不能替代连续输出电流额定。

## 5. 输出

- 可读摘要（stdout）：源端工况、负载工况（持续电流 + 峰值另列）、反馈分压（标称/极限/余量/走线预算/
  条件覆盖/风险/外推提示）、电感（包络角点、各工况限值对照、不适用原因）、电容（介质、各项核对）、
  缺失数据、结论（含参考建议不满足项列表）。展示值舍入（V 6 位小数、mV 3 位小数、A 6 位小数）；
  **机器 JSON 保留未舍入值**。
- 机器 JSON（`--json OUT`，schema `voltreach.buck.result.v1`）主要字段：
  `status / exit_code / mixed / known_fail / known_failures / recommendation_failures / chip / scope / inputs /
  cases / checks / missing_data / not_covered / notes / sources`；
  各检查项带 `status / mixed / items`；电容子项带 `limit_kind`（`device_rating` 或 `reference_recommendation`）与
  `recommendation` / `screening` / `evidence` 等说明；输入错误时为 `status: "ERROR"` + `errors[]`
  （`code/field/reason/hint`）。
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
| B07 | 区间颠倒 / 大小关系不成立（v_min > v_max、峰值 < 持续电流、`vin_peak_v < v_max` 等） |
| B08 | 不合理公差（< 0 或 > 0.5） |
| B09 | 芯片参数库加载 / 校验失败、型号不一致 |
| B10 | 工况固定 `vin_v` / `fsw_hz` 超出规格或芯片手册范围 |
| B11 | 命令行参数错误 |

## 7. 示例输入与预期

| 文件（相对仓库根） | 请求范围 | 结果 | 说明 |
|---|---|---|---|
| `design/examples/tps54302_5v_feedback_12v.json` | feedback | PASS，退出 0 | 12 V 条件点 ±0.1%：5.000440 V，4.866011~5.135330 V，下限余量 +16.011 mV |
| `design/examples/tps54302_5v_feedback_tol1pct.json` | feedback | FAIL，退出 1 | ±1%：4.789568~5.217508 V，两侧余量均负，12 V 条件覆盖 → 确定 FAIL 并标“不能靠加宽走线解决” |
| `design/examples/tps54302_5v_reference.json` | 全部三项 | UNDETERMINED（混合），退出 2 | 反馈：数值在窗口内，但 9–16 V 未覆盖 12 V 条件 → 未定；走线 10 mV 后剩 +6.011 mV。电感：A 单开 0.5 A 最大纹波角谷值 < 0 → NOT_APPLICABLE；B 单开、同时 2 A PASS。电容：输入 ΔVIN=0.4 Vpp → 上界 16.2 V < 35 V PASS；输入 10 µF 不满足陶瓷去耦 >10 µF → 参考建议 FAIL；输出耐压因输入范围仅部分覆盖 VFB 条件（12 V 点可证上界 5.135 V < 25 V、其余未覆盖）→ 未定；输出有效容量缺数据 → 未定。整体混合（已知 FAIL 保留） |
| `design/examples/tps54302_5v_ccm_point.json` | inductor | PASS，退出 0 | 固定 VIN 16 V、fSW 290 kHz、L 8 µH（容差 0）、Iout 2 A：ΔIL 1.481681 A，峰值 2.740841 A，谷值 1.259159 A，RMS 2.045226 A |

## 8. 未覆盖 / 不承诺

展频调制（手册未给参数）；环路稳定性、瞬态、EMI、效率、热；**额定连续输出电流核对不等于温升/热设计核查**；
温度/老化降额外推（只采用输入给出的有效值）；BOOT 电容、ΔVIN 求解、输入电容 RMS 纹波电流；
DCM 模型（仅明确“不适用”）；实测/EDA 数据。
工具只给出解析结果与数据手册限值对照，不替代原厂确认与实测。

## 9. 新增一款芯片

1. 复制 `design/chips/tps54302.json` 为新文件，按数据手册填 `parameters`（`vfb`、`vin_recommended`、`fsw_hz`、
   `ilimit_high_peak_a`、`ilimit_low_valley_a`、`iout_continuous_a`，可选 `vin_abs_max`、`pulse_skip_peak_threshold_a`）与
   `application_recommendations`（`input_decoupling` 含 `ceramic_min_farad`/`comparator`/`requires_ceramic`、
   `output_table` 等）；每项写明数值、单位、页码、测试条件与适用说明；手册没给的值写 `null` 并在 `notes` 说明，不得编造。
   `iout_continuous_a` 需含 `value/unit="A"/section/page/notes`；缺失时加载不报错但判定会标未定、不默认合格。
2. 设计 JSON 的 `chip.library` / `chip.model` 指向新库即可，**不改 `verify/buck.py`**。
3. `vfb.test_conditions.applies_over_vin_range_v` 必须如实填写（只在单点测试就写 `[12, 12]` 之类）；
   该范围决定外推证据等级与输出电容可证实的最高电压是否可用。

## 10. V0.2.1 判定口径变更摘要（相对 V0.2）

| 项目 | V0.2 旧行为 | V0.2.1 新行为 | 依据 |
|---|---|---|---|
| 持续输出电流 | 仅核对高低侧限流与电感电流，3.2 A 可 PASS | 独立读取额定连续电流 3 A，按工况求和，严格小于才 PASS；缺资料未定；互斥负载不相加 | 手册 p.8 6.1；p.1 Features；p.14 Table 7-1；16 号单 A |
| 输出电容耐压 | 只与标称输出电压 5 V 比较；未覆盖条件也 PASS | 条件覆盖时用源端最高电压上界（5.135330 V）；仅标称时只做初筛/未定；已知低于标称仍 FAIL | 16 号单 B |
| 输入电容耐压 | 只与 VINmax 比较并提示未算纹波 | 给定 ΔVIN/峰值时按 VINmax + ΔVIN/2 或实际峰值核对；未知时直流初筛并标未定；已知欠压仍 FAIL | 手册 p.15；16 号单 B |
| 输入陶瓷去耦建议 | 有效容量 `≥ 10 µF`，不区分介质 | 严格 `> 10 µF`，只计已确认陶瓷介质；介质未确认不判达标；标注参考建议 | 手册 p.15 “over 10uF”；16 号单 C |
| Table 7-2 输出容量 | 未区分建议与额定 | 仍按有效容量对照，但标为项目筛查策略/参考建议，不声称电路失效；与器件额定超限分开 | 16 号单 C |
| 同模块 FAIL+未定 | `_combine` 折叠成 FAIL，整体 mixed=false 退出 1 | 保留混合：模块/整体 UNDETERMINED、退出 2、mixed=true、已知 FAIL 保留；纯 FAIL 仍退出 1 | 16 号单 D |
| 外推负余量 | 完全不含 12 V 范围也按 FAIL 写入 known_failures | 完全不相交时负余量仅风险提示、未定、不写入 known_failures；范围含 12 V 时保留该点证据，其余未覆盖仍单列 | 16 号单 E |

## 11. V0.2.2 定向补修摘要（相对 V0.2.1，依据 18 号单）

| 项目 | V0.2.1 旧行为 | V0.2.2 新行为 | 依据 |
|---|---|---|---|
| 输入峰值 vs 芯片绝对最大 | 仅电容核对输入电压；31 V 峰值输入配 35 V 电容时综合 PASS | 源端工况独立核对同一节点峰值（显式优先/纹波推算；所有检查组合），> 30 V 硬性失败并写明来源限值；未给峰值不凭空制造 | 手册 p.4 5.1；18 号单 A |
| 3.00 A 额定边界 | 持续电流必须严格小于 3 A，3.00 A 标 FAIL | 按 ≤ 额定值：3.00 A PASS、余量 0，提示“已达额定上限，零余量，热设计待验证”；3.01 A FAIL；保护限流判据不变 | 手册 p.8/p.14；18 号单 B |
| 部分覆盖输出耐压 | 9–16 V + 5.10 V 电容只有未定、无已知失败 | 包含 12 V 条件点时保留该点最坏组合风险 FAIL（不称实物必然），其余范围未定 → 整体 rc2 mixed=true，known_failures 含 output_voltage_rating；15–16 V 仍仅参考外推 | 手册 p.5；18 号单 C |
| 电容介质分类 | 子串匹配：non-ceramic / not ceramic 误判为陶瓷 PASS | 规范化词表：否定归非陶瓷不算陶瓷；unknown/冲突/无法识别 → 未定；保留 X7R 正例、电解负例 | 18 号单 D；手册 p.15 |


## 12. V0.3 原理图自动生成摘要（本地提交 `234909b`）

V0.3 不改动 V0.2.2 计算引擎的判定口径，而是在其上新增原理图交付链路：

| 模块 | 作用 |
|---|---|
| `verify/sch_spec.py` | 请求文本 → 确定性规格 JSON；V0.2.2 引擎计算结果 → 闸门（ALLOW_DRAFT / BLOCK）；变更用例回写显示值 |
| `verify/sch_plan.py` | 受控拓扑 11 器件 / 6 网络 / 1 有意悬空（U1.5）；布局与 16 条网络折线（覆盖 46 段导线）；离线几何/交叉/连通检查 |
| `verify/sch_js/*.js` | 官方 CLI `invoke` 下的编辑器脚本：放置、`getGeometry` 回读、按实际端点连线、NoConnect、文字、保存前/重开采集（网表/ERC/属性/BOM/PNG） |
| `verify/sch_compare.py` | 按「位号.脚号」比较连通分组（无极性两端器件允许互换）、网络名、属性与 ERC 汇总、反例网表副本 |
| `verify/sch_gen.py` | 入口命令 `extract/gate/plan/generate/verify/counterexamples/manifest`；三种运行模式与会话归属登记 |

关键口径：

- 31 V 输入峰值 → 闸门在调用 EDA 前 BLOCK（退出 3、零写入）；反馈上臂公差变更（如 0.002）
  重算生成值与显示值（`73.9kΩ ±0.2%`）后仍允许草稿。
- 判定基准：`acceptance`/`background` 以保存→关闭→重开后的网表为准；`visible` 以同一会话保存后
  经官方持久化/一致性等待读取的结果为准（仅开发展示，不降低验收标准）。
- 反例自检：FB/SW 互换、断开 C2 一端、合并 VIN 与 VOUT 均须检出；仅改网络名正例须通过。
- 无源器件仅为数学输入，原理图属性「参数待选型」，不构成可生产 BOM。
