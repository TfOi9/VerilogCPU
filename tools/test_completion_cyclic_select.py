#!/usr/bin/env python3
"""Count combinational comparisons separately from clocked completion cases."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time


ROOT = Path(__file__).resolve().parents[1]
RTL = ROOT / "rtl/rv32_completion_writeback_network.v"
TB = ROOT / "tb/rv32_completion_cyclic_select_tb.v"
REFERENCE = ROOT / "rtl/rv32_ranked_select.v"
SEQUENCE_TB = ROOT / "tb/rv32_completion_cyclic_sequence_tb.v"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "build/completion-cyclic-select")
    parser.add_argument("--temporal-only", action="store_true",
                        help="run the clocked narrow-source cases without repeating combinational checks")
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    paths = (RTL, TB, SEQUENCE_TB, REFERENCE, Path(__file__).resolve())
    hashes = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    results = {"completed": False, "passed": False, "source_sha256": hashes, "checks": [],
               "temporal_only": args.temporal_only,
               "scope": ("Clocked narrow-source cases only; combinational checks were not rerun"
                         if args.temporal_only else
                         "Combinational selection comparisons and clocked cases are counted separately"),
               "temporal_cases": []}

    def save():
        (out / "results.json").write_text(json.dumps(results, indent=2) + "\n")

    def run(name, command, limit=30, negative=False, expected_error=None):
        bounded = ["timeout", "-k", "5", str(limit), *map(str, command)]
        (out / (name + ".command.json")).write_text(json.dumps(bounded, indent=2) + "\n")
        started = time.monotonic()
        result = subprocess.run(bounded, cwd=ROOT, capture_output=True, text=True)
        log = result.stdout + result.stderr
        (out / (name + ".log")).write_text(log)
        errors = bool(re.search(r"(?m)^(ERROR|FAIL|%Error)\b", log))
        passed = (bool(re.search(r"(?m)^FAIL cyclic selection entries=\d+\b", log)) and result.returncode == 0) if negative else (
            result.returncode == 0 and not errors)
        if expected_error is not None:
            passed = result.returncode in (0, 1) and expected_error in log and "PASS rv32_completion_cyclic_sequence_tb" not in log
        if negative or expected_error is not None:
            passed = passed and not re.search(r"\btimeout\b", log, re.IGNORECASE)
        receipt = {"name": name, "exit_code": result.returncode,
                   "elapsed_s": time.monotonic() - started, "passed": passed,
                   "negative_control": negative or expected_error is not None,
                   "log_sha256": hashlib.sha256(log.encode()).hexdigest()}
        results["checks"].append(receipt)
        (out / (name + ".exit.json")).write_text(json.dumps(receipt, indent=2) + "\n")
        save()
        if not passed:
            raise RuntimeError("inspect " + str(out / (name + ".log")))
        return log

    def compile_case(name, entries, ports, rtl=RTL):
        binary = out / (name + ".vvp")
        run(name + "-build", ["iverilog", "-g2005", "-I", "rtl",
            "-s", "rv32_completion_cyclic_select_tb",
            "-P", "rv32_completion_cyclic_select_tb.ENTRIES=" + str(entries),
            "-P", "rv32_completion_cyclic_select_tb.PORTS=" + str(ports),
            "-P", "rv32_completion_cyclic_select_tb.SLOT_WIDTH=" + str(max(1, (entries-1).bit_length())),
            "-o", binary, REFERENCE, rtl, TB])
        return binary

    def run_clocked_cases():
        text = RTL.read_text()
        begin = text.index("    wire cyclic_enable =")
        end = text.index("    always @* begin\n        completion_valid_reg =", begin)
        old_selection = """    wire [(SOURCE_COUNT*TREE_SLOT_WIDTH)-1:0] reference_age;
    integer reference_start_index;
    integer reference_source_index;
    always @* begin
        reference_start_index = 0;
        for (reference_source_index = 0; reference_source_index < SOURCE_COUNT;
                reference_source_index = reference_source_index + 1)
            if (round_robin_start_reg[reference_source_index])
                reference_start_index = reference_source_index;
    end
    genvar reference_entry;
    generate
        for (reference_entry = 0; reference_entry < SOURCE_COUNT;
                reference_entry = reference_entry + 1) begin: reference_distance
            wire [31:0] full_age = reference_entry >= reference_start_index ?
                reference_entry-reference_start_index : reference_entry+SOURCE_COUNT-reference_start_index;
            assign reference_age[reference_entry*TREE_SLOT_WIDTH +: TREE_SLOT_WIDTH] =
                full_age[TREE_SLOT_WIDTH-1:0];
        end
    endgenerate
    rv32_ranked_select #(.ENTRIES(SOURCE_COUNT), .PORTS(BE_WIDTH),
        .SLOT_WIDTH(TREE_SLOT_WIDTH), .AGE_WIDTH(TREE_SLOT_WIDTH),
        .DATA_WIDTH(TREE_DATA_WIDTH)) reference_selector (
        .enable_i(!reset_i && !flush_i && !recover_i), .valid_i(tree_valid),
        .age_i(reference_age), .data_i(tree_input), .locked_i(stalled_lane),
        .locked_slot_i(stalled_slot), .valid_o(tree_selected_valid),
        .slot_o(selected_slot), .mask_o(tree_selected_mask), .data_o(tree_output));

