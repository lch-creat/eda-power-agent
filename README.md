# 电之所至 VoltReach · 电源设计与供电余量分析

想知道一块板还能加多少负载，先确认电源输出有多少余量，再看正线和回流用了多少。只要有一条必需路径没算清，就把缺口留在报告里。

## 第一次使用

需要 Python 3.10 或更高版本。先在终端运行下列命令。前两步下载源码并进入项目目录，第三步使用仓库自带样例，无需打开 EDA。

~~~sh
git clone https://github.com/lch-creat/eda-power-agent.git
cd eda-power-agent
python -B verify/joint_review.py --net tests/fixtures/tps54302_review.net --pcb tests/fixtures/v05_compat_v042_snapshot.json --config design/examples/joint_review.json --out out/joint-first
~~~

用浏览器打开 `out/joint-first/review.html`。再次运行时换一个新的输出目录。使用支持本地 Skill 的 Agent 时，让它加载仓库根目录的 [SKILL.md](SKILL.md)，并允许它运行本地 Python 脚本。可以先说「用自带的配电板案例，检查双开时哪一路先欠压，解释还可以增加多少电流」。

## 用自己的板子看反馈和布局

需要嘉立创 EDA 专业版及可用的 CLI。同一工程限单页原理图、单块 PCB，引脚与焊盘需一一对应。先点原理图画布，运行第一行。再点同一工程的 PCB 画布，运行第二行。两次之间暂停编辑。

~~~sh
python -B verify/current_sheet.py --component-view --out out/my-page.json
python -B verify/workbench.py --current --sheet out/my-page.json --out out/my-board
~~~

打开 `out/my-board/index.html`。只看 PCB 时可省略第一行和第二行的 `--sheet out/my-page.json`，此时不核对料号。没有唯一窗口时先用 `python -B verify/current_board.py --list` 确认会话。

| 想知道什么 | 在哪里看 |
|---|---|
| 哪个转换级给哪一路供电 | 电源树 → 转换路径，点击芯片与输出网络 |
| 图纸阻值和料号能否算出相同输出 | 电源树 → 反馈与布局，核对上下臂、参考电压和资料来源 |
| 只换一颗反馈电阻会怎样 | 展开修改预览，输入目标，比较理论解、相邻 E24 和分压电流 |
| 反馈和开关网络哪里靠得近 | 点击同层最近位置。仅比较已采集的走线和可用填充轮廓 |
| 负载接地点会影响另一路吗 | 按 [双路说明](docs/DUAL_DC.md) 核实端点与工况，再附加条件重算 |

以上入口只读。页面中的阻值推算不会改板，也不会替换双路工况。双路数值模型另需 NumPy 和 SciPy。工作台的器件覆盖、计算边界和离线验证见 [工作台说明](docs/WORKBENCH.md)。采集的原理图、工程快照和报告可能包含设计资料，请在本地保存。

## 供电分析工作台

打开本次分析生成的 `voltreach_report.html`，在电源树、原理图示意、PCB 路径和工况对比中切换。选取一个负载查看正负焊盘，点共用段看电流和压降。观察负载与调节目标可以不同。更换表笔参考点只改变正负端读数，端电压保持不变。

选择双开工况，观察 A，把 B 从 1.5 A 拖到 1 A，可在下方离线配电例子中看见 A 恢复 10 mV。点击“还原工况”返回正式值。未给定的额定值、热与瞬态要求不计入电压结论。原理图示意来自配置端点，不能用于确认原始图页上的元件位置或内部接线。详见 [工作台框架](docs/WORKBENCH.md)。

## 真实原理图和 PCB 双向查线

缺少负载参数时也可以查线。只支持同一个嘉立创专业版工程内的单图页、单 PCB、位号唯一、引脚与焊盘一一对应。命令从仓库根目录运行，输出路径须为新文件。先在编辑器点原理图画布，执行第一条。再点同一工程的 PCB 画布，执行第二条。多窗口可先用 `current_board.py --list`，给两条采集命令加同一个 `--session`。两次采集中间不要编辑。

```sh
python -B verify/current_sheet.py --out out/page.json
python -B verify/current_board.py --out out/pcb.json
python -B verify/sheet_link.py --sheet out/page.json --snapshot out/pcb.json --out out/pins.html
```

点原图符号、引脚或 PCB 焊盘即可互相定位。点击器件本体默认选择其首个引脚，精确定位请选引脚。橙色为选中脚，青色为同网对象。图页是 EDA 原生区域渲染，定位靠源数据坐标和结构化网表。板图只展示走线和焊盘中心，不能据此判断铜面、过孔导通或电流分布。

如已用同一份 PCB JSON 完成供电分析，可把图页加入工作台。

```sh
python -B verify/sheet_link.py --sheet out/page.json --snapshot out/pcb.json --result out/analysis/result.json --out out/linked.html
```

`--result` 指向已有分析输出，替换为实际路径。程序复核工程 ID、PCB ID、位号集合、脚号、网络和 PCB 快照摘要。校验不能证明两次采集之间没有改动元件参数，修改后应重新采集。只有联动页时可不提供电流。生成成功不代表电气通过。运行时不改动 EDA，也不会把网页点击回写到 EDA。图纸和报告含设计内容，勿上传用户私有工程。

## 直接读取当前打开的嘉立创 PCB

当用户说“看一下我现在打开的板子”，先使用本地 CLI 查询可见窗口。只读已有会话，禁止为了读取而打开、切换、保存或关闭用户的文档。不要从截图猜测走线。

```sh
python -B verify/current_board.py --list
python -B verify/current_board.py --out out/live-first.json
```

- 使用嘉立创专业版，单击目标 PCB 画布。若有多个可见窗口，给第二条命令追加 `--session 会话ID`。缺少 CLI 时用 `--cli` 指向本机可执行文件。可以用 `--net VOUT` 缩小屏幕上的端点列表，保存的仍是整板数据。省略 `--out` 不保存快照。
- 只读最后获得输入焦点的 PCB 标签，连续采集两次并比对。切换文档或数据变化时停止。读取的是当前画布，可能包含未保存编辑，不代表磁盘版本或 DRC 通过。采集期间请暂停编辑，修改后用新的文件名重新读取。
- 流程完成后用下方 `board_intake.py run` 的参数格式，把输入路径换为刚生成的 JSON。让用户确认源与负载、额定值和建模范围。工程包含多块板时仅提供当前板快照。铜面、圆弧、叠层等存在未建模项时仅做端点查看，不能绕过限制给出余量。遇到输出已存在或采集失败，切勿用旧文件代替本次读取。
- 快照和报告含板级设计数据，默认只供本地分析，请勿提交到公开仓库。

## 用自己的 PCB 快照快速分析

可以直接对 Skill 说“看一下这份快照，J1 供电，J2 接 500 mA，J3 接 1.5 A。两路同时开，J3 还能加多少？” 附上本工具回读的 PCB JSON。由助手把已确认的信息转成命令，无需手写两份 JSON。命令本身接收结构化参数。

1. 先运行 `scan`，按网络列出位号和焊盘。大板可加 `--net VOUT` 筛选。不要把所有同网器件都认作负载，也不要从引脚编号猜极性。
2. 核对正负网络、单一电源和两路恒流负载、源端电压窗口、共同的负载允许范围、反馈方式、铜参数及是否存在铺铜。只问缺少的内容。若有已知源电流上限，追加 `--source-max 2A` 等实际约束。远端反馈、铺铜、并联路径以及不同负载窗口不走此快捷入口。
3. 确认后运行 `run`。以下两条命令针对仓库里的演示快照。铜参数依次为厚度 µm、对应温度下电阻率 Ω·m、温度 ℃。示例数值不得默认用于用户工程。

```sh
python -B verify/board_intake.py scan tests/fixtures/v05_case_b_snapshot.json
python -B verify/board_intake.py run tests/fixtures/v05_case_b_snapshot.json --rails VIN GND --source J1 --load A J2 500mA --load B J3 1.5A --vary B --volts 4.95 4.95 --limits 4.85 5.15 --copper 35 1.75e-8 20 --feedback none --explicit-only --out out/board-first
```

`--explicit-only` 表示已确认相关网络没有未采集的铜面，不能根据缺少铺铜字段自行添加。反馈方式 `none` 表示无反馈，`local_pad` 表示源端焊盘本地采样。若位号对应多脚，使用正焊盘/负焊盘，例如 `J2.2/J2.1`。目标名称与 `--load` 的第一个参数一致。

输出到新目录，保留配置、计算明细和 `voltreach_report.html`。先回答双开下的负载电压、谁先触限以及可增加或需减少多少电流。返回 0 表示已建模项目通过，1 表示存在违规，2 表示输入错误或未能判定。示例预期返回 1。缺少的热、器件或电流限制必须另行说明。

## 从两个离线例子开始

在仓库根目录运行，使用 Python 3.10 或更高版本。以下命令只读输入，不打开嘉立创 EDA。

**我画了一块 TPS54302 降压板，哪里值得先查？**

```sh
python -B verify/joint_review.py --net tests/fixtures/tps54302_review.net --pcb tests/fixtures/v05_compat_v042_snapshot.json --config design/examples/joint_review.json --out out/joint-first
```

打开 `out/joint-first/review.html`，点选器件和路径，查看反馈分压、输出压降预算和布局。示例的反馈最坏下限距负载下限只剩约 16 mV，回流模型也不完整。不能据此给整板定额。每次用新输出目录。返回 0 表示已生成待复核结果，2 表示输入或审查受阻。

**已有单源树形配电板，再接 100 mA 能带动吗？**

```sh
python -B verify/power_tree_cli.py --snapshot tests/fixtures/v05_case_b_snapshot.json --config tests/fixtures/v05_case_b_config.json --load-spec tests/fixtures/v06_case_b_load_spec.json --out-dir out/first --html
```

打开 `out/first/voltreach_report.html`，切换到双开，输入增量和希望在各负载电压下限之上再留的毫伏数。这个独立例子中 B 原本已超过模型上界 250 mA，命令预期返回 1，仍会生成报告。试算只改变目标负载，保留其它已开启负载与已知电流限制。页面不改写正式判定或 PCB。

### 换成自己的板子

