# IPC 1.12 / 面积 36000 / 频率 400–500 MHz 验收简报

当前独立工作树中的同一版本已通过本地完整验收，三项指标均达标。用户解除截止时间后，重新运行了正式 PPA、完整 unit/lint/HUM 和参数矩阵；没有把先前中断的实验改写为成功。

| 指标 | 原基线 `505ebdf` | 当前版本 | 相对基线 | 目标 |
|---|---:|---:|---:|---:|
| 六项官方 perf IPC 几何平均 | 1.098538 | **1.123357** | +2.26% | ≥1.12 |
| 面积 µm² | 35954.24 | **35744.74** | −0.58% | ≤36000 |
| 估算 Fmax MHz | 340.77 | **401.41** | +17.80% | 400–500 |

面积余量为 255.26 µm²；IPC 高于门槛 0.003357。频率超过 400 MHz 约 1.41 MHz，对应周期余量约 8.79 ps。它是官方综合/STA 流程下的估算，使用理想时钟、未计布线寄生，不能当作布局布线或芯片实测结果。2 ns 分析目标下 setup slack 为 −0.491093 ns，说明尚未达到 500 MHz；估算最小周期为 2.491211 ns。

## 源码与测量口径

- 开发分支：`codex/ipc112-f400-20261022`，原基线 `505ebdf0f41a0a7a6d1bc3f6375b910ed1ce3dd4`。2026-10-22 用户授权将本验收版本本地提交并合入 `main`，后续 500 MHz 优化另开分支；不推送远程。
- 工作树：`/Users/zhaoruicheng/.codex/worktrees/ipc112-f400/VerilogCPU`。
- 配置：FE4 / BE4 / PRF56 / ROB32 / LSQ8 / recovery7；64 项 LVB、64 项 SRAM Fetch line buffer；Icache 1 KiB、64 sets、1 way；Dcache 16 KiB、512 sets、2 ways、4 MSHR、每个 2 waiters；Store hints 8、Store directory 0、prefetch distance 4。其他选项见归档的 `student_top.v`。
- 流程保持官方 Yosys 0.63 / OpenSTA 3.1.0 / ASAP7 RVT TT / FakeRAM，`opt`、2 ns、`INVx1_ASAP7_75t_R` 驱动、5 fF 负载；未调整评分约束或测试输入。
- 冻结快照 SHA256：`5bb9eab13a68a7be1b4ccace0eb25560c42854b0752100946a1014112e857961`。127 项依赖、25 项源码和 17 项官方框架文件已核对；当前 RTL 与冻结源码逐文件一致。

## 采用的改动

1. Icache 将实际整行写入的 128 位数据 SRAM 改为整行写粒度，消除不需要的逐字节写掩码结构。
2. Fetch 容量判断只使用已登记的队列占用，去掉同拍 dequeue credit 的组合依赖；payload 由首次有效写入初始化，继续复位队列控制状态。没有采用空队列返回旁路。
3. 发射仲裁和 LSQ 支持在后端宽度允许时同时接收 Load、Store 地址，仍受总发射宽度和各自有效身份约束。
4. Dcache 成功 refill 仅在有效 S1 与 refill bank 冲突时 replay；不同 bank 保留同步读。最后 waiter 的错误返回无条件 replay，覆盖停留 S1 和同拍新进入 S1 两种情况。
5. LVB 填充使用局部条件，利用后续 Store 失效和提交写入的优先级保证可见数据一致，缩短填充控制依赖。
6. 默认 PRF 从 59 缩至 56，换取面积余量；完整程序和参数化验证已重新执行。

组件结构与接线说明已更新到 [Fetch](fetch.md)、[Icache](icache.md)、[issue](issue.md)、[LSQ](lsq.md) 和 [Dcache MSHR](dcache-mshr.md)。错误返回的两个反例和修复见 [错误 replay 回归](cache-error-replay-screen-20261022.md)。

## 验收结果

