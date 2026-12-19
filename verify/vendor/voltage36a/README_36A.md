# 36A 计算模块接入

在本目录执行 python -B test_voltage.py，然后执行 python -B voltage.py "实际路径/radial_model.json" spec.json。直接复用 34 号归档 05_分析输出_三工况 下的模型即可试算。spec.json 数值为案例 B 演示假设，非电源实测。仅使用 Python 标准库。

调用 evaluate(report, model, spec)，report 必须由同一 model 调用 33A solve 得到。适配层先核验 V0.5 主结论、来源与端点，禁止将不可信的模型和无关报告配对。spec 的 source_v 和 limits_v 为伏特闭区间，vary 为调节目标，固定其余电流。可选 source_max_a 为源总电流上限，edge_max_a 为边 ID 到安培上限的字典。两项仅约束反求，当前载流合规由接入层单独核对。

线性关系为端电压等于源电压减 fixed_drop_v 减 slope_ohm 乘目标电流。每条物理边沿同一路径只扣一次。loads 按当前通断判断电压。on_interval 假设目标将开启，min_a 为 0 时只表示正电流可趋近 0。binding 表示最高电流的约束。delta_to_max_a 为负表示当前高于上限，若低于最低所需电流还须检查 min_a。约束 tag 的 min_v/max_v 对应负载电压下限/上限。无已知有限上限并不代表能提供无限电流。

仅用于单源固定窗口、已知电阻、恒流树形模型。源端远端采样及关键资料不完整返回未定。COMPUTED 或脚本退出 0 表示完成计算，不表示所有负载合格。8 项单测含 100 组随机边界核验；实际案例 B 的压降与反求另行实跑。
