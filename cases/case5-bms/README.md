# case5 · LibreSolar BMS C1

- 来源：`github.com/LibreSolar/bms-c1` → `kicad/bms-c1.kicad_pcb`（CERN-OHL-W v2）
- 版本：KiCad 9.0（`(version 20241229)`），135 × 70 mm，四层，16 串 / 100 A
- 采集：`python collect/kicad2geo.py bms-c1.kicad_pcb -o cases/case5-bms/geo.json`
- 结果：210 器件 / 1344 焊盘 / 1097 走线 / 805 过孔 / 117 块铺铜 / 143 网络
  - `bounds.py` → `PASS: all copper inside board outline`，1 处断头
  - `connectivity.py` → `PASS: all 142 nets fully connected`

完整过程、与 case4 的对照、以及这块板逼出来的三个采集器 bug（KiCad 9 层号、`(property "Reference")`、无层 zone）
记在 [`../case4-mppt/RUN-LOG.md`](../case4-mppt/RUN-LOG.md)。

`geo.json` 3.2 MB，不入库；按上面的命令与源文件 sha256 前缀 `e9da18c610ae379a…` 可复现。
