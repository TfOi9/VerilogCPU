# 完成仲裁与写回网络

## 功能与接口

`rv32_completion_writeback_network` 连接执行单元响应、ROB completion 端口、物理寄存器文件、rename 就绪记分牌和全部保留站的广播端口。模块每周期最多向 ROB 交付 `BE_WIDTH` 条结果，并且只广播 ROB 接受的 live 指令结果。

默认 `SOURCE_COUNT` 为 `BE_WIDTH + 2`，适用于整数 ALU、乘法器和除法器。整机核心还接入 LSQ，因此显式配置为 `BE_WIDTH + 3`：来源 0 到 `BE_WIDTH-1` 对应整数 ALU，之后依次为乘法器、除法器和 LSQ。端口采用通用压平总线，每个来源携带 ROB tag、结果值、控制流信息和异常信息；不支持某类信息的执行单元把对应字段接零。

## 来源缓冲与握手

每个来源配置一个独立的单项弹性缓冲。空缓冲可以接收结果；缓冲结果正在与 ROB 握手时，也可以在同一上升沿接收该来源的下一项结果。这样，整数 ALU 和流水乘法器在无冲突时仍可保持逐周期吞吐。未获仲裁或 ROB 回压时，缓冲保持全部 payload，不覆盖或丢失结果。

ROB completion ready 当前采用全开或全关的 bundle 语义。网络在仿真中检查所有 ready lane 一致。发生回压时，网络停止接收新的来源结果，使已经显示的 completion lane 保持稳定。同步 reset 和全局 `flush_i` 清空全部缓冲；`recover_i` 只屏蔽来源与 ROB 握手并保留已有结果。恢复结束后，ROB 使用完整 generation tag 接受 live 结果并排空 stale 结果。

## 轮询仲裁

仲裁器保存 one-hot 轮询起点，使用完成网络内部的专用环形多选逻辑，每周期选择最多 `BE_WIDTH` 个有效项。没有锁定项时，输出 lane 按循环顺序形成连续有效前缀。只有 `completion_valid_o && completion_ready_i` 才会移除缓冲项，轮询起点更新为最高编号实际交付 lane 对应来源的下一项。

所有被回压锁定的来源先从新候选中排除；锁定 lane 保持原来源，其余 lane 按未锁定 lane 的序号选择候选。对于候选 `e` 与另一来源 `o`，无需先计算二者年龄：若 `o > e`，起点位于 `(e, o]` 时 `o` 更早；若 `o < e`，起点位于 `[0, o]` 或 `(e, SOURCE_COUNT)` 时 `o` 更早。常量区间的 OR 直接译码该关系，平衡加法树统计更早的有效来源数。计数位宽覆盖 `max(SOURCE_COUNT, BE_WIDTH)`，避免来源少于端口数时未锁定端口序号回绕。

各 lane 的选择掩码同时驱动来源释放、槽位编码和 payload OR 树；授权、ROB tag、结果、控制流与异常字段保持原来同一个来源。轮询指针、来源缓冲和回压锁槽的时序逻辑不变，没有增加流水周期。[通用 ranked selector](ranked_select.md) 继续供保留站使用，不再参与完成仲裁。此结构目标是去除通用距离运算及年龄比较；面积和频率收益必须以同源整机 PPA 为准。

轮询依据 ROB ready 而不是 accept 更新。因而已经回滚、generation 不匹配、重复或已经完成的结果虽然不会再次修改 ROB，仍能从完成网络排空，不会永久占用来源缓冲。所有来源具有相同仲裁地位，持续的整数完成流量不会饿死乘除法结果。环回使用常量接线，不使用行为级除法或取模。

## ROB 查询与写回

执行单元只传递 ROB tag 和结果，不携带目的物理寄存器。ROB 对每个被接受的 completion lane 输出 `completion_writes_rd_o` 和 `completion_phys_o`；未接受 lane 的两个字段固定为零。这样无需扩大 ALU、乘除法器或保留站中的在途 payload。

当前核心启用`SOURCE_AUTH`：各源的完整ROB tag先查询活跃性、generation和物理目的号，授权与数据共同参与仲裁。缓冲源查询其缓冲tag，空源查询执行单元tag，避免跨回滚缓存授权。兼容模式仍使用仲裁后ROB的completion查询。结构见[结果旁路](posted-stores-and-result-bypass.md)。

物理写回使能满足以下全部条件：completion 与 ROB 完成握手、ROB accept、指令写 rd、没有完成异常且目的物理寄存器不为 p0。写回物理编号和值同时连接 PRF 写端口、rename writeback 端口以及全部保留站的广播端口。不写rd的控制流指令、store、异常完成和stale tag可以更新或排空ROB，但不会修改PRF或唤醒依赖项。

目的物理号和值现在直接连接已选payload，独立于`writeback_valid_o`计算；SOURCE_AUTH模式取`selected_phys`，兼容模式取`completion_phys_i`。有效性仍保留原有握手、live授权、重复tag、异常和p0过滤，开启SOURCE_AUTH时由断言核对与ROB接受决定一致。PRF、rename和所有RS继续以`writeback_valid_o`决定写入或捕获，valid为零时不承诺数据字段为零。这样物理号比较可与写回资格并行，减少从返回valid到消费者唤醒的串行门控；没有增加流水级。

新增`make int-rs-reuse-unit`覆盖BE1/2/4与ROB16/32/64的无效广播、同拍唤醒发射、槽位复用、不同物理号、反压锁定、恢复及flush。完整项目回归与新版官方IPC、面积、频率对照见[返回路径优化验收](return-path-optimization-20261014.md)。

仿真协议检查覆盖非法参数、非统一 ROB ready、无握手 accept、越界物理寄存器、重复物理写回和损坏的 one-hot 轮询状态。单元测试使用独立 Python 模型穷举 1/2/4 路后端的来源 mask 与轮询起点，并额外覆盖回压、连续补入、公平性、恢复、flush、异常和 stale/重复 tag。集成测试连接真实 ROB 与 PRF，检查同周期旁路和上升沿写入。

`make completion-selector-unit` 对真实完成网络同时使用旧 ranked selector 和独立环形扫描模型作组合对照，比较 valid、slot、mask 及所有 payload 字段。检查包含 1/2/3/4/5/6/7/8 个来源、1/2/4 个端口、所有起点与互异锁槽布局；小配置和无锁状态穷举有效掩码，大配置对每个锁槽布局覆盖空、满、单有效、单无效及额外掩码。另覆盖 reset/recover 屏蔽、严格 Verilog 2005 lint、综合锁存器和除模运算检查，并要求错误环回与错误端口序号两个负对照被拒绝。命令、日志、退出码和输入哈希保存在 `build/completion-cyclic-select/`，每个子进程均有超时。

同一入口还对 SOURCE_COUNT=1/2、BE_WIDTH=4 执行真实时钟对照，检查稀疏 valid 配统一 ready 的握手、锁定和释放、轮转、recover、flush 与热复位。每组 17 拍，分别执行 77/79 项检查；非一致 ready 的协议错误和三个错误状态更新变体必须被拒绝。组合选择与时序生命周期分别计数，可用 `--temporal-only` 单独复查后者。
