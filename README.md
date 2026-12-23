# 电之所至 VoltReach · 电源设计与供电余量分析

**再接一块负载，哪一路会先欠压？** 电之所至把正线压降和回流地抬升分开计算。点选负载、调节电流，就能看到另一条支路受了多少影响。画图时还可以对照图纸阻值与料号，定位反馈和开关节点。

`#嘉立创EDA AI生态热身赛`　·　[运行案例](#三个离线案例)　·　[使用自己的板子](#用自己的板子看反馈和布局)　·　[Skill 入口](SKILL.md)　·　[MIT](LICENSE)

![双路同时开启时，选中负载 B，正线与地回流分别高亮显示](docs/demo/board.png)

**读图**　示例中源端为 4.950 V。正线掉 56 mV，回流地抬升 62 mV，B 端只剩 4.832 V，比 4.850 V 下限低 18 mV。只看正线就会漏掉这次欠压。

## Windows 双击入口

完整解压后双击根目录的 **VoltReach.pyw**。使用带 Tcl/Tk 的 Python 3.10 或以上版本。若系统未关联此扩展名，可在仓库根目录运行 `python -B VoltReach.pyw`。界面独立于编辑器，不安装插件。

1. 初次使用可直接点「体验三个离线案例」。读自己的板子时，先打开嘉立创专业版工程，点「连接 / 刷新窗口」。多窗口需要手动选一个。
2. 先点原理图画布再按「读取原理图」，然后点同一个工程的 PCB 画布，再按「读取 PCB」。也可以只读 PCB，此时不检查料号。
3. 确认参考地。遇到未收录的 Buck 或 Boost 芯片时，可点「补充芯片参数」，按手册填写功能脚和反馈参考电压。点「生成并打开工作台」，进入本地浏览器报告。
4. 需要复用时，从「打开采集目录」查看本次快照。下次用「打开已存快照」选该目录，再按需载入原配置。详见[桌面入口与限制](docs/WORKBENCH.md#桌面入口与限制)。

### 不写 JSON，直接设置两路负载

读入 PCB 后点「设置双路工况」。在第一栏按位号与坐标确认供电正端、取流孔、地参考，填写源电压和负载电流。在第二栏点选 2 至 6 个地孔。在第三栏按实际材料填写参数，可先点「查找倍率候选」。核对后应用，再生成工作台。生成的 conditions.json 位于报告目录上一级，后续可载入同一快照继续编辑。

双路功能仅用于满足[模型条件](docs/DUAL_DC.md)的两路独立稳压输出，需 NumPy 和 SciPy。只有焊盘符合筛选条件不代表该网是独立输出。缺数据时仍可用基础工作台查线。

## 三个离线案例

[下载 ZIP](https://github.com/lch-creat/eda-power-agent/archive/refs/heads/main.zip) 并解压，在包含 `SKILL.md` 的目录打开终端。使用 Python 3.10 或更高版本，三个案例仅需标准库，无需启动 EDA 或配置模型。

~~~sh
python -B demo/run.py
~~~

看到 `3/3 OK` 后用浏览器打开 **`out/demo/index.html`**。再次运行请换用新目录，例如 `python -B demo/run.py --out out/demo2`。脚本会保留计算明细和 `manifest.json`，不覆盖上次结果。

### 目标验收表

| 案例与输入 | 亲手试一下 | 可核验的结果 |
|---|---|---|
| 01 · TPS54302 降压板，网表与 PCB 快照 | 打开联合审查，查看分压下限和回流证据 | 下限约 4.866 V，比 4.850 V 高约 16.01 mV。回流模型不完整，整板待复核 |
| 02 · 双负载配电板，铜段和恒流工况 | 选双开，保持 A 为 0.5 A，把 B 从 1.50 A 调到 1.25 A | B 端由 4.832 V 回到 4.850 V。只按电压约束，B 需减少 0.25 A |
| 03 · MT3608 升压教学图，带料号冲突 | 点 U1 的电压差异，展开修改预览，再按图纸恢复全部阻值 | 按料号为 5.0 V，按图纸为 6.6 V。原始记录不变 |

案例 01、02 使用两块独立的工程快照。案例 03 是专门构造的教学电路，图纸、布局和网络见 [demo](demo/)，未在 EDA 中执行 DRC。数值为模型推算。验收通过表示复现了预期结果，包括案例 02 的欠压。

| 从原理图查料号 | 从料号试算输出 |
|---|---|
| ![反馈上臂电阻 R1 的原图位置](docs/demo/sheet.png) | ![修改前后的分压电流和 E24 取值](docs/demo/preview.png) |

## 让 Agent 使用

将完整仓库放在支持本地 Skill 的 Agent 可访问的目录，让它加载根目录的 [SKILL.md](SKILL.md) 并在本地运行 Python。可直接发送这段话。

~~~text
使用电之所至 Skill，在仓库根目录运行三个离线案例，打开双负载报告。
保持 A 不变，解释 B 还能增加多少电流、先受什么限制，给出正线和回流各自的贡献。
只读分析，不修改工程。
~~~

想从需求生成可编辑草稿，可查看 [TPS54302 设计入口](design/README.md)。写入仅限明确授权的新建隔离工程。当前元件和电路支持范围见 [工作台说明](docs/WORKBENCH.md)。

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

## 单源配电报告与增载试算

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

## 验证与开发记录

- [三案例复现与模型验证方法](demo/README.md) · [双层地回流](docs/DUAL_DC.md) · [早期开发与测试记录](docs/DEVELOPMENT_HISTORY.md) · [旧版结论勘误](docs/ERRATA-V0.1.md)
- 仓库的 MIT 许可适用于自编代码。第三方案例、数据和手册保留各自来源与许可。
