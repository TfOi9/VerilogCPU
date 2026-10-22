#!/usr/bin/env python3
"""Check ordered and tagged retirement using the selected top-level defaults."""
import argparse
from pathlib import Path
import re
import sys

from measure import ROOT, digest, run, save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(ROOT / 'third_party/cpu2026/scripts'))
    from build import read_sources
    from fakeram import RAM_SOURCE
    top = ROOT / 'rtl/student_top.v'
    text = top.read_text()
    names = ('FE_WIDTH', 'BE_WIDTH', 'PHYS_REGS', 'ROB_ENTRIES',
             'RECOVERY_WIDTH', 'LOAD_VALUE_ENTRIES',
             'FETCH_LINE_BUFFER_ENTRIES', 'FETCH_LINE_BUFFER_SRAM')
    config = {}
    for name in names:
        match = re.search(r'parameter\s+' + name + r'\s*=\s*(\d+)\s*,', text)
        assert match, name
        config[name] = int(match[1])
    sources = [RAM_SOURCE] + [p for p in read_sources(ROOT / 'verilog/filelist.f')
        if p.name not in ('student_top.v', 'rv32_l1_instruction_cache.v',
                          'rv32_l1_data_cache.v', 'rv32_l1_cache_axi_bridge.v')]
    benches = [ROOT / 'tb' / (name + '.v') for name in
               ('rv32_cpu_core_width_tb', 'rv32_cpu_core_tagged_tb')]
    files = sources + list((ROOT / 'rtl').glob('*.vh')) + benches + [
        top, Path(__file__), ROOT / 'tools/generate_core_vectors.py']
    result = dict(completed=False, passed=False, configuration=config,
                  source_sha256={str(p): digest(p) for p in files}, tests=[])
    seeds = (0x2401, 0x2402, 0x2403)
    try:
        for seed in seeds:
            run([sys.executable, ROOT / 'tools/generate_core_vectors.py',
                 '--out', out / str(seed), '--seed', str(seed)],
                out / (str(seed) + '-generate.log'), 30)
        for bench in benches:
            binary = out / bench.stem / 'core_tb'
            run(['verilator', '--binary', '--timing', '--trace', '--assert',
                 '--language', '1364-2005', '+1800-2012ext+sv', '-Wall',
                 '-Wno-fatal', '-DRV32_TEST_WATCHDOG', '--top-module', bench.stem,
                 '-I' + str(ROOT / 'rtl'), '--Mdir', binary.parent,
                 '-o', 'core_tb', '-j', '2',
                 *['-G{}={}'.format(k, v) for k, v in config.items()],
                 *sources, bench], out / (bench.stem + '-build.log'), 600)
            for seed in seeds:
                vectors = out / str(seed)
                log = out / (bench.stem + '-' + str(seed) + '.log')
                run([binary, '+PROGRAM=' + str(vectors.with_suffix('.words')),
                     '+TRACE=' + str(vectors.with_suffix('.trace')),
                     '+EXPECTED=' + vectors.with_suffix('.result').read_text().strip(),
                     '+SEED=' + str(seed)], log, 30)
                assert 'PASS core ' in log.read_text(), log
                result['tests'].append(dict(bench=bench.stem, seed=seed,
                    passed=True, log_sha256=digest(log)))
                print('PASS retirement', bench.stem, seed, flush=True)
        assert all(digest(Path(p)) == h for p, h in result['source_sha256'].items())
        result.update(completed=True, passed=True, sources_unchanged=True)
    finally:
        save(out / 'results.json', result)


if __name__ == '__main__':
    main()
