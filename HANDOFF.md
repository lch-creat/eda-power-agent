# HANDOFF —— 给接手的 AI / 评审

> 这份文件不依赖任何聊天记录。只看它 + 仓库就能知道项目到哪一步、诺言兑现了什么、哪里还没兑现。
> 最后更新：2026-12-16（V0.1 开发收尾；基线 `ad9fd31`；本地提交见 §0.5，未 push）。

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

## 1. 在哪里

| 项 | 值 |
|---|---|
| 项目根 | `../eda-power-agent` |
| 赛事目录 | `../contest\报名立项文案.md`（v3，**内容已落后于实现**，见 §6） |
| GitHub | https://github.com/lch-creat/eda-power-agent （MIT） |
| 本地 / 远程 | **27 个提交，17 个未推**（`origin/main` 停在 `7a1969a`；含 V0.1 文档收尾提交） |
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
tests/test_v01.py      V0.1 Python 回归测试（unittest，31 项）
tests/test_widen.js    Node 内存模拟 EDA 写操作（19 项）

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

# 0. V0.1 验收（不连 EDA、不写工程）
python "%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/audit_checks.py" .
#   预期: 11 项全 PASS，退出 0
python -m unittest discover -s tests -v          # 31 项 OK
node tests/test_widen.js                         # 19 项通过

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

1. **等待技术负责人独立验收 V0.1**；验收前不要自行进入 V0.2（Buck 参数计算、铜面网格、复杂分流求解均未做）
2. **推 17 个提交**（需要用户点头；`git push origin main`；不自行推送）
3. V0.1 未验证项：真实 `act/widen.js` 写板未在本轮执行（沙箱限制，仅内存模拟）；
   case4/case5 的 `SUSPECT_SHORT` 需对照原工程判断是数据几何重叠还是设计短路；铺铜真实载流未建模
4. case3/4/5 的边界与拒绝证据 + 实体图（尤其 case4：证明"铺铜里的大电流我看不见"）
5. 异常处理证据 4 条（四种拒绝场景各跑一次，留原始输出）
6. 文案 v4（按 §6 改）
7. 视频（≤2 分钟）：五个镜头见下
8. 目标验收表（四要素：输入 / EDA 操作 / 输出 / 验收方法）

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
