# Stage1 completion 环形选择器审阅

审阅对象仅为 `01-completion-cyclic` 冻结源及其正式 PPA，对比 `resume-final-error-prf56` 的 400 MHz 基线；不把其他阶段或后续修复结果混入。

## 结论

面积从 **35744.7380 增至 35988.4427 µm²**（+243.7047，+0.6818%），距离 36000 只剩 **11.5573 µm²**。Fmax 从 **401.4112 增至 409.1091 MHz**（+1.9177%）；最小周期缩短 **46.875 ps** 至 2.4443359375 ns，距 500 MHz 仍需约 **444.336 ps**。这是较小频率收益、较大面积裕量消耗的结果，不能据此宣布接近 500 MHz。

## 面积增加在哪里

| 类别 | 面积变化 µm² | 单元数变化 |
|---|---:|---:|
| 普通组合逻辑 | +236.48760 | +3771 |
| Buffer | +58.34916 | +979 |
| XOR/XNOR | -42.01956 | -321 |
| Inverter | -9.22914 | -210 |
| DFF | +0.29160 | +1 |
| Tie | -0.17496 | -4 |
| SRAM | 0 | 0 |

组合逻辑净增 243.4131 µm²，约占总增量 99.88%。较大正项包括 NAND2xp33 +190.88136、OAI21xp33 +177.65730、AOI221xp5 +114.20514 µm²，同时其他复合门减少，表中为抵消后的分类总和。全片增加 4216 个单元。

额外 DFF 已追溯到 `round_robin_start_reg[0]`：旧实现 `arb_start_index` 默认为 0，rr[0] 为真仍赋 0，因此该位可被消除；新 cyclic-precedes 直接读取该位，保留 7 位而非原来的 6 位。没有新增流水级。当前预 ABC 有 25724 个 DFF，映射清理后 25674 个；基线分别是 25723/25673。

这些是 flattened ABC 后的**全片单元类别差值**，不是 completion 模块独立面积。门级结构全局重映射，不能把 +243.7047 µm² 全解释成 selector 本体增量。07 的同源单因素撤销对照更适合判断其与其他优化组合后的取舍。

## 精确关键路径

前五条 launch 均为 `_609384_/QN`，精确 RTL 别名是 **`core.writeback_network.stalled_slot[6]`**，即第 2 号 completion lane 的 3 位锁槽编号最低位。对应冻结 RTL `rv32_completion_writeback_network.v:72`，更新在 438 行。

| 顺位 | STA capture | RTL 寄存器 | 组合弧 |
|---|---|---|---:|
| 1 | `_607990_/D` | `core.int_rs.entry_lhs_value[3][13]` | 66 |
| 2 | `_607926_/D` | `core.int_rs.entry_lhs_value[1][13]` | 66 |
| 3 | `_608304_/D` | `core.int_rs.entry_rhs_value[3][15]` | 67 |
| 4 | `_600487_/D` | `core.store_rs.base_value[7][9]` | 66 |
| 5 | `_603840_/D` | `core.load_rs.base_value[0][15]` | 66 |

最差 mapped arrival 为 2.3835 ns，针对 2 ns 的 slack 为 -0.443379 ns。路径中 10 个 buffer 弧累计约 448.1 ps；总组合弧延时约 2.3055 ns（按文本 STA 报告的四位小数求和）。最大的单弧是 `_415550_/Y` NAND4xp25，约 71.2 ps。基线的 DCache response ID → LSQ/Fetch 端点已不在当前前五条中。

结构追踪显示仍存在下列长依赖：

`stalled_slot[6] → reserved/eligible → cyclic rank → selected completion_tag → ROB completion_accept → mispredict/redirect → dispatch selection → rename readiness → RS captured operand value`。

锁槽排除在 completion 232–235 行，计数树/选择在 249–283 行；最终 Integer RS captured operand 写入在 673–675 行。该路径同时穿过仲裁、ROB 重定向和分派/重命名控制，不能只当作 completion payload mux 或 RS wakeup 数据通路处理。预 ABC 最长结构链为 335 primitive levels；这仅证明依赖存在，**不等于** STA 的 66 个映射弧，也不证明该结构最长链可全部同时敏化。ABC 已丢弃中间公开别名，不能把该链的模块边界硬分配给 STA 延时。

## 证据与边界

全部 32 个源文件/库哈希匹配，Yosys 0.63、OpenSTA 3.1.0；模型使用 ideal clock、无互连寄生。首次分析专用 pre-ABC 重建在 300 秒超时，日志保留；retry 已于 00:03 正常结束（exit 0，CPU user 385.63 秒），本次恢复直接读取完成产物，没有重跑综合或修改源码。

精确别名来自同一 frozen synthesis 前缀重放后的寄存器 JSON 名称匹配及反相 Q 别名追踪；具体对应关系、面积类别及哈希见同目录 `review.json`、`analysis.json`，结构追踪见 `cone/longest-chain.json`。这里只评价 Stage1 的已测行为，最终选型应以 06/07/08 的同源结果和完整正确性验证为准。
