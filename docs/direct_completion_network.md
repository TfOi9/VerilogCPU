# 直接完成网络与 520 MHz 关键路径优化设计

## 1. 模块概述与目标

`rv32_direct_completion_network`（[rtl/rv32_direct_completion_network.v](../rtl/rv32_direct_completion_network.v)）是面向多发射乱序核心设计的低深度组合完成与物理寄存器写回网络，用于替代核心内原有的带缓冲轮询完成网络（原有 `rv32_completion_writeback_network` 保留，继续供独立单元测试回归）。

配合 `rv32_cpu_core` 中的无仲裁直连旁路总线（`direct_bcast_*`）以及全流水线时序/面积协同改造，当前默认配置（`FE_WIDTH=4, BE_WIDTH=4, RECOVERY_WIDTH=8`）在官方 ASAP7 7.5t RVT + FakeRAM 流程下达到 **520.59 MHz**、面积 **33,998.922 µm²**、六程序几何平均 IPC **1.119542**，同时满足 104/104 满分门槛。

## 2. `rv32_direct_completion_network` 内部结构与逻辑

### 2.1 输入来源与输出端口

- 默认参数：`BE_WIDTH=4`、`SOURCE_COUNT=BE_WIDTH+3=7`、`PHYS_REGS=56`、`PHYS_REG_ADDR_WIDTH=6`、`ROB_TAG_WIDTH=7`。
- 来源映射：
  - `source[0 .. BE_WIDTH-1]`：各整数 ALU 通道响应（固定对应同名输出通道 `dp`）。
  - `NA0 = BE_WIDTH + 2`：LSQ 访存完成（非 ALU 最高优先级）。
  - `NA1 = BE_WIDTH`：乘法器完成（次高优先级）。
  - `NA2 = BE_WIDTH + 1`：除法器完成（最低优先级）。
- 输出端口：
  - `completion_*_o`：最多 `BE_WIDTH` 条并发完成结果送入 ROB（ROB tag、值、控制流分支结果与 `next_pc`、异常字段）。
  - `writeback_*_o`：最多 `BE_WIDTH` 条物理寄存器写回通道送入 PRF 与 Rename 就绪记分牌（已过滤异常与 `p0`）。
  - `source_ready_o`：各执行单元反压握手信号。

### 2.2 无缓冲单级 1-Hot 直接压缩逻辑

核心侧已在执行单元发射/执行阶段携带 `dest_phys` 与 `live` 状态，因此完成网络不再维护 7 路弹性缓冲或通用环形年龄比较器，而采用固定槽位 + 单级 1-hot 压缩：

1. **ALU 直通与非 ALU 防饥饿机制**：
   - 每个输出通道 `dp` 优先直通 `ALU[dp]`（`alu_wins[dp] = source_valid_i[dp] && alu_permitted`）。
   - 模块仅保留 1 bit 状态寄存器 `non_alu_priority_reg`：若上一拍存在有效但未获得通道的非 ALU 来源，则下一拍在末通道（`dp == BE_WIDTH - 1`）将 `alu_permitted` 置零，保证 LSQ/MUL/DIV 永不被持续的 4 路整数指令饿死。
2. **前缀空闲计数与单级多路选择**：
   - 对每个通道 `dp`，仅基于低位通道 `0 .. dp-1` 的空闲位 `lane_idle` 计算 1-hot 空闲数 `prev_idle_eq0 / eq1 / eq2`。
   - 通道 `dp` 依据 `lane_idle[dp]`、`prev_idle_eq*` 和 `na_v0/1/2` 直接生成互斥的 4 路 1-hot 选择信号 `sel_alu / sel_na0 / sel_na1 / sel_na2`，以单级 AND-OR 树选择合并后的 `lane_payload`。
   - 控制流字段（`completion_control_valid_o`、`completion_control_taken_o`、`completion_next_pc_o`）仅由对应 `ALU[dp]` 驱动，不参与非 ALU 复用。
3. **复位与恢复语义**：
   - 统一使能 `direct_enable = !reset_i && !flush_i && !recover_i && (&completion_ready_i)`。
   - `recover_i` 期间屏蔽所有完成输出与来源握手，并保持 `non_alu_priority_reg` 不变；`reset_i || flush_i` 清零该寄存器。

## 3. 核心接线与 520 MHz 关键路径协同优化

### 3.1 无压缩直连唤醒旁路（`direct_bcast_*`）

在 `rv32_cpu_core` 中，为消除 `ALU/LSQ -> direct_completion_network -> int_rs/load_rs -> 发射` 路径上的约 10–13 级完成仲裁逻辑，将保留站唤醒广播与 ROB/PRF 完成网络解耦：

- **直接广播总线**：`direct_bcast_{valid,phys,value}`（宽度 `BROADCAST_WIDTH = COMPLETION_SOURCES = 7`）按固定槽位直连各源：`{DIV, MUL, LSQ, ALU[BE_WIDTH-1:0]}`，跳过 `rv32_direct_completion_network` 的压缩与仲裁。
- **分级同拍唤醒**：`int_rs` 与 `load_rs` 配置 `BROADCAST_WIDTH=7`、`SAME_CYCLE_BROADCAST_WIDTH=BE_WIDTH+1=5`：
  - 低 5 路（`ALU[0..3]` 与 `LSQ`）参与同拍唤醒与值旁路，保持背靠背整数和 load-to-use 零额外周期延迟。
  - 高 2 路（`MUL` 与 `DIV`）仅更新保留站寄存器状态（次拍发射），避免慢速乘除路径并入同拍选择树。