- 联合审查限当前 TPS54302 双负载拓扑。导出同一版 Protel2 网表和本工具的 PCB 回读 JSON。复制 `design/examples/joint_review.json`，核对位号、正负引脚、EN 悬空意图、工况、器件额定值及来源。仅当确认分析网络没有铺铜等其它导体时设置 `explicit_copper_only=true`。不确定时填 false，跳过正线反求。省略 `--pcb` 可只查网表。
- 配电扩容使用另一个配置格式。按示例分别提供快照、正负根节点和负载配置、源与负载电压范围及已知电流上限。只在单源、恒流、树形回路且数据完整时给出条件区间。接入新支路、改变拓扑或换电源后须重新采集计算。
- 两个例子是不同工程。把结果分为已知风险、条件估算、待补资料。先告诉用户负载端能否满足要求、哪项限制先到，再给端点、图元和假设。没有校核的温升、瞬态和实际器件余量不能算作通过。

> **V0.1 勘误（2026-12-16）**：旧稿中的「真实路径 95 mV/路」「并联后 48 mV」「高估 7.7 倍」
> 「13.2 °C 是几何极限 / 2 oz 是唯一解」「铺铜短路是下界」等结论均已撤销；统一见
> [`docs/ERRATA-V0.1.md`](docs/ERRATA-V0.1.md)。历史运行输出不改，以勘误为准。

`#嘉立创EDA AI生态热身赛`

## 为什么需要「实体化」这一步

用 AI 生成一块能跑的板子，今天已经不难。难的是**看见它到底能不能过电流**。

自动布线器会把整块板的走线设成同一个默认宽度，因为它不知道哪条线要过 1A、哪条只过 1mA。
本项目实测：一块 1A 锂电充电板上，25 个网络、369 段走线的宽度**清一色 10 mil，无一例外**；
其中 VBUS / VBAT / B_NEG / GND 四条 1A 路径共 **153 段全部欠宽**，按 IPC-2221 对应
**13.2°C 温升**，而布线器不会报任何错。

问题是这些数字在报告里躺着，没人会对着一行 `FAIL 153 段` 去想「到底是哪段」。
所以本项目的产出不是「一份体检报告」，而是**一副能看见电流的眼镜**：

- 每个网络一条实体档案（电流 / 段数 / 总长 / 最小宽 / 需宽 / **宽余** / 温升 / **温余** / 压降）
- 板上按档位着色，有电流的铜跳出来，没电流的退到背景
- 鼠标指到哪段，那段自己的宽度、长度、温升、本段压降就在手边
- 「吃压降最多的 8 段」点一下就定位到板上

## 三十秒跑通……

不需要打开 EDA，仓库里带了一块真实板子的几何快照：

```bash
git clone https://github.com/lch-creat/eda-power-agent && cd eda-power-agent
python verify/report.py cases/case1-555-lipo/geo.json
```

电流清单由案例目录下的 `case.json` 自动注入，不必在命令行逐个网络手打。

输出三行汇总表，预期 `connectivity PASS` / `ampacity FAIL` / `bounds FAIL`，退出码 1。
逐条解读见 `cases/case1-555-lipo/expected.txt` —— **两项 FAIL 都是这块板子上的真实问题，不是为凑测试注入的假故障。**

再跑一步分支级审计，看每条电源链路自己的账：

```bash
python verify/chain.py cases/case1-555-lipo/geo.json \
    --chain cases/case1-555-lipo/chain.json

# 不给电流 = 只反查这条铜最多能过多少安；反查成功不代表合格，退出码 2
python verify/chain.py cases/case2-newpower/geo.json \
    --chain cases/case2-newpower/chain.json
```

`chain.py` 的输出是「给定路径试载」：路径与电流都由调用者给定，不能据此判断真实 GND 分流。
案例 1 的 7 条路径按原假设有 5 条 MARGINAL（超过 10 °C 目标），汇总退出码 1；
只做上限反查或存在未判定链路时退出码 2，不会报 PASS。网表默认取 `geo.json` 同目录的
`netlist.net`；`chain.json` 定义网络 + 起止引脚 + 分支电流。
案例目录里 `geo.json` / `case.json` / `chain.json` / `netlist.net` 四件套齐备，克隆即可跑。

## 目标验收表

体检报告由下列 5 项组成，每项都有确定的判定方法，不依赖主观判断。

| 编号 | 验收项 | 判定方法 | 通过标准 | 状态 |
|---|---|---|---|---|
| A1 | 充电电流一致性 | 从网表取 Rprog 阻值，按 `I(A) = 1200 / R(kΩ)` 换算 | 与需求偏差 ≤ 5% | 待实现 |
| A2 | 走线载流（按网络） | IPC-2221 `I = k·ΔT^0.44·A^0.725`，按网络额定电流逐段核算 | `ΔT ≤ 10°C`（可切 2oz / 内层系数） | **已实现** |
| A2b | 铜路径载流（按分支） | 给定网络 + 起止引脚 + 电流，沿真实铜走最短路径，算长度 / 最窄宽 / 电阻 / 压降 | `ΔT ≤ 10°C` 且给出直流电阻 | **已实现** |
| A2c | 载流上限反查 | 不给电流，由最窄段线宽反解 `I_max` | 输出每段路径「最多能过多少安」 | **已实现** |
| A3 | 保护链路完整性 | 检查锂电保护拓扑（DW01A + 双 NMOS）、Type-C CC1/CC2 5.1k 下拉 | 元件齐备且拓扑正确 | 待实现 |
| A4-a | 网络连通性 | 并查集按真实几何建图，判每个网络的焊盘是否全部连通 | 无网络分裂 | **已实现** |
| A4-b | 几何合规 | 铜皮外沿是否越出板框；走线端点是否有落点 | 越界 0；断头 0 或已说明 | **已实现** |

A2 与 A4 已在案例 1 上跑通，见上文复现命令。A1、A3 按路线图补齐。

**A2 与 A2b 不是替代关系，是两个问法。** A2 问「这个网络有没有欠宽的铜」，宁多勿漏，用于排查；A2b 问「这条电流路径的铜够不够」，逐条可追，用于定责。案例 1 上 A2 报 153 段，A2b 认下来只有 4 条链路真的跑 1 A —— 结论一致，粒度不同，A2 的段数不能直接当修改清单用。

DRC 不由本仓库实现，直接调 EDA 原生引擎。案例 1 的 DRC 结论（2 项，均在 USB-C 封装内部）记在 `cases/case1-555-lipo/expected.txt` 末尾。

## 三个测试案例

| 案例 | 内容 | 预期结果 | 状态 |
|---|---|---|---|
| case1 | 555 锂电呼吸灯（Type-C 输入 / TP4056 1 A 充电 / DW01A+8205A 保护），全板统一 10 mil | A2 报出 153 段载流不足；A4-b 报出 266 mil GND 死支；A2b 给出 1 A 回路 184 mΩ | **已跑通** |
| case2 | 直流输入多路输出电源板（DC 座 / 充电 IC / 四路命名输出），线宽分 25 / 20 / 10 三档 | 四路输出中三路裕量充足、OUT6.6 有 2 段 10 mil 欠宽；连通性报出 2 网络断裂（充电 IC 的 VCC 与 BAT 未布铜） | **已跑通** |
| case3 | 志伟电源工程的「电源模块」板（60 器件 / 31 网络 / 37 块铺铜，走线极少、铜几乎全靠铺铜） | 连通性报出 1 处真断：+3.3V 的一条 1290 mil 长线末端悬空 88.7 mil，与右上角主铜差 70 mil 没接上 | **已跑通** |
| case4 | LibreSolar MPPT 2420 HC（开源，CERN-OHL-W，KiCad 5，100×100 mm 四层，80 V / 20 A） | 板框全过；99 个网络全部连通；4 处断头待用铺铜复核 | **已跑通** |
| case5 | LibreSolar BMS C1（开源，CERN-OHL-W，KiCad 9，135×70 mm 四层，16 串 / 100 A） | 板框全过；142 个网络全部连通；1 处断头 | **已跑通** |

case3 是在一块**没见过的板**上盲跑，用来验证流程不依赖「已知答案」。
case4 / case5 换掉格式、换掉工具链、换掉作者，用来验证**通用**，过程记录在 `cases/case4-mppt/RUN-LOG.md`。

> case3 的过程值得单独说一句：第一遍它报了 7 个网络断裂、11 个脚孤立。
> 自查后发现是我自己的错 —— EasyEDA 把一块大铜皮避让走线后切成多条 `POUR` 记录，
> 它们共边、物理上是一块铜，而连通性只判「对象是否落在铺铜内部」，没判铺铜之间的相邻。
> 补上 `polys_touch()` 之后 **7 处误报剩下 1 处真断**。这块板的 7 个「断网」网络，
> 一个不差地全都有「同网铺铜彼此相邻」—— 这就是自查的抓手。

### 两块板放在一起看，才是「通用」的证据

| | case1 | case2 |
|---|---|---|
| 板型 | 单节锂电充电 + 定时器负载 | 直流输入、多路输出 |
| 线宽策略 | 全板清一色 10 mil | 25 / 20 / 10 三档按用途分开 |
| 载流结论 | 4 条 1 A 链路**全部**欠宽 | 4 路输出中**3 路过、1 路 2 段欠宽** |
| 连通性结论 | 无断网，1 处死支 | 2 网络断裂、5 个引脚未布铜 |
| 工具做对了什么 | 识别「统一默认线宽、不感知电流」的系统性疏忽 | 识别「大面正确、局部一处缩窄」的卡脖子 |

同一套脚本、同一套判据，两块板给出不同结论，差异都能追到具体坐标与具体走线。
如果只是把 case1 的结论复述一遍，那叫复现；两块板给出不同的、可核对的话，才叫复用。

## 运行

**已有 `geo.json`** —— 只要 Python 3.8+，无第三方依赖：

```bash
python verify/report.py geo.json --current VBUS=1.0 --current VBAT=1.0
```

`--current` 必须**每个网络写一次**，写成 `--current VBUS=1.0 VBAT=1.0` 会报 unknown arg。
若 `geo.json` 同目录有 `case.json`，`report.py` 会**自动注入**其中的电流清单，命令行可完全省略 `--current`。
案例的自带电流以 `case.json` 为准 —— 这样换案例不会因为忘记某条路径而漏检。

**从工程采集** —— 两条路，按手上有什么选：

```bash
# 路线一：手上是 .epro（或在线工程的备份 .zip）—— 不需要 EDA
python collect/eproj2geo.py 工程.epro -o geo.json

# 路线一·b：手上是 KiCad 的 .kicad_pcb（开源硬件的常见格式）—— 不需要 KiCad
python collect/kicad2geo.py board.kicad_pcb -o geo.json

# 路线二：手上只有打开着的 EDA 工程 —— 需 EDA ≥ 4.1.123，lceda-pro 在 PATH
lceda-pro invoke --session <sessionId> --code-file collect/dump_geo.js > geo.json
```

