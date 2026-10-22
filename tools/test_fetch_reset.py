#!/usr/bin/env python3
"""Check Fetch FIFO ownership across cold/warm reset and payload rewrites."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path,
                        default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out', type=Path)
    parser.add_argument('--fakeram', type=Path)
    args = parser.parse_args()
    root = args.source_root.resolve()
    ram = (args.fakeram or root/'third_party/cpu2026/scripts/ram/sram_fakeram.sv').resolve()
    out = (args.out or root/'build'/('fetch-reset-'+str(time.time_ns()))).resolve()
    if out.exists():
        out = out/('run-'+str(time.time_ns()))
    out.mkdir(parents=True, exist_ok=False)
    source = root/'rtl/rv32_fetch_pipeline.v'
    bench = root/'tb/rv32_fetch_reset_tb.v'
    common = [ram, root/'rtl/rv32im_decoder.v', root/'rtl/rv32_branch_predictor.v']
    inputs = [*common, source, bench, root/'rtl/rv32im_defs.vh', Path(__file__)]
    result = dict(completed=False, passed=False, tests=[],
                  source_sha256={str(p): digest(p) for p in inputs})

    def command(arguments, log):
        arguments = ['timeout', '-k', '5', '45', *map(str, arguments)]
        save(log.with_suffix('.command.json'), arguments)
        start = time.monotonic()
        process = subprocess.run(arguments, cwd=root, capture_output=True, text=True)
        log.write_text(process.stdout+process.stderr)
        save(log.with_suffix('.exit.json'), dict(returncode=process.returncode,
             elapsed_seconds=time.monotonic()-start, log_sha256=digest(log)))
        return process.returncode

    def check(label, fe, sram, rtl, expected_error=None):
        binary = out/label
        top = 'rv32_fetch_reset_tb'
        build_log = out/(label+'-build.log')
        code = command(['iverilog', '-g2012', '-Wall', '-I', root/'rtl', '-s', top,
            '-P', f'{top}.FE_WIDTH={fe}', '-P', f'{top}.BE_WIDTH=4',
            '-P', f'{top}.USE_SRAM={sram}', '-o', binary, *common, rtl, bench], build_log)
        assert code == 0, build_log
        log = out/(label+'-run.log')
        code = command(['vvp', '-N', binary], log)
        output = log.read_text()
        if expected_error:
            assert code in (0, 1) and 'ERROR fetch_reset ' in output, log
            assert expected_error in output and 'timeout' not in output, log
        else:
            assert code == 0 and 'PASS fetch_reset ' in output, log
            assert not re.search(r'(?m)^(ERROR|FAIL|FATAL)\b', output), log
        result['tests'].append(dict(name=label, passed=True,
            negative_control=bool(expected_error), log_sha256=digest(log)))

    try:
        for fe, sram in itertools.product((1, 2, 4), (0, 1)):
            check(f'positive-f{fe}-s{sram}', fe, sram, source)
        original = source.read_text()
        errors = dict(pc='wrong ordered PC', instruction='wrong ordered instruction',
                      predicted_next_pc='wrong next PC', error='unexpected fetch error')
        for field, expected in errors.items():
            expression = (rf'                        queue_{field}\[queue_index_add\('
                          rf'\s*queue_tail_reg,\s*sequential_lane_index\)\] <='
                          rf'\s*enqueue_{field}\[\s*sequential_lane_index\];')
            # Preserve the old fault payload, then suppress one new packet field.
            changed, count = re.subn(expression, lambda match:
                '                        if (enqueue_pc[sequential_lane_index] != 0)\n'
                + match.group(0), original)
            assert count == 1, field
            mutant = out/f'missing-{field}-enqueue.v'
            mutant.write_text(changed)
            check(f'missing-{field}-enqueue', 4, 1, mutant, expected)
        before = "queue_occupancy_reg <=\n                {(FETCH_QUEUE_INDEX_WIDTH+1){1'b0}};"
        assert original.count(before) == 2, 'reset and redirect occupancy assignments'
        # Case inequality initializes cold X state while retaining the warm item.
        changed = original.replace(before, 'if (queue_occupancy_reg !== 1)\n                '+before, 1)
        mutant = out/'stale-occupancy.v'
        mutant.write_text(changed)
        check('stale-occupancy', 4, 1, mutant, 'warm reset did not clear occupancy')
        assert all(digest(Path(p)) == expected for p, expected in result['source_sha256'].items())
        result.update(completed=True, passed=True, source_unchanged=True)
    finally:
        save(out/'results.json', result)
    print('PASS Fetch reset: 6 positive configurations, 5 rejected mutants', out, flush=True)


if __name__ == '__main__':
    main()
