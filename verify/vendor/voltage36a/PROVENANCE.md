# 36A voltage.py 来源说明（vendored，原字节未改动）

- 来源：技术负责人（Codex）随 36 号开工单提供的桌面文件 `36A-负载电压与电流反求.zip`
  （`%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/36A-负载电压与电流反求.zip`）
- 原 zip SHA256：`7ba43d6697737bde4f5368d97d9057401c7dbd5d1cf64d212db7d1ad82199b69`
- 本目录文件与原 zip 内文件逐字节一致（仅 `接入说明.md` 改名 `README_36A.md`）：

  | 文件 | 原 zip 内路径 | 字节数 | SHA256 |
  |---|---|---|---|
  | `voltage.py` | `36A-负载电压与电流反求/voltage.py` | 5235 | `6f5f837c67879faa…`（完整哈希见 `V0.6-证据/00_总览/SHA256SUMS.txt`） |
  | `spec.json` | `36A-负载电压与电流反求/spec.json` | 182 | `0546d49b02d1f597…` |
  | `test_voltage.py` | `36A-负载电压与电流反求/test_voltage.py` | 2808 | `54b05541a4df8a95…` |
  | `README_36A.md` | `36A-负载电压与电流反求/接入说明.md` | 1580 | `4008bf82f4246239…` |

- 原 zip 内另含一份 `radial_dc.py`，与仓库既有 `verify/vendor/radial_dc/radial_dc.py` 字节相同
  （SHA256 `e7ac4e7200c71d79c6a41cc10cef0c6fb698eaa5f8441a4f39165df4e99d59df`）；
  按 36 号开工单“沿用已有 verify/vendor/radial_dc，避免复制第二份”，**未复制**到本目录。
- 运行自带测试（8 项，含 100 组随机边界核验）：需让 `radial_dc` 可被导入（沿用已有 vendored 副本）：

  ```bash
  cd eda-power-agent
  PYTHONPATH=verify/vendor/radial_dc python -B verify/vendor/voltage36a/test_voltage.py
  ```

- 集成层：`verify/volt_assess.py` 以 `evaluate(report, model, spec)` 调用本模块，不修改 `voltage.py`。