`eproj2geo.py` 直接解开 zip 读 eprj3 平铺结构（`PCB/*.epcb` + `FOOTPRINT/*.efoo`），
纯 Python、无第三方依赖、不用开 EDA。它同时把**铺铜区域和过孔孔径**带出来 ——
后者是 `dump_geo.js` 一直缺的字段，过孔载流因此才具备核算条件。

`kicad2geo.py` 读 S 表达式，输出**同一套 geo.json**，下游三个脚本一行不改就能跑。
它把 KiCad 的 mm 换成 mil、y 轴翻成向上、把 3~4 层板的层号统一成
「1=顶、2=底、3 起为内层、12=通孔贯穿所有铜层」。踩过的坑写在
`cases/case4-mppt/RUN-LOG.md` 第 3 节，其中两条值得记：

- KiCad 的角度是**屏幕逆时针**，而坐标是 y 向下；把 y 翻成向上之后，旋转方向必须一起翻，否则封装里的脚会整片错位；
- 层号随版本变（KiCad 5 的 B.Cu 是 31，KiCad 9 是 2），层名还可能被用户改掉，**层号只能当排序依据，不能当身份**。

`geo.json` 是**快照**。改了板子必须重新采集，否则测的是旧板。

## 在 EDA 里改板（写路径）

前三条路线都只**读**。`act/` 是**写**：在活着的 EDA 工程里改铜、`save()`、复检、回退。

```bash
S=<sessionId>
lceda-pro invoke --session $S --code-file act/drc.js        # 取 DRC 基线（计数 + 明细）
lceda-pro invoke --session $S --code-file act/widen.js \    # 把欠宽走线加宽到指定值
  --args '{"targets":{"GND":12,"VBUS":12}}'
python act/gen_revert.py                                    # 按 undo 清单生成回退脚本
lceda-pro invoke --session $S --code-file act/_revert_gen.js
```

`widen.js` 先对整批目标与上限（默认 `maxWidth=40`）预检：目标非法、超上限
（如 50→60 且上限 40 直接拒绝，不会截断成 40 写入）、目标网络不存在、多板未指定
`pcbUuid`/`pcbIndex` 时一律零写入；通过后只改「线宽 < 目标」的走线，已有更宽的线不动、
绝不缩窄，并回传 `undo`、`failedDetail`、`notCompleted` 与回读核对结果。
**逐段失败会如实报告已改对象与未完成项，不会伪报成功。**

**会话用完必须 `close --destroy`**：对 CLI 打开的可见窗口，`session close` 默认只结束会话、
**不关窗口**，窗口会继续占一个渲染进程。实测为找可用的 `open` 路径连试 4 次没关，
留下 13 个进程 / 4.2 GB 内存：

```bash
lceda-pro session close --session $S --destroy
```

三条实测结论（完整记录见 `cases/case1-555-lipo/LIVE-EDIT-LOG.md`）：

1. **只按载流加宽的自动修复是危险的**。案例 1 把 153 段从 10 mil 加到 12 mil，
   载流达标了，但 DRC 从 2 处涨到 60 处 —— 加宽挤掉了走线间距。间距是二阶约束，
   必须过 DRC 再落盘，否则这块板会以短路的形式从产线回来。
2. **DRC 违规里的 `minDistance` / `clearance` 单位是 0.254 mm，不是 mm**。
   实测校准：规则表 `Track↔Track = 0.10199878 mm`，违规记录写 `0.40157`；
   `SMD Pad↔Slot Region = 0.1524 mm`，违规记录写 `0.6`。两者都正好差 3.937 倍。
   把 0.3658 当 0.37 mm 读，会得出与事实相反的结论。
3. **`modify` 会分割线段、换掉 `primitiveId`**。走线与图元相交处 EDA 原生切分，
   undo 清单里的旧 id 会 `Cannot read properties of undefined`。必须按记录的几何反查兜底。


## 把网络变成实体（尺寸 / 电流 / 余量，摆在眼前）

`ampacity.py` 的回答是 `FAIL 153 段`。但工程师要的不是这个字，而是一个具体的东西：
**GND 这条铜，多长、多宽、上面流多少电流、温升多少、还剩多少余量。**
`GND` 三个字母本身没有物理量 —— 这一步把它变成实体。

```bash
# 1. 每个网络一条实体档案（表 + JSON）
python verify/entity.py cases/case1-555-lipo/geo-live.json \
    --json cases/case1-555-lipo/entity.json

# 2. 按段的温升给铜上色，把实体标签直接贴在板上
python verify/overlay.py cases/case1-555-lipo/geo-live.json \
    -o cases/case1-555-lipo/entity.html --entity cases/case1-555-lipo/entity.json
```

`entity.py` 输出每个网络一行：电流 / 段数 / **最窄那一段的宽度** / 需宽 / **宽余** / 温升 / **温余** /
最长单段 / 最窄段位置 / 档位，档位分 `OK`（≤10 °C）/ `MARGINAL`（≤20 °C）/ `FAIL`（>20 °C）/ `NO_CURRENT`，
四档配色同步到 `overlay.py --entity` 的图上。case1 跑出来是这样：

```
网络        电流   段  最窄   需宽   宽余   温升   温余  最长段        档   最窄段位置
GND        1.00   80  10.0  11.8  -1.83   13.2   -3.2    591  MARGINAL  (914,1145) 长 591 mil
VBAT       1.00   21  10.0  11.8  -1.83   13.2   -3.2    684  MARGINAL  (1001,1083) 长 684 mil
VBUS       1.00   38  10.0  11.8  -1.83   13.2   -3.2    306  MARGINAL  (1518,731) 长 306 mil
B_NEG      1.00   15  10.0  11.8  -1.83   13.2   -3.2    199  MARGINAL  (537,819) 长 199 mil
```

**表里不出现「全网总长」和「全网压降」。** 因为电流不走网络：没有电流流经全部 7480 mil，
把 80 段并联/分支的铜相加得到的东西没有物理意义。要压降就用 `chain.py` 按引脚走真实路径：

| 口径 | GND 压降 | 说明 |
|---|---|---|
| 全网段相加（**不可用**） | 370 mV | 只是无物理意义的逐段相加，**不是上界/下界** |
| `chain.py` 单路按 1 A 试载 | 81 / 95 mV（两条选定路径） | 给定路径 + 给定 1 A 的估算；两条路径共享约 1558 mil 铜段 |
| 两路并联分流 | **不计算** | 真实分流与总压降未知；旧稿「各 0.5 A → 48 mV」已撤销 |

规矩：**温升与宽度直接用（逐段独立），压降必须按路径算。**
这条差异本身也是产物之一 —— 它说明「网络」和「路径」不是一回事，而电源设计要的是路径。

## 作为 Agent Skill 使用

`SKILL.md` 是这个项目交付给大模型的部分。它不教模型怎么调脚本，而教模型**怎么判断**：

- 从网表认电源拓扑，给每条路径定电流（脚本不知道电流从哪来）
- 从 Rprog 反推充电电流，而不是取一个让结果好看的值
- 读到「断头」时**必须先做两条反查**才能下删除结论 —— 一段看似孤立的铜皮可能被别的走线 T 接在中段，删掉即断网
- 把三项结果交叉成结论，并给出改到多少 mil 的定量修法

脚本负责测量，模型负责判断。这是本项目对「AI Agent 赛道」这条要求的实质回答，而不是给脚本套一层聊天外壳。

## 仓库结构

```
SKILL.md                给大模型的判断规则（拓扑识别 / 判定反查 / 定量修法）
collect/dump_geo.js     从 EDA 会话导出 PCB 真实几何（板框/焊盘/走线/过孔/丝印）
collect/eproj2geo.py    从 .epro / 工程备份 .zip 直接重建 geo.json（不必打开 EDA，含铺铜与孔径）
collect/kicad2geo.py    从 .kicad_pcb 直接重建 geo.json（mm→mil、多层板、S 表达式解析）
verify/report.py        总入口：跑完三项并汇总，--json 输出机器可读报告
verify/ampacity.py      A2 载流核算（IPC-2221，支持 --oz / --inner / --dt）
verify/chain.py         A2b 分支级铜路径审计（按引脚走真实铜，算长度/电阻/压降）
verify/netlist.py       Protel 2.0 网表解析（引脚↔网络，补 geo.json 没有的电气归属）
verify/connectivity.py  A4-a 网络连通性（并查集）
verify/bounds.py        A4-b 几何合规（铜皮越界 / 走线断头）
verify/geom.py          共用几何工具（焊盘包围盒、点线距、线段到矩形距离）
act/drc.js              在 EDA 会话内跑 DRC，返回 totalCount + 明细样本（改板前后对比用）
act/widen.js            在 EDA 会话内按目标线宽改板，回传 undo 清单
act/gen_revert.py       把 undo 清单生成可执行的回退脚本（绕开命令行长度上限）
docs/pitfalls.md        嘉立创 EDA CLI 实操踩坑记录（一手，含复现代价）
docs/ERRATA-V0.1.md     V0.1 勘误汇总（撤销的旧结论与依据）
verify/verr.py          统一输入错误（ERROR [Vxx] 字段+原因）与 UNDETERMINED 输出
tests/test_v01.py       V0.1 回归测试（unittest：输入校验/四态/连通性反例/历史口径）
tests/test_widen.js     Node 内存模拟 EDA 写操作（widen.js 预检与失败报告）
cases/<case>/geo.json   该案例的板子几何快照
cases/<case>/case.json  该案例的电流清单与折算依据（report.py 自动读取）
cases/<case>/chain.json 该案例的电源链路定义（A2b 用：网络 + 起止引脚 + 分支电流）
cases/<case>/expected.txt  预期输出与逐条解读
```

## 为什么需要单独的网表解析

`geo.json` 只有位号、坐标、角度，**没有引脚归属、没有元件值**。光看 PCB 几何，无法判断某个焊盘是不是承载充电电流的那一条；也无法知道 R1 是 1.2kΩ 还是 100Ω，因而算不出充电电流。

网表补上这一层。这不是新增 EDA 依赖 —— Protel / Altium NETLIST 2.0 是纯文本，任何能出网表的工具都能产出，连 EDA 都不用开。

## 与 EDA CLI 的关系

本项目**不重写** EDA 能力，而是在嘉立创 EDA CLI 之上封装一层「电源设计意图 → 可核验结果」。所有几何与网表都来自 CLI 的真实读取，不使用模型臆造的坐标。

## 已知限制

