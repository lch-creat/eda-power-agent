# case4 / case5 开源电源板 · 实跑记录

- **时间**：2026-12-14
- **模型**：DeepSeek-V4.1-Flash
- **目的**：前面三块板都是嘉立创 EDA 的工程，说「通用」没有说服力。这里换到**开源硬件**，换格式、换工具链、换作者，看流程是否还成立。

## 0. 一句话结论

两块 CERN-OHL-W 开源电源板（KiCad 5 与 KiCad 9 各一）都跑通了，**99 / 142 个网络全部连通**。
代价是：为把 KiCad 接进来写了新采集器，过程中被两块板分别打脸 5 次（见第 3 节），每次都是**采集错、判定跟着错**。

## 1. 板子与许可

| | case4 | case5 |
|---|---|---|
| 项目 | LibreSolar MPPT 2420 HC | LibreSolar BMS C1 |
| 用途 | 80 V 光伏 MPPT 充电控制器，DC/DC 20 A | 16 串 / 100 A 电池管理系统 |
| 来源 | `github.com/LibreSolar/mppt-2420-hc` → `kicad/mppt-2420-hc.kicad_pcb` | `github.com/LibreSolar/bms-c1` → `kicad/bms-c1.kicad_pcb` |
| 大小 / sha256 | 1,163,371 B / `9cc787c4bf72e3a6…` | 2,738,382 B / `e9da18c610ae379a…` |
| 许可 | CERN-OHL-W v2 | CERN-OHL-W v2（文件头 comment 3 自述） |
| 格式版本 | `(version 20171130)`，pcbnew 5.1.9 | `(version 20241229)`，pcbnew 9.0 |

选这两块的理由：一块是功率变换器（功率回路短、电流 20 A），一块是大电流母线（100 A、多管并联、大量铜皮），正好覆盖「载流审计」最难的两种形态。

## 2. 结果

```
# case4 MPPT
python collect/kicad2geo.py mppt-2420-hc.kicad_pcb -o cases/case4-mppt/geo.json
板 3937.0 x 3937.0 mil（100.0 x 100.0 mm）  铜层 4
器件 172 / 焊盘 440 / 走线 1263 / 过孔 282 / 铺铜 38 / 网络 100
层： 1→Top, 2→Bottom, 3→GND, 4→3V3

python verify/bounds.py       → PASS: all copper inside board outline
                                 4 处断头（56.2 mil）
python verify/connectivity.py → PASS: all 99 nets fully connected

# case5 BMS
板 5315.0 x 2755.9 mil（135.0 x 70.0 mm）  铜层 4
器件 210 / 焊盘 1344 / 走线 1097 / 过孔 805 / 铺铜 117 / 网络 143
层： 1→F.Cu, 2→B.Cu, 3→In1.Cu, 4→In2.Cu

python verify/bounds.py       → PASS: all copper inside board outline
                                 1 处断头（139.2 mil）
python verify/connectivity.py → PASS: all 142 nets fully connected
```

`PASS: all copper inside board outline` 在这两块板上分量很重：它同时验证了 mm→mil 换算、y 轴翻转、封装旋转、以及板框拼接（含圆弧倒角）全对。任一处错，铜就会跑到板外。

## 3. 被两块板打脸的五次

记录下来，因为这五次全是「采集错 → 判定跟着错」，而不是算法错。

