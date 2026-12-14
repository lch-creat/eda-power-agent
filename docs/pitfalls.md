# 嘉立创 EDA CLI 实操踩坑记录

全部为 2026-12 在嘉立创 EDA 专业版 4.1.123 上实测所得，含复现代价。按用途分组。

## 一、调用层

**1. `invoke` 只认 `--code-file`，且返回值必须由顶层 `return` 给出**

源码是 async function body。若写成 `(async () => { ... })()` 这种 IIFE，返回值不会被捕获，CLI 返回 `{"ok":true,"value":null}` —— 表现为「执行成功但什么都没有」。

**2. `ok:true` 只代表代码跑完了，不代表业务操作成功**

所有业务结果必须在源码里自行校验并 `throw`，否则失败会被吞掉。

**3. 走线在相交处会被原生分割**

`pcb_PrimitiveLine.create` 调一次，若新线与既有图元相交，可能得到 2 段。**段数不能作为几何校验依据**。

## 二、读模型

**4. 组件 `pads[].primitiveId` 是局部短 id，与全局焊盘 id 对不上**

组件侧返回形如 `e27`，而 `pcb_PrimitivePad.getAll()` 的 `primitiveId` 是 18 位十六进制。二者无法 join。

绕过方式：按坐标最近邻归属焊盘。**但必须用「每器件预期焊盘数」校验分配结果**——对有大面积散热焊盘的封装（如 TP4056 的 EP），器件原点被拉偏，最近邻会把邻居的焊盘抢过来，导致包围盒算错且不报错。

**5. `pcb_PrimitiveComponent.get()` 返回 null**

传设计位号或 primitiveId 都拿不到带几何的焊盘信息，只能用 `pcb_PrimitivePad.getAll()` 自行归属。

**6. DRC 报告的 `clearance` 与 `minDistance` 语义容易读反**

- `clearance` = **要求值**
- `minDistance` = **实测值**

`minDistance: 0` 表示两个对象已经重叠，不是「间距为零通过」。

## 三、写模型

**7. `pcb_PrimitiveLine.modify` 实际是「删旧建新」**

返回 `true`，但原 `primitiveId` 已不存在。改走线端点必须显式 `delete` + `create`，不能指望 modify。

**8. `pcb_PrimitivePour.create` 有参数个数 bug**

- 传 3 个参数：正常
- 传 4 个参数：抛 `Cannot read properties of undefined (reading 'primitiveId')`
- 传 9 个参数：正常

且 `complexPolygon` 必须用 `pcb_MathPolygon.createComplexPolygon(src)`（返回带 `getSource` 的对象）。用 `createPolygon`（返回 `{polygon:[...]}` 的纯数据）会失败。

**9. 不要给封装焊盘单独挂网络**

给 USB-C 外壳槽孔脚设 `net='GND'` 以图「同网豁免间距」，会同时触发：

- `Import Changes / Netlist Error`（原理图侧没有对应引脚）
- 该焊盘及其相邻焊盘多个 `No Connection`

**10. 判断「悬空铜」不能只看两端**

一段 45° 斜向走线，两端都不连任何东西，看似孤立铜皮；但另有走线 **T 接在它中段**。删掉即断网。必须建连通图判断，不能只查端点。

## 四、设计规则

**11. 规则配置表和引擎实际执行值不一致**

规则集 `JLCPCB Capability(Two Layers Board)`：

| 对象对 | 配置表写 | 引擎实际要求 |
|---|---|---|
| Board Outline × TH/Slot Pad | 0.29972 mm | **1.18 mm** |
| Slot Region × SMD Pad | 0.1524 mm | **0.6 mm** |

以引擎报的 `clearance` 为准，不要以配置表为准。

**12. 同封装内焊盘之间豁免间距规则，但「焊盘 × 槽区」不豁免**

USB-C 0.5 mm 脚距（相邻焊盘间隙 0.198 mm）不报错；但同一封装的 GND 焊盘到外壳铣槽区 0.492 mm（要求 0.600 mm）会报错，且改网络无法豁免。

**13. 库封装本身可能带着无法消除的 DRC 项**

`USB-SMD_TYPE-C16PIN-1` 的最外侧 GND 焊盘距外壳铣槽区 0.492 mm，差 0.108 mm。改网络、移器件都无效，只能改封装焊盘尺寸（会缩小电源焊盘）或写字面例外。这属于选型时应当预先检查的事项。

## 五、文件与出图

**14. `sys_FileSystem.saveFileToFileSystem` 有路径白名单**