- **A2 的电流假设由网络整体给定**，未做分支级电流传播（同一网络不同支路电流未区分），属一阶估算。GND 这类多点汇聚网络按最坏情况取整网络电流，会高估部分支路的温升 —— **要逐支路定责请用 A2b**。
- **A2b 只报单条最短路径**，不做多条并联路径的电流分配。案例 1 的两条 GND 回流有 10 段共用主干，按并联算会把风险低估一半，所以宁可不合并。
- **A2b 不把铺铜当导体**，路径只走显式走线。对 GND 这类靠铺铜回流的板会偏保守（会把铺铜当不存在，路径算长）。案例 1 受影响很小：全板只有 3 个 GND 过孔，铺铜再大也要先绕到过孔才能下去。
- **铺铜的载流能力未核算 —— 这是当前最大的缺口**。铺铜是否算连通证据取决于数据：
  只有 `pourData.complete=true` 且 `kind=fill`、几何正常的填充才可作为同网导通证据；
  仅有边框、异常填充或完整性未知时，依赖铺铜的网络判 `UNDETERMINED`（退出 2），不判 PASS。
  载流仍按走线宽度算。对案例 4（20 A）这是硬伤：那块板**最宽的走线只有 20 mil**，
  按 IPC-2221（1 oz、ΔT=10 °C）20 A 需要 737 mil ≈ 18.7 mm 连续铜宽，
  电流根本不在走线里，全在铺铜里。所以 `chain.py` 在那块板上只能诚实拒绝：
  「该网络有铺铜，两端可能只经铺铜相连」。案例 5（100 A）同理。
- **旧案例的 `geo.json` 没有铺铜完整性字段（`pourData`）**，`connectivity.py` 不再退回
  「底层 GND 视为同一节点」的旧假设；有焊盘尚未被显式同网铜连上的网络会判 `UNDETERMINED`
  （案例 2/3/4/5 因此从旧的「全部连通」变为未判定；具体差异见 `10-V0.1开发与自测报告` 与
  `docs/ERRATA-V0.1.md`）。
- **异网铜的物理接触会标 `SUSPECT_SHORT`**（按焊盘真实形状 RECT/OVAL/ELLIPSE 计算，
  不用外接矩形），不能借异网铜证明同网连通；是否真实短路仍需人工核对焊盘几何与设计意图。
- **过孔载流未核算**。`dump_geo.js` 导出的过孔只有外径，孔径字段取不到值，因此无法算过孔载流 —— 电源路径上过孔可能是比走线更早出现的瓶颈。属已知缺陷，待补。
- **连通性并组中焊盘仍按外接矩形判连接**（短路检测已按真实形状）。极端密排场合可能误连相邻网络。
- **未做热仿真**。`ΔT` 为 IPC-2221 解析式估算，不是有限元结果。
- **判定档位（10°C / 20°C）是本项目自定的工程约定，不是 IPC 原文**，可用 `--dt` 改主档位。
- **`ampacity.py` 仍是二档（达标 / 超目标）**，`entity.py` 已分四档
  （OK / MARGINAL / FAIL / NO_CURRENT，其中 MARGINAL 计为超目标并退出 1）。
  案例 1 的 ΔT=13.2 °C 属 MARGINAL；旧稿「宽度上限 11.64 mil、13.2 °C 是几何极限、
  `--oz 2` 是唯一解」均已撤销（见 `docs/ERRATA-V0.1.md`）。
- **不判断拓扑对错**。能报出 VBUS 走线欠宽，不能报出 TP4056 的 TEMP 脚接错。
- 器件选型依赖立创库既有元件，不做跨库比价或供货周期判断。
- **`bounds.py` 的断头判定阈值固定 0.6 mil**，不接受配置。窄于该值的真实断口会漏报。
- **`bounds.py` 的断头判定不认铺铜**：伸进铺铜里的短桩（thermal spoke）也会被算成断头。
  案例 4 报的 4 处、案例 5 报的 1 处，大概都是这一类，未逐一复核。
- **通孔焊盘按「贯穿所有铜层」处理**（`nLayers` 决定层数）。这在四层板上是对的，
  但会掩盖「通孔焊盘在某一内层被挖开」这种设计（本工具不读内层的反焊盘）。

### 明确不做的事

通用 DRC 不在本项目范围内 —— 嘉立创 EDA 客户端与官方 eprj3 工具链已有更细的规则检查（焊盘短路、封装越界、网络未连等）。本项目只补它们没有的那一个维度：**电流**。

## 许可

MIT，见 `LICENSE`。


---

## V0.3 原理图自动生成（2026-12-17，本地提交 `234909b`）

在既有「铜够不够 / 改不改得动」能力之上，新增 TPS54302 12 V→5 V 双负载**可编辑原理图**
自动生成（`verify/sch_gen.py` + `verify/sch_js/`）。全流程**结构化数据驱动**：
请求文本 → 规格 → V0.2.2 电源计算引擎闸门 → 确定性布局/折线连线 → 嘉立创 EDA 原生
Source API 放置器件、按实际回读引脚坐标连线、保存、重开、采集网表/ERC/属性并比较。
核心判定不使用图片识别或视觉模型；PNG 仅用于展示与美观复核。

```bash
python verify/sch_gen.py generate --spec spec.json --project <新建隔离工程.eprj3> \
    --out-dir DIR [--run-mode acceptance|visible|background] [--keep-open]
```

- **三种运行模式**：`acceptance`（默认，保存→关闭→重开→复验）、`visible`（可见窗口连续
  写入并保持打开）、`background`（headless 隐藏窗口运行并重开复验）。
- **会话归属**：仅自动关闭本程序创建并登记的会话；用户/其它任务的会话只借用不关闭；
  写入前核对工程身份，非空页拒绝覆盖。
- **V0.3.1 补修（2026-12-17，代码 `be9c7fb` / 测试 `7f3b080`）**：
  显式 `--session` 与自动选择共用写前校验；`acceptance`/`background` 拒绝外部会话，
  `background` 仅 owned+headless，`visible` 仅可见（可借用外部可见：写前提示会写入、不登记、不关闭）；
  区分本轮新建 `opened_this_run` 与历史登记复用，复用 `kept_open` 展示窗口遇错也不自动关闭。
  原理图重排：C2 竖放标注右置避开导线、R1/R2/C3/C4 与 FB 标签留距、J1 文字离开地线、
  J2/J3 分别标注「负载 A 0.5 A」「负载 B 1.5 A」；46 导线段 / 17 条网络折线。
  输出窗口统一为 **±3%（4.85–5.15 V，项目约束）**；22 号报告末段「±2%」为笔误，原始记录不改，以 24 号报告勘误为准。
- **交付证据**：V0.3 原始记录见 `22-V0.3开发与自测报告.md`；V0.3.1 见 `24-V0.3.1补修与自测报告.md`
  与 `V0.3.1-证据/`。回归测试 `tests/test_v03.py`（全部离线，不启动 EDA，37 项）。
- **限制**：仅 TPS54302 受控拓扑；无源器件为数学输入（图中「参数待选型」），非可生产 BOM；
  不在 V0.3 范围内做 PCB、不进入 V0.4。

---

## V0.4 原理图转 PCB 与供电/回流布线（2026-12-17，本地提交 `6b8e313` / `6da6163`）

在 V0.3.1 原理图草稿之上，新增「同步到 PCB → 关键器件布局 → 显式铜段与过孔布线 → 保存/重开回读 → 几何连通与 DRC 核验 → 确定性 SVG/PNG 板图」链路（`verify/pcb_plan.py`、`verify/pcb_js/`、`verify/pcb_gen.py`、`verify/pcb_compare.py`、`verify/pcb_verify.py`、`verify/pcb_render.py`）。核心判定只用官方 API 回读数据与确定性几何，不依赖图片识别。

```bash
python verify/pcb_gen.py plan --out-dir DIR
python verify/pcb_gen.py generate --project <新建隔离工程.eprj3> --out-dir DIR \
    [--spec spec.json] [--run-mode acceptance|visible|background] [--reset] [--keep-open]
python verify/pcb_verify.py --snapshot snapshot.json [--presave snapshot.json] --out-dir DIR
python verify/pcb_render.py --snapshot snapshot.json --out-dir DIR
```

- **流程**：先用 V0.3.1 `sch_gen.py generate` 在新建隔离工程生成原理图 → `pcb_gen.py generate`（`acceptance` 默认）读同步前快照（0 器件/0 焊盘）→ `pcb_Document.importChanges(undefined, true)` 同步 → 核对 11 器件 / 26 焊盘 / 6 网 25 个接入引脚 + U1.5 空网络（与 21 号引脚集合一致）→ 应用布局、板框（层 11，3000×1500 mil）、51 段显式铜段与 7 个通孔 → 预保存快照（`skipDrc`，不宣称零违规）→ 保存 → 关闭自建写会话 → 新会话重开 → 回读 DRC/飞线与几何 → 关闭重开会话。
- **实测数据（工程 `VoltReach V0.4 TPS54302 验收默认自测`，`acceptance` 模式）**：同步后 11 器件 / 26 焊盘；铜段 51（顶层 33 + 底层 18；功率 30 mil、信号 12 mil、SW 支路 20 mil），通孔 7（孔径 12 / 焊盘 24 mil）；重开后 DRC `passed`、`totalCount=0`、`failedItems=0`、飞线 0；必做路径全通——VOUT L1.2→J2.1（公共 725.6 + J2 分支 700.0 mil）、L1.2→J3.1（公共 725.6 + J3 分支 510.0 mil）；GND J2.2/J3.2→C3.2/C4.2 全通（返回公共 1474.8 mil，J2 分支 820.0、J3 分支 170.0 mil）。保存前与重开 51 段同 ID、几何一致。
- **实测注意**：同一会话内新建走线后 DRC/飞线缓存不刷新（出现假 `No Connection` 与 0 长飞线），必须保存、关闭自建会话、重开再读；`drc_summary` 仅在 `executed=true & state=passed & totalCount=0 & failedItems=0` 时才记为 clean，未运行/不完整/失败绝不写作零违规。
- **限制**：无源器件与封装是占位临时封装（C0603 / R0603 / SOT-23-6 / IND-SMD / HDR-TH_2P），不是已验证生产选型；板框、线宽、间距、过孔尺寸与铜厚为草稿假设；全板无铺铜/铜平面，未做载流、压降或热签核；仅 TPS54302 双负载受控拓扑；不含 V0.5 分流求解、压降反查或 K01。
- **证据**：桌面 `27-V0.4开发与自测报告.md` 与 `V0.4-证据/`；离线回归 `tests/test_v04.py`（14 项，不启动 EDA），全套 `unittest discover` 186 项。

