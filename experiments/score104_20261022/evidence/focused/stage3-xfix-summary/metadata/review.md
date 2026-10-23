# Fetch payload 四态修复复核

Stage3 原实现允许未知 reset/redirect 时 PC 提前前进，但 valid 与行数据沿用旧值。在真实 Fetch 差分测试中，两者分别重现 `refPC=0`、`dutPC=0x10`、`refV=dutV=1`。负对照保存在 final-x 下。

最小修复保持原同步 if(reset) 清零，再用两个单比特 case 明确规定 reset、redirect 为已知 0/1 时允许预捕获，其余情况保持 PC。已知 redirect=1 仍可写入随后被 valid 撤销的 payload。没有 synthesis pragma，也未修改 valid、队列、SRAM 地址或使能。

最终版本完成 FE=1/2/4 与 SRAM=0/1 六组真实模块对 0d429af 差分，逐一覆盖 reset、redirect、flush、fault、request blocked、path mismatch、外部 error 和 valid 的 0/1/X/Z，并比较后续三拍。已知 redirect 的无效 payload 提前捕获也有断言。另有两个弱化修复负对照，分别被 reset=X、redirect=X 场景拒绝。

Yosys 对源码精确提取的 PC 捕获块执行 proc; opt 后，修复前后 cell/type/parameter/connection 完全一致，均为一个 32-bit $sdffe，EN 为 local_payload_accept，SRST 为 reset_i，redirect 没有消费者。该证据仅是捕获块结构证明，不是全芯片 PPA。

原有 payload focused 测试在最终 RTL 上完成 6 正例和 4 负对照；测试驱动仅调整两个源码变异位置，使其匹配新的独立 if。最终验收文件为 final-x/results.json 与 final-capture/results.json；同级早期探索文件不是最终验收。

其他简化条件：count=0 时 response_matches_head=0，因此不发生 fill；count=1 分支要求 local valid=1，因此仍不发生 fill。两种条件都保证 request-count capacity。flush/fault/blocked 的未知值仍在 payload 条件中阻止捕获；path mismatch 的未知值不应额外阻止原本就可发生的 local request，差分测试覆盖了这一点。