只允许写 EDA 目录与工程目录。写其他路径（如 D 盘）**返回 false 且不抛异常**，极易误判为成功。uri 以 `\` 结尾会被当作目录从而返回 false，必须传完整文件路径。

**15. `pcb_ManufactureData.getPdfFile` 会把调用挂死**

超过 4 分钟无返回，invoke 被中断。生产资料导出只可靠于 `getGerberFile` 与 `getPickAndPlaceFile`。

**16. PCB 画布截图接口不可用**

`dmt_EditorControl.getCurrentRenderedAreaImage` 对 PCB 返回 `{}`。可行替代：导出几何后用 Pillow 自绘，注意 **y 轴需翻转**（`y_img = (H - y) * S`）才能与编辑器视图一致。

## 六、单位与坐标

- PCB 1 单位 = 1 mil；原理图 1 单位 = 10 mil（A4 = 1170 × 825）
- 图层：1 = 顶层，2 = 底层，3 = 顶层丝印，4 = 底层丝印，11 = 板框，12 = 多层
- 板框必须用 `pcb_PrimitivePolyline.create`（图层 11），不能用 `pcb_PrimitiveLine.create`

**17. `pcb_Drc.checkDetailed` 的距离单位是 0.254 mm，不是 mm**

违规对象的 `minDistance` / `clearance` 看着像毫米，实际是**除以 0.254 的值**（即 10 mil 为 1）。

| 违规对 | 记录值 | 规则表真值 | 比值 |
|---|---|---|---|
| `SMD Pad` ↔ `Slot Region` | 0.6 | 0.1524 mm | 3.937 |
| `Track` ↔ `Track` | 0.40157 | 0.10199878 mm | 3.937 |

判据来源：`pcb_Drc.getCurrentRuleConfiguration()` 里的 `table[行][列]`，行列名在 `row` / `column`。
先把 `clearance` 和规则表对上，才知道单位怎么换算 —— 直接把 `minDistance` 当毫米，
会把 3.66 mil 的真实间距读成 0.37 mm，结论会反过来（以为间距宽松，实际已破 4 mil 规则）。

**18. `pcb_PrimitiveLine.modify` 会分割线段、换掉 `primitiveId`**

走线与既有图元相交处会被原生切分，一次 `modify` 可能让 1 条线变 2 条，原 id 失效。
之后的 `modify(旧id, ...)` 抛 `Cannot read properties of undefined (reading 'isAsync')` ——
报错信息完全看不出是 id 失效。批量改板必须存下每段的**几何**，按首尾坐标反查兜底。
实测：153 段回退成功 152 段，剩 1 段靠 `|startX - 记录值| < 2 mil` 找回来，是 1 段拆成 2 段。

**19. DRC 计数只能用 `checkDetailed().totalCount`**

`check(true, false, true)` 返回的是**分组树**，顶层数组长度是「错误类别数」不是错误总数，
拿 `.length` 当违规数会少报一个数量级（案例 1 实际 2 处、加宽后 60 处，都只有 2~3 个类别）。

**20. 工程文件是双向同步的：编辑器里的改动会自己落盘**

`open` 的说明里「disk edits reload automatically, editor saves land on disk automatically」
是真的 —— 改完不调 `save()`，磁盘上的 `.epcb2` 也可能已经变了。
所以「我没保存，所以板子没变」是错的假设。**动板子之前先复制工程目录**，
且验证是否还原要看**语义**（线宽分布 / 连通性复跑），不能只看文件哈希 ——
线段被切分后字节必然不同，但铜是一样的。

**21. `lceda-pro open` 在一个循环里试错，每次泄漏一个完整窗口**

`session close --help` 原文就警告过：*"any `open` in a loop, MUST pass it, otherwise every call
leaks a full editor window that keeps holding a renderer"*。我没照做 —— 为找出哪个工程路径
`getReadyState()` 能返回 `ready`，连开 4 次 `open` 试错，一次都没关。

现场代价（实测）：**13 个 `lceda-pro.exe` / 4.2 GB 内存**，电脑一直在跑五个看不见的编辑器。

更坑的是 `session close` **默认不关窗口**：对 CLI 开的可见窗口，它只结束会话、
窗口留着继续占渲染进程。必须 `--destroy`：

```bash
lceda-pro session close --session <id> --destroy     # 连同窗口一起关
```

清理后：10 个进程 / 1.37 GB（只剩用户自己开的那个窗口）。

**规矩**：任何脚本里 `open` 之后都要配一次 `close --destroy`；
写探针/试错脚本时更是每开必关，别等"最后统一清"。

**21-b. 主进程退出后，Electron 子进程会变孤儿继续常驻**

`lceda-pro.exe` 是**常驻服务**：用 `nohup` 式的后台命令启动它，那条命令要等整个服务退出才返回
（实测 `lceda-pro.exe >/dev/null 2>&1` 跑了 **56 分 36 秒**，退出码 0）——这就是「后台任务一直显示运行中」的来源，
不是脚本卡住。

主进程退出后还剩下 6 个同路径的 `lceda-pro.exe`（每个 40~75 MB，合计约 320 MB），
`session list` 已空、`doctor` 已 `connected:false`，它们不会自己回收。清理：

```bash
taskkill //F //PID <pid>    # Git Bash 必须写 //F，单个 /F 会被转义成路径 F:/
```

先确认是孤儿再杀：`doctor` 断开 + 会话为空 + 磁盘工程已落盘，三条都成立才动手。
