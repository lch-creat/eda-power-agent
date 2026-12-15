# HANDOFF —— 给接手的 AI / 评审

> 这份文件不依赖任何聊天记录。只看它 + 仓库就能知道项目到哪一步、诺言兑现了什么、哪里还没兑现。
> 最后更新：2026-12-15（对应提交 `0255e1d`）。

## 0. 一句话定位（已冻结，不要再改方向）

> **把网表里抽象的网络，变成板上有长度、有宽度、有电流、有余量的实体，摆在眼前。**

`GND` 三个字母本身没有物理量。这个工具把它变成：一条 591 mil 长、10 mil 宽的铜，
1 A 流过升到 13.2 °C，离 10 °C 准则差 3.2 °C，这一段自己吃掉 29 mV。

在实体化之上回答两件事，缺一不可：
1. **够不够** —— 按 IPC-2221 逐段算温升
2. **改不改得动** —— 在嘉立创工艺约束（间距 / 铜厚）里能不能做出来，必要时直接在 EDA 里改、复检、撤销

**边界**：不做通用 DRC、不做 SPICE / 纹波 / 环路、不做原理图拓扑对错。
不作「一块 555 板的检查器」—— 那是官方练习题，不是作品。作品是这套能力，案例只是验证对象。

## 1. 在哪里

| 项 | 值 |
|---|---|
| 项目根 | `../eda-power-agent` |
| 赛事目录 | `../contest\报名立项文案.md`（v3，**内容已落后于实现**，见 §6） |
| GitHub | https://github.com/lch-creat/eda-power-agent （MIT） |
| 本地 / 远程 | **21 个提交，11 个未推**（`origin/main` 停在 `7a1969a`） |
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

- case1（555 锂电，1 A）：**153 段**载 1 A 的铜全部 10 mil → 13.2 °C，档位 **MARGINAL**；需要 11.83 mil。
- 这块板**加不宽**：实测 153 段改到 12 mil → DRC 从 **2 处变 60 处**（新增 58 条 Track↔Track 间距）；
  回退后 DRC 精确回到 2 处。Track-Track 规则 4.02 mil，10 mil 时间距 5.66 mil，
  **单向最多加到 11.64 mil，比 IPC 需宽只差 0.19 mil** → 13.2 °C 是几何极限，不是设计疏忽。
  要严格 ≤10 °C 唯一不动几何的解：**1 oz → 2 oz**（同 10 mil 降到 4.2 °C）。
- case2（多路输出，1 A）：**四路里 1 路 MARGINAL（10 mil → 13.2 °C）、3 路 OK（2.9~4.2 °C）**
  → 证明不是"全红报警器"。
- 三层口径（**最容易犯的错**）：**电流走「段」，不走「网络」**。
  段→温升/该段压降可算；路径→串联相加才是压降（`chain.py`）；网络→只是索引，**不能相加**。
  case1 的 GND 全网 80 段相加是 370 mV（无物理意义），真实路径 95 mV/路，并联后 ≈48 mV（高估 7.7 倍）。

### 还没做（诚实清单）

| # | 缺口 | 说明 |
|---|---|---|
| 1 | **铺铜载流不核算** | 最大缺口。case4（20 A）/case5（100 A）电流基本在铺铜里，`chain.py` 只能拒绝。这是已知边界，不是 bug |
| 2 | 过孔载流、`bounds.py` 断头判定不认铺铜 | 已知 |
| 3 | case3/4/5 无 `case.json`（电流清单）与 `expected.txt` | 只有 `geo.json` + `RUN-LOG.md`；案例完备度不齐 |
| 4 | 实体图只做了 case1/case2 | case3/4/5 未出图（case4 的图应是"我看不见铺铜里的大电流"的边界证据） |
| 5 | 异常处理证据 0/4 | 公告点名要"遇到不支持的情况如何处理"，文案写了四种拒绝场景，**一次都没实测** |
| 6 | 视频 | 无 |
| 7 | 报名/中期文案 v3 与实现脱节 | 见 §6 |
| 8 | 判定档位只在 `entity.py` 里分了四档；`ampacity.py` 仍是二档（PASS/FAIL） | 未统一 |

## 3. 文件地图（仓库 42 个文件）

