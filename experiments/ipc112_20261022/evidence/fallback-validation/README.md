# Fetch bypass + conservative credit + Icache full-line fallback

本目录是隔离审计和补充测试产物。未修改原始冻结快照、主工作区、正在验收的 Makefile/tb/tools 或 SORA；没有合并代码。

## 已核验结论

- 原冻结快照：`/private/tmp/verilogcpu-ipc112-20261022/fetch-bypass-credit-line128`。
- 六 perf IPC geomean **1.1291125883904665**，25 个官方程序通过；screen/suite 使用同一 simulator SHA。
- 正常完成的官方 ASAP7/Yosys/OpenSTA PPA：总面积 **35770.74876096158 µm²**，Fmax **285.63458856345886 MHz**。
- IPC 与面积满足后备要求；频率未达 400 MHz。`qualification_complete=false`，不得称三个目标全部达标。
- snapshot 的 127 项依赖、各阶段 snapshot SHA、实际 PASS/cycles/result/expected、IPC numerator/denominator、所有相关退出码/日志哈希、PPA 输入集合/库哈希、同 2 ns 与 ABC 驱动/负载约束均已核验。
- 相对 `505ebdf` 只有 `rv32_fetch_pipeline.v` 与 `rv32_l1_instruction_cache.v` 改变；LSQ/LVB、core 及其余 RTL 字节一致，不包含本轮新 banked-LVB 改动。此事实不扩展为对基线任何潜在未知问题的保证。

## 此次补充验证

直接复制原冻结 RTL/verilog 后运行，复制件哈希逐文件与原快照匹配：

- Fetch 57 项通过：9 FE/BE 功能、9 严格 Verilog-2005 lint、18 SRAM 参数组合、真实 Icache 集成、2 协议负对照、18 旁路参数组合。
- 6 条退休轨迹通过：ordered/tagged 两种 test memory model，各 3 seeds；FE4/BE4、PRF59、ROB32、RECOVERY7、LVB64、FB64 SRAM1。两种 TB 只匹配所列参数，不能声称所有 student_top 内存选项均相同。
- Fetch 每步限时 45 秒；退休 build 每步限时 600 秒、每条 trace 30 秒，整个退休命令外层另限时 180 秒。所有步骤正常退出。
- 第一次退休启动因隔离副本漏复制 `generate_mdu_rs_vectors.py` 依赖而失败；保存于 `retirement-missing-dependency`。补全测试依赖后在全新 `retirement` 目录重跑成功，未修改任何 RTL。

## 交付与复核

- `evidence-audit.json`：紧凑总清单及所有证据 SHA256，`passed=true` 仅指此审计通过。
- `audit_existing.py`：仅核验既有证据/源文件，重写本目录清单及补丁；不执行仿真或综合。
- `baseline-relative.patch`：只含两项相对 505ebdf 的 RTL 修改。
- `source/qa/results.json`、`retirement/results.json`：新增测试结果及逐项 raw logs/command/exit receipts。
- `qa-source-manifest.json`：冻结测试源、生成器和辅助脚本哈希。

紧凑归档应保留上述文件、31 个官方程序 PASS logs/exit/command、build/PPA receipt、PPA report/area/timing/stat/constraints，以及新增 QA/retirement 文本日志和参考 vectors。官方 generated object trees、elaborated/design JSON、mapped.v 和大 synth log 可继续在原 tmp raw-artifact 目录保留，以 manifest 哈希索引；不应放入 Git，也不应在截止前清理原证据。
