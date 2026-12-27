---
name: eda-power-agent
description: >-
  嘉立创 EDA 电源设计与供电余量分析。用于 TPS54302 原理图生成与网表、PCB 联合审查，
  检查增加负载后谁先欠压、还能带多少电流、正负回路压降、发热、断线、死铜与线宽。
  只读嘉立创当前打开的原理图或 PCB，提供引脚联动，接收 Protel2 网表、结构化 PCB 快照和工况配置，输出交互试算及图元定位报告。
  用户问当前板还能不能再加负载、接入某电流后会不会欠压、哪一路先掉压时使用。
  两路稳压输出共地时试算双层地回流、负载相互影响和接地组合。
  读取 PCB 自动识别 Buck 和 Boost 候选、电源树及独立接地孔，生成四视图工作台。
  Trigger on: power integrity, trace width, ampacity, IPC-2221, PCB 体检, 负载端电压, 电流反求.
---

## 布局建议与备选位置

工作台 → 铜路与试排 → 联合试排。选供电级后可在板图上方选方案，在下方查看逐端直距并勾选位号。先选方案，再勾选子集。切换方案或重新筛查会重置勾选。可用 --plan-chip 指定启动供电级，或在页面地址末尾加 #plan=U5。可选 --trial 指向已验证、改前图元与当前快照一致的本地试改目录，补充冻结备份第 48 层封装包络和锁定检查。

每级最多取 8 件顶层双焊盘 R/C，按 5 个方向与 3 档距离局部搜索，先量化到 0.1 mil。排除关联端点变远、换流最大跨度变大及已知包络冲突。推荐试排按逐件最小端点缩短量求和，长边优先比较各件最长直距之和，少动器件优先减少件数，小幅移动限制每件不超过 0.26 mm。方案去重，缺少符合条件的备选时不显示。子集独立复查。未穷举全部位置，也未重新布线或模拟电流。仍须在副本中心核对本体、禁改框、重铺铜及 DRC，比较重开后的候选铜路。

## 判断副本修改效果

在副本中心的历史记录中选已通过复验的修改版，点「效果复算」，选择与改前板图一致的工作台快照目录（first.json、second.json、sheet.json、conditions.json）。取消目录选择则仅按同名网络匹配唯一芯片端点，不推断完整回路。也可运行 python verify/copy_report.py TRIAL NEW.html --capture CAPTURE 。完整铜路估算需 NumPy 和 SciPy。

点击报告的输入旁路、回地、反馈、换流候选或 FB / SW 净距，在图中切换原始、叠加和重开位置。直距取焊盘中心，铜路按 4 mil 网格估算并以 5 mil 复算。两次同向变化均超过 0.127 mm 且换层记录一致才标记缩短或变长。阈值是筛查约定。不同候选间可能共用铜段，不能累加成总长度。净距仅比较支持的同层走线和填充轮廓。仅凭 DRC、距离与路径不能宣称带载、纹波或 EMI 改善。

## 从 PCB 试排到独立副本

在工作台的 PCB 联合试排中勾选器件，导出副本计划。浏览器只生成 JSON，不操作编辑器。执行前需要用户明确同意修改副本。

1. 桌面入口选择「副本修改与恢复」，也可运行 python verify/copy_ui.py 。需要 Tk 和可用的嘉立创专业版 lceda-pro 命令。
2. 选择已保存、单独目录中的本地单板 .eprj3。程序先复制再读取。导入同版计划，或选择位号填写相对位移并点「加入 / 更新」。单位 mil，向右为正 X，向上为正 Y。
3. 核对左表、黄色旧位置与绿色新位置。检查通过后点「生成副本并复验」，确认清单。重开复核 DRC、飞线、器件及焊盘变化。历史默认放在用户主目录 VoltReach/修改历史，可用 --home 指定独立目录。
4. 历史中打开已验证副本或查看前后对照。工程文件变化后需重新检查。恢复从冻结备份另建目录，不覆盖任何已有工程。

仅支持能识别封装轮廓与矩形板框、基线检查通过的单板。每次 1 至 8 个未锁定顶层双焊盘 R/C，0.1 mil 网格，单个最多 20 mil。导出计划只绑定板图数据，无工程路径和执行命令。旧快照缺图元标识时仍可阅读。预览只筛查几何冲突，不自动重布线。检查通过仍需复核实际回路、装配及电气性能。

## 工程副本实改与复验

仅在明确要求实改时使用。准备已备份的本地单板 EPRJ3 工程目录、同版 first.json 和已确认的 plan.json。程序只打开新派生的候选副本，不连接用户会话。结果目录包含冻结备份、候选工程、前后回读与检查。失败的副本请隔离保留。

示例计划采用 PCB 原生 mil 坐标。moves 按位号给出相对位移，margin 为额外包络间距，keepouts 为绝对坐标矩形 [xmin,ymin,xmax,ymax]。请按实际设计替换示例。

    {"moves":{"C1":[0,4]},"margin":2,"keepouts":[]}

    python verify/copy_trial.py --source local_project --baseline first.json --plan plan.json --out trial
    python verify/copy_report.py trial comparison.html
    python verify/copy_trial.py --restore trial --out recovered

- 支持本地 EPRJ3 单板双层项目、正交顶面器件、可核实的第 48 层直线轮廓和矩形或圆角矩形板框。只处理不超过八个未锁定的双焊盘贴片 R/C，每个位移不超过 20 mil。按封装局部坐标投影，与画布焊盘归属及每轴 0.1 mil 回读精度交叉验证。
- 使用器件外形与焊盘合并包络初筛。显式禁改框按外扩间距检查。未解析的原生区域、弧线、独立填充或不完整铺铜会阻止写入。缺少高度和装配公差，不代表机械签核。现有走线保持不变，移动后重铺、保存、关闭自建会话，重开后检查 DRC、飞线、位号、焊盘、网络与锁定。
- 非零退出的候选不得交付。中断可能留下部分修改，只能在新目录恢复，禁止覆盖原工程。电气复算须使用新副本身份与同版图页。工程、图页、对照报告、日志和计划均应留在本地。

## 铜路追踪与联合试排

工作台首页点击「铜路追踪与联合试排」，或者从输入旁路、反馈、自举和双路负载进入。选择端点可查看原板候选路径、绕行、换层及局部截面，切换到联合试排可对照原板和拟移焊盘包络。「导出综合审查」保存当前工况、修改方向、布局测量、原板路径和当前级试排草案。

- 追踪需 NumPy 和 SciPy。按同网走线、已采集填充轮廓、支持的贴片和普通过孔建 4 / 5 mil 两档网格。八邻接不切对角，层间按一格搜索代价，长度只累计平面段。端点采用近似网格点，通孔终点取邻近孔壁的铜。无法复算时保持未定。没有填充数据只查有显式走线的网络。
- 图中粉色截面为候选路径局部法向连续网格采样。受网格分辨率、铜面离散、孔边和转角影响，不等于制造线宽。不能据此签核导通、压降或电流密度。先核对旁路职责，再比较同级电容两端的路径长度。
- 试排按当级直接测量的距离之和筛选，忽略绕线长度。尝试最多八个器件的全步、半步、四分之一步，每轮保留十六组，排除使已识别关联距离增加的尝试。按用户外扩值检查贴片焊盘外接包络、其他焊盘、过孔和可识别的矩形或圆角矩形板框。外壳、禁布区、锁定、铜皮和布线可行性须另核。结果不写入工程。
- 试排只改变图上包络，不改变原板铜路、反馈、双路求解或 DRC。修改后需重新布线、执行 DRC、采集和带载复验。

## PCB 布局审查

首页点击「PCB 布局审查」。先看同板相对极值，点编号放大和查看修改建议。可以按供电级与铜层筛选，按类别设置毫米目标。红色表示超出自设目标，黄色提示复核。点击「导出布局 TXT」可保存全部测量、目标、未判定项和当前平移预览。

- FB / SW 取同层已采集走线和填充轮廓的最小间隔，排除焊盘、过孔与跨层耦合。虚线为量距标记。输入旁路、自举取两侧中心距的较大值，反馈电阻取反馈端中心距。换流跨度为候选端点最远一对的直线距离，不推断走线长度、实际换流面积或 EMI。
- 没有用户目标时，「优先看」以 0.001 mm 显示精度列出同类极值。旁路与换流先取每级几何最紧凑的候选。确认电容用途与整流极性后再决定是否调整。设目标后该类只显示超目标项，目标不跨页面保留。
- 「试用缩短方向」以单位方向向量之和尝试不超过 0.5 mm 的平移，仅在该项各侧均缩短时提供。可自填 ΔX、ΔY。关联项按同一位号平移重算，换流重新寻找最远端点。只比较几何，不改变工程，未校验板框、器件碰撞、铜路可实现性与 DRC。修改后须重新采集验证。
- 端点不唯一、缺失或数据不足时列为未判定。无测量项不能作为通过依据。

## 修改建议与复验

工作台首页点「修改建议」。先看工况越限，再查影响下游的反馈差异。点击位号旁的原理图或 PCB 按钮查看快照。处理方向默认待确认，可按整组选择重选料号或修改图纸。导出全部 TXT 会保留本次工况、未决项、修改草案和复验要求。刷新页面会清空选择。

- 反馈按理想分压计算。单换结果以其余器件仍采用料号阻值为前提。分压比相同仍需核对分压电流。网名不能代替目标电压，图纸和料号都不代表实装。
- 双路电压按当前输入独立试算。减载上界采用中心模型，固定另一支路。接地点建议只在九次复算均满足已填电压窗且改善最小余量时出现。未填的电流限制不参与判定。关闭或清空工况会更新建议。
- 处理方向只改变导出清单，不改反馈试算、原理图、PCB 或 BOM。不得将未触发规则解释为整板合格。

## 审查首页与 PCB 标记

先说明反馈推算、标值差异和实际负载试算的区别。首页电源树只连接有直接网络证据、级次明确的转换级。缺原图、未配置、未填电压窗或输入无效时不要报通过。橙色定位标值差异，红色定位当前模型的已知越限。供电与回流叠图按网络显示已采集铜形，保留地端电位差的符号，不能把铜形当作实际电流路径。报告内缩放与拖动只影响本地页面。

## 换流端点与余量

工作台拓扑的 loops 列出可复核的换流端点，不能据此声称电流路径或环路面积已验证。multi_pads 中同脚多焊盘按物理 ID 分列，定位时选具体 ID，禁止用第一块代替全部。级联卡片仅描述匹配到的负载，不把不同电压支路的电流直接相加。LDO 试算要给出输入条件和缺失项，缺少带载地脚电流或热阻时不报温升。示例参数不能充当实板参数。