---

## V0.4.1 补修（2026-12-18，依据桌面 28 号补修单）

针对独立验收脚本 `28-pcb-checks.py` 暴露的 10 项问题做定向补修，未改动判定标准以外的业务结论；未 push、不进入 V0.5、不处理 K01。

- **A 写入前保护**（`verify/pcb_gen.py`、`verify/pcb_js/*.js`）
  - `acceptance`/`background` 在首次可能写入前（读板之后、同步之前）要求会话为**本轮新建且归属工具**；历史 owned/外部会话**不写、不关**。拒绝退出码 `10`。
  - `visible` 写入必须显式 `--isolated-debug-target` 且会话必须是本程序持有（owned）的隔离调试会话；禁止自动接管用户/外部工程。未给参数退出码 `11`，非 owned 退出码 `10`。
  - **`--reset` 已停用**：传入即在创建 EDA 会话前拒绝，退出码 `12`；`apply_plan.js`/`sync_pcb.js` 不再包含任何删除旧板框/旧铜的路径。
  - 同步前只读门禁 `target_precheck`：采集 `ok=true`、五类列表完整、工程 UUID 与会话一致、工程内 PCB 唯一（`pcbs==1`）、当前 PCB 与列表/所属工程一致、器件/焊盘/走线/过孔/板框全为 0；否则退出码 `13` 零写入停止。
  - 同步/布局/保存/回读全部固定 `projectUuid` + `pcbUuid`，JS 端 `pcbUuid` 缺失或不匹配直接拒绝，不再 `|| pcbs[0]` 回退首板；`apply_plan.js` 写入前再加一层只读检查（已有走线/过孔/层 11 板框/器件数不符 → 零修改拒绝）。
- **B 七类离线误通过**（`verify/pcb_compare.py`、`verify/pcb_verify.py`）
  - 采集 `ok=false` 或 `errors` 非空、缺列表/身份 → `checks.capture_ok=false`，整体 FAIL；
  - `ratlinesError` 非空即使数组为空 → `ratlines_zero=false`，不宣称零飞线；
  - DRC 分组计数与 totalCount/failedItems 矛盾（如单组 1 而总数 0）→ `drc.verdict="inconsistent"`、`groups_consistent=false`、不 clean；
  - 板框校验 `closed`（显式闭合边）+ 四角点 + 四条边集合 + 线宽，缺闭合边即使包围盒不变也拒绝；
  - 过孔 `hole >= diameter`（含 30>24）在建图前拦截；线段宽度非正/非有限/类型无效同样拦截（`checks.geometry_valid=false`，`copper.connectivity_checked=false`，不建图）；
  - `compare_snapshots` 前置核对采集可用性、工程/PCB UUID 一致、几何与板框合法；PCB UUID 改变直接拒绝。
  - **可见调试 vs 正式验收**：`drc_required=false` 时 `checks.drc_clean=false`、`checks.drc_executed=false`，summary 写“DRC: 未检查”，`overall.drc_claimed_clean=false`；未执行 DRC 绝不显示已检查且干净。
- **实测（新建隔离工程 `VoltReach V0.4.1 补修验收 隔离工程`，uuid `e48731fc…`）**：V0.3.1 原理图 acceptance PASS（ERC 0）→ PCB acceptance：target_precheck 0/0/0/0/0 → 11 器件/26 焊盘 → 51 段/7 过孔 → 重开 DRC passed/0、飞线 0、路径与 V0.4 一致（725.6/700/510；1474.8/820/170）→ 总体 PASS；同一工程二次运行被 `target_precheck` 拒绝（退出 13，工程文件哈希未变）；`--reset` 退出 12。另新建隔离工程 `…可见调试 隔离工程` 实测 `visible --isolated-debug-target`：报告 `drc_required=false`、DRC 未检查、同会话飞线缓存 7 条 → 总体 FAIL（退出 7），诚实反映未重开刷新。
- **验证**：`28-pcb-checks.py` → `Review: 0` 退出 0；`tests/test_v041.py` 新增 33 项；全套 `unittest discover` **219 项** OK；node 27/27；18/16/audit/11/23 全部退出 0。证据见桌面 `29-V0.4.1补修与自测报告.md` 与 `V0.4.1-证据/`。

---

## V0.4.2 补修（2026-12-18，依据桌面 30 号补修单）

仅修同步/保存失败处理与缺失/矛盾证据判定，不重画样板、不扩展功能。

- **A 同步/保存出错即停**（`verify/pcb_js/sync_pcb.js`、`apply_plan.js`、`save_pcb.js`、`readback_pcb.js`、`verify/pcb_gen.py`）
  - 所有 `getAll` 列表只接受真实数组或 `{value:数组}`；`null`/缺字段/类型无效记为读取失败并拒绝（不再 `norm` 转空数组）。`sync_pcb.js` 已移除 `norm`。
  - `importChanges` 非 `true` 或抛错 → 立即返回结构化失败（`stage=import/import_attempted=true/write_attempted=true/save_attempted=false/saved=false/partial_write_possible=true/rollback_performed=false`），**不保存**；等待就绪超时 `stage=wait_timeout` 同样不保存；`save()` 非真 → `stage=save` 失败；保存后回读失败 → `stage=post_read` 失败。成功才 `ok=true, stage=done`。
  - `readback_pcb.js`：飞线必须 `items` 为数组、`hasMore` 为布尔；`hasMore=true` 必须有 `nextCursor`；超过 30 页仍未结束或任一页异常 → `ratlines=null`、`ratlinesError` 非空，不得当作 0 条。
  - `apply_plan.js`/`save_pcb.js` 同类列表严格化，读取失败零修改拒绝。
  - `pcb_gen.py`：`sync_project`/`save_pcb` 失败信息含结构化字段；主流程同步或保存失败即停（不再布局/保存/重开），退出 6/8 并记录 `step_failure`/`refusal`。
- **B 缺失或矛盾证据**（`verify/pcb_compare.py`）
  - `validate_empty_target`：`ok` 必须布尔 `true`、`errors` 必须存在且为 `[]`、`docReady` 必须布尔 `true`；缺字段即拒绝。
  - `drc_summary`：`executed` 只接受布尔 `true`（字符串 `"false"` 判未执行并记原因）；`violations` 非空明细但 `totalCount=0` 判 `inconsistent`；`error` 非空判 `execution_error`；分别保留 `execution_error`、`violation_details_count`、`consistency_errors`，真实违规/未知(`unknown_count`)/执行失败/未执行/跳过语义分开，均不得 clean。
  - `verify_snapshot` 与 `compare_snapshots` 的快照可用性同样要求 `docReady===true` 与 `errors` 数组。
- **验证**：`node 30-sync-checks.js` 基线 Review 4 → **Review 0**；`python 30-evidence-checks.py` 基线 Review 5 → **Review 0**；新增 `tests/test_v042.py`（13 项）与 `tests/test_v042_js.js`（25 项模拟）；全套 `unittest discover` 232 项 OK；`28-pcb-checks.py` 仍 `Review: 0`；新建隔离工程 `VoltReach V0.4.2 补修验收 隔离工程` acceptance 冒烟 **PASS**（11 器件/26 焊盘、51 段/7 孔、重开 DRC passed/0、飞线 0）。证据见桌面 `31-V0.4.2补修与自测报告.md` 与 `V0.4.2-证据/`。

---

## V0.5 双负载供电与回流树形网络分析（2026-12-19，依据桌面 33 号开工单 + 33A radial_dc 模块）

- **入口**：`python -B verify/power_tree_cli.py --snapshot <回读快照.json> --config <端点/工况配置.json> [--out-dir DIR] [--project-dir 隔离工程目录] [--text]`。只读快照与配置（不读布局计划/手算 CSV/固定坐标）；`--project-dir` 在分析前后各取目录清单（相对路径/大小/SHA256）并写入 `read_only`，证明未写入工程。退出码：0 ok / 2 input_error / 3 unsupported / 4 open / 5 partial / 6 unknown / 7 conflict。
- **流水线**：`verify/power_tree.py`（真实回读快照 → 焊盘/走线/过孔/金属化通孔接触关系 → 切割成节点与边；焊盘与过孔金属化区按零阻节点合并同网接触点，走线铜段为几何边，过孔孔壁为未知电阻边）→ `verify/radial_adapter.py`（把物理图原样转为 33A `radial_dc.solve` 模型：正负图节点 `P:`/`N:` 全局唯一、边 ID 唯一、走线以 length/width/thickness/rho 几何传入、过孔 `r_ohm=null`）→ 与 power_tree 自身算术逐边/逐负载/逐工况交叉核对；不一致时状态降级 `unknown`（退出码 6），不静默通过。
- **33A 计算模块**：技术负责人随单提供的 `33A-电之所至计算模块.zip` 原字节保存在 `verify/vendor/radial_dc/`（`radial_dc.py` / `example.json` / `test_radial_dc.py` / `README_33A.md`，来源与 SHA256 见 `PROVENANCE.md`），未改动；`radial_adapter.run(result)` 返回 `model/report/逐工况已知损耗/unknown_edges/cross_check`；其自带 10 项测试与 example（双开 A 72.5 mV、B 118 mV、总损耗 213.25 mW）均通过。
- **真实工程实测（新建隔离工程 `VoltReach V0.5 案例B 最终验收工程`，uuid `ff87f8e7ad17cde4af3d0c386706d4ab8ec21eed338a802476cc3a03c4535b82`，PCB `b39c5fa9eb444517`）**：3× A2541WV-2P（供应商编号 C3202445，库封装 HDR-TH_2P-P2.54-V-M，脚距 100 mil）/ 6 金属化通孔焊盘 / 10 走线（顶层 VIN 5 段 + 底层 GND 5 段）/ 0 过孔 / 板框层 11（2000×1600 mil）；重开回读 DRC `passed`/`totalCount=0`/飞线 0。分析结果 `ok`：正极 VIN 树 5 边、负极 GND 树 5 边；分支聚合 6 项：公共正 800×40 mil=10 mΩ，A/B 正分支各 1200 mil（20/25 mil → 30/24 mΩ），公共回 600×30 mil=10 mΩ，A/B 回分支各 1400 mil（20/25 mil → 35/28 mΩ）；环路压降：仅A A 42.5 mV（B 未开启不判电压）、仅B B 108.0 mV、双开 A 72.5 mV / B 118.0 mV；双开平面铜损耗 213.25 mW；分支表 18 行与 33 号手算 CSV 逐项一致（未舍入值比较，误差 <1e-9）；radial_dc 独立结果 OK、交叉核对 0 差异。
- **边界（如实报告，不硬凑完整通过）**：
  - 仅单源、恒流、无环（树）且端子连通时定量；并联/环网、多源、铜层多边形/铺铜（含仅边框）→ `unsupported`；断路 → `open`（另一侧仍保留可确认结果）；快照 `ok/errors/docReady/唯一 PCB` 不满足或端点未知/无网络/误配 → `input_error`。
  - 缺铜厚/电阻率（或仅显式方阻）→ `partial`：拓扑与电流保留，未核算项注明；仅显式方阻时 R 按方阻算出但仍按参数不完整报告。过孔孔壁电阻未知 → `partial`：已知平面铜电阻另列 `copper_resistance_mOhm`，未知孔壁不猜零；非通孔过孔不跨层。
  - 异网线-线/线-焊盘/焊盘-焊盘/过孔-焊盘/线-过孔接触 → `conflict`；端点误配/同网络 → `input_error`。不按最短路、平均分流或理想地给出结果。
  - 电阻模型只算平面铜 `R = rho*L/(W*t)`；焊盘内铜扩散、连接器接触与导线电阻不计；完全落在同一焊盘零阻节点内的走线段不单列（视为焊盘铜区）。完整负载端电压判定/反求留 V0.6。