| 范围 | 结果 |
|---|---|
| `make unit lint hum-unit` | 正常退出 0，源码未变，全部通过 |
| 默认配置官方程序 | 25/25 通过，六项 perf 与独立 screen 周期一致 |
| 参数矩阵 | 81 种 FE/BE/PRF/ROB 组合；381/381 检查通过 |
| 矩阵功能回归 | 9 个代表配置 × 27 程序 = 243 次通过，包含全部官方程序与 2 个 smoke |
| 选定配置提交轨迹 | ordered/tagged 两种存储测试模型 × 3 seeds = 6 次通过 |
| Fetch reset | 6 个正向配置通过，5 个错误变异被拒绝 |
| Cache error replay | 48 个正例通过，48 个错误变异被拒绝 |
| 其他定向验证 | memory、17 deep、34 handoff、64 Store confirm、299 tier3 检查通过 |
| 证据工具对照 | 12 项最终审计身份测试、10 项打包验证测试通过 |
| 最终同源审计 | `completed=true`、`passed=true`、`qualification_complete=true` |

选定配置的 6 次提交轨迹覆盖核心宽度、容量、恢复、LVB 和 Fetch 参数；它们不单独证明所有 `student_top` 存储选项。完整顶层程序和缓存协议验证由其他门禁覆盖。本次结论是本地 RTL 与官方综合/STA 验收，未提交 OJ，也没有物理实现验收。

| 官方 perf | 动态指令 | 周期 | IPC |
|---|---:|---:|---:|
| median | 6961 | 7283 | 0.955787 |
| multiply | 21722 | 17168 | 1.265261 |
| qsort | 139900 | 144327 | 0.969327 |
| rsort | 195719 | 129205 | 1.514794 |
| towers | 5278 | 5710 | 0.924343 |
| vvadd | 4524 | 3695 | 1.224357 |

## 当前热点与后续空间

最差映射路径为 `dcache.r_id[0] → core.lsq.write_requested[5]`，包含 62 个组合弧；其他接近路径到 Fetch 本地响应 PC。原 Icache SRAM 地址端点与中间候选的 LVB 数据端点已退出最慢前五。结构追踪显示 Cache response slot 选择、Load 返回旁路、完成仲裁、ROB redirect 到后端/Fetch 控制之间存在长依赖。结构依赖链不等于实际可激活的 STA 路径，后续拆分必须同时评估旁路延迟、IPC 和 replay 正确性。

面积组成是组合逻辑 21362.66、顺序逻辑 7486.25、SRAM 6895.83 µm²。相对基线，组合减少 162.26、顺序减少 47.24 µm²，SRAM 基本不变。多项 RTL 改动伴随 ABC 全局映射，不能把全部改善单独归因于某一项。

本次保留已经完成全部门禁的版本。Dcache 整行写粒度和更小 PRF 的隔离筛选没有合入：前者尚无同配置正式 PPA，PRF55 的 IPC 仅为 1.120804，PRF54 已低于目标，不宜替代当前验收版本。

## 证据与复查

- [最终审计](../experiments/ipc112_20261022/evidence/final-qualification/final-audit.json)、[完整验收归档清单](../experiments/ipc112_20261022/evidence/final-qualification/manifest.json)。矩阵原始日志压缩归档，清单记录每个成员的原路径和 SHA256。
- [源码与正式 PPA 归档](../experiments/ipc112_20261022/evidence/resumed-qualified-candidate/manifest.json)、[源码包](../experiments/ipc112_20261022/evidence/resumed-qualified-candidate/source.tar.gz)、[相对基线源码补丁](../experiments/ipc112_20261022/evidence/resumed-qualified-candidate/source.patch)、[PPA 报告](../experiments/ipc112_20261022/evidence/resumed-qualified-candidate/ppa/report.json)。该包的 `full_goal_qualified=false` 表示打包器只审核测量；完整验收状态在独立的最终审计中。
- [独立时序/面积复核](../experiments/ipc112_20261022/evidence/final-qualification/independent-review/review.md)。
- 原始完整运行目录：`/private/tmp/verilogcpu-ipc112-20261022/resume-final-error-prf56`；大体积中间网表保留原地，归档记录其哈希。
- [先前截止收尾记录](performance-progress-20261022.md) 保留为历史；其中“未完成/暂停”描述仅对应当时状态，本报告为续跑后的结果。旧失败和中断证据未删除。

可使用 `experiments/ipc112_20261022/measure.py` 在新输出目录重建冻结实验；最终审计入口是 `experiments/ipc112_20261022/audit_final.py`。重跑应使用新目录，保留已有证据，且完整验证必须对应同一份源码。
