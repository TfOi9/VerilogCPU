# D-cache 整行 SRAM 写粒度候选

候选只改 `rv32_l1_data_cache.v` 中两个数据阵列的写粒度和掩码，共四处：`WRITE_GRANULARITY(8)` 改为 `128`，动态的 `16'hffff/0` 掩码改为 `1'b1`。其余 RTL 与 `resume-final-error-prf56/source` 一致。未改根工作树，未运行 PPA。

## 等价性依据

- Store hit 写入的是 `store_line = merge_word(s2_line, word_index, write_data, byte_enable)`。`merge_word` 先复制原 128 位整行，再按四位 byte enable 更新选定 word 中的字节。
- refill 写入的是 `refill_result`：普通 Load 使用完整 128 位返回行；Store miss 或合并 Store waiter 使用相同的 `merge_word` 在完整行上修改。
- banked 路径 `we = write_store || write_refill`，原掩码在 `we=1` 时恒为 `16'hffff`。single-array 路径 `we = data_ram_write[way]`，原掩码也在 `we=1` 时恒为 `16'hffff`。两者均无独立的局部 SRAM 字节写入。
- 因而对合法的二值控制轨迹，SRAM 状态转移相同：写周期全部 128 位赋为同一 `wdata`；读周期返回同一地址的整行；禁用周期不改存储。写周期和禁用周期的读输出继续保持未定义。读延迟仍为一周期，reset、转发、bank 选择、错误处理和 replay 控制没有改动。

这是基于当前四处连线和官方 RAM 语义的局部等价性论证；没有将有限仿真称为全 CPU 形式证明。

## 已完成验证

- `focused-results.json`：cache/LSQ integration 与 cache 参数测试通过；Verilog-2005 编译通过。
- `mshr-bank/results.json`：120 个正常用例通过，3 个错误变体被拒绝。
- `error-replay/results.json`：48 个 held/new S1 错误恢复用例通过，48 个错误变体被拒绝，包含 2/4/8 sets、1/2 ways、2/4 MSHRs。
- victim-buffer lifetime：12 个正常用例通过，12 个错误变体被拒绝。
- `tier3-paths/results.json`：296 个正常用例通过，3 个错误变体被拒绝。
- `equivalence-final/results.json`：77 个配置逐周期比较原版和候选的全部 21 个输出端口，完全一致。包括单阵列、banked、512-set 配置、部分字节 Store、dirty victim、backpressure 和 held/new S1 error replay。

额外等价仿真的前三次失败日志保留在 `equivalence*` 目录：原测试的 backing memory 只有 256 words，scoreboard 使用 `address[9:2]`，不能直接扩展到 512 sets；临时大内存 fixture 将两者一起扩到 8192 words。另一个测试显式要求四个不同 set 同时 miss，因此不能用于 MSHR=4、SETS=2；该组合由已有错误恢复测试覆盖，未纳入四并发场景。上述失败均未出现原版与候选输出差异。维护源码和原测试没有为此修改。

## 官方 SRAM 模型中的取舍

默认配置为 2 ways、512 sets、每 way 4 banks，所以数据部分有 8 个深度 128、宽度 128 的 SRAM。

| 模型量 | byte lane | whole line |
|---|---:|---:|
| 数据容量 bit | 131072 | 131072 |
| 数据 macro 数 | 128 | 8 |
| 每 bank 每地址位输入电容 fF | 80 | 5 |
| 数据部分总 clock 输入电容 pF | 3.2 | 0.2 |
| macro clock-to-Q ps | 83.347616 | 232.538096 |
| 数据 SRAM 估算面积 µm² | 5503.765760 | 5503.765712 |

面积仅有模型逐 macro 四舍五入产生的 0.000048 µm² 差异。这个改动本身不节省 SRAM bit 面积；潜在好处是共享地址/使能的负载和相关 buffer，代价是 SRAM clock-to-Q 增加 149.190480 ps。整片面积和 Fmax 必须等待同一候选的正式综合，不能由这些局部数字推算为已改善。

`macro-model.json` 记录模型源与哈希，已核对与当前冻结 framework 一致。候选 cache SHA256 为 `74e997b344283cf3f95e7c5c4d66fa1d99f9f7994e92faa6f8a4aa6c8b6ddc04`。
