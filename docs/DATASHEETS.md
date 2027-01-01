# 从原厂手册开始一份设计

先确认完整订货号、封装、输入范围、输出电压和持续电流。使用本地 PDF 时安装可选依赖。手填资料卡与既有离线示例仍只需要标准库。

    python -m pip install -r requirements-datasheet.txt
    python -B verify/assist.py "12V转3.3V输出1.5A" --model TPS54202HDDCR --datasheet tps54202h.pdf --inventory design/examples/sample_buck.json --out out/h
    python -B verify/assist.py "3.3V转1.8V输出200mA" --model TLV75518PDBVR --datasheet tlv755p.pdf --out out/ldo

下载对应厂商手册到工作目录，或把文件名替换为本地路径。每次使用新输出目录。PDF 模式只做离线分析，禁止与 --create-local、--bind-library 或 --profile 同用。没有 PDF 时可按 [资料卡说明](PARAMETRIC.md) 手工核实。资料卡与候选清单只作为数据。

## 目前经过验证的表格

|原厂手册|适配范围|读取重点|
|---|---|---|
|[TPS54202H](https://www.ti.com/lit/ds/symlink/tps54202h.pdf) SLVSDG7A|TPS54202HDDCR|悬空关断，J3.1 引出 EN，J3.2 接地。不得把 EN 直接接 12 V。|
|[TPS54308](https://www.ti.com/lit/ds/symlink/tps54308.pdf) SLUSCV2B|TPS54308DDCR|悬空使能，推荐表仅提取电感与输出电容。|
|[TLV755P](https://www.ti.com/lit/ds/symlink/tlv755p.pdf) SBVS320D|DBVR，实测 1.8、3.3 V|按在产订货行、输出编码和 500 mA 全温压差行读取。|
|[TLV757P](https://www.ti.com/lit/ds/symlink/tlv757p.pdf) SBVS322C|DBVR，实测 3.3 V|1 A 全温最大压差，跳过 DYD 封装行。|

适配器只对已核对的版次、页结构和条件开放。原厂链接可能更新。需有可提取文本、对应封装及订单行。PDF 文件大小上限 32 MiB，页数上限 150。摘要标识输入文件，不证明来源。表格解析依赖具体版式，设计前须核对原文。扫描件不做 OCR。本工具不自动下载或上传手册。

- 已匹配时查看 profile.json、peripherals.html 和 circuit.html。按 PDF 物理页码核对。逻辑图使用理想起始值，筛选页另按最低频率、手册参考表和 E96 电阻计算。两者用途不同，未将候选写回设计。
- 其他型号只查找订货号和关键词页码，返回 NEEDS_INPUT，见 evidence.html。前缀匹配不确认订货号。完整型号或文本层缺失时停止。无效手册或冲突退出 2，规格越界退出 3。退出 0 仅表示有结果。
- 新增了 sync 的 external 使能方式，要求 en_rising_max_v 和 en_max_v 及相应页码。只引出控制端，不设计外部逻辑和时序。

## 导入自己的器件清单

--inventory 是可选的本地 JSON 数组，按单件筛查，不查询库存和价格。内置示例取自 [Coilcraft XAL6060](https://www.coilcraft.com/en-us/products/power/high-voltage-inductors/xal/xal60xx/) 和 [Murata MLCC 目录](https://www.murata.com/-/media/webrenewal/tool/library/common-pdf/dynamic-model/component-list-d-mlcc-2608.ashx?cvid=20261106010000000000&la=en-us#page=42)。不凭零偏标称值确认工作点性能。

|器件|字段|
|---|---|
|通用|kind 为 L 或 C，mpn 唯一，source 写手册、页码和条件。未知值省略。|
|电感|nominal_uh 与 tol_pct 仅供零偏试算。min_uh 要给出包含温度、公差和直流偏置的下限，at_a 为其覆盖的电流。isat_a、irms_a 分别与峰值、有效值比较。dcr_mohm 只用于估算直流绕组损耗。|
|陶瓷电容|ceramic 布尔值，rated_v 额定电压，nominal_uf 标称容量。bias_v 与对应节点电压一致时，采用 effective_min_uf 和 effective_max_uf。偏压、温度、公差和老化需由数据提供方核对。|

“排除”表示不符合当前筛选目标，“待补资料”表示没有足够依据，“保留初筛”不代表采购通过。Buck 采用理想 CCM，允许纹波为负载的 30%。推荐表中的输出容量作为初筛目标，非强制规格。未复核完整控制环、故障限流、热设计、瞬态及生产封装。PDF 入口不执行 EDA 实画。

    python -B -m unittest discover -s tests -p test_datasheet.py