- **V0.4.2 兼容性复测**：归档快照 `snapshot_03_after_reopen.json` 以显式参考点（源正 L1.2=VOUT 输出端、源负 J1.2=GND、负载 A=J2、B=J3，feedback=local_pad）运行：VOUT 树 9 条平面铜边（725.6/700/510 mil @30 mil），GND 树 27 边（含 5 条不服务负载、电流 0 的过孔孔壁支路，孔壁电阻未知 → 整体 `partial`）；三工况环路压降与平面铜手算一致（双开 A 139.1867 mV / B 143.52 mV），radial_dc 为 PARTIAL 且交叉核对通过。归档工程与历史证据未改动。
- **证据与回归**：桌面 `34-V0.5开发与自测报告.md` 与 `V0.5-证据/`（工程副本、回读快照与 DRC/飞线原始字段、端点配置、分段表/边表/工况汇总、radial_dc 模型与报告、手算 18 行对照、31 案例自检矩阵 `verify/v05_case_matrix.py`、V0.4.2 兼容性复测、回归输出、提交记录）。新增 `tests/test_v05.py`（42 项）与 `tests/fixtures/`；全套 `unittest discover` 274 项 OK；node 27+25；`30-sync-checks.js`/`30-evidence-checks.py`/`28-pcb-checks.py` 均 `Review: 0`；18/16/audit/11/23 退出 0。未 push，不处理 K01，未进入 V0.6。

### V0.5 联调补丁（33B 拓扑联调，2026-12-19 追加）

技术负责人并行提供的 `33B-拓扑联调.zip`（独立 `centerline.py` 参考实现 + 111 个合成用例 + 对 `power_tree.py` 的定向补丁）在联调时对当时主程序给出 Review 2（109/111），两项问题已按语义合并（原补丁基线 SHA 与已重构的 `build_side` 不同，未直接 `git apply`，逐条等价实现）：

- **图元 ID 唯一性**（`verify/power_tree.py` `analyze_snapshot`）：`lines`/`vias` 每条记录的 `id` 必须是非空、非纯空白、去重后唯一的字符串（线与过孔共用同一命名空间）；否则 `input_error`（退出码 2，错误含“图元 ID”），不再在重复 ID 下返回 `ok`（影响图元追溯）。
- **圆焊盘/过孔按真实半径接触，取消以容差充当铜**：
  - 焊盘：`ELLIPSE/OVAL/ROUND` 且 `w==h` 的圆焊盘按 `max(0, dist(center, segment) - r) <= width/2` 判定；轴向 `RECT` 用外接矩形；其余形状或非 90° 倍旋转未精确建模，按外接矩形近似并在该侧 `issues` 记 `pad_shape_contact_unverified`（整体 `partial`，单列为未定，不宣称 `ok`）。
  - 过孔：金属化孔盘 `reach = r + 走线半宽`（不加 `TOUCH`）；`hole/diameter` 缺失（`r=0`）时仅认走线经过过孔中心，不再用 0.05 mil 容差扩边。
  - 典型反例：J2 正焊盘为直径 60 mil 圆、20 mil 走线末端距圆心 40.02 mil（间隙 0.02 mil）→ 旧容差误接通；现判断路。
- **独立对照结果**：`33B/compare_tree.py --compare verify` → `Reference 111 OK. Compared: True Review: 0 []`；用 33B 独立 `centerline.py` 直接跑真实案例 B 快照 → `OK`，三工况 4 个启用负载环路压降与 3 个已知损耗合计与 `power_tree`+`radial_dc` 完全一致（最大差 7.1e-15 mV）。证据见 `V0.5-证据/11_33B拓扑联调/`。
- **回归更新**：`tests/test_v05.py` 新增 `TopoPatch33BTests` 4 项（重复/缺失/非字符串/跨类型图元 ID；圆焊盘 0.02 mil 间隙与正切；过孔金属化盘 0.01 mil 间隙与相切；非圆椭圆焊盘单列未定），V0.5 共 46 项；全套 `unittest discover` **278 项 OK**；node 27+25、30/28 外部脚本 `Review: 0`、18/16/audit/11/23 全部退出 0；案例 B 真实结果与手算 18 行不变。提交 `cf883cc`（代码）、`0fe70c0`（测试）。

---

## V0.6 负载端电压与单变量电流反求（2026-12-19，依据桌面 36 号开工单 + 36A voltage.py）

- **入口（在 V0.5 流程上叠加，不改无 spec 行为）**：`python -B verify/power_tree_cli.py --snapshot SNAP.json --config CFG.json [--load-spec SPEC.json] [--out-dir DIR] [--project-dir 隔离工程目录] [--text]`。带 `--load-spec` 时进程退出码按 **V0.6 工程汇总**：`0`=全部开启负载合格（PASS）、`1`=完成计算但存在超限（FAIL）、`2`=输入错误或未能判定（INPUT_ERROR/UNDETERMINED，请求未完整评估）；**COMPUTED 求解状态不等于工程合格**（stdout/摘要/报告同时单列“求解状态”与“工程汇总”）。不带 `--load-spec` 时 V0.5 退出码与输出原样保留（0/2/3/4/5/6/7）。
- **36A 模块**：`36A-负载电压与电流反求.zip` 原字节保存在 `verify/vendor/voltage36a/`（`voltage.py`、`spec.json`、`test_voltage.py`、`README_36A.md`，来源与哈希见 `PROVENANCE.md`）；**复用既有 `verify/vendor/radial_dc/`，未复制第二份**。`voltage.py` 未改动，`evaluate(report, model, spec)` 提供逐工况电压窗口/余量/判定与单变量目标 `on_interval`（min/max/binding/constraints/delta）。
- **集成层 `verify/volt_assess.py`**：
  - `assess_v06(result, spec, spec_path=None, spec_sha256=None)`：输入必须是**同一次 V0.5 分析结果**（绑定工程/PCB UUID、快照与配置 SHA256、spec SHA256、端点、单位、工况、铜参数来源、radial 模型/报告指纹与电压模块哈希）。门禁顺序：spec 校验（非法参数 → INPUT_ERROR）→ 主分析 `status` 必须 `ok`（partial/open/unsupported/conflict/unknown 一律 UNDETERMINED，不因 `radial_report=OK` 覆盖）→ 绑定/`parameters.source` 缺失 → 反馈：`remote_sense` 或未知位置 → UNDETERMINED、与配置不一致 → INPUT_ERROR → radial 门禁（executed/OK/cross_check.ok/model.complete/source_count=1）→ 按同一模型重新 `radial_dc.solve` 与存档报告逐项比对（差异 → UNDETERMINED）→ 与 V0.5 `conditions` 环路压降互核 → 调 36A `evaluate`。任何不一致都给出原因、保留 V0.5 可核实的局部信息（`local_evidence`：分支聚合、工况环路压降、主分析错误/限制）。
  - `assess_model(model, spec)`：直接对解析/合成径向模型评估（白皮书解析样例、共用电阻为零等非快照场景）。
  - 解释结果：逐工况逐负载 端电压窗口/稳态值（源窗口等值时）、`正线压降`、`回流地抬升`、`下限余量`、`上限余量`、PASS/FAIL、关断 OFF 单列；分负载压降贡献（`drop_by_load_v`/`other_loads_effect_v`，如双开时 B 经共用正/回线使 A 多掉 30 mV、A 使 B 多掉 10 mV）与共用铜段清单（边 ID/图元 ID/长宽/电阻/服务负载/电流/该段压降）；单变量反求逐工况给出可行区间 `[min_a, max_a]`、上限触限 `binding`、下限触限 `lower_binding`、全部约束解码（`source` / `edge:<边ID>` / `<负载>:min_v` / `<负载>:max_v` / `impossible`）、距上限差、距下限差、可增加量、需减少量、需增至下限量；关断目标按“开启”假设求区间。
  - 已知电流上限：可选 `source_max_a`（源总电流）与 `edge_max_a:{边ID: A}`（V0.5 径向模型边 ID，如 `PE0001`/`NE0001`）纳入反求交集，并**单独核对当前工况是否违规**（`current_limits.violations` 计入工程 FAIL）；这些是外部输入上限，不是热/载流签核。未提供时 `bound_basis=voltage_only_conditional`，摘要明确“条件上限（仅电压约束；不是安全载流值）”，无有限上界时 `NO_FINITE_BOUND`（不代表可无限供电）；无可行正电流区间 → `NO_FEASIBLE_ON`（约束冲突/固定支路已违规；`min_a=0` 仅表示正电流趋近 0）。
