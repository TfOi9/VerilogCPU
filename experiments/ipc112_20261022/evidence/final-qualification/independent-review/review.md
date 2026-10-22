# Current frozen candidate independent PPA review

Source: `/private/tmp/verilogcpu-ipc112-20261022/resume-final-error-prf56/source`.
Worktree: `/Users/zhaoruicheng/.codex/worktrees/ipc112-f400/VerilogCPU`.
Baseline revision: `505ebdf0f41a0a7a6d1bc3f6375b910ed1ce3dd4`.

## Result and qualification

The same frozen source meets area <= 36000, IPC >= 1.12, and the lower end of the 400-500 MHz objective under the unmodified official estimation flow:

| Metric | Measured | Margin |
|---|---:|---:|
| Area | 35744.73804096239 um2 | 255.26195903761 um2 below 36000 |
| Six-program geometric mean IPC | 1.1233569492301796 | 0.0033569492301796 above 1.12 |
| Estimated Fmax | 401.4112112896903 MHz | 1.4112112896903 MHz above 400 |
| Minimum period | 2.4912109375 ns | 8.7890625 ps below 2.5 ns |

The timing estimate uses ideal clock and no interconnect parasitics. The 0.3528% frequency margin above 400 MHz is small. The report's -0.491093 ns slack is against its 2.0 ns / 500 MHz analysis target, and does not contradict its passing 400 MHz estimated minimum period. Reaching 500 MHz would require another 491.2109375 ps reduction. Full unit and parameter-matrix runs remain under the parent task's ownership and are not qualified by this review.

## Provenance

- PPA command exited normally with code 0 after 1015.882 seconds. `ppa-results.json` is completed=true/passed=true and embeds exactly the final `ppa/opt/report.json`.
- Snapshot SHA256: `5bb9eab13a68a7be1b4ccace0eb25560c42854b0752100946a1014112e857961`.
- Report SHA256: `0465e66c27046da96c4a12a3ffff5a8462b2507ab34f1dcbc5508c9c7c50ff93`.
- All 127 snapshot file hashes still match. All 25 source files match the current worktree byte for byte. All 17 framework files match both their upstream manifest and the local official repository. All 31 screen/suite raw-log hashes match.
- PPA report source and library hashes all match. Timing and ABC constraints match both the original baseline and IC128 comparison. Tool versions match the original baseline: Yosys 0.63 and OpenSTA 3.1.0.
- Six performance cases and the 25-program suite are completed and passing with the same snapshot SHA256. Recomputing geometric mean from individual instruction and cycle counts gives exactly 1.1233569492301796.
- Analysis receipts: `provenance.json`, `analysis.json`, and `baseline-comparison.json` in this directory.

## Actual critical endpoints

The common launch register is `dcache.r_id[0]`, mapped as `_595605_/QN` and pre-ABC `$auto$ff.cc:337:slice$420228`. Its RTL declaration is `rtl/rv32_l1_data_cache.v:136`; it feeds `lsq.response_slot` (`rtl/rv32_load_store_queue.v:166`).

| Rank | STA endpoint | Exact RTL register | Mapped combinational arcs |
|---|---|---|---:|
| 1 | `_594093_/D` | `core.lsq.write_requested[5]` | 62 |
| 2 | `_595901_/D` | `core.fetch_pipeline.local_response_pc_reg[4]` | 63 |
| 3 | `_595919_/D` | `core.fetch_pipeline.local_response_pc_reg[22]` | 63 |
| 4 | `_594092_/D` | `core.lsq.write_requested[4]` | 62 |
| 5 | `_595899_/D` | `core.fetch_pipeline.local_response_pc_reg[2]` | 63 |

The original Icache SRAM address endpoint and the intermediate IC128 candidate's LVB data endpoint are absent from these top five. On the worst path, the largest mapped cell arc is NOR4xp25 `_338810_/Y` at 78.0 ps; maximum reported load is 8.5696 fF at BUFx2 `_332888_/Y` (fanout 10), far below the original 85 fF SRAM address load.

Structural pre-ABC tracing exposes response-slot selection -> Load response bypass (`LSQ:575-577`) -> completion arbitration -> ROB completion / redirect (`ROB:458-475`) -> allocation or local-fetch request control. LSQ `write_requested` updates are at 1264-1285 and 1360-1387; local-response PC update is at `fetch:518-525`. The reconstructed structural longest cones are 283 and 221 primitive levels respectively. These are dependency traces, not the actual mapped STA route or proofs that the longest structural path is sensitizable. The authoritative mapped paths have 62/63 arcs above.

## Area attribution

Final area = 21362.659739962404 combinational + 7486.2468 sequential + 6895.831500999985 SRAM um2. Final mapped DFF count is 25673. The pre-ABC snapshot has 25723 DFFs; cleanup after ABC removes a further 50, so the final count supersedes the earlier preparatory estimate.

| Comparison | Total delta | Combinational delta | Sequential delta | SRAM delta |
|---|---:|---:|---:|---:|
| Original 100-point baseline | -209.500023 | -162.260820 | -47.239200 | -0.000003 rounding |
| IC128-only candidate | -446.337540 | -398.806740 | -47.530800 | 0 |

Relative to IC128, mapped buffer area falls by 218.087640, inverter area by 8.048160, DFF area by 47.530800, and other combinational area by 172.670940 um2. These are exact cell-class differences; several source changes and global ABC remapping contribute, so the delta cannot be assigned causally to one RTL optimization without an ablation.

## Correctness scope

No additional blocking RTL defect was found in this review. The current replay guard at `rtl/rv32_l1_data_cache.v:1160-1162` unconditionally replays the final error delivery, covering both held S1 and S0-to-S1 promotion. The preserved dedicated regression has 48 passing positive cases and 48 rejected negative controls. No RTL, official script, or parent worktree edits and no additional ABC/PPA runs were performed by this review.
