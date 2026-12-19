# 33A radial_dc 来源说明（vendored，原字节未改动）

- 来源：技术负责人（Codex）随 33 号开工单提供的桌面文件 `33A-电之所至计算模块.zip`
  （`%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/33A-电之所至计算模块.zip`）
- 原 zip SHA256：`e55140a1517b1c0f3c26ec67b5eef3c87b436556a986c54a904b0d57ac30c11a`
- 本目录文件与原 zip 逐字节一致（仅 `接入说明.md` 改名为 `README_33A.md`）：

  | 文件 | 原 zip 内路径 | 字节数 | SHA256 |
  |---|---|---|---|
  | `radial_dc.py` | `33A-电之所至计算模块/radial_dc.py` | 5890 | `e7ac4e7200c71d79c6a41cc10cef0c6fb698eaa5f8441a4f39165df4e99d59df` |
  | `example.json` | `33A-电之所至计算模块/example.json` | 1619 | `87624ba13cdb5c7021e979d6223ccfd899137ab69f9d21bfcf6b9ae5db76a675` |
  | `test_radial_dc.py` | `33A-电之所至计算模块/test_radial_dc.py` | 2806 | `03a3074737adb15e7142614aed7d29378e9b2599cd68c49c8b846fddb4eedd05` |
  | `README_33A.md` | `33A-电之所至计算模块/接入说明.md` | 2787 | `3b7af60c54fdb51833e2b41bbb27c4d035bb64d6a24c50b8f15cadd703780773` |

- 用途：`verify/radial_adapter.py` 把 `power_tree.py` 从真实 PCB 回读快照抽出的节点/边转为 `radial_dc.solve` 的输入模型，
  调用其计算结果，并与 `power_tree.py` 自身算术逐边/逐负载/逐工况交叉核对。`radial_dc.py` 本身未被修改。
- 运行其自带测试：`cd verify/vendor/radial_dc && python -B test_radial_dc.py`（纯标准库，不启动 EDA）。
