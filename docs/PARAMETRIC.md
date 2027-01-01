# 给电之所至接入一个新型号

先给出最低、最高输入电压、目标电压、持续电流和型号。只有峰值电流时先补持续负载。下面的命令从仓库根目录运行，每次换一个新输出目录。

    python -B verify/assist.py "12V转3.3V输出1.5A" --model TPS54202 --out out/buck
    python -B verify/assist.py "5V转3.3V输出300mA" --model TLV75533P --out out/ldo
    python -B verify/assist.py "9-16V转5V输出2A" --model TPS54308 --profile design/examples/tps54308_profile.json --out out/profile

打开 index.html。默认生成逻辑图，可按网络追踪引脚。满足旧版 TPS54302 固定 12 V 转 5 V 条件时仍默认走原有计划。只想比较内置 Buck 的用户可在需求开头写“选型”。

## 资料卡怎么做

由助手读取器件厂商手册，按具体订货号和封装整理 JSON，再逐项对照原文。当前没有自动提取整本 PDF 的功能。外部文件采用只含一个对象的数组。先复制最接近的结构，去掉 device，逐项替换数据。禁止拿相似型号的参数、引脚、料号或库 ID 代用。

|要求|字段与用法|
|---|---|
|身份与来源|model 大写型号，aliases 是完整订货号数组。doc 写文件版本，datasheet 写原厂 HTTPS 地址，package 写封装，notes 记录限制。pages 写各参数和引脚表的正整数页码。|
|通用|vin_v 是工作输入范围，max_a 是持续额定电流。pins 按功能给出字符串脚号，names 可注明实际库脚名。|
|同步 Buck|参考 design/examples/tps54308_profile.json。family 为 sync。仅支持明确允许 EN 悬空的此类控制器。填 fb_v、fb_condition、khz、frequency、boot_nf 和可选 vout_max。|
|非同步 Buck|参考 design/buck_selection.json 的 async_ss 或 async_rt。前者增加补偿与软启动，后者增加频率设定和接地裸焊盘。rt_k 为与 khz 配套的千欧值。|
|固定 LDO|参考 design/linear.json。family 为 fixed_ldo，EN 接 VIN，有一只 NC。输出 output_v、压差 dropout_v 和 dropout_condition、输入输出有效容量 cin_uf 和 cout_uf 单列。|

资料卡必须和实际外围结构相符。负压、升压、隔离、可调 LDO、不同使能策略或不同补偿结构均需先新增相应电路规则和反例，不能改标签套用。程序能校验结构和范围，无法证明手工录入的手册数据正确。

## 如何得到可编辑的库工程

仅在允许新建隔离工程时运行。先确认本地客户端与 CLI 版本、离线或半离线模式和唯一工程根目录，串行执行。外部资料卡须补齐 device 中的库、器件、符号、封装 UUID，名称、订货号和供应商编号。通过系统库精确检索核对。缺项时保留离线逻辑图。

    python -B verify/assist.py "24V转5V输出3A" --model TPS54331 --bind-library --out out/native

- library-project.zip 为实际系统库工程，解压后保留完整目录打开 .eprj3。保存重开后核对 Protel 网表、ERC、芯片与封装，再同步至 PCB，核对重开后位号、中心坐标和每个焊盘的网络。详见 library-checks.json。
- circuit.html 可点选网络或焊盘。PCB 图按重开回读坐标绘制中心点。逻辑图使用功能框和同名网络。VoltReach.zip 仅含离线逻辑图，禁用同步 PCB，不带实际封装。
- 只有旧版固定示例的 --create-local 包含专用布线与规则复验。通用初排没有完成板框、布线、DRC、散热、稳定性及量产料号验证。3 A 额定处余量为零。D1、补偿和软启动元件须重选，任何占位库件均不可直接采购。
- 结构验证失败时保留诊断，停止后续步骤。勿重用非空输出目录，勿清理用户工程。

## 离线回归

    python -B -m unittest discover -s tests -p test_parametric.py
    node tests/test_library_pcb.cjs