"""
        golden = out / "ranked-sequence-reference.v"
        golden.write_text((text[:begin] + old_selection + text[end:]).replace(
            "module rv32_completion_writeback_network #(",
            "module rv32_completion_writeback_reference #(", 1))
        results["clocked_reference_sha256"] = hashlib.sha256(golden.read_bytes()).hexdigest()

        def compile_sequence(name, entries, rtl=RTL, violation=0):
            binary = out / (name + ".vvp")
            run(name + "-build", ["iverilog", "-g2005", "-I", "rtl",
                "-s", "rv32_completion_cyclic_sequence_tb", "-P",
                "rv32_completion_cyclic_sequence_tb.ENTRIES=" + str(entries), "-P",
                "rv32_completion_cyclic_sequence_tb.VIOLATION=" + str(violation),
                "-o", binary, REFERENCE, golden, rtl, SEQUENCE_TB])
            return binary

        for entries in (1, 2):
            name = "sequence-{}x4".format(entries)
            binary = compile_sequence(name, entries)
            log = run(name, ["vvp", "-N", binary])
            match = re.search(r"PASS rv32_completion_cyclic_sequence_tb entries=(\d+) clocks=(\d+) checks=(\d+) accepted=(\d+) stalled=(\d+) recover=(\d+) flush=(\d+)", log)
            if match is None:
                raise RuntimeError("missing clocked PASS in " + name)
            results["temporal_cases"].append(dict(zip(
                ("entries", "clocks", "comparisons", "accepted", "stalled", "recover", "flush"),
                map(int, match.groups()))))
            print(log.splitlines()[0], flush=True)
            violation_name = name + "-nonuniform-ready"
            binary = compile_sequence(violation_name, entries, violation=1)
            run(violation_name, ["vvp", "-N", binary],
                expected_error="ERROR rv32_completion_writeback_network nonuniform completion ready")

        mutations = (
            ("sequence-bad-next", "round_robin_start_reg <= round_robin_next_reg;",
             "round_robin_start_reg <= {{(SOURCE_COUNT-1){1'b0}}, 1'b1};"),
            ("sequence-drop-lock", "stalled_lane <= (FALLTHROUGH != 0) ?",
             "stalled_lane <= (1'b0) ?"),
            ("sequence-drop-recover-hold", "end else if (!recover_i) begin", "end else begin"),
        )
        for name, before, after in mutations:
            if text.count(before) != 1:
                raise RuntimeError("clocked negative control target changed: " + name)
            mutant = out / (name + ".v")
            mutant.write_text(text.replace(before, after))
            binary = compile_sequence(name, 2, mutant)
            run(name, ["vvp", "-N", binary], expected_error="FAIL cyclic sequence entries=")
            print("PASS rejected " + name, flush=True)

    save()
    try:
        run_clocked_cases()
        if not args.temporal_only:
            for entries, ports in ((1, 1), (1, 4), (2, 4), (3, 1), (4, 2), (5, 2), (6, 4), (7, 4), (8, 4)):
                name = "selector-{}x{}".format(entries, ports)
                binary = compile_case(name, entries, ports)
                log = run(name, ["vvp", "-N", binary], limit=120)
                if "PASS rv32_completion_cyclic_select_tb" not in log:
                    raise RuntimeError("missing PASS in " + name)
                print(log.splitlines()[0], flush=True)
                run(name + "-lint", ["verilator", "--lint-only", "--language", "1364-2005", "-Wall",
                    "--top-module", "rv32_completion_writeback_network", "-GBE_WIDTH=" + str(ports),
                    "-GSOURCE_COUNT=" + str(entries), "-Irtl", RTL])

            mutations = (
                ("bad-wrap", "(|round_robin_start_reg[cyclic_other:0]) ||",
                 "(|round_robin_start_reg[cyclic_other:0]) &&"),
                ("bad-unlocked-ordinal", "cyclic_rank[cyclic_entry] == cyclic_ordinal[cyclic_port]",
                 "cyclic_rank[cyclic_entry] == cyclic_port"),
            )
            for name, before, after in mutations:
                text = RTL.read_text()
                if text.count(before) != 1:
                    raise RuntimeError("negative control target changed: " + name)
                mutant = out / (name + ".v")
                mutant.write_text(text.replace(before, after))
                binary = compile_case(name, 4, 2, mutant)
                run(name, ["vvp", "-N", binary], negative=True)
                print("PASS rejected " + name, flush=True)

            for entries, ports in ((1, 4), (7, 4)):
                run("synth-{}x{}".format(entries, ports), [ROOT / ".deps/yosys/bin/yosys", "-Q", "-T", "-p",
                    "read_verilog -D SYNTHESIS rtl/rv32_completion_writeback_network.v; "
                    "chparam -set SOURCE_COUNT {} -set BE_WIDTH {} rv32_completion_writeback_network; "
                    "hierarchy -check -top rv32_completion_writeback_network; proc; memory; opt; "
                    "select -assert-none t:$dlatch t:$div t:$mod t:$divfloor t:$modfloor; check".format(entries, ports)],
                    limit=60)

        results["sources_unchanged"] = all(hashlib.sha256(path.read_bytes()).hexdigest() == hashes[str(path)]
                                           for path in paths)
        results["completed"] = True
        results["passed"] = results["sources_unchanged"]
        save()
        if not results["passed"]:
            raise RuntimeError("sources changed during checks")
        print("PASS completion cyclic selector validation", flush=True)
    except Exception as error:
        results["error"] = str(error)
        save()
        raise


if __name__ == "__main__":
    main()
