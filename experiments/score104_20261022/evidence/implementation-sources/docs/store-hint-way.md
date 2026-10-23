# Store 提示的 way 身份

`rv32_l1_data_cache` 在 `STORE_DIRECTORY_ENTRIES=0` 时使用有限条目的环形提示表。提示只证明某条缓存行仍然驻留，不存放 Store 数据。2026-10-22 的修改保持提示容量、插入条件、环形替换顺序及请求时序，只让同 set 的另一 way 在替换时继续保有证明。

## 内部结构与接线

每项保留原有 `hint_valid`、完整 28 位 `hint_line`，新增 `WAY_WIDTH` 位 `hint_way`。S2 命中插入记录 `s2_way`，成功 refill 插入记录 `miss_way`；复位清除有效位，way 数据由有效位遮罩，无需增加复位网络。8 项、2 ways 配置新增 8 位逻辑状态，实际面积与时序需要同源 PPA 另行确认。

`miss_allocate` 根据 S2 选中的 victim，仅清除 `hint_line` 的 set 等于 `s2_set` 且 `hint_way` 等于 `s2_way` 的条目。请求查询仍只比较完整行地址，无新增 pipeline 周期。原有重复行命中不插入、refill 强制插入与 `hint_next` 轮转规则不变。若不同 set 的 refill 与 miss allocation 同拍出现，原有顺序保证当前插入槽写入成功 refill，其余槽完成 victim 撤销。

`STORE_HINTS=0` 独立生成常零证明，避免零容量数组；1 项和 1 way 使用同一逻辑，综合可消除常量 way。`STORE_DIRECTORY_ENTRIES>0` 仍使用原有每 way 目录，仅把组合查询输出接到统一的 `hint_match` 连线。

## 不可撤销 Store 的保证

证明成立仍同时要求请求可接受、普通对齐 RAM 写、完整行命中以及不存在同 set 不同行的旧 S0/S1/S2 请求。MSHR 对同 set 不同行的 admission 排他也保留。该改动仅延长未被替换 way 的有效提示，不放宽请求所有权、旧请求冲突、回放或错误处理条件。

替换分配就撤销 victim 提示；refill 或 dirty writeback 失败不会创建新提示。即使失败后旧 victim 仍物理驻留，被撤销提示也只能导致保守等待。成功命中可重新建立该提示。多个 MSHR 的 way 来自当前 delivery slot，错误后的 S1 replay 条件保持原样。

## 验证

运行 `make store-hint-way-unit`。新增定向测试使用独立内存与字节级参考数据，检查外部 grant、response identity、数据、错误及背压保持；只读内部信号用于确认旧请求冲突、多 MSHR 与同拍更新覆盖。

- 24 组：ways 1/2，hints 0/1/8，单 MSHR 阻塞/非阻塞、2/4 MSHR 非阻塞。
- 另外 2 组同拍定向场景：2 ways、8 hints，分别使用 2/4 MSHR；每组必须实际发生一次 `m_allocate && refill_install`，且 `hint_next` 指向有效的 victim 提示槽。
- 覆盖所有 way 的 refill 证明、成功替换只撤销 victim、非零 way 的 hit 建表、refill/writeback 失败、旧请求冲突、同时在途的不同 set miss、字节写、背压、非法地址及复位。
- 每组 strict Verilator lint；沿用仓库针对 FakeRAM 的 `TIMESCALEMOD`/`BLKSEQ` 选项，未关闭额外告警。RTL 另用 `iverilog -g2005` 解析。
- 6 个故障负例必须被拒绝：撤销整 set、不撤销 victim、错误 hit way、错误 refill way、删除旧请求冲突条件、将同拍撤销改为高于插入的优先级。错误 hit way 使用失败 refill 后的探测，避免单项提示被成功 refill 覆盖而掩盖故障。

同拍场景只通过请求接口和延迟尚未拉高 valid 的内存响应构造，不使用 `force`，不写 DUT 内部状态。先用 8 次合法 refill 将 victim 放入提示槽 0，将同 set 的另一 way 放入槽 2，并使 `hint_next` 回到 0。随后暂缓 set 7 的读响应，让 set 0 的新替换请求正常进入 S2，再释放读响应，使 refill 插入和 miss 撤销在同一上升沿命中槽 0。后续替换的 refill 写槽 1，因此不会覆盖另一 way 的槽 2。完成后外部探针必须分别得到新 refill 有证明、旧 victim 无证明、另一 way 仍有证明；两条获证明的 Store 还检查字节写及读回。内部覆盖计数必须恰为 1，防止刺激没有触达而误报通过。

反向优先级负例只在输出目录生成变异 RTL，交换 legacy hint 的撤销块和插入块顺序。同样必须先触达同槽重叠，再由新 refill 的外部证明缺失拒绝，不能仅凭任意仿真失败算通过。可用 `python3 tools/test_store_hint_way.py --overlap-only --out /private/tmp/store-hint-overlap-new` 单独运行这 2 个正例和 1 个负例；输出目录须不存在，默认入口仍保留原有 24 组检查。

初次隔离验证还通过 `make dcache-unit dcache-lint`、`tools/test_deep_cpu.py` 的 17 组及 `tools/test_cache_error_replay.py` 的 48 正例/48 被拒绝负例。定向驱动每个构建、仿真、lint 都有 30 秒 timeout，顶层目标 300 秒；JSON 保存源哈希、命令、退出码和日志哈希。

测试开发的失败记录独立保留：一次为零容量分支暴露两个未使用元数据信号，使用局部 `unused_hint_updates` 连接后保留严格 lint；一次为错误 hit-way 负例灵敏度不足，补充失败 refill 探测。两次均不作为通过记录。

这些检查证明当前测试覆盖下的协议行为，不等于 IPC、面积或频率资格结论；最终结论以与其他阶段合并后的冻结源及正式测量为准。
