# 42A width42a 来源说明（vendored，原字节未改动）

- 来源：技术负责人（Codex）随 42 号开工单提供的桌面文件 `42A-加宽方案筛选.zip`
  （`%USERPROFILE%/Desktop/嘉立创-AI工具开发热身赛/42A-加宽方案筛选.zip`）
- 原 zip SHA256：`a4509ff12f57fa1f10faaf0bf9dc5400e1036cbcb86739e3a6302c14f0fd8c28`
- 本目录文件与原 zip 内文件逐字节一致（仅 `使用说明.md` 改名为 `README_42A.md`、`案例B候选.json` 改名为 `case_b_candidate.json`）：

  | 文件 | 原 zip 内路径 | 字节数 | SHA256 |
  |---|---|---|---|
  | `rank_width.py` | `42A-加宽方案筛选/rank_width.py` | 6398 | `81c8e57299374e0b1ed620433ef9c0d25d766d19f8b5716ae4af9329da99477d` |
  | `policy.json` | `42A-加宽方案筛选/policy.json` | 148 | `fda610e3aa204a256526a52dd6fa635761881115e3477bac89ab4ed370bda92a` |
  | `test_rank.py` | `42A-加宽方案筛选/test_rank.py` | 1382 | `ac43b086054ed8ca6249616984b5e5f6cc4bed424d1a13089b6c49dc2f5415d2` |
  | `case_b_candidate.json` | `42A-加宽方案筛选/案例B候选.json` | 2306 | `fec8e9bd1d692cdc4b116f0475b3171a0f515c73f54f64af369610b1c504ffc4` |
  | `README_42A.md` | `42A-加宽方案筛选/使用说明.md` | 1664 | `f0af1d3e213a2ed2b7163ceb44c6e04564a3e94d6eeb51e2bdcedc7a9d77a13d` |
  | `review_browser.cjs` | `42A-加宽方案筛选/review_browser.cjs` | 1898 | `f64ac54a6c362c501ba1466f7814e286d1362dc5887943da9bb7903e36e76610` |

- 集成方式（不修改上述文件、不重写算法）：
  - `verify/widen_cli.py::run_vendor_rank()` 以子进程调用 `rank_width.py <snapshot> <result> <policy>`；
  - `policy.json` 仅提供演示参数（reserve_mv / widths_mil / max_width_mil / max_edits）；接入方用
    `verify/widen_precheck.py::derive_policy()` 按真实快照与禁改区重新导出 `protected_ids`
    （锁定图元 ∪ 与禁改区相交图元 ∪ 外部显式保护），写入 `policy_resolved.json` 后再传给 42A；
  - 42A 输出 `PREVIEW_ONLY` 仅为只读候选，`geometry_checked=false` / `write_authorized=false`；
    必须再经 `widen_precheck.py` 空间预检并在隔离副本上显式 `widen_cli.py apply` 才能写入。
- 运行自带测试（8 项离线检查）：

  ```bash
  cd eda-power-agent/verify/vendor/width42a
  python -B test_rank.py "<含 snapshot.json 与 result.json 的案例目录>"
  ```
