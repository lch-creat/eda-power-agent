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