| # | 现象 | 根因 | 修法 |
|---|---|---|---|
| 1 | MPPT 只解析出 1263 根走线中的 **0** 根 | 这块板的层名被改成 `Top / GND / 3V3 / Bottom`，文件里根本没有 `F.Cu` 三个字 | 层映射改为「铜层排序：第一个=顶层、最后=底层、中间=内层」 |
| 2 | 1 个焊盘跑到板外 71.7 mil，17 处假断头 | KiCad 角度是「屏幕逆时针」，而它的坐标是 y 向下；我把 y 翻成向上后**没把旋转方向一起翻** | 组合封装内坐标时取负角 |
| 3 | 同上修完：越界 1 → 0，断头 18 → 4 | 这就是修对了的判据 | — |
| 4 | MPPT 37 块铺铜全被当成顶层铜 | 层记在 `zone` 上，不在 `filled_polygon` 上；我读了后者的层，读到 None 就默认 1 | 层取 `zone` 的，`filled_polygon` 只取多边形 |
| 5 | BMS 器件数 = **0**，层号乱套（`F.CrtYd` 变成第 2 层） | ① KiCad 6+ 用 `(property "Reference" "R1")`，不再有 `fp_text`；② 层号随版本变：KiCad 5 的 B.Cu 是 **31**，KiCad 9 是 **2** | 位号两种写法都认；层号只当排序依据，不当身份 |
| 6 | BMS 的 `/CHG+` 357 个焊盘分裂成 300 多个单脚孤岛 | `/CHG+` `/PACK+` 的 zone 连 `(layer)` 都没有，层写在各自的 `filled_polygon` 上；我按「zone 没层就跳过」把它整块丢了 | zone→layers→filled_polygon 三级回退 |

第 6 条是最险的一次：铺铜少一块，`/CHG+` 就「断」成 300 多段，看着像板子烂了，实际是我把铜丢了。

## 4. 这两块板暴露的功能缺口

### 4.1 电流根本不走线，走铺铜

MPPT 那块板的走线**最宽只有 20 mil（0.5 mm）**，全部 1263 根都一样。而它的 DC/DC 是 20 A。

用 IPC-2221 反算（1 oz、ΔT=10 °C）：

```
20 A 需要连续铜宽 737 mil ≈ 18.7 mm
```

所以 20 A 只能走铺铜 —— 板上一共 38 块铺铜，19 块在顶层、12 块在底层、5 块在 3V3 内层、2 块在 GND 内层。

`chain.py` 面对的正是这个局面：

```
[/DC/DC/SW_NODE] Q1.3 -> L1.1
  未通过: 该网络有铺铜，两端可能只经铺铜相连 —— 路径审计不覆盖铺铜
```

这个「未通过」是**诚实的拒绝**，不是判定通过也不是判定失败。但它意味着：**这块 20 A 的板，当前工具算不出它的载流余量。**

### 4.2 内层整片铜现在能参与了，但只参与连通

`connectivity.py` 已经改成按 `nLayers` 判通孔焊盘贯穿所有铜层（原来写死 `{1,2}`，四层板会把内层平面漏掉）。所以连通性 PASS 是可信的；但载流仍然只算走线。

## 5. 下一步（按性价比排）

1. **铺铜载流**：把「铺铜最窄处宽度」算出来，代入 IPC-2221。做法上先做「多边形瓶颈宽度」（非相邻边之间的最小距离），结论标注为「铺铜最窄通道」，不假装是精确电流密度。
2. 过孔载流：铜壁截面积 = π·d·t，MPPT 有 282 个、BMS 有 805 个过孔，20 A 换层不可能只靠一个。
3. `bounds.py` 的断头判定要认铺铜：目前这两块板报的 4 处 / 1 处断头，都极可能是伸进铺铜的短桩（thermal spoke），不是真空断头。

## 6. 复现方式

```bash
curl -sL -o mppt.kicad_pcb https://raw.githubusercontent.com/LibreSolar/mppt-2420-hc/main/kicad/mppt-2420-hc.kicad_pcb
curl -sL -o bms.kicad_pcb  https://raw.githubusercontent.com/LibreSolar/bms-c1/main/kicad/bms-c1.kicad_pcb
python collect/kicad2geo.py mppt.kicad_pcb -o geo4.json
python verify/connectivity.py geo4.json
```

原文件不入库（版权与体积），只记 URL + sha256 前缀，任何人可自行校验拿到的是同一份。
