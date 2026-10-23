#!/usr/bin/env python3
"""Check way ownership of bounded Store hints without changing their capacity."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import subprocess
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--overlap-only', action='store_true',
                        help='Run only the reachable allocation/refill overlap and its priority mutant')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    out = args.out or root/'build'/('store-hint-way-'+str(time.time_ns()))
    out.mkdir(parents=True, exist_ok=False)
    cache = root/'rtl/rv32_l1_data_cache.v'
    tb = root/'tb/rv32_store_hint_way_tb.v'
    ram = root.parent/'RISC-V-CPU-2026/scripts/ram/sram_fakeram.sv'
    inputs = (cache, tb, ram, Path(__file__))
    result = {'completed': False, 'passed': False,
              'overlap_only': args.overlap_only,
              'source_sha256': {str(p): digest(p) for p in inputs}, 'tests': []}

    def command(name, argv, expect_failure=False):
        argv = ['timeout', '-k', '2', '30', *map(str, argv)]
        start = time.monotonic()
        process = subprocess.run(argv, cwd=root, capture_output=True, text=True)
        log = out/(name+'.log')
        log.write_text(process.stdout+process.stderr)
        receipt = {'command': argv, 'exit_code': process.returncode,
                   'elapsed_seconds': time.monotonic()-start,
                   'log': str(log), 'log_sha256': digest(log)}
        (out/(name+'.json')).write_text(json.dumps(receipt, indent=2)+'\n')
        if expect_failure:
            assert process.returncode == 1 and 'FAIL Store hint way' in process.stdout, log
        else:
            assert process.returncode == 0 and not any(
                token in process.stdout+process.stderr for token in ('FAIL ', 'ERROR ', '%Error')), log
        return receipt, process.stdout

    def simulate(name, source, ways, hints, mshrs, nonblocking, negative=False, overlap=False):
        top = 'rv32_store_hint_way_tb'
        sim = out/name
        build = ['iverilog', '-g2012', '-s', top, '-o', sim]
        for key, value in (('WAYS', ways), ('HINTS', hints), ('MSHRS', mshrs),
                           ('NONBLOCKING', nonblocking), ('OVERLAP_ONLY', int(overlap))):
            build.extend(['-P', f'{top}.{key}={value}'])
        first, _ = command(name+'-build', [*build, ram, source, tb])
        second, output = command(name+'-run', ['vvp', '-N', sim], negative)
        if overlap:
            assert 'COVER Store hint overlap allocate_set=0 refill_set=7 victim_way=0 slot_match=1' in output, name
            if negative:
                assert 'unexpected idle residency proof' in output, name
                assert 'PASS Store hint overlap' not in output, name
            else:
                assert 'PASS Store hint overlap' in output and 'overlaps=1 slot_collisions=1' in output, name
        elif not negative:
            assert 'PASS Store hint way' in output, name
        result['tests'].append({'name': name, 'passed': True,
                                'overlap': overlap,
                                'negative_control': negative, 'receipts': [first, second]})

    try:
        matrix = itertools.product(
                (1, 2), (0, 1, 8), ((1, 0), (1, 1), (2, 1), (4, 1)))
        for ways, hints, (mshrs, nonblocking) in (() if args.overlap_only else matrix):
            name = f'w{ways}-h{hints}-m{mshrs}-nb{nonblocking}'
            simulate(name, cache, ways, hints, mshrs, nonblocking)
            parameters = {'NUM_SETS': 8, 'NUM_WAYS': ways, 'CACHE_SIZE_BYTES': 128*ways,
                          'STORE_HINTS': hints, 'MSHR_ENTRIES': mshrs, 'NONBLOCKING': nonblocking}
            lint, _ = command(name+'-lint', ['verilator', '--lint-only', '--language', '1800-2012',
                '-Wall', '-Wno-TIMESCALEMOD', '-Wno-BLKSEQ', '--top-module', 'rv32_l1_data_cache',
                *[f'-G{key}={value}' for key, value in parameters.items()], ram, cache])
            result['tests'].append({'name': name+'-lint', 'passed': True, 'receipts': [lint]})
        if not args.overlap_only:
            rtl2005, _ = command('rtl-2005', ['iverilog', '-g2005', '-i', '-Wall',
                '-s', 'rv32_l1_data_cache', '-o', out/'rtl-2005.vvp', cache])
            result['tests'].append({'name': 'rtl-2005', 'passed': True, 'receipts': [rtl2005]})
        text = cache.read_text()
        victim = 'hint_way[hint_update] == s2_way'
        insert = 'hint_way[hint_next] <= refill_install ? miss_way : s2_way;'
        variants = (
            ('set-wide-revocation', victim, "1'b1", 8),
            ('missed-victim', victim, "1'b0", 8),
            ('wrong-hit-way', insert, "hint_way[hint_next] <= refill_install ? miss_way : {WAY_WIDTH{1'b0}};", 1),
            ('wrong-refill-way', insert, "hint_way[hint_next] <= refill_install ? {WAY_WIDTH{1'b0}} : s2_way;", 8),
            ('missing-older-conflict', 'hint_match && !older_conflict;', 'hint_match;', 8),
        )
        for label, original, replacement, hints in (() if args.overlap_only else variants):
            assert text.count(original) == 1, original
            source = out/(label+'.v')
            source.write_text(text.replace(original, replacement))
            simulate(label, source, 2, hints, 2, 1, True)
        for mshrs in (2, 4):
            simulate(f'overlap-m{mshrs}', cache, 2, 8, mshrs, 1, overlap=True)
        revoke = '''                    if (miss_allocate)
                        for (hint_update = 0; hint_update < STORE_HINTS; hint_update = hint_update + 1)
                            if (hint_line[hint_update][INDEX_WIDTH-1:0] == s2_set &&
                                    hint_way[hint_update] == s2_way)
                                hint_valid[hint_update] <= 1'b0;
'''
        insertion = '''                    if ((pipeline_run && !refill_install && s2_valid && !s2_bad_address && s2_hit && r_ready) ||
                            refill_install) begin
                        if (!hint_update_match || refill_install) begin
                            hint_valid[hint_next] <= 1'b1;
                            hint_line[hint_next] <= refill_install ? refill_address[31:4] : s2_address[31:4];
                            hint_way[hint_next] <= refill_install ? miss_way : s2_way;
                            hint_next <= hint_next == LAST_HINT ? {HINT_WIDTH{1'b0}} : hint_next + 1'b1;
                        end
                    end
'''
        assert text.count(revoke + insertion) == 1
        source = out/'revocation-over-insertion.v'
        source.write_text(text.replace(revoke + insertion, insertion + revoke))
        simulate('revocation-over-insertion', source, 2, 8, 2, 1, negative=True, overlap=True)
        result['sources_unchanged'] = all(digest(Path(p)) == h for p, h in result['source_sha256'].items())
        assert result['sources_unchanged']
        result.update(completed=True, passed=True)
    finally:
        (out/'results.json').write_text(json.dumps(result, indent=2)+'\n')
    scope = ('2 reachable overlaps, 1 rejected priority mutant' if args.overlap_only else
             '24 directed, 2 reachable overlaps, 24 strict lint, Verilog 2005, 6 rejected mutants')
    print('PASS Store hint way:', scope, out, flush=True)


if __name__ == '__main__':
    main()