```
README.md              项目说明（开头第一句就是定位）
SKILL.md               给大模型的判断规则（作品核心之一：判断而不是转述脚本）
HANDOFF.md             本文件
LICENSE                MIT
docs/pitfalls.md       21 条一手踩坑

collect/               采集（三条路线）
  eproj2geo.py           .epro / 工程备份 zip → geo.json（纯 Python）
  kicad2geo.py           .kicad_pcb → geo.json（mm→mil、y 翻转、多层、zone 回退）
  dump_geo_live.js       在活着的 EDA 会话里取真实几何
  dump_geo.js            旧版（保留）

verify/                测量
  report.py              总入口（run 全部检查；支持传案例目录；崩溃报 ERROR 不报 FAIL）
  connectivity.py        并查集判连通（含同网铺铜相邻、通孔焊盘贯穿）
  ampacity.py            IPC-2221 逐段温升（--dt / --oz / --inner）
  bounds.py              越界 / 断头（判定阈值 0.6 mil）
  chain.py               按引脚走真实铜的分支级路径审计（算路径电阻/压降）
  netlist.py             Protel 网表 → 引脚归属
  geom.py                几何工具
  entity.py              网络 → 段级实体档案（四档：OK / MARGINAL / FAIL / NO_CURRENT）
  overlay.py             几何图 / 实体图（--entity 着色、悬停、最差 8 段定位）

act/                   写路径（在 EDA 里改板）
  drc.js                 取 DRC 基线（checkDetailed().totalCount）
  widen.js               按目标线宽改板，回传 undo 清单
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

# A. 核心结论：三项检查（case1，1 A 锂电）
python verify/report.py cases/case1-555-lipo/geo-live.json
#   预期: connectivity PASS / ampacity FAIL(153 段, 13.2°C) / bounds FAIL(死支)

# B. 实体化：段级表 + 图
python verify/entity.py cases/case1-555-lipo/geo-live.json --json /tmp/e.json
python verify/overlay.py cases/case1-555-lipo/geo-live.json -o /tmp/e.html --entity /tmp/e.json
#   用浏览器打开 /tmp/e.html：悬停任意铜段出卡；点「吃压降最多的 8 段」定位

# C. 多案例分辨力
python verify/report.py cases/case2-newpower/geo.json      # 1 路 MARGINAL + 3 路 OK
python verify/chain.py  cases/case1-555-lipo/geo-live.json --chain cases/case1-555-lipo/chain.json

# D. 只在有 EDA 时：写路径（会真的改工程，务必先备份工程目录！）
lceda-pro open --path "<工程>.eprj3"          # 记下 sessionId
lceda-pro invoke --session <id> --code-file act/drc.js
lceda-pro invoke --session <id> --code-file act/widen.js \
   --args '{"targets":{"GND":12,"VBUS":12,"VBAT":12,"B_NEG":12}}'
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
4. **`chain.py` 不做并联分流**：每条路径都按给定电流算，所以两路并联的 GND 它报 95 mV/路，
   真实是各 0.5 A。它给的是"单路径上界"，不是网络真实压降。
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
- 「153 段超 10 °C 准则」的叙事会被问「那你改啊」—— 要补：几何上限 11.64 mil、加宽会爆 DRC、
  唯一解是 2 oz。这条已在 `LIVE-EDIT-LOG.md`，要搬进文案。

## 7. 待办（按阻断程度）

1. **推 11 个提交**（需要用户点头；`git push origin main`）
2. case3/4/5 的边界与拒绝证据 + 实体图（尤其 case4：证明"铺铜里的大电流我看不见"）
3. 异常处理证据 4 条（四种拒绝场景各跑一次，留原始输出）
4. 文案 v4（按 §6 改）
5. 视频（≤3 分钟）：五个镜头见下
6. 目标验收表（四要素：输入 / EDA 操作 / 输出 / 验收方法）

视频五个镜头：① DRC 全绿但不回答"铜够不够" ② 一条命令 → 实体表 + 图（悬停、点最差段）
③ EDA 里改 153 段 → DRC 2→60 → 回退 → 回到 2 ④ 结论"改不动，只能 2 oz"
⑤ 换一块 20 A 开源板 → 它直接说"电流在铺铜里，我不核算"。

## 8. 纪律（接手者请遵守）

- **不要在声明里写"已验证"而实际没跑**。本仓库每条结论都附命令与输出。
- **不要为了凑数把 case3/4/5 硬填电流**。硬给 case4 整板 20 A 会得出"所有走线欠宽"的荒谬结论；
  它们的价值是证明工具知道自己在哪儿不适用。
- **改板工具必须能回退**；动用户工程前先复制目录；`open` 过的会话必须 `close --destroy`。
- **压降不能取网络相加**（见 §2 三层口径）。
- 不主动推 GitHub，需用户确认。
- 不要改 `.workbuddy/` 目录。