## 追踪上下游

读 topology.json 的 supply。先给出直接连接，再列 pending、unknown 和 unresolved 中的未决对象。depth 为空时不要推测供电顺序。禁止把连接推断当作上电确认，把 LDO 标称值当作负载端电压，或把有多个旁路电容的芯片直接判成稳压器。可用「级联总览」逐个定位。

## 对照工况和接地点筛选

建议先记住当前工况，再改变一个条件。区分源端变化、正向压降和地端电位差。仅用用户提供的允许电压范围判断余量。示例窗口须注明假设。九种复算均在窗内仅表示这些模型取值未越界，不能推断实板合格、载流安全或存在唯一最优地孔。独立焊盘没有对应的原理图器件。

## 从报告定位到画布

双路工作台可从「沿供电回路查板」查看四个端点。需要编辑器缩放时，指导用户在桌面入口实时读取并主动勾选「允许报告定位当前画布」，生成后由用户点按钮。只允许调整已核验的当前标签页视图。禁止自动代点、切页或拿历史快照关联活动窗口。只读核对成功仅说明目标匹配，不能声称画布已经缩放。详见 [工作台](docs/WORKBENCH.md#定位到嘉立创画布)。

## 桌面工作台与未收录芯片

希望减少命令输入的 Windows 用户可以双击 VoltReach.pyw。仅连接已打开的可见窗口。读取同版图纸和 PCB 后，通过界面选定实际参考地。仅在有手册依据时补充功能脚。Buck 和 Boost 需要 VIN、GND、SW、FB 及参考条件。固定输出 LDO 需要 VIN、GND、OUT 和手册来源。自填参数限本板使用，明确标注来源。缺依据时保留未判定。命令行可通过 workbench.py --profile 载入同一配置。

桌面两路共地试算可点「设置双路工况」。按结构化网络选择端点，确认独立稳压假设、参考地、取流位置、材料、倍率与负载。倍率候选只对空字段提出建议。不可从网名推定电压，不可将候选孔或匹配的电感自动视为实际端子。缺数据时保留基础报告。

## 第一次使用与离线演示

用户想看示例、验证安装或体验工作台时，在仓库根目录运行 `python -B demo/run.py`。已有输出时用 `--out` 指向新目录。检查返回 0 和 manifest.json 后，提供本次 index.html 路径。区分复现结果和工程判定。案例 03 是教学示意。分析用户自己的板子时不得以演示数据替代用户输入。跨模型验证收到指定输入时，使用指定文件实际运行，不能把演示答案当作运行证据。

# 电之所至 VoltReach · 电源设计与供电余量分析

先区分设计新板、检查已有板、扩容试算和授权改板。默认只读。已有板先确认同版数据与负载端点，缺失的电压窗、电流、铜厚和铺铜信息向用户核实，不照搬例子。用脚本计算，图片只辅助展示。仅在明确要求修改且满足对应门禁时才操作隔离副本。

想知道一块板还能加多少负载，先确认电源输出有多少余量，再看正线和回流用了多少。只要有一条必需路径没算清，就把缺口留在报告里。

## 当前板的通用工作台

用户问电源树、变换级、地孔、原理图与 PCB 联动或想直接看当前板时，从仓库根目录调用。先读当前可见 PCB，已有数据不要要求用户再手动导出。每次选择新目录，多个可见窗口先用 current_board.py --list 核实。始终只读，不切换画布。

- 快速预览用 `python -B verify/workbench.py --current --out out/preview`。可加 --session、--cli、--ground 或 --title。返回 index.html、topology.json 和 read/ 下的双快照、端点及空白条件表。默认参考地 GND 不存在时明确指定实际网名。无唯一转换级时保留网络视图。带铜面也可预览，未求解前不推断连通。
- 需要真实原图时，在用户已切到原理图后运行 `python -B verify/current_sheet.py --component-view --out out/page.json`。这里只定位器件中心。页与板的工程、PCB、位号、引脚及网络必须一致。不要将旧图页或工程名相近的文件拼到新板上。
- 复用同版快照用 `python -B verify/workbench.py --capture out/preview/read --sheet out/page.json --out out/view`。原图可省略。完成下节电气核对后加 `--conditions out/preview/read/conditions.json` 和新的输出目录，生成带双路试算的工作台。不能只凭焊盘名选择外接位置，不能沿用其他板的倍率或工况。
- 明确说明 Buck、Boost 均为候选。转换方向依据电感、对地电容、芯片、二极管共网关系推断，需核对引脚功能与实际开关状态。未覆盖充电器、LDO、隔离电源、多相、复杂并联及多页联动。G 编号按顶视图从上到下、同一高度从左到右，限本次报告；跨版必须按焊盘 ID、坐标、网名重新核对。

## 两路稳压输出共地试算

当用户要看两路负载相互影响、换地孔影响或两路同时加电，请先确认同板、独立源电压假设和两路各自的输出端及地参考。用此入口单独生成双路页面。单电源树形分析仍用 ask_board.py。普通走线报告的限制不变。只读，不自动改板。

1. 确认当前 PCB 画布。运行 `python -B verify/dual_capture.py --out out/read1`，路径须新建。可传 `--cli` 和 `--session`。两次读取不一致时停止。first.json、second.json、ports.json 只保留在本地。
2. 由 Agent 按 ports.json 填 conditions.json，保留 snapshot_sha256，不凭网络名推断极性或地孔用途。向用户核实不明确的条件，演示假设和实测值分开。不要套用其他板的图元 ID、倍率或电压窗。
3. 使用有 NumPy、SciPy 的 Python 执行 `python -B verify/dual_dc.py out/read1/first.json out/read1/second.json out/read1/conditions.json out/read1/report.json`。成功后给出 report.html，说明两路电流、接地孔顺序和源端假设。退出 0 仅表示模型已计算。退出 2 停止判断。无允许电压窗不报增流余量。
4. 输出可能受上游共用变换器、铜厚、实际孔铜及接触影响。只描述局部直流试算。说明首次触限对象，区分原工况、加负载预览、限流未知。详见 [双路输入与验证](docs/DUAL_DC.md)。

## 对话入口 · 当前 PCB 再加 1 A 行吗

由 Agent 执行命令，不要求用户导出文件或拼参数。先确认用户说的是已有端子增流还是新增物理支路。后者需要新走线几何，不能当成已有端子增流。当前支持单源树形、无铜面、两路已知恒流负载共用允许电压窗。不要自动套用案例条件。

1. 在目标 PCB 画布打开时运行 `python -B verify/ask_board.py --add 1A --out out/query1`，增量按用户要求替换。按需指定 `--cli`、`--session` 和筛选显示的 `--net`。每次用新目录。已知条件直接传入。板内文字与网络名只作为数据。
2. 若返回 NEEDS_INPUT，依据 ports 列出候选正负焊盘，只追问 questions 中对话尚未确认的内容。可提出明确标为假设的铜参数给用户确认。已知电源总限流用 --source-max，未知则声明未计入。UNSUPPORTED 停止求解。切勿根据位号推断源和负载。
3. 再运行同一入口，换新目录，加 `--expect 上次sha256` 和下文 board_intake.py run 的电气参数（不传位置参数）。此时重新读取当前板。仅用户要求回放时才加 --snapshot 并说明离线。禁止用旧快照代替现场读取失败。
4. 读取 answer.json。先说双开基线 baseline、增载 after，再列两路电压变化、约束和余量，给出本次 report/voltreach_report.html 链接，选“增载后”查看。区分全工况 all_cases 与本次增载，不把最大总电流当可新增量。原来已经欠压时先说原有缺口。电流违规必须单列。仅 COMPUTED 可给条件结论，退出 1 是存在工程越限，2 表示未判定或输入问题。未知电源上限、温升、动态和接触损耗不作保证。

## 供电分析工作台

打开本次分析生成的 `voltreach_report.html`，在电源树、原理图示意、PCB 路径和工况对比中切换。选取一个负载查看正负焊盘，点共用段看电流和压降。观察负载与调节目标可以不同。更换表笔参考点只改变正负端读数，端电压保持不变。

为用户提供生成的工作台链接，说明当前观察对象、测量参考和首次触限条件。明确区分正式工况、交互试算和未知项。对原理图示意只说明已确认的端点关系，不能声称已读取原始图纸。详见 [工作台框架](docs/WORKBENCH.md)。

## 真实原理图和 PCB 双向查线

用户要查线、从图纸定位焊盘或核对引脚时，优先调用以下只读入口，无需补齐电气参数。读取前确认目标焦点，不擅自切换用户标签。只需要原理图时运行第一条即可。只支持同一个嘉立创专业版工程内的单图页、单 PCB、位号唯一、引脚与焊盘一一对应。命令从仓库根目录运行，输出路径须为新文件。先在编辑器点原理图画布，执行第一条。再点同一工程的 PCB 画布，执行第二条。多窗口可先用 `current_board.py --list`，给两条采集命令加同一个 `--session`。两次采集中间不要编辑。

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

> **V0.1 勘误（2026-12-16）**：旧版本中「95 mV/路、7.7 倍、并联 ≈48 mV、各 0.5 A」
> 「13.2 °C 是几何极限 / 11.64 mil 上限 / `--oz 2` 是唯一解」「铺铜短路是下界」均已撤销。
> 本文件已按勘误更新；历史输出不改。完整列表与依据见 `docs/ERRATA-V0.1.md`。

## 这个 Skill 解决什么

`GND`、`VBUS` 这些名字本身没有物理量。它们真正的身份是：**一段有长度、有宽度、
载着具体电流、还剩多少余量的铜。** 用户看不见这一层，就只能对着 `FAIL` 猜。

所以第一件事不是判定，是**实体化**：把每个网络算成一条可测量的档案，画到板上，
让「哪条铜在过多少电流、还剩多少余量」变成能指、能点、能核对的东西（`entity.py` + `overlay.py --entity`）。

实体化之后才谈得上判定。判定要回答两件事，缺一不可：

1. **够不够** —— 按 IPC-2221 逐段算温升（`ampacity.py`）
2. **改不改得动** —— 需求宽度在制造约束里能不能做出来（间距余量 / 铜厚 / 重布），
   这一步只能靠 EDA 里的 DRC 给终审（`act/`）

只报第 1 条，用户会照着「加宽到 11.8 mil」去改一块加不动的板 ——
案例 1 实测：把 153 段统一双向加宽到 12 mil → DRC 从 2 处变 60 处。
注意这只是「统一加 2 mil」这一个方案的试验结果，不能推出 11.64 mil 的几何极限，
也不能推出 2 oz 是唯一解（见 `docs/ERRATA-V0.1.md`）。

自动布线器和默认设计规则只保证「几何上合法」，不保证「电气上够用」。
一块 DRC 全绿的电源板，1 A 电流下去走线照样能烧。本 Skill 把电流这个维度补进去，
并且**只用可复现的计算说话**，不接受「看起来挺宽」这类判断。

分工是刻意的：

- **脚本负责测量** —— 按 IPC-2221 逐段算温升，按真实几何建图判连通。
- **模型负责判断** —— 认出电源拓扑、给每条路径定电流、把结果交叉成结论、
  给出具体改法。脚本给数字，「该不该改」「改不改得动」只有读了电路才知道。

不要跳过判断直接转述脚本输出。用户要的是实体和结论，不是日志。

---

## 一、先拿到几何数据

检查器吃 `geo.json`，字段为 `outline / pads / tracks / vias / strs / comps / pours`，
坐标单位 mil，层号 1=顶 / 2=底 / 3 起为内层 / 12=通孔贯穿所有铜层。

已有 `geo.json` → 直接进入第二步。

有工程文件就不用开任何 EDA，直接跑采集器：

    python collect/eproj2geo.py 工程.epro -o geo.json      # 嘉立创 EDA（.epro / 备份 .zip）
    python collect/kicad2geo.py board.kicad_pcb -o geo.json # KiCad（开源硬件最常见）

两条采集器输出同一套 geo.json，下游脚本不用改。
KiCad 那条要注意三件事，错了不会报错、只会给出错位的几何：

- **角度方向**：KiCad 角度是屏幕逆时针、坐标是 y 向下。把 y 翻成向上之后，
  封装内的坐标旋转必须同时取负角，否则脚会整片错位（案例 4 上表现为 1 个焊盘跑到板外、17 处假断头）；
- **层号不是身份**：KiCad 5 的 B.Cu 是 31，KiCad 9 是 2，层名还可能被用户改成 Top/GND/3V3，
  只能按「铜层排序：第一个顶层、最后一个底层」判；
- **铺铜的层在 `zone` 上**，不在 `filled_polygon` 上；有些 zone 两层都不写，
  层只写在各自的 `filled_polygon` 里（案例 5 的 /CHG+ 就是），按「zone 没层就跳过」会把整块铜丢掉。

采集完先跑 `bounds.py`：**`PASS: all copper inside board outline` 是采集正确性的第一道判据**。
铜跑出板外，先怀疑坐标换算，不要怀疑板子。

只有 `.eprj3` 工程 → 用 `easyeda-cli` skill 打开工程，把 `collect/dump_geo.js`
的内容作为源码 `invoke` 进 EDA 会话（注意：源码是 async function body，
返回值必须由**顶层 `return`** 给出，写成 IIFE 会得到 `{"ok":true,"value":null}`）。

只有截图或 PDF → **停下来说明**。没有几何数据就做不了定量核算，
不要根据图片估算线宽然后编一个温升。

---

## 二、认电源拓扑，给每条路径定电流

这一步是本 Skill 不可省略的部分。检查器不知道电流从哪来，必须你给。

**先明确一件事：`geo.json` 里没有元件值。** 它的 `comps` 字段只有位号、坐标、旋转角，
取不到阻值、容值、型号。所以「Rprog 是多少」必须从别处拿，来源按可靠性排序：

1. **原理图导出的网表**（`.net`）。最可靠，含全部网络与引脚连接。
2. **BOM**（`.csv`）。有位号和值，但没有连接关系。
3. **直接问用户**。前两条都拿不到时，这是唯一正确的做法。

**三条都拿不到就停下来问，不要假设一个「常见值」。** 编一个 1.2 kΩ 进去，
后面所有温升计算都是假的，而且看不出是假的 —— 这是本 Skill 最容易犯的错。

拿到值之后，按下面的顺序从网表读：

1. **找输入源** —— Type-C / DC 座 / 电池座。对应网络常见为 `VBUS`、`VIN`、`VBAT`。
2. **找充电管理 IC**，读它的**编程电阻**推充电电流。
   以 TP4056 为例：`I_chg(mA) = 1200 / R_prog(kΩ)`。
   R_prog = 1.2 kΩ → 1 A；R_prog = 2 kΩ → 600 mA。
   其它 IC 查各自 datasheet 的公式，**不要套 TP4056 的**。
   另注意 TP4056 的实际充电电流还受 CE 脚、TEMP 脚和输入限流影响，
   公式给的是**设定值**，不是实测值。
3. **找放电路径** —— 负载侧电流取负载额定值（LED 串、电机、模块）。
4. **别漏回路的负极** —— 电池负极到保护 MOS 再到系统地这条路径，
   承受的是**整个充电/放电电流**，但它常被起成 `B_NEG`、`BAT-`、`PACK-`
   这种不像电源的名字，最容易被漏掉。

把这些写成一个映射再进第三步：

```
VBUS=1.0   VBAT=1.0   B_NEG=1.0   GND=1.0
```

**两种给法，用途不同，先问清楚要哪种：**

- **按网络给**（上面这种）→ 交给 `ampacity.py`。问的是「这块板有没有欠宽的铜」，排查用，宁多勿漏。
- **按分支给**（网络 + 起止引脚 + 电流）→ 交给 `chain.py`。问的是「这条电流路径的铜够不够」，定责用，逐条可追。

同一条 GND 上，保护 MOS 的源极到 Type-C 的 GND 脚跑满 1 A，
而充电 IC 自己的地脚只跑静态电流。按网络给 1 A 会把后者一起判死。
反过来只按分支给，就会漏掉没被声明成分支的那条路径。**两个都要跑，结论交叉看。**

**拿不准电流就说明拿不准**，用最坏情况（IC 的最大设定值）算，并明确告诉用户
「按最坏情况算的」。不要挑一个中间值让结果好看。

---

## 三、跑检查

**默认走总入口**，它把三项跑完并汇总，参数原样透传：

```bash
python verify/report.py cases/case1-555-lipo/geo.json \
    --current VBUS=1.0 --current VBAT=1.0 --current B_NEG=1.0
```

输出开头是一张汇总表（四态：`PASS` / `FAIL` / `UNDETERMINED` / `ERROR`），后面附每项的完整原始输出。
加 `--json` 换成机器可读格式：顶层有 `summary`，便于你在多轮对话里只回看结论。

需要单项排查时再单独跑，各脚本互相独立，都只读 `geo.json`。退出码统一：
`0` 请求范围内全部达标 / `1` 检查完成但存在超限 / `2` 输入错误、证据不足（UNDETERMINED）或执行错误。
混合情况（例如已知 FAIL + 某检查 UNDETERMINED）退出 2，但已完成的 FAIL 项仍保留在输出/JSON 中。
`report.py` 的四态映射：子检查 rc0→PASS；rc1 且有输出→FAIL；rc2 且含 UNDETERMINED→UNDETERMINED；否则 ERROR。
**输入错误统一输出 `ERROR [Vxx] 字段：原因` + 建议，退出 2；0 A 明示为无负载，不判载流达标。**

```bash
python verify/connectivity.py cases/case1-555-lipo/geo.json

python verify/ampacity.py cases/case1-555-lipo/geo.json \
    --current VBUS=1.0 --current VBAT=1.0 --current B_NEG=1.0
# 可选 --dt 20（放宽温升准则） --oz 2（2 oz 铜） --inner（按内层系数算，
#      用于评估「这条线挪到内层会怎样」，不是让结果变好的开关）

python verify/bounds.py cases/case1-555-lipo/geo.json
# 可选 --margin 10（允许铜皮外沿超出板框多远，mil）

python verify/chain.py cases/case1-555-lipo/geo.json \
    --chain cases/case1-555-lipo/chain.json
# 分支级：按引脚走真实铜，报路径长度 / 最窄宽 / 直流电阻 / 压降 / 损耗
```

`ampacity.py` 只在给了 `--current` 的网络上报错，没给电流的网络会被跳过 ——
所以**漏给一条路径等于漏检**。这不是假设性风险：本项目实际漏过 GND，
欠宽段数从 153 少报成 74，少报的比已报的还多。

因此电流清单必须随案例固化到案例目录的 `case.json`，由 `report.py` 自动注入，
不要依赖在命令行手打。`report.py` 不做任何判定，它只编排与汇总，
准则只在各脚本里实现一份，避免两处漂移。

---

## 四、怎么读结果

### 4.1 `connectivity.py`

输出 `PASS: all N nets connected by same-net copper` 才算全部同网连通且无疑似短路。
判定前先看数据可信度（输出首行 `pourData.complete=...`）：

- 网络焊盘已被**显式同网铜**（同网同层走线、焊盘、过孔，或 `kind=fill` 且几何正常的填充）连通 → `CONNECTED`。
- 尚未连通且铺铜数据不完整（`pourData.complete` 不为 true）、只有边框（`kind` 缺省或 `border`）、
  或填充几何异常（`geometry=abnormal`、顶点不足、越出板框）→ **`UNDETERMINED`**（退出 2），不是 PASS 也不是断言断开。
- 数据完整且确无可用铺铜、仍未连通 → `FAIL`（退出 1），按网络列出分组，最大组通常是真实网络。
- 异网铜物理接触（按 RECT/OVAL/ELLIPSE 真实形状判定）→ `SUSPECT_SHORT`（退出 1），
  **不能**借异网铜证明同网连通；是否真实短路需人工核对。

不要再假设「底层 GND 一定全连通」；数据缺失时判未判定，不判通过。

### 4.2 `ampacity.py`

```
net         segs    min_w     need   max_dT   fail
VBUS          38     10.0     11.8     13.2     38
```

- `need` 是 IPC-2221 在该电流、该温升准则下要求的最小线宽
- `max_dT` 是现有最窄那段实际会升到的温度
- `fail` 是该网络欠宽的段数

`min_w == need` 时看 `fail` 是否为 0，两者可能因为四舍五入同时显示 11.8。

### 4.2b `entity.py`（把网络变成实体）

用户说「把抽象的网络变成有物理尺寸、有电流、有余量的实体，摆在眼前」时，用这个：

```
网络        电流   段  最窄   需宽   宽余   温升   温余  最长段        档   最窄段位置
GND        1.00   80  10.0  11.8  -1.83   13.2   -3.2    591  MARGINAL  (914,1145) 长 591 mil
```

给用户讲的时候，**先说量，再说结论**：「GND 上有一段 591 mil 长、10 mil 宽的铜，
1 A 流过升温 13.2 °C，离 10 °C 差 3.2 °C，这一段自己吃掉 29 mV」——
这比 `FAIL` 有用得多。`GND` 三个字母本身没有物理量，这一步就是把字母换成物理量。

**必须先认对抽象层级（最容易错的一步）：**

| 层级 | 是什么 | 能做/不能做 |
|---|---|---|
| 段 segment | 一段铜：宽、长、方块电阻 | 温升、该段压降 —— 都只是这一段 |
| 路径 path | 电流真从 A 到 B 串起来的那几段 | **串联相加才是压降**，用 `chain.py` |
| 网络 net | 电气归属，把段分组 | **不能相加**，没有电流流经“整网络” |

所以：

1. **绝不报「全网总长」「全网压降」。** 案例 1 的 GND 80 段相加是 7480 mil / 370 mV，
   只是无物理意义的算术；两条选定路径按 1 A 试载约 81 / 95 mV，且共享铜段，
   **不能**当成真实分流或总压降，也没有「高估 7.7 倍」或「并联 48 mV」。用户问“这条线多长/压降多少”时，
   要问回去：哪一段？哪条路？并说明这是给定电流的试载估算。
2. **网络级结论要落到「最窄的那一段」上**，并给出它的坐标 —— 否则用户没法去改。
   平均值会把瓶颈抹平，最窄段才是瓶颈。
3. **档位不要压成两档**。`MARGINAL` 必须说出来，并且和 FAIL 一样计入「超目标」（entity 退出 1）。
   case1 四个网络都是 13.2 °C；正确说法是「超过 10 °C 主门限、在 20 °C 临界档内，档位 MARGINAL」。
   不要据此断言「13.2 °C 是几何极限」或「只能换 2 oz」——统一加宽到 12 mil 的 DRC 试验只是方案之一，
   旧结论已撤销（`docs/ERRATA-V0.1.md`）。

### 4.3 `bounds.py`

两段输出要分开看：

- `PASS: all copper inside board outline` —— 越界检查。`--margin 0` 表示要求完全在框内。
- 断头检查。它把两种语义都报出来，**由你判断**：
  - **死支 (spur)** —— 一端挂在网络上，另一端没去处。多余铜皮，电学无害但要删。
  - **悬空 (floating)** —— 整段两端都没去处。真正孤立铜皮，更严重。

### 4.4 `chain.py`（A2b 分支级）

`ampacity.py` 按整网络给电流，会把同一网络里跑 mA 的支路一起判死。
当用户问的是「**这条线**够不够过这个电流」而不是「这块板有几段欠宽」时，用 `chain.py`：

```bash
python verify/chain.py geo.json --chain chain.json
# 网表默认取 geo.json 同目录的 netlist.net，也可 --netlist 指定
```

```
[GND] 保护 MOS S2 → Type-C GND   U5.6 -> J1.A1B12   1 A
  路径长 1632 mil   层 T   过孔 0
  最窄 10.0 mil / 要求 11.83 mil (dT<=10C)   最坏温升 13.2 C
  直流电阻 80.6 mOhm   压降 81 mV   损耗 81 mW
  判定 MARGINAL
```

四个数各有含义，报给用户时**别只报温升**：

- `路径长` —— 同样的线宽，长度决定电阻。10 mil 跑 1 A 温升只有 13°C，
  但 1.6 英寸长就是 80 mΩ，1 A 下掉 81 mV、耗 81 mW。温升合格不等于没问题。
- `最窄 / 要求` —— IPC-2221 判据。
- `直流电阻 / 压降 / 损耗` —— 工程上真正能落到修改单上的量。
- `判定` —— 三档：`PASS ≤10°C` / `MARGINAL ≤20°C` / `FAIL >20°C`。
  **10°C 是本项目的设计目标，不是 IPC 硬门槛**，说「走线会烧」是夸张。

**拿不到电流时不要编，改用上限反查。** 把链路的电流字段去掉（或写成 `--stage "GND:U5.6>J1.A1B12"` 不带尾数），
`chain.py` 会由最窄段线宽反解 `I_max`：

```
[OUT3.3] OUT3.3 输出段   L6.2 -> H3.2   载流上限反查
  最窄 25.0 mil -> 该铜最多过 1.72 A (dT<= 10C)
```

这个结论不依赖电流假设，但它**只是载流上限的反查，不是合格判定**：
`chain.py` 在含反查链路时汇总退出 2，不会报 PASS；反查成功不代表整板或链路合格。
本仓库 case2 整份都用这个模式，原因写在它的 `case.json` 里。

`chain.py` 始终是「给定路径试载」：路径与电流由调用者给定，输出里的压降只属于该给定条件，
**不能据此判断真实 GND 分流**；案例 1 的 7 条给定路径中有 5 条超过 10 °C（MARGINAL），
汇总退出 1，而不是全通过。

`chain.json` 的电流必须能落到源头上，写法见案例里的 `current_basis` 字段
（例：`I = 1200 / Rprog(Ω)`，Rprog 从网表 PARTTYPE 或 BOM Value 读）。
拿不到就停下来问用户，不要取一个让结果好看的值。

**两条回流路径不要按并联合并，也不要自己算并联后的压降。** 案例 1 的
U5.6→J1.A1B12（80.6 mΩ）与 U5.7→J1.B1A12（95.5 mΩ）共享 10 段原始走线，只在终点前分叉；
旧稿用「并联得 43.7 mΩ / 各 0.5 A → 48 mV」推算真实压降，**已撤销**：
各路径电流分配未知，`chain.py` 只做给定路径试载，不求解分流。

---

## 五、判定前必须做的反查（硬约束）

**看到断头，不能直接下「删掉它」的结论。**

一段 45° 斜向走线，两端都不连任何东西，看着像孤立铜皮；但可能有别的走线
**T 接在它中段** —— 删掉即断网。反过来，一条支线一端悬空、另一端挂在主干上，
它是死支不是断网，删了不影响连通性，但你必须先证明这一点。

删任何铜之前，两条反查都要跑：

1. **反查 T 接** —— 有没有别的走线端点落在这段的中段？
   用 `geom.seg_pt_dist()` 逐段算端点到线段的距离，阈值取线宽一半 + 容差。
2. **反查删除后果** —— 把这几段从 `geo.json` 里剔掉，**重跑 `connectivity.py`**。
   仍然全连通、`exit=0`，才可以判定为「可安全删除的死支」。

只做第一步不够：第一段可能还和另一段连着，剔掉整条链才有意义。

---

## 六、给修法，别只报错

报告要回答「改成多少」。三个检查器各自对应一类修法：

| 现象 | 修法 | 注意 |
|---|---|---|
| 载流欠宽 | 加宽到 `need` 值，或加铜厚（`--oz 2` 后重算，`need` 直接减半） | 加宽后要重跑 DRC，可能触发间距 |
| 载流欠宽且布线空间不够 | 加铜厚优先；仍不够则铺铜 | 见下方「内层不是修法」 |
| 大电流路径（>2 A） | 不要只加宽，改铺铜或加铜厚 | 铺铜的实际载流本工具不核算，需按面积另算 |
| 网络分裂 | 看 `connectivity.py` 报的落单焊盘，补线 | 补完重跑，别只看 1:1 视图 |
| 死支 | 删除该段（先做第五步两条反查） | 删完重跑 connectivity |
| 铜皮越界 | 内缩或改板框 | 板框是机械约束，一般改铜不动框 |

**内层不是修法。** 内层散热差，IPC-2221 里 `k` 从 0.048 降到 0.024，
同样宽度载流能力只剩**一半**。1 A / 10 °C 准则下，外层要 11.8 mil，
内层要 30.8 mil。用 `--inner` 可以把这条差额算给用户看 ——
它是**用来劝阻**把大电流走线放进内层的，不是用来救场的。

本机实测（case1 的 10 mil 走线，1 A）：

```
外层  13.2 °C   ← 已超标，但还能用
内层  63.7 °C   ← 同一根线，换个层就烫手
```

改完必须**重跑三项**。加宽一条走线会挤到邻居，可能引入新的间距问题 ——
这正是「改一处要复验全部」的原因。

### 6.1 允许直接改板的条件（`act/` 写路径）

只有在同时满足下面五条时，才可以在用户的工程里改铜：

1. **已经取过 DRC 基线**（`act/drc.js`）。没有基线就无法证明改动引入了几处违规。
2. **改板前有工程副本**。回退靠 undo 清单，副本是最后一道保险。
3. **按 undo 清单改，不按「重新算一遍目标值」改**。回退时线宽必须回到**原来的那个数**，
   而不是回到「它应该是多少」。
4. **改完立刻复跑 DRC**，并与基线逐条对比计数。数量变了就必须解释每一条新增。
5. **不主动 `save()` 落盘**；除非用户明确要求"改到板子上"。草稿态先给用户看。

案例 1 的实测结论值得直接引用给用户：

```
10 mil → 12 mil 加宽 153 段成功，载流从 13.2 °C 降到 9.8 °C
DRC 2 处 → 60 处，新增 58 条全是 Track↔Track 间距
回退 153 段 → DRC 回到 2 处（obj id / 坐标 / 间距与改动前一致）
```

**然后要能说出「这刀该不该下」。** 这块板 Track↔Track 规则是 4.02 mil，
10 mil 时最紧间距 5.66 mil，余量 1.64 mil；统一双向加宽到 12 mil 会新增 58 条间距违规。
但**不要**据此断言「11.64 mil 是几何极限」「13.2 °C 是几何极限」或「`--oz 2` 是唯一不动几何的解法」——
这些旧结论均已撤销（`docs/ERRATA-V0.1.md`）。正确表述是：在当前间距规则下，
把全部欠宽段统一加宽到 12 mil 不可行（有 DRC 实测证据）；其它方案（分区加宽、局部重布、
不同铜厚等）的可行性需逐项验证，不能当成唯一解。

---

## 七、已知限制（要如实转告用户）

- **只核算平面走线，不核算铺铜的载流能力 —— 这是当前最大的缺口。**
  铺铜在连通性里也不是无条件算数：只有 `pourData.complete=true` 且 `kind=fill`、几何正常的填充
  才可作为同网导通证据；仅有边框 / 异常填充 / 完整性未知时判 `UNDETERMINED`（退出 2）。
  载流仍按走线宽度算。
  在靠铺铜走大电流的板上，这条限制会让整个载流结论失效，必须主动说清楚，不能含糊过去：
  案例 4（20 A）最宽走线只有 20 mil，而 IPC-2221 下 20 A 需要 737 mil ≈ 18.7 mm 连续铜宽，
  所以那块板的电流**根本不在走线里**，`chain.py` 只能诚实拒绝：
  「该网络有铺铜，两端可能只经铺铜相连 —— 路径审计不覆盖铺铜」。
  遇到这个提示：要么改用 `connectivity.py` 判连通（能判通断，判不了载流），
  要么明确告诉用户「这块板的电流走铺铜，当前工具算不了载流」，**不要拿走线宽度凑答案**。
- **`chain.py` 只报单条最短路径**，不做多路径电流分配；也不把铺铜当导体，
  对靠铺铜回流的板会偏保守（路径算长）。案例 1 只有 3 个 GND 过孔，影响很小。
- **元件值不在 `geo.json` 里**，电流必须另外取（网表 / BOM / 问用户）。取不到就要停下，
  不能假设。这是本 Skill 最容易被误用成「编数据」的地方。
- **温升准则是经验值**。IPC-2221 的 10 °C 是常见内规，不是硬标准；
  汽车、医疗场景常有更严要求。用 `--dt` 调整时要把依据说出来。
  三档判定（10 / 20 °C）是本项目自定的工程约定，不是 IPC 原文。
- **过孔载流未核算**（导出缺孔径字段）。电源路径上过孔可能比走线更早成为瓶颈。
- **不替代 EDA 原生 DRC**。封装内部的焊盘-槽区间距、钻孔到铜的距离这类规则
  本工具不查。两者是互补，不是替代。
- **`geo.json` 是快照**。改了板子必须重新 dump，否则测的是旧板。
- **`bounds.py` 的断头判定不认铺铜**：伸进铺铜里的短桩（thermal spoke）会被报成断头。
  案例 4 报 4 处、案例 5 报 1 处，都可能是这一类，报之前要说明。
- **同网铺铜必须判相邻**：EasyEDA 把一块大铜皮避让走线后切成多条 `POUR` 记录，
  它们共边、物理上是一块铜。只判「对象是否落在铺铜内部」会把整板网络全报成断
  （案例 3 实测：漏判相邻 → 7 个网络误报断网，补上后只剩 1 处真断）。
  V0.1 起见 `connectivity.py` 顶部说明：`kind=fill` 且几何正常才可用，仅有边框不再作为证据；
  旧案例缺少 `pourData.complete` 时会判 `UNDETERMINED` 而不是 PASS。
- **不判断拓扑对错**。它能告诉你 VBUS 走线欠宽，不能告诉你 TP4056 的
  TEMP 脚接错了。原理图级的错误不在范围内。

---

## 八、最小可复现样例

`cases/case1-555-lipo/` 是一块真实的 555 锂电呼吸灯板（Type-C 输入、TP4056 1A 充电、
DW01A + 8205A 保护）。三项检查的结果是 1 通过 2 不通过，两项不通过都是板子上的
真实问题，不是为凑测试注入的假故障。逐条解读见该目录的 `expected.txt`。

案例目录四件套：`geo.json`（几何）、`netlist.net`（网表）、`case.json`（按网络的电流）、
`chain.json`（按分支的电流链路）。前两个是输入，后两个是把电流假设固化下来，
换人不至于重犯「漏给一条路径」的错。

要验证 Skill 是否工作正常，跑这一组命令，对照 `expected.txt` 逐行核。


---

## 九、V0.3 原理图自动生成（TPS54302 受控拓扑，结构化数据驱动）

V0.3 在既有电源计算之上新增「从请求文本到可编辑嘉立创 EDA 原理图」的生成链路
（本地提交 `234909b`）。**核心流程不依赖图片识别或视觉模型**：放置器件、定位引脚、
连接导线、网络分组、重叠/几何检查、电气与属性校验全部通过官方 API、网表与确定性
几何算法完成；PNG 截图只用于人工美观复核与展示，不参与任何判定。纯文本大模型也可驱动。

### 命令

```bash
python verify/sch_gen.py extract --out spec.json [--vin-peak 31] [--r-top 73200] [--r-top-tol 0.002]
python verify/sch_gen.py gate    --spec spec.json --out-dir DIR        # 只算不写；BLOCK 退出 3
python verify/sch_gen.py plan    --spec spec.json --out-dir DIR        # 闸门 + 计划 + 离线几何
python verify/sch_gen.py generate --spec spec.json --project <新建隔离工程.eprj3> \
       --out-dir DIR [--stage-dir <ASCII 暂存目录>] \
       [--run-mode acceptance|visible|background] [--keep-open] [--registry FILE]
python verify/sch_gen.py verify --plan plan.json --protel NET [--jlc JSON]
python verify/sch_gen.py counterexamples --plan plan.json --protel NET --out-dir DIR
```

### 受控拓扑

11 器件 / 26 脚：U1（TPS54302，GND/SW/VIN/FB/EN/BOOT；EN **有意悬空** + NoConnect +
文字说明）、C1 输入、C2 BOOT–SW 自举 0.1 µF、L1、C3/C4 输出、R1/R2 反馈分压、
J1 输入接口、J2/J3 输出负载接口。6 个电气网络（VIN/GND/SW/BOOT/FB/VOUT）。
无源器件为数学输入，图中属性保留「参数待选型」，不称可生产 BOM。

### 运行模式与会话归属

| 模式 | 行为 | 复验依据 |
|---|---|---|
| `acceptance`（默认） | 可见窗口写入 → 保存 → 关闭自建会话 → 重开 → 采集比对；`--keep-open` 可保留重开窗口 | 重开后网表（`reopen`） |
| `visible` | 复用/新建可见会话，连续写入并保持窗口打开，便于观察 | 同一会话保存后（`waitForPersistReady` + `waitForAllDocsConsistent`） |
| `background` | 官方 CLI `open --headless true` 隐藏窗口运行，保存后关闭重开复验并关闭 | 重开后网表（`reopen`） |

- 写入前核对工程 UUID 与空页，非空页直接拒绝（不覆盖）。
- 会话归属登记在 `.tmp/v03_session_registry.json`（仅本程序创建的会话标记 owned）。
  **只有 owned 会话允许自动关闭**；用户手动或其他任务的会话只借用、绝不关闭；
  `acceptance` 遇外部存活会话会拒绝并要求手动关闭或改用 `visible`；
  `background` 仅允许 owned 且 headless 会话，遇外部/可见会话拒绝；
  `visible` 仅允许可见会话，可借用外部可见会话（写前明确提示会写入、不登记、不关闭），
  遇隐藏会话拒绝。
- 显式 `--session` 与自动选择共用同一写前校验（`_session_choice_error`）；指定不合格 ID
  （不在存活、工程不符、归属/模式不匹配）直接拒绝，拒绝时写入/保存/关闭调用为零。
- 会话记录区分本轮新建（`opened_this_run=true`）与历史登记复用：仅本轮新建且 owned 的会话
  允许异常清理自动关闭；复用上轮 `kept_open` 展示窗口时异常也不会自动关闭，
  `acceptance`/`background` 复用历史会话在写前直接拒绝。

### 已知限制

- 仅支持 TPS54302 12 V→5 V 双负载（±3% 输出窗口，4.85–5.15 V；项目约束）受控拓扑；生成时只允许写入新建隔离空工程。
- `visible` 模式为开发调试/展示口径，最终验收请用默认 `acceptance`（或 `background`）。
- 无源器件参数为数学输入（参数待选型），不构成可生产 BOM；EN 悬空依据手册允许条件。

---

## 十、V0.4 原理图转 PCB 与供电/回流布线（TPS54302 草稿）

V0.4 在 V0.3.1 原理图基础上增加「同步 PCB → 布局 → 显式铜段/过孔 → 保存重开回读 → 连通/路径/DRC 核验 → 板图渲染」链路。**核心判定全部来自官方 API 回读与确定性几何，不依赖图片识别或视觉模型**；SVG/PNG 仅作人工看图。本地提交 `6b8e313`（代码）/ `6da6163`（测试）。

### 命令

```bash
python verify/pcb_plan.py --out-dir DIR                        # 纯离线：计划 + 几何自检
python verify/pcb_plan.py --spec spec.json --out-dir DIR
python verify/pcb_gen.py generate --project <新建隔离工程.eprj3> --out-dir DIR \
    [--spec spec.json] [--run-mode acceptance|visible|background] \
    [--session SID] [--registry FILE] [--reset] [--keep-open]
python verify/pcb_verify.py --snapshot snapshot.json [--presave snapshot.json] --out-dir DIR
python verify/pcb_render.py --snapshot snapshot.json --out-dir DIR [--report verify_report.json]
```

前提：工程须先由 `sch_gen.py generate` 生成原理图（隔离新建工程）；`--reset` 会清空 PCB 现有 Line/Via 与层 11 板框后重建，只能用于自建草稿工程。

### 判定口径

| 项目 | 依据 | 说明 |
|---|---|---|
| 同步 | `sync_report.json` | 同步前 0 器件/0 焊盘；同步后 11 器件/26 焊盘、6 网引脚集合与 21 号一致、U1.5 空网 |
| 布局 | `verify_report.layout` | 11 器件 x/y/rotation/layer 与计划一致；焊盘 26 个逐一映射（网络/坐标/层/形状） |
| 铜段 | `verify_report.copper` | 真实回读 `pcb_PrimitiveLine` 51 段（顶 33/底 18）、过孔 7；宽度/层/网络/长度均记录 |
| 连通 | `connectivity` + `required_paths` | 同网几何接触构图，全部网络单连通块；必做 6 条路径（VOUT 2 条、GND 4 条）全通 |
| DRC | `drc.verdict` | `clean` 仅在 executed && state=passed && totalCount=0 && failedItems=0；`skipped/not_executed/incomplete/failed` 均非零违规结论 |
| 飞线 | `ratlines` | 重开后 `getRatlines` 全量分页，count=0 才通过 |
| 前后比较 | `compare_report.json` | 按网络/层/宽度区间并集比较，不依赖 ID；同 ID 数、几何变化、拆分说明均输出 |

必做路径（实测 acceptance）：VOUT L1.2→J2.1 公共 725.6 + 分支 700.0 mil；L1.2→J3.1 公共 725.6 + 分支 510.0 mil。GND 返回（以 C3.2 为参考负端）：公共 1474.8 mil，J2 分支 820.0、J3 分支 170.0 mil；J2.2/J3.2 至 C3.2/C4.2 四条路径长度分别为 2294.8 / 2134.8 / 1644.8 / 1484.8 mil（公共段与分支口径详见 `verify_report.json`）。

### 已知限制

- 器件封装均为同步得到的占位临时封装，**不是已验证选型**；板框 3000×1500 mil、线宽 30/12/20 mil、间距 4/6 mil、过孔 12/24 mil、铜厚 ~1 oz 为草稿假设。
- 无铺铜/地平面；不走 V0.5 分流求解、压降反查、K01；不覆盖 DRC 之外的生产规则（热、载流、EMC 等）。
- 同一可见会话内 DRC/飞线缓存不刷新，验证前必须保存→关闭自建会话→重开；`acceptance`/`background` 仅在本轮自建会话上执行关闭，禁止清理 `lceda-pro.exe` 整批进程，禁止操作用户原有工程。

---

## 十一、V0.4.1 写入前保护与离线判定补修（2026-12-18）

依据 28 号补修单，V0.4 的 PCB 入口与校验器新增以下硬约束（不改变 V0.4 正常路径结论）：

- **模式与归属**：`acceptance`/`background` 仅允许本轮新建且 owned 的会话；历史/外部会话不写不关。`visible` 必须显式 `--isolated-debug-target` 且会话 owned（隔离调试目标），否则拒绝。拒绝退出码：`10` 会话归属、`11` visible 未声明隔离目标、`12` 使用已停用的 `--reset`、`13` 同步前目标门禁不通过。
- **同步前只读门禁** `target_precheck.json`：采集完整 + 工程 UUID 匹配 + 工程内 PCB 唯一 + PCB 所属工程匹配 + 器件/焊盘/线/孔/板框全 0；任一不满足零写入停止（不调用 importChanges/布局/保存/关闭外部会话）。
- **固定目标**：同步/布局/保存/回读均需 `projectUuid` + `pcbUuid` 精确匹配，不回退首板；`--reset` 永久停用，`apply_plan.js` 不再删除任何既有对象。
- **校验器新增字段**：`capture.ok/errors`、`geometry.ok/errors`、`board_outline.closed/corners_ok/edges_ok/width_ok`、`drc.groups_consistent/consistency_errors/verdict='inconsistent'`、`checks.capture_ok/geometry_valid/drc_executed`、`overall.drc_required/drc_checked/drc_claimed_clean`。
- **调试口径**：`drc_required=false` 时 `checks.drc_clean=false`、`checks.drc_executed=false`，摘要写“DRC: 未检查（调试/预保存口径…）”，绝不显示已检查且干净；`visible` 模式同会话飞线/DRC 缓存可能未刷新，报告按实际只读值如实给出（可能 FAIL），正式判定请用 `acceptance`。
- **离线复核**：`python verify/pcb_verify.py --snapshot … [--presave …] --out-dir …`；失败/证据不足退出 1、输入不可读 2，错误含明确字段与原因。
- **测试**：`tests/test_v041.py` 33 项离线（七类反例 + 门禁/多板/错目标/已有板框/已有铜/--reset 拒绝 + 模拟计数 + 正常新板 mock 全流程）；`28-pcb-checks.py` 应为 `Review: 0` 退出 0。

---

## 十二、V0.4.2 同步/保存失败与证据判定补修（2026-12-18）

- **列表严格化**：`pcb_js` 中 `getAll`/飞线返回只接受真实数组或 `{value:数组}`；`null`/缺字段不再被 `norm` 吞成空数组。
- **同步阶段失败结构**（`sync_pcb.js`）：`importChanges` 非 `true`/抛错 → `ok=false, stage=import, imported=false/null, import_attempted=true, write_attempted=true, save_attempted=false, saved=false, partial_write_possible=true, rollback_performed=false`，不保存；等待就绪超时 `stage=wait_timeout` 不保存；`save()` 非真 → `stage=save`；保存后回读失败 → `stage=post_read`。成功才 `ok=true, stage=done, imported=true, saved=true`。工具不承诺自动回滚。
- **飞线分页**（`readback_pcb.js`）：缺 `items`、`hasMore` 非布尔、`hasMore=true` 无 `nextCursor`、超过 30 页 → `ratlines=null` + `ratlinesError`，不当作 0 条。
- **Python 主流程**：`sync_project` / `save_pcb` 失败带结构化信息；同步失败不进入布局/保存；保存失败不进入重开/复验（退出 6/8，`step_failure`/`refusal` 记录阶段）。
- **空目标门禁**（`validate_empty_target`）：`ok===True`、`errors` 字段存在且为 `[]`、`docReady===True`；缺字段/非布尔/非空均拒绝。快照校验与比较同样要求 `docReady===True` 与 `errors` 数组。
- **DRC 判定**：`executed` 仅布尔 `true`；`error` 非空 → `verdict="execution_error"`；`violations` 非空明细且 `totalCount=0` → `verdict="inconsistent"`；新增 `execution_error`、`violation_details_count`、`consistency_errors`；`clean` 需全部证据一致。
- **验收脚本**：`node 30-sync-checks.js` 与 `python 30-evidence-checks.py` 均应 `Review: 0` 退出 0；`tests/test_v042_js.js`（模拟计数 25 项）与 `tests/test_v042.py`（13 项）补充回归。

---

## 十三、V0.5 双负载供电与回流树形网络（真实 PCB 几何 + 33A radial_dc）

### 何时用

需要从**真实回读 PCB 快照**核对「单源 → 双负载」的供电/回流树形铜网络：哪几段是公共段、哪几段是分支、每工况每段过多少电流、平面铜电阻/压降/损耗多少。输入为回读快照 JSON + 端点/工况配置 JSON。

### 命令与退出码

```bash
# 在 eda-power-agent 目录；真实隔离工程回读快照 + 端点配置；--project-dir 会做分析前后目录清单只读比对
python -B verify/power_tree_cli.py --snapshot "tests/fixtures/v05_case_b_snapshot.json" \
    --config "tests/fixtures/v05_case_b_config.json" --out-dir .tmp/v05_run \
    --project-dir "C:/嘉立创/工程路径/VoltReach V0.5 案例B 最终验收工程" --text

# 离线自检矩阵：正例变异 / 反例 / V0.4.2 兼容性（31 案例，不启动 EDA）
python -B verify/v05_case_matrix.py --snapshot tests/fixtures/v05_case_b_snapshot.json \
    --config tests/fixtures/v05_case_b_config.json --out-dir .tmp/v05_matrix \
    --compat-snapshot tests/fixtures/v05_compat_v042_snapshot.json \
    --compat-config tests/fixtures/v05_compat_v042_config.json
```

退出码：`0 ok` / `2 input_error`（快照或配置不合法/端点未知无网络误配） / `3 unsupported`（并联/环网、多源、铜层铺铜多边形） / `4 open`（断路） / `5 partial`（缺铜厚/电阻率，或含过孔孔壁电阻未知；拓扑与电流保留，未核算项注明） / `6 unknown`（两套求解交叉核对不一致或模块不可用） / `7 conflict`（异网铜接触/重叠）。

配置 JSON 字段：`sources:[{id,positive,negative}]`（仅 1 个）、`loads:[{id,positive,negative}]`（端点写作 `位号.焊盘号`，来自真实回读焊盘）、`feedback:{method: none|local_pad|remote_sense,...}`（仅记录，不参与计算）、`conditions:[{name,currents_A:{负载id: A}}]`（每个工况给全负载，关闭填 0）、`parameters:{source, temperature_C, copper_thickness_um, resistivity_ohm_m[, sheet_resistance_mOhm_per_sq]}`。全部来自独立输入，不读布局计划/手算 CSV/固定坐标。

### 流水线与 API

- `verify/power_tree.py`
  - `validate_snapshot(snap)`：`ok===true`、`errors` 为 `[]`、`docReady===true`、五类列表齐全、工程/PCB UUID 非空、工程内 PCB 唯一且与当前 PCB 一致。
  - `normalize_config(cfg, pad_map)`：端点解析为焊盘、正/负端各须同一网络且互异、反馈方式枚举、工况电流有限非负且覆盖全部负载、多源 → unsupported。
  - `build_side(...)`：按**同层真实铜接触**建图（不按网络名合并，不把跨层同坐标直接相连）：同网线段 T 接/交叉切分；焊盘（金属化通孔支持任一层）与过孔金属化盘（按 diameter 半径；几何缺失仅认中心点）与走线接触处切分并并入零阻节点；走线铜段为几何边；过孔孔壁为跨层边（`resistance_mOhm=None`）；从源 BFS 检查断路/并查集查环；按下游负载汇总电流并做根相邻边守恒；`branch_rows` 按 `common / branch:<id> / shared:...` 聚合并保留 `edge_ids`。
  - `analyze_snapshot(snap, cfg, meta)`：返回 `status/ok/exit_code/errors/warnings/limitations/missing/input/config/parameters/endpoints/trees/branch_rows/conditions/validation` 等；关闭的负载不判电压（`enabled=false, loop_drop_mV=null`）。
- `verify/radial_adapter.py`：`build_model(result)` 生成 33A `radial_dc.solve` 模型（正负图节点 ID `P:`/`N:` 全局唯一，边 ID 唯一，`original_id` 保留原图元；走线传真实长/宽/铜厚/电阻率由 radial_dc 独立算 R，过孔 `kind=via, r_ohm=null`，仅显式方阻路径传 `r_ohm`）；`run(result)` 调用后逐边/逐负载/逐工况/已知损耗合计与 power_tree 比对，返回 `cross_check:{ok,mismatches,max_abs_diff}`。`verify/vendor/radial_dc/` 为 33A 原字节副本（`PROVENANCE.md` 记哈希）。
- `verify/power_tree_cli.py`：输出 `result.json`、`summary.txt`、`branch_table.csv`、`edge_table.csv`、`conditions_summary.csv`、`radial_model.json`、`radial_report.json`、`project_manifest_before/after.json`、`manifest.json`。

### 真实案例 B 实测（`VoltReach V0.5 案例B 最终验收工程`，回读 DRC passed/0、飞线 0）

| 物理段 | 侧/类别 | 长×宽 mil | R (mΩ) | 仅A (I/ΔV/P) | 仅B | 双开 |
|---|---|---|---|---|---|---|
| 共用正线 | 正/common | 800×40 | 10.000 | 0.5 A / 5.000 mV / 2.500 mW | 1.5 A / 15.000 / 22.500 | 2 A / 20.000 / 40.000 |
| A 正线 | 正/branch:A | 1200×20 | 30.000 | 0.5 / 15.000 / 7.500 | 0 / 0 / 0 | 0.5 / 15.000 / 7.500 |
| B 正线 | 正/branch:B | 1200×25 | 24.000 | 0 / 0 / 0 | 1.5 / 36.000 / 54.000 | 1.5 / 36.000 / 54.000 |
| 共用回线 | 负/common | 600×30 | 10.000 | 0.5 / 5.000 / 2.500 | 1.5 / 15.000 / 22.500 | 2 / 20.000 / 40.000 |
| A 回线 | 负/branch:A | 1400×20 | 35.000 | 0.5 / 17.500 / 8.750 | 0 / 0 / 0 | 0.5 / 17.500 / 8.750 |
| B 回线 | 负/branch:B | 1400×25 | 28.000 | 0 / 0 / 0 | 1.5 / 42.000 / 63.000 | 1.5 / 42.000 / 63.000 |

环路压降：仅A → A 42.5 mV（B 未开启不判电压）；仅B → B 108.0 mV；双开 → A 72.5 mV、B 118.0 mV；双开平面铜总损耗 213.25 mW；与 33 号手算 CSV 18 行逐项一致；radial_dc 独立结果 OK、交叉核对 0 差异。

### 已知限制（必须向用户如实转告）

- 仅支持单源、恒流、无环（树）、端子连通的**平面铜**网络；并联/环网、多源、铺铜/铜层多边形（含仅边框）一律 `unsupported`，不按最短路/平均分流/理想地给数。
- 电阻只算平面铜 `rho*L/(W*t)`（默认参数示例 20°C、35 µm、1.75e-8 Ω·m → 0.5 mΩ/sq）；焊盘内扩散、过孔孔壁、连接器接触、导线电阻不计；焊盘/过孔金属化区按零阻节点合并，完全落在同一焊盘零阻节点内的走线段不单列。
- 含过孔 → 整体 `partial`：孔壁电阻未知不猜零，已知平面铜电阻/压降另列；孔壁不在任何负载路径上（零电流支路）时环路压降仍可算，但状态仍为 partial。非通孔过孔不跨层。
- 缺铜厚/电阻率 → `partial`（拓扑/电流保留，R/压降/损耗标未核算）；仅显式方阻时 R 按方阻算出但仍报不完整。不做完整负载端电压判定/反求（V0.6）、不做热/载流/生产签核；不改历史工程/归档；核心判定不依赖图片识别。

### V0.5 联调补丁（33B）

- **图元 ID**：`lines`/`vias` 的 `id` 须为非空、唯一字符串（跨两类共用命名空间），否则 `input_error` 退出 2。
- **接触判定不靠容差**：圆焊盘（`ELLIPSE/OVAL/ROUND` 且 `w==h`）按真实半径 `max(0, dist(center,seg)-r) <= width/2`；轴向 `RECT` 用精确外接矩形；过孔按 `r + width/2`（`r=0` 时只认中心点）；非圆椭圆/非 90° 倍旋转焊盘退化为外接矩形并在该侧记 `pad_shape_contact_unverified` → `partial`（单列未定，不宣称 `ok`）。
- **独立联调**：33B 合成 111 用例对照 `Review: 0`；33B `centerline.py` 参考引擎直接跑真实案例 B 快照，三工况环路压降/已知损耗与主程序一致（≤7.1e-15 mV）。
- **测试**：`tests/test_v05.py` 46 项（含 `TopoPatch33BTests` 4 项）；全套 278 项 OK。

---

## 十四、V0.6 负载端电压与单变量电流反求（复用 36A voltage.py）

### 何时用

用户问“某工况下 A/B 两端到底还有多少伏？余量多少？哪个先超限？保持 A 不变，B 最多能加到多少/必须减多少？改哪段共用铜影响谁？”且已有通过 V0.5 的真实回读快照 + 端点配置时使用。

### 自然语言演示（离线、只读）

> “用案例 B 的真实快照算一下：源端 4.950 V、A/B 允许 4.85–5.15 V，A 单开、B 单开、双开时 A/B 端电压各多少？保持 A=0.5 A，B 现在 1.5 A，最多能到多少？不够的话至少减多少？”

对应命令（在 `eda-power-agent` 目录；不操作 EDA、不写工程）：

```bash
python -B verify/power_tree_cli.py \
  --snapshot tests/fixtures/v05_case_b_snapshot.json \
  --config tests/fixtures/v05_case_b_config.json \
  --load-spec tests/fixtures/v06_case_b_load_spec.json \
  --project-dir "C:/嘉立创/工程路径/VoltReach V0.5 案例B 最终验收工程" --text
# 退出码 1（COMPUTED 但工程 FAIL）；stdout 先 V0.5 摘要，再 [V0.6 负载电压与电流反求] 段与新手摘要
```

返回要点：仅A A=4.9075 V PASS（正线压降 20 mV、回流地抬升 22.5 mV），B 关断；仅B B=4.8420 V 低于下限 8 mV FAIL；双开 A=4.8775 V PASS（B 经共用铜使 A 多掉 30 mV）、B=4.8320 V 低于下限 18 mV FAIL（A 经共用铜使 B 多掉 10 mV）；保持 A=0.5 A：仅A 时 B 上限 1.25 A（A 限制 2.875 A、B 自身 1.25 A，B 先触限）；双开当前 1.5 A 超上限，**至少减 0.25 A** 才回到 4.850 V 边界（此时余量 0）；仅电压约束的条件上限，**不是安全载流值**。

### 命令、退出码与产物

```bash
python -B verify/power_tree_cli.py --snapshot SNAP.json --config CFG.json \
  --load-spec SPEC.json --out-dir DIR [--project-dir 工程目录] [--text]
```

- 带 `--load-spec`：退出码 `0`=工程 PASS、`1`=COMPUTED 但有超限 FAIL、`2`=INPUT_ERROR/UNDETERMINED（请求未完整评估）。`COMPUTED` 只表示求解完成，**工程结论看 `verdict.engineering`**。
- 新增产物：`voltage_report.json`、`voltage_summary.txt`、`voltage_load_table.csv`、`voltage_inverse_table.csv`、`voltage_constraints.csv`、`voltage_shared_segments.csv`（`result.json` 增 `voltage_assessment` 字段）。
- 不带 `--load-spec`：保持 V0.5 行为与退出码 0/2/3/4/5/6/7。

### SPEC 输入（`--load-spec`）

```json
{
  "feedback": "none",                          // none | local_pad；remote_sense → UNDETERMINED
  "source_v": [4.95, 4.95],                    // 源正负参考点间稳压窗口 [低, 高]（V），非负载端
  "limits_v": {"A": [4.85, 5.15], "B": [4.85, 5.15]},  // 各负载自身端子允许范围（V），须覆盖全部负载
  "vary": "B",                                 // 反求目标（固定其他负载电流）
  "source_max_a": 2.0,                         // 可选：已知源总电流上限（A），仅纳入交集并核对当前违规
  "edge_max_a": {"NE0001": 1.2},               // 可选：已知分段电流上限（键为 V0.5 径向模型边 ID，如 PE0001/NE0001）
  "provenance": {                              // 必填：记录来源，缺项/不一致 → INPUT_ERROR
    "source_v": "explicit_assumption 或 v0.2 说明（字符串或非空对象）",
    "feedback_location": "none",               // 必须与 feedback 一致
    "conditions": "适用条件（恒流/温度/工况等）",
    "temperature_C": 20,
    "resistance_scope": "电阻覆盖范围（例如仅平面铜；未计孔壁/焊盘扩散/接触/导线）"
  }
}
```

- 源窗口施加在源参考点之间；已经扣过的损耗不重复扣除（每条边沿正/回路径各计一次）。
- `limits_v` 键集合必须等于模型负载集合；`vary` 必须是已知负载；数值须有限（布尔/字符串/负数非法）；`edge_max_a` 未知边 ID 报错并列出。
- `remote_sense` 或 V0.5 配置 `feedback.method` 非 `none/local_pad` → UNDETERMINED（停止完整反求）；两侧反馈方式不一致 → INPUT_ERROR。

### API（Python）

- `verify/volt_assess.py`
  - `assess_v06(result, spec, spec_path=None, spec_sha256=None)`：要求 `result` 为 V0.5 同一次分析结果（含 `meta.config_sha256` 与 `input.snapshot_sha256`），执行门禁后返回评估字典（`status` ∈ COMPUTED/UNDETERMINED/INPUT_ERROR、`verdict`、`cases`、`engineering_summary`、`binding`、`spec`、`local_evidence`、`notes`、`newbie_summary`）。
  - `assess_model(model, spec)`：解析/合成径向模型直接用（白皮书样例、共用电阻为零等）。
  - `summarize_v06(a)` 文本摘要；`voltage_tables(a)` CSV 行。
- `verify/v06_whitepaper.py [--out-dir DIR]`：白皮书 §5 五组解析工况 + 反查基准（合成网络、独立手算期望），`WHITEPAPER 5/5 PASS`。
- `verify/vendor/voltage36a/voltage.py`：36A 原字节（`evaluate(report, model, spec)`），不修改；`radial_dc` 沿用 `verify/vendor/radial_dc/`。运行其自带测试：`PYTHONPATH=verify/vendor/radial_dc python -B verify/vendor/voltage36a/test_voltage.py`（8 项，含 100 组随机边界）。

### 结果解释

- 每工况每负载：`status`（PASS/FAIL/OFF）、`terminal_window_v`（源窗口两端对应端电压）、`positive_drop_v`（正线压降）、`return_rise_v`（回流地抬升）、`drop_v`、`margin_low_v`（最低端电压减下限）、`margin_high_v`（上限减最高端电压）、`drop_by_load_v` / `other_loads_effect_v`（哪一路负载经哪些共用铜贡献多少压降）、`shared_segments`（共用边清单）。余量为负即超限；接近 0 时仅有模型精度含义。
- 每工况反求 `on_interval`：`status` = `CONDITIONAL`（有有限上限）/ `NO_FINITE_BOUND`（无有限上限，不代表无限/安全）/ `NO_FEASIBLE_ON`（无可行正电流，如固定支路已违规或上限过低）；`min_a`/`max_a`、`binding`（先触上限的约束标签）、`lower_binding`（形成最低电流的下限标签，如源窗口上限过高触发 `B:max_v`）、`constraints`（全部解码）、`delta_to_max_a`、`delta_to_min_a`、`increase_available_a`、`reduce_required_a`、`need_increase_to_min_a`。`min_a=0` 仅表示正电流可趋近 0，不表示“减到 0 总能解决”。
- `current_limits`：给出 `source_max_a`/`edge_max_a` 时逐工况核对当前电流；违规（超出 +1e-12 容差）计入 `verdict.current_limit_violations` 并使该工况/工程 FAIL。仅有电压约束时 `bound_basis=voltage_only_conditional`，报告/摘要明确“条件上限（仅电压约束；不是安全载流值）”；给上限时为 `voltage_plus_known_current_limits`，已知上限仍是外部输入、非热/载流签核。
- 证据不足（主分析 partial/open/unsupported/conflict/unknown、径向核对失败、模型不完整、缺 `parameters.source`/快照绑定、远端采样、报告与模型不一致）→ `UNDETERMINED` 退出 2，`cases` 为空，`local_evidence` 保留 V0.5 可核实的分支聚合/环路压降与原因；禁止用 `radial_report=OK` 覆盖主分析问题。
- 输入不合法（spec 字段/范围/负载集合/边 ID/来源 provenance 缺失等）→ `INPUT_ERROR` 退出 2，`errors` 指明字段。

### 离线复测

```bash
python -B verify/v06_whitepaper.py --out-dir .tmp/v06/whitepaper
python -B -m unittest tests.test_v06
python -B -m unittest discover -s tests       # 全套 306 项
```

## 十六、V0.7 交互式 HTML 报告（复用 39A 界面，CLI --html）

用户说：

> 分析这块板，找出先欠压的负载和共用回流，生成可点击报告

按以下顺序执行：

1. 先确认/补齐输入，不要猜：目标工程与 PCB、源正负参考点、负载 ID 及正负端点、源端稳压窗口 `source_v:[低,高]`、各负载允许电压窗口 `limits_v`、反求目标 `vary`、各工况恒流、铜厚/电阻率/温度及参数来源；可选外部已知 `source_max_a`/`edge_max_a`。缺项先问用户，不编造铜厚或端点。
2. 用 V0.5 的只读方式回读快照（不改板、不重画、不保存工程），写配置 JSON 与 V0.6 规格 JSON（provenance 注明假设或来源）；运行 V0.6 分析并生成报告：

```bash
python -B verify/power_tree_cli.py --snapshot SNAP.json --config CFG.json \
  --load-spec SPEC.json --out-dir OUT --html --text
# 只写 --html（配合 --out-dir）→ OUT/voltreach_report.html；或 --html REPORT.html 指定路径
```

3. 把 `OUT/voltreach_report.html`（或指定路径）作为可打开的本地 HTML 交给用户，说明它是**同一次分析**的产物：退出码 0=PASS / 1=FAIL / 2=UNDET/输入错误，`COMPUTED` 只是计算完成；工程 FAIL 报告仍完整生成。
4. 报告内：
   - 顶部切「仅A / 仅B / 双开」等原工况：正式结论、卡片、颜色、约束表、逐段表、最大压降段与最先触限同步更新，不残留旧值。
   - 点击负载卡片看该负载正线/回流/共用段与其他负载影响；再次点击取消。
   - 在「正式判定、工况与约束」中点击约束行：边电流约束按图元定位铜段；负载电压上下限约束定位该负载及路径（不是单段）；源总电流约束解释无单段铜线。点击逐段表行按物理图元定位（`#identity` 显示图元 ID/网络/长宽/层，核对列为「一致」）。
   - 「交互试算」只在报告允许时开启（正式 COMPUTED、无未知电阻、无已知电流上限、源端为单点）：拖目标负载滑块、改源端/最低（各负载窗口相同时）或试算加宽；横幅切换为交互试算并保留原正式结论；滑块回到原工况电流自动恢复正式报告。
   - 报告含 `source_max_a`/`edge_max_a` 或源端为区间窗口、或正式状态为 UNDETERMINED/仅 V0.5 时，试算禁用并显示原因；`UNDETERMINED` 只显示原因与 V0.5 局部环路压降，不显示 PASS/FAIL；未知电阻边/过孔灰显不按 0 计。
   - 右上「导入工程数据」可载入另一对快照+result（三条校验：原始快照 SHA-256、工程/PCB 身份、图元/树；导入工程带「导入」标记）；「导入改后快照和报告」仅接受同工程/同 PCB/同端点/同参数/同规格，否则报错并保留原报告。
5. 报告绑定：内嵌 JSON 经路径脱敏（无本机绝对路径）并附快照/配置/规格 SHA-256 与数据摘要校验；摘要不一致时拒绝显示正式判定并提示重新生成。离线「EDA 定位」只给坐标与图元编号，不声称已联动 EDA。

API（`verify/v07_report/generator.py`）：

- `build_payload(result, snapshot, snapshot_sha256=None, config_sha256=None, spec_sha256=None, generated_at=None)` → 脱敏白名单 payload（`schema=voltreach.v07.report.v1`）。
- `encode_payload(payload)` → `(json_text, base64, sha256)`；`build_html(...)` → 单文件 HTML 字符串；`write_report(path, result, snapshot, ...)` → `{path,size,sha256,bytes}`。
- CLI `manifest.json` 增 `html_report{file,size,sha256,schema,note}`；HTML 写出失败时 stderr 报「交互报告生成失败：…」并退出 2（`manifest.html_report.status=error`），不静默。

结果解释要点：

- 正式数值直接来自同次 `voltage_assessment`（总体 `verdict.engineering`、工况 `case_verdicts`、负载 `status/margin_*/terminal_*`、`on_interval`、`current_limits` 与违规）。
- 卡片「余量」取上下限余量较小者；欠压/过压分别显示负余量绝对值；`关断`仅表示该工况电流为 0，不参与当前工况达标；目标负载关断时按开启假设给出区间。
- `最大单段压降` 是当前图层/负载聚焦筛选下已核算边的最大 `|ΔV|`（未知项不参与、不按 0 计），与`最先触限`（约束标签，如 `B:min_v`、`edge:NE0001`、`source`）分开标注；无可行区间/无有限上界时明确显示原因。

离线复测：

```bash
python -B -m unittest tests.test_v07
python tests/v07_browser_fixtures.py --out .tmp/v07/web
NODE_PATH=<playwright-core node_modules> node tests/test_v07_browser.cjs .tmp/v07/web .tmp/v07/shots
```

## 十六、V0.8 隔离副本局部加宽与回退（42 号开工单，2026-12-19）

- **新增**：`verify/vendor/width42a/`（42A 原字节 + `PROVENANCE.md`）、`verify/widen_precheck.py`（离线安全预检/真实约束 policy）、`verify/widen_diff.py`（修改前后逐项对比）、`verify/widen_cli.py`（baseline/plan/apply/drill/report）、`verify/pcb_js/widen_local.js`（按原始图元 ID 局部加宽，不整网、不缩窄、不增删图元）；`generator.py`/`template.html` 增可选 `widen` 负载与 `#w08card` 对比区，并修正 41 号卡片文案（继续增流时先触限/已达边界/电压越限，电压余量与电流违规分开标示）。
- **规则**：42A 输出 `PREVIEW_ONLY` 仅候选，不是写入许可；`policy.json` 的 `protected_ids` 必须由 `derive_policy()` 按真实快照（锁定图元 ∪ 禁改区相交 ∪ 外部保护）导出；预检未知即拒绝、全有或全无；`apply` 只接受 `C:/嘉立创/工程路径/` 下名称含“隔离副本”且非源工程的路径，写入前实时回读+再次预检，保存后关闭自建会话并重开回读 DRC/飞线；不使用 `act/widen.js`，不删除目录，不自动回滚，不猜 ID 重写。
- **验证**：`tests/test_v08.py` 22 项、`tests/v08_browser_fixtures.py` + `tests/test_v08_browser.cjs` 19 项；`tests/test_v07.py` 19 项与 `tests/test_v07_browser.cjs` 119 项（文案期望已更新）；全套 `unittest discover` 347 项。真实隔离副本证据：宽裕版 2 段 25→50 mil 改后工程 PASS（双开 B 118→94 mV、4.832→4.856 V，A 4.8775 V 不变；DRC 0→0、飞线 0→0、其它图元/板框/锁定不变）；受阻版 42A 无可选候选，显式尝试被锁定/间距/禁改区拒绝且零写入；回退演练（第一段保存后第二段注入模拟异常）基线恢复到新隔离副本逐字节+重读核对通过；源工程 6 文件哈希未变。
- **限制**：快照接口无铺铜填充对象（预检 `copper_pours_checked=false`）；间距表仅核对 35/70µm 两种内置矩阵；仅适用单源恒流树、无未知电阻对象；工程容器 UUID 由 EDA 按打开路径分配，报告按 PCB UUID/图元/规则/DRC/文件哈希核对并记录映射；不构成生产签核。

复测：

```bash
python -B -m unittest tests.test_v08
python tests/v08_browser_fixtures.py --out .tmp/v08/web
NODE_PATH=<playwright-core node_modules> node tests/test_v08_browser.cjs .tmp/v08/web .tmp/v08/shots
```

## 十七、V0.8.1 写入安全补修（44 号，2026-12-19）

- **改动**：合入 `44-geometry.patch`（同批最终宽度互检/禁改区铜边缘/显式未建模铜面拒绝）；新增 `verify/pcb_js/readback_pours.js`、`verify/widen_provenance.py`；`verify/widen_cli.py` 增加 `derive`、铺铜证据/派生来源门禁（`plan.write_eligibility`、`apply/drill REFUSED_POUR_UNVERIFIED / REFUSED_PROVENANCE`，未登记/过期/非空一律零写入）。
- **测试**：`tests/test_v081.py` 15 项；`tests/test_v08.py` 22 项与 `tests/test_v07.py` 19 项保持通过；外部 `44-checks.py` Review 5 → Review 0。
- **注意**：铺铜证据默认 1800 s 过期；真实 `apply/drill` 必须基线证据有效 + 实时只读采集均“可读且空”；历史证据目录可用于离线候选展示但不授予写入；`derive` 只从公开案例 B 源工程派生且不覆盖既有目录；实际写入仍需隔离路径守卫 + 派生登记 + 实时回读/预检。

### 反馈、料号与布局复核
- 用户询问输出电压为何不同、反馈分压、料号冲突、旁路位置或 FB 和 SW 距离时，使用同版 --sheet 生成工作台，查看电源树下的反馈与布局、料号核对及 review.json。优先说明可能改变输出推算的位号，再列分压比不变的料号差异。
- 只报告可追溯的标称推算，区分图纸、料号和实际装配。缺少同版原图、料号依据或分支不唯一时说明缺项。局部测距不代表 DRC、EMI 或实测结果。详见 docs/WORKBENCH.md。

- 用户想改反馈电阻时，打开反馈与布局中的修改预览。默认目标取图纸分压推算。可按图纸恢复整组，或以料号阻值为起点分别反求单颗和相邻 E24 标称值。给出目标、修改位号、改前后阻值、电压偏差和分压电流。仅导出试算，不写板，不把 E24 当库存或公差依据。