- **ALU 输出去门控**：`rv32i_alu` 启用 `GATE_RESPONSE_DATA=0`，直接输出寄存后的 `response_value_o`；分支目标 `taken_target`/`pc_plus_4` 选择后移至寄存器之后。
- **ROB / PRF / Rename 路径**：仍由 `rv32_direct_completion_network` 输出的 `BE_WIDTH=4` 路 `completion_*` 与 `writeback_*` 驱动，保持 4 写端口 PRF（`REGISTERED_WRITE=1` + 并行 1-hot 读旁路）与 4 路 ROB 完成端口面积不变。

### 3.2 其余关键路径与面积协同改造

| 模块 | 主要改动 | 作用 |
| --- | --- | --- |
| `rv32_integer_reservation_station` | 分库发射 `BANKED_ISSUE=1`、并行 1-hot 广播捕获、直连 7 路/5 路同拍唤醒 | 缩短选择与旁路深度并降低面积 |
| `rv32_memory_reservation_station` | `LOAD_RS=4`（`PARALLEL_ADDR_ADD=1`）、`STORE_RS=4`（`PARALLEL_ADDR_ADD=0`）、直连唤醒 | 保持地址加与选择并行，显著节省面积并提升 IPC |
| `rv32_mdu_reservation_stations` | `SAME_CYCLE_WAKEUP=0` | 解除乘除法保留站同拍唤醒关键路径 |
| `rv32_reorder_buffer` | `USE_DEDICATED_CONTROL_TAG=1`（控制流完成直连 `alu_response_rob_tag`）、4×8-bit 平衡不等比较 | 切断完成仲裁到分支重定向的串行链 |
| `rv32_fetch_pipeline` / `rv32_l1_instruction_cache` | `REDIRECT_GATES_FETCH_VALID=0` + `dispatch_suppress_i`；`icache` `FLUSH_GATES_RESPONSE=0` | 切断 ROB 重定向经 I-Cache 到 BTB/BHT 的长组合回路 |
| `rv32_decode_rename_dispatch` / `rv32_rename_unit` | `PRECHECKED_READY=1`；空闲表容量 `FLB=32` | 缩短译码/重命名就绪路径并降低寄存器开销 |
| `rv32_load_store_queue` | 64 项 LVB 直接多路查找、2 的幂掩码 `address_fault()`、并行 `slot_response_value[0..3]`、载荷寄存器去耦 | 缩短 `dcache -> LSQ -> load_rs` 关键路径，同时维持 64 项 LVB 命中率 |
| `rv32_l1_data_cache` | 128-bit 写粒度数据组织与写回路径整理 | 降低 D-Cache 组合逻辑与 SRAM 外围开销 |
| `rv32i_alu` / `rv32_memory_reservation_station` | Kogge-Stone `fast_add32` | 压低 32-bit 加法器逻辑级数 |

## 4. 同源验收结果

全部指标均基于同一份最终 RTL 实测：

### 4.1 官方综合与静态时序（`third_party/cpu2026/scripts/synth.py --mode opt`）

| 指标 | 实测值 | 满分门槛 | 裕量 |
| --- | ---: | ---: | ---: |
| 总面积（Total Area） | **33,998.922 µm²** | ≤ 36,000 µm² | **-2,001.078 µm²** |
| 组合面积 / 时序面积 / SRAM | 20,125.051 / 7,150.032 / 6,723.839 µm² | — | — |
| 估算最高频率（OpenSTA Fmax） | **520.59 MHz** | ≥ 500.0 MHz（+4 分） | **+20.59 MHz** |
| 最小周期（Minimum Period） | **1.9209 ns** | ≤ 2.000 ns | **-0.0791 ns** |
| 最差建立裕量（Worst Setup Slack） | **+0.0794 ns** | ≥ 0.000 ns | **0 条违例路径** |

### 4.2 性能测试（`--latency 10`）

| 基准程序 | 动态指令数 | 周期数 | IPC |
| --- | ---: | ---: | ---: |
| `perf_median` | 6,961 | 7,215 | 0.964796 |
| `perf_multiply` | 21,722 | 17,179 | 1.264451 |
| `perf_qsort` | 139,900 | 144,464 | 0.968407 |
| `perf_rsort` | 195,719 | 130,434 | 1.500521 |
| `perf_towers` | 5,278 | 5,818 | 0.907185 |
| `perf_vvadd` | 4,524 | 3,695 | 1.224357 |
| **6 程序几何平均（GEOMEAN IPC）** | — | — | **1.119542**（门槛 ≥ 1.0985，**+1.92%**） |

### 4.3 正确性与回归验证

- **官方 25 项程序**：25/25 PASS（24 项常规程序全部通过；`correctness_pi` 在 `--max-cycles 200000000` 下 PASS，`cycles=20003100 result=112 expected=112`）。
- **OJ 标准输入协议**：`CPU2026-OJ 1` 管道输入 `./code` 通过（`5050` / `CPU2026 cycles=339`）。
- **静态检查与单元测试**：`make lint`（0 警告）、`make unit` 与 `make optimization-unit`（含 45 组配置 / 21,000 次选择器测试及 LVB/alias/width/core 全量单元与集成测试）全部通过。
