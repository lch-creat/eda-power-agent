# 33A　给 WorkBuddy 的 V0.5 计算模块

本包与 33 号任务配套。保留 34 号给正式交付。可直接复用 radial_dc.py，避免重复开发。若已经有同类模块，可取作独立对照，避免覆盖正在进行的改动。

在解压目录运行 python -B test_radial_dc.py 和 python -B radial_dc.py example.json。程序只读 JSON，结果发往标准输出。也可在 Python 中调用 radial_dc.solve(model)。零第三方依赖。example.json 是 33 号设计的数学输入，未从真实工程采集。案例 B 实际工程仍需建立并回读。

## 接口及分工

1. WorkBuddy 负责工程采集和把实际铜几何转换为图。先按层、网络与接触关系切分段中 T 接或交叉，处理过孔、金属化孔和焊盘，检查异网冲突。不能凭网络名连接或把跨层同坐标直接合并。节点 ID 为全局唯一字符串，正负图不能复用节点 ID。图元拆分后的边 ID 唯一，original_id 可保存原 ID；在适配层按边 ID 保留坐标、层和图元位置，供定位。
2. source 是源正负参考节点，loads 为任意负载到正负节点的映射。cases 的每个工况都要给出全部负载电流，关闭填 0 A。source_count 只在确认单源后填 1。complete 只在端点、连接和分析范围可信时填 true。限定为已确认的恒流工况，未建模铺铜或连接不明时传 false。请仅输入与该电源分析有关的子图，不可裁去并联路径。
3. 每条边有 id、u、v。平面铜用 length_m、width_m、thickness_m、rho_ohm_m。也可改用已知的 r_ohm，不混用。过孔或接触电阻用 kind 为 via 或 contact，r_ohm 未知填 null，不能猜作零。工程长度 mil 乘 0.0000254 转 m。温度、铜厚、电阻率等取值来源由适配层记录。每条物理边只传一次。
4. 模块自动以源为根，检查断路和环路，逐段合并下游负载。paths.pos 按源到负载排序，paths.neg 按负载到源排序。每个工况 edges 的 start/end 给方向，loads 标例行分支归属，current_a、drop_v、loss_w 给本工况绝对电流、压降、损耗。known_loss_w 仅累加已知边，每条一次。关闭的负载不判电压，drop_v 为 null。
5. OK 仅表示给定模型可计算。PARTIAL 表示电阻信息不全，保留电流及不受影响的结果。DISCONNECTED 为图断开，UNDETERMINED 为多源、环路或证据不足，ERROR 为输入不合法。本模块不判断 PCB 几何、稳压器反馈、负载电压合规、热设计或生产安全。

对照值为双开 A 72.5 mV、B 118 mV、平面铜总损耗 213.25 mW。应独立用 33 号 CSV 核对。不得将示例参数写入分析器。真实板、三工况报告、反例、原有回归、文档及 34 号交付仍按原单执行。