- **load spec 字段**（JSON；示例 `tests/fixtures/v06_case_b_load_spec.json`）：必填 `feedback`（`none`/`local_pad`；`remote_sense` 给出 UNDETERMINED）、`source_v:[低,高]`（源正负参考点之间稳压窗口，V，0≤低≤高且高>0）、`limits_v:{负载:[vmin,vmax]}`（须覆盖且仅覆盖模型全部负载）、`vary`（目标负载 id）、`provenance:{source_v, feedback_location, conditions, temperature_C, resistance_scope}`（缺失/不一致 → INPUT_ERROR）；可选 `source_max_a`、`edge_max_a`（非负有限；未知边 ID → INPUT_ERROR）。源窗口施加在源参考点之间；正/回路径每条边只扣一次，不重复扣除已含损失。
- **白皮书 §5 五组解析工况（`verify/v06_whitepaper.py`，合成网络，独立手算期望，不读真实板）**：① 仅A A=4.9125 V PASS；② 仅B B=4.8750 V PASS；③ 双开 A=4.8450 V（欠 5 mV，FAIL）、B=4.8525 V（余 2.5 mV，PASS）；④ 仅 B 支路降至 2 mΩ：A 仍 4.8450 FAIL、B 4.8570 PASS；⑤ 共享总阻降至 25 mΩ：A=4.8850、B=4.8925 均 PASS；反求（IA=0.5 A、IB=1.5 A，vary=B）：A 限制 25/18≈1.388889 A 先触限，B 自身 1.55 A，当前 IB 需至少减 1/9≈0.111111 A（零余量）。脚本 `WHITEPAPER 5/5 PASS`（电压误差 ≤1e-9 V ≪0.1 mV；反求误差 ≤1e-6 A ≪1 mA）。
- **真实案例 B（真实回读快照 + `v06_case_b_load_spec.json`：源 4.950 V，A/B 4.850–5.150 V，vary=B）**：`COMPUTED`，工程汇总 **FAIL**（退出码 1）。仅A：A=4.907500 V PASS（正线 20.000 mV + 回流抬升 22.500 mV，余量 下限 +57.500 / 上限 +242.500 mV）；B 关断。仅B：B=4.842000 V FAIL（低于下限 8.000 mV；正 51.000 + 回 57.000 mV）；A 关断。双开：A=4.877500 V PASS（正 35.000 + 回 37.500 mV，余量 +27.500 / +272.500 mV；B 影响 30.000 mV）；B=4.832000 V FAIL（低于下限 18.000 mV；正 56.000 + 回 62.000 mV；A 影响 10.000 mV）。反求 B：仅A 当前 0 A，上限 1.25 A（约束 A:min_v=2.875 A、B:min_v=1.25 A，B 先触限），可增加 1.25 A；仅B 当前 1.5 A，上限 1.388889 A（B:min_v），需减 0.111111 A；双开 当前 1.5 A，上限 1.25 A（B:min_v；A:min_v=2.875 A），需减 **0.25 A** 到电压边界（零余量）。仅电压约束 → 条件上限，不是安全载流值。
- **验证**：`tests/test_v06.py` 28 项（白皮书五工况/反查、案例 B 电压/余量/正回压降/共用段、±1 mA 边界、A/B 对调与端点互换、共用电阻为零、仅固定支路已违规、上限形成最低电流、源/分段电流上限交集与当前违规、关断、未知孔壁与 V0.4.2 partial、非法参数、缺失来源、远端采样、篡改/冲突主分析不被 radial OK 覆盖、CLI 退出码与产物、确定性）；全套 `unittest discover` **306 项 OK**；node 27+25；30/28 外部脚本 `Review: 0`；18/16/audit/11/23 退出 0；36A 自带 8 项（含 100 组随机边界）、33A 10 项、33B 111 例对照 `Review: 0`。未 push，不处理 K01，未进入 V0.7。

## V0.7 交互式 HTML 报告（2026-12-19，依据桌面 39 号开工单 + 39A 界面）

`power_tree_cli.py` 新增 `--html [PATH]`：由**同一次分析的**真实快照、树、V0.5 局部结果与 V0.6 `voltage_assessment` 生成单文件可交互 HTML（浏览器本地打开，无需联网或 Python 服务；不启动 EDA、不改板）。

```bash
# 在仓库根目录
python -B verify/power_tree_cli.py \
  --snapshot tests/fixtures/v05_case_b_snapshot.json \
  --config tests/fixtures/v05_case_b_config.json \
  --load-spec tests/fixtures/v06_case_b_load_spec.json \
  --out-dir OUT --project-dir "C:/嘉立创/工程路径/VoltReach V0.5 案例B 最终验收工程" \
  --html --text
# 退出码 1（工程 FAIL；报告仍生成）。只写 --html 配合 --out-dir 时生成 OUT/voltreach_report.html。
# 也可 --html PATH 指定文件；此时可省略 --out-dir。不给 --load-spec 时生成仅 V0.5 几何/损耗报告（不作电压合格判定）。
```

- **界面复用与去硬编码**：`verify/v07_report/template.html` 沿用 39A 联调界面（样式/布局/交互），JS 改为数据驱动：负载 ID、目标负载、工况名、源窗口、各负载窗口、已知电流上限全部取自结果/规格；模板与生成器不含案例名、位号、坐标、负载 ID 或预期数值。`verify/v07_report/generator.py` 为通用生成器（`build_payload / encode_payload / build_html / write_report`），39A 的 `build.py`（两板演示打包脚本）未进入正式路径。
- **报告绑定与安全**：负载白名单化并递归脱敏（丢弃 `*_path` 等路径键、替换盘符/用户主目录路径为 `[本地路径已省略]`）；内嵌 JSON 以 base64 装入单一 `<script>`，页面加载用 SHA-256 摘要校验（`REPORT_B64/REPORT_SHA256`），篡改/缓存损坏时停止显示正式判定并报错；动态文本一律转义，注入串按字面显示；快照/结果/规格摘要、工程/PCB UUID 写入报告与 manifest。
- **正式结论 / 交互试算 / 未核算分开**：
  - 正式视图直接使用同次 `voltage_assessment`：总体结论、各工况与逐负载判定/余量/端子窗口（含多值源窗）、反求区间与最先触限、当前电流上限核对及违规；`COMPUTED` 不等于合格，工程 FAIL 仍生成完整报告并保留退出码 1。
  - 只有满足「COMPUTED 正式结论 + 全部用到的边电阻完整已知 + 无 `source_max_a`/`edge_max_a` + 源端为单点电压」时开启滑块/加宽/改源端试算；含已知电流上限或源端为区间窗口时**禁用交互试算**并显示原因，保留原报告静态结论（不套用固定 4.95 V 示例）。
  - 试算状态下横幅明确「交互试算（非正式结论）· 未改写正式结论」，并静态显示原正式结论；滑块恢复到原工况电流值自动回到正式报告；`返回正式报告`/`恢复初始值`复位。
  - `UNDETERMINED`（partial/未知孔壁/缺来源/错配/被篡改等）与 `INPUT_ERROR`：不显示合格/不合格或反求；保留原因与 V0.5 可核实局部环路压降；未知电阻边/过孔灰显且不按 0 计（`#rows tr.unk`、图中灰块、`未核算 1 项`）。
- **定位与图元对应**：点击负载卡片聚焦并展开该负载的正线/回流/共用段与受其他负载影响；点击约束行：`edge:*` 按图元 ID 定位到边（`#identity` 显示图元 ID/网络/长宽/层），负载上下限约束定位到对应负载及其路径（选中其最大压降段并解释电压约束不指向单段铜线），`source` 约束解释不对应单段铜线；点击逐段表行选中并定位图元；`最大单段压降`（红线与 `#worstinfo`）与`最先触限`（负载卡片徽标与 `#worstinfo`）分别标注；逐段表新增层、图元 ID、核对列（全部 `一致`），未核算项灰显。
- **图元与报告一致性（02 号验收项）**：页面准备阶段逐边核对：计算边的 `primitive_id` 必须在快照 `lines` 中，网络/层/宽一致，端点落在原始线段上（允许同图元切分多段与反向）；按各工况电流复算压降与 V0.5 环路压降逐一比对（≤0.0001 mV）；`positive_drop_v + return_rise_v = drop_v`；评估绑定与快照哈希/工程/PCB 身份一致；`--pair` 改后对比要求同工程/同 PCB/同端点/同负载/同铜参数/同规格，否则拒绝并保留原报告。
- **label.patch 修复**：`verify/volt_assess.py` 的 `_decode_constraint` 对 `:max_v` 改为 `tag[:-len(":max_v")]`（原先截 5 字符会留下多余冒号，`load` 成 `A:`/`B:`）；`tests/test_v07.py` 覆盖 `A/B/多字符 ID` 与 `:min_v/:max_v`，并验证上限形成最低电流时可由 `load` 字段精确找到对应负载。
- **限制**：交互试算不重算源窗区间、已知电流上限或热/载流；试算与加宽仅浏览器内展示，不改写正式结论、不修改任何文件或 PCB；离线「EDA 定位」仅给坐标与图元编号，不宣称与 EDA 窗口联动（36C 实验性定位工具独立保留，未经真实确认）。

离线复测：

```bash
python -B -m unittest tests.test_v07          # label + 生成器 + CLI 场景（19 项）
python -B -m unittest discover -s tests       # 全套（325 项）
python tests/v07_browser_fixtures.py --out .tmp/v07/web   # 生成浏览器验收场景（输出目录必须是新目录/空目录）
NODE_PATH=<playwright-core 所在 node_modules> node tests/test_v07_browser.cjs .tmp/v07/web .tmp/v07/shots
```

## V0.8 隔离副本局部加宽与回退（2026-12-19，依据桌面 42 号开工单 + 42A 筛选器）

42A 只做电气候选排序（`geometry_checked=false` / `write_authorized=false`），不判断空间、锁定、禁改区；V0.8 在其后增加安全预检与真实副本执行/回退/对比，未重写 42A 算法、未改原字节：

