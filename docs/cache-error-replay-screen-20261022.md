# 多 MSHR 错误返回后的 S1 元数据刷新

banked replay 优化最初仅在成功 refill 安装且发生 bank 冲突时重读 S1。独立错误注入发现遗漏：dirty victim 的 writeback 已成功并清除 line_dirty，但 refill 随后失败；提前进入 S1 的年轻请求仍可能保留旧的 dirty 快照。若直接释放 set 锁，它会再次写回已经 clean 的 victim；第二次写回故障甚至会错误地让年轻 Load 报错。

最终修复在最后一个 waiter 交付时，针对任何 delivery error 无条件 replay。错误完成不执行 refill，仍允许 S0 同拍进入原本为空的 S1；若以旧 `s1_valid` 门控，则新 S1 可能抓取同拍 WB 清零之前的 dirty 位。第二个纯外部握手反例已复现这一遗漏。正常成功 refill 会阻止 S0 进入 S1，仍只需对已有有效 S1 的 bank 冲突执行 replay。replay 更新 valid/dirty 快照和同步阵列读取后，再允许请求推进。

`tb/rv32_cache_error_replay_tb.v` 检查停在 S1 的请求；`tb/rv32_cache_error_new_s1_tb.v` 检查 read 先报错、WB 随后成功时，同 line 重试从 S0 进入空 S1 的请求。均检查第二个 miss 不重复 WB，且错误仅归属于第一个请求。MSHR=2/4、WAYS=1/2、SETS=2/4/8、可选第二次 WB 注错、两种场景共 48 个正向配置。`tools/test_cache_error_replay.py` 同时生成遗漏 error replay 和以旧 S1 valid 门控的两类变异，要求全部 48 个负控因重复 WB 或错误归属被拒绝。

旧失败目录与旧 PPA 源均保留；本修复在新的独立目录执行。修复后的同一快照已完成完整验收，正式面积/频率结果见 [性能验收简报](performance-qualification-20261022.md)。
