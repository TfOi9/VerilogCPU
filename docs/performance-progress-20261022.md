# 2026-10-22 性能优化收尾简报

> 历史记录：用户随后解除截止并授权继续优化。续跑后的同源完整验收已通过，最新结果见 [性能验收简报](performance-qualification-20261022.md)；下文保留截止收尾时的原始状态。

本轮保留了同一源码快照实测满足 IPC ≥ 1.12、面积 ≤ 36000 µm² 的回退版本；400–500 MHz 目标尚未完成。所有修改留在独立分支 `codex/ipc112-f400-20261022`，按要求用 `git add` 暂存供审阅，不合并 main，不推送，不提交。

| 版本 | 六 perf IPC 几何平均 | 面积 µm² | 估计 Fmax MHz | 状态 |
|---|---:|---:|---:|---|
| 原 main `505ebdf` | 1.098538 | 35954.24 | 340.77 | 原已验收基线 |
| IPC/面积回退版 | **1.129113** | **35770.75** | 285.63 | IPC、面积达标；频率未达标 |
| 当前频率候选 | **1.123357** | 未完成 | 未完成 | 正确性筛选通过，PPA 中断，未完成验收 |

各行 IPC、面积、频率只对应本行自己的源码。PPA 使用官方 Yosys 0.63 / OpenSTA / ASAP7 RVT TT / FakeRAM、opt、2 ns、INVx1 驱动、5 fF 负载；频率是综合/STA 估计，不是布局布线或实测芯片频率。

## 已保留的 IPC/面积版本

回退版只改变 Fetch 空队列返回旁路、保守容量判断，以及 Icache 128 位整行写粒度；PRF59 和其他结构沿用基线。它不包含本轮 banked replay 或 LVB guard 改动。

- 同快照 25 个官方程序、六项 perf、正式 PPA 均正常完成；127 项快照依赖和原始 PASS/周期/退出码/源码及库哈希已复核。
- 补充 57 项 Fetch QA、6 组核心提交轨迹检查通过。提交轨迹覆盖选定宽度、容量、恢复及前端参数的两种测试存储模型，不代表全部 student_top 存储选项。
- 本版本没有完成新的全参数矩阵，不宣称完整新目标验收。
- [源码与原始证据清单](../experiments/ipc112_20261022/evidence/ipc-area-fallback/manifest.json)、[源码压缩包](../experiments/ipc112_20261022/evidence/ipc-area-fallback/source.tar.gz)、[相对 505ebdf 的源码补丁](../experiments/ipc112_20261022/evidence/ipc-area-fallback/source.patch)、[独立复核](../experiments/ipc112_20261022/evidence/fallback-validation/evidence-audit.json)。补丁仅供从基线另建的干净工作树应用，不能叠加到当前候选。

## 当前工作树与已完成验证

当前工作树保留频率方向候选：Icache 整行写、Fetch 保守容量及 payload 延迟初始化、Load/Store 双地址接收、按 bank 减少成功 refill replay、LVB 填充局部判断，以及 PRF56。它没有采用回退版的空 Fetch 队列旁路。

- 25 个官方程序全部通过，六项 perf 周期为 7283 / 17168 / 144327 / 129205 / 5710 / 3695，依次对应 median / multiply / qsort / rsort / towers / vvadd。
- 6 组核心提交轨迹通过；memory、17 deep、34 handoff、64 Store confirm、299 tier3 定向检查通过。
- 两个错误返回反例均已修复：已有 S1 停顿请求，以及错误完成同拍从 S0 新进入 S1 的请求。最终逻辑对最后 waiter 的错误返回无条件 replay，成功 refill 才按有效 S1 和 bank 冲突判断。维护测试覆盖 48 个正例、48 个定向错误变异，全部达到预期。
- 新 PPA 在 ABC 映射阶段停止；完整 unit/lint/HUM 验收也按截止要求中断，不能当作通过。未重新完成全参数矩阵。
- [当前快照](../experiments/ipc112_20261022/evidence/frequency-candidate/manifest.json)、[访存定向结果](../experiments/ipc112_20261022/evidence/final-focused-validation/results.json)、[错误路径回归](../experiments/ipc112_20261022/evidence/error-replay-validation/results.json)。

## 收尾与继续工作

本机时间的相邻读取从 18:18:55 跳至 22:15:18；原因未确认，因此未能保证在 18:30 前完成收尾。发现时间越过截止后立即停止剩余自有进程，记录在 [停止回执](../experiments/ipc112_20261022/evidence/stop/deadline-stop-20261022.json)。原始失败、中断实验均保留；没有覆盖冻结源码或将中断记录改为成功。

后续应从当前候选重新运行完整 PPA，再根据实际路径与面积选择下一步；使用新的实验输出目录，保留已有中断目录。最终仍需同一源码完成完整 unit/lint/HUM、参数矩阵、官方程序和 PPA，才能运行 `experiments/ipc112_20261022/audit_final.py` 并宣称全部目标达成。当前目标暂停，等待后续指示。