- **vendored 42A**：`verify/vendor/width42a/`（`rank_width.py`、`policy.json`、`test_rank.py`、`case_b_candidate.json`、`README_42A.md`、`review_browser.cjs` 原字节 + `PROVENANCE.md`）。`verify/widen_cli.py::run_vendor_rank()` 以子进程调用 `rank_width.py`；`policy.json` 只是演示参数，接入方由 `widen_precheck.py::derive_policy()` 按真实快照与禁改区导出 `protected_ids` 写入 `policy_resolved.json`（锁定图元 ∪ 与禁改区相交图元 ∪ 外部显式保护），不再用空数组代替真实约束。
- **空间预检** `verify/widen_precheck.py`（离线、只读）：逐项检查图元 ID 唯一、net/layer/原宽一致、目标宽 > 原宽（不缩窄）、在上限/候选宽度表内、非锁定/非保护、不与禁改区相交、加宽后铜（中心线 ± 目标半宽）在板框内且到异网同层走线/焊盘/孔/过孔间距满足快照 `ruleConfig.Spacing.Safe Spacing` 的 35µm(1oz)/70µm(2oz) 矩阵（Track-Track 4.0157 mil、Track-Pad/Via 5.9843 mil、Track-Hole 6.929 mil、Track-Board Outline 11.8 mil）。规则缺失/铜厚不支持/对象不受支持 → 未知即拒绝；全有或全无。铺铜：快照接口无填充区对象，`copper_pours_checked=false` 明示未核对，不声称已核对。
- **局部写入** `verify/pcb_js/widen_local.js`：仅按原始图元 ID `pcb_PrimitiveLine.modify(id,{lineWidth})`，写入前校验工程/PCB 身份与画布状态，写入后逐段回读；不新增/删除图元、不整网加宽（禁用 `act/widen.js`）；`injectFailAtEdit` 只是测试钩子（标注 simulated_fault，不冒充 DRC/电气违规），失败不自动回滚。
- **编排 CLI** `verify/widen_cli.py`：`baseline`（隔离副本回读+DRC+V0.5–V0.7 分析+可选修改前完整备份）→ `plan`（默认仅预演：真实约束 policy → 42A → 空间预检 → `PLAN_READY_PREVIEW_ONLY` / `NO_RANK_CANDIDATE` / `PRECHECK_REJECT`）→ `apply`（仅接受 `C:/嘉立创/工程路径/` 下名称含“隔离副本”且非源工程的路径；打开自建会话 → 实时回读并与基线核对 → 再跑预检 → 通过才写入 → 保存 → 关闭自建会话 → 重开回读含 DRC → 分析改后结果）→ `drill`（可丢弃副本：合法写第一段并保存 → 第二段注入模拟异常零写入 → 记录失败现场 → 基线备份文件级复制到全新隔离目录并逐文件 SHA-256 对照 → 重开回读核对）→ `report`（`verify/widen_diff.py` 逐项比较改动 ID、其它图元、板框、锁定、DRC 具体违规项、飞线、各工况/负载前后电压/压降/余量、树边宽度/电阻与端点/配置一致性，并生成对比 HTML）。只关闭本轮登记的自建会话；不删除目录、不猜 ID 重写、不批量结束进程。
- **报告复用 V0.7 页面**：`verify/v07_report/generator.py` 新增可选 `widen` 负载（未给出时与 V0.7 逐字节行为一致），`template.html` 新增 `#w08card` 改板对比区（检查项、改动图元、供电前后、树边电阻、DRC/飞线、预检逐项、回退演练摘要），页面仍做 SHA-256 校验与路径脱敏。
- **41 号文案修正**：负载卡片绑定约束不再固定显示“试算触限/最先触限”：当前仍有余量时显示“继续增流时先触限”，到达边界（余量≈0）才显示“已达边界”，电压越限显示“电压越限”；正式卡片电压状态显式前缀“电压”（电压余量/电压欠压/电压过压）；已知电流上限违规另加独立芯片“电流违规：源总电流超限/边 X 电流超限”，与电压状态分开标示。
- **实测（本轮隔离副本，详见桌面 `V0.8-证据/`）**：宽裕版仅改 2 个原始图元 ID（`98fadfac86941945` GND 底层 NE0005 25→50 mil、`e4c7fd2d298189f4` VIN 顶层 PE0005 25→50 mil），保存-关闭-重开回读：仅这两段宽度变化，焊盘/器件/过孔/板框/端点/网络/层不变，DRC 0→0（具体违规新增 0）、飞线 0→0，工程 FAIL→PASS（仅A PASS、仅B 4.842→4.866 V、双开 B 压降 118→94 mV 端电压 4.832→4.856 V、A 4.8775 V 不变）。受阻版（锁定 PE0005 + 同层近距离障碍线 + 覆盖 NE0005 的禁改区）：42A 在真实约束下 `NO_MATCH_IN_GRID`（`tested=599`），对 PE0005/NE0005 的显式尝试分别被 `LOCKED/CLEARANCE_TRACK` 与 `KEEPOUT/PROTECTED` 拒绝，`apply` 实时预检拒绝且零写入（6 文件清单与实时回读均与基线一致）。回退演练：演练副本第 1 段合法写入保存成功（50 mil），第 2 段写入前注入模拟异常（0 次尝试、零写入）；用修改前基线备份复制到新隔离目录后 6 文件逐字节一致、PCB UUID 一致、重读几何/规则/DRC 与基线一致（`restored_verified=true`）。注：EDA 按打开路径重新分配工程容器 UUID（`project.uuid` 与 `footprint.libraryUuid`），PCB/图元/规则/文件哈希不变，报告已如实记录映射。
- **测试**：`tests/test_v08.py` 22 项（42A vendor 哈希/自测 8 项/994 组合复算/单段不足/保护 ID/真实约束 policy/预检 7 类拒绝与规则值/前后对比正反例/plan 三种状态/报告 widen 负载与脱敏/文案静态/隔离路径守卫/容器 UUID 归一）；`tests/v08_browser_fixtures.py` + `tests/test_v08_browser.cjs` 19 项（无头 Edge 离线：对比区渲染、数值、预检、继续增流时先触限/已达边界、电压与电流违规分示）；`tests/test_v07_browser.cjs` 同步更新 41 号文案期望（119 项）。

复测命令：

```bash
python -B -m unittest discover -s tests -p "test_v08.py"
python tests/v08_browser_fixtures.py --out .tmp/v08/web
NODE_PATH=<playwright-core node_modules> node tests/test_v08_browser.cjs .tmp/v08/web .tmp/v08/shots
python verify/widen_cli.py baseline --project "<隔离副本.eprj3>" --config tests/fixtures/v05_case_b_config.json --spec tests/fixtures/v06_case_b_load_spec.json --out-dir <新目录> --backup-dir <备份目录>
python verify/widen_cli.py plan --baseline-dir <基线目录> --out-dir <计划目录> [--constraints <禁改区.json>]
python verify/widen_cli.py apply --plan <plan.json> --project "<隔离副本.eprj3>" --baseline-dir <基线目录> --config ... --spec ... --out-dir <改后目录>
python verify/widen_cli.py drill --plan <plan.json> --project "<演练副本.eprj3>" --baseline-dir <基线目录> --baseline-backup <备份目录> --baseline-manifest <备份清单.json> --restore-dir "<新恢复隔离目录>" --config ... --spec ... --out-dir <演练目录>
python verify/widen_cli.py report --baseline-dir <基线目录> --after-dir <改后目录> --plan <plan.json> --precheck <precheck.json> --apply <apply_result.json> [--drill <drill_report.json>] --out-dir <报告目录> --html <对比报告.html>
```

## V0.8.1 补修（2026-12-19，依据桌面 44 号重点验收与补修单）

- **合入 44-geometry.patch**（`verify/widen_precheck.py` 语义原样合入，21 行）：预检按“同批最终宽度的未来快照”互检（一段被拒不会缩回另一段的已请求增宽；正序/反序同结果、整批全有或全无）；禁改区同时检查铜边缘（中心线到禁改区矩形距离 ≤ 目标半宽即拒绝，不再只查中心线）；显式未建模铜面字段（`pours/poured/pourFills/fills/copper_pours/planes` 非空）与 `pourData` 不完整/非空 → `UNVERIFIED_POUR` 拒绝。外部 `44-checks.py` 由 Review 5 降为 Review 0（10/10）。
- **铺铜采集完整性（补丁之外）**：新增 `verify/pcb_js/readback_pours.js`（只读 `PCB_PrimitivePour/Poured/Fill/Region/Polyline` 严格取数组；任一不可读/抛错/非数组即 `readable=false`，不当作空）；`widen_cli baseline` 在指定 PCB 实时采集并写出 `pour_evidence.json`（绑定基线快照 sha256、工程/PCB UUID、脚本 sha256、板框 ID、采集时间）；`validate_pour_evidence_obj/file()` 区分“确认接口可读且各列表为空”与“未采集/异常/非空/过期/脚本变/快照不符”。`plan` 仍可离线显示候选，但 `write_eligibility.eligible=false`（历史样例无证据只标 `offline_candidate_display_only`，不授予写入资格）；`apply`/`drill` 写入前同时要求基线证据有效 + 本会话实时只读采集可读且空（`POUR_MAX_AGE_S=1800`），任一不满足 → `REFUSED_POUR_UNVERIFIED` 零写入。
- **隔离副本真实来源（补丁之外）**：新增 `verify/widen_provenance.py` 与 `widen_cli.py derive/--prov-registry`。`derive` 从公开案例 B 源工程只读派生全新隔离副本（替换 5 个容器 UUID、改名、核对源派生前后哈希一致），并把源/目标清单、UUID 映射、PCB UUID、创建时间写入 `provenance_registry.json`。`apply`/`drill` 打开会话前校验：登记记录存在、目标路径与登记一致、源/目标互不包含、源清单未变、目标文件清单与派生时一致、PCB UUID 与记录/基线/计划一致、基线快照哈希与备份清单一致；未登记但名称含“隔离副本”的目录 → `REFUSED_PROVENANCE`（不打开会话、不写）。
- **实测（新派生副本，单次定向验证）**：`VoltReach V0.8.1 案例C 定向验证 隔离副本`（PCB `88dea749f29110bd`）：实时铺铜读取 pour/poured/fill/region 均 readable=true count=0、板框 1；42A 候选 2 段 25→50；禁改区近边实验（y=270 起，原铜边 262.5、改后 275）经真实 `apply` 被 `KEEPOUT` 拒绝（modify=0、save=0、清单不变）；正常 `apply` 写入 2 段、保存 1 次、重开工程 PASS（双开 B 118→94 mV、4.832→4.856 V，A 4.8775 V 不变，DRC 0、飞线 0）；过期铺铜证据的 `apply` 被 `REFUSED_POUR_UNVERIFIED` 拒绝（modify=0、save=0、清单不变）；旧未登记“隔离副本”目标被 `REFUSED_PROVENANCE` 拒绝（未开会话）；新派生回退演练副本过门禁后第一段写 1 段存 1 次、第二段注入异常 0 写入，基线恢复到新目录后重读核对 `restored_verified=true`。
- **测试**：`tests/test_v081.py` 15 项（同批互检正反序/间距边界、禁改区铜边缘/其它层不误伤、显式铜面与 pourData、铺铜证据有效/过期/未来时间/绑定不符/非空/脚本变/板框不符/缺失、plan 无证据仅离线候选/有证据可写/显式铜面拒绝、派生登记/未登记拒绝/目标或源被改/源目标同目录/PCB 不符、基线绑定与备份清单）；原 `test_v08.py` 22 项、`test_v07.py` 19 项不变通过。
