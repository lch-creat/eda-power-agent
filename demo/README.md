# 如何复现三个案例

从仓库根目录执行 `python -B demo/run.py --out out/demo`。默认路径也是 out/demo。三个案例均离线运行，不访问已有 EDA 会话。页面、表格和计算结果保存在本地。若出现错误，保留终端输出，使用新目录重试。

| 案例 | 材料 | 复核入口 |
|---|---|---|
| 01 | tests/fixtures/tps54302_review.net、v05_compat_v042_snapshot.json 和 design/examples/joint_review.json | 01-buck/review.json 中的 electrical.feedback.min_v、path.status 和 release_authorized |
| 02 | tests/fixtures/ 下的 v05_case_b_snapshot.json、v05_case_b_config.json、v06_case_b_load_spec.json | 02-load/voltage_load_table.csv 与 voltage_inverse_table.csv 的双开 B 行 |
| 03 | [教学电路](boost.svg)、[图元与器件](boost.py)、[规格来源](../design/review_catalog.json) | 03-boost/review.json 中的 components、stages 及工作台修改预览 |

案例 02 的分析程序预期退出 1，表示在给定模型下检出欠压。总入口会复核数值和限制条件，只有与预期一致才返回 0。案例 03 故意保留两颗反馈电阻的标注与料号差异。内嵌的 boost.png 由同目录 SVG 按 960 × 530 渲染。连线和位置由脚本定义，无需识图。案例中的图元、物料和目标值不要直接用于生产。

## 可选浏览器验收

在准备了 Node.js 和 Playwright 的环境执行 `node tests/test_demo.cjs out/demo`，也可追加截图输出目录。默认使用 Windows Edge，可用 EDGE_PATH 指定本机兼容浏览器。测试在浏览器断网模式下点击三个入口，检查电流调节、反馈分压、试算、原理图与板图定位。

## 跨厂商同题验证

1. 固定仓库提交号，使用该版本的 Skill 与同一份独立任务输入。记录工具版本和环境。公开演示已有预期数值，不宜用来证明盲测能力。
2. 每家厂商开新会话。仅提供 Skill、任务和必要原始输入，保持任务、文件摘要和权限一致。不要给出评分表、参考结果和其他模型输出。
3. 保留首次回复、模型标识、厂商、时间、实际执行命令与退出码、生成文件及关键结果。若需人工补充提示，保留原始记录并单列重试。
4. 由验收人复核生成的报告与指定输入是否对应，复算端点、工况、压降贡献、最先触限项和边界。工具运行与模型解释分别记录。不提供实测证据的厂商不计入已验证数。分享记录前脱敏。

本目录包含验证方法和开发自测，未声明独立模型厂商实测通过。
