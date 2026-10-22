#!/usr/bin/env python3
"""Measure frozen default RTL with unchanged official simulation and PPA tools."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def run(command, log, seconds):
    command = ['timeout', '-k', '5', str(seconds), *map(str, command)]
    save(log.with_suffix('.command.json'), command)
    started = time.monotonic()
    with log.open('w') as output:
        process = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT)
    save(log.with_suffix('.exit.json'), {
        'returncode': process.returncode, 'elapsed_seconds': time.monotonic() - started,
        'log_sha256': digest(log)})
    assert process.returncode == 0, log
    assert not re.search(r'(?m)^(ERROR|FAIL|%Error)\b', log.read_text()), log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phase', choices=('prepare', 'screen', 'suite', 'ppa'), required=True)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--testcases', type=Path)
    parser.add_argument('--deps', type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    if args.phase == 'prepare':
        assert args.testcases and args.deps
        out.mkdir(parents=True, exist_ok=False)
        for name in ('rtl', 'verilog'):
            shutil.copytree(args.source / name, out / 'source' / name)
        shutil.copytree(ROOT / 'third_party/cpu2026', out / 'framework')
        shutil.copy2(__file__, out / 'measure.py')
        dependencies = [p for folder in ('source', 'framework')
                        for p in (out / folder).rglob('*') if p.is_file()]
        dependencies += [out / 'measure.py']
        dependencies += [p for p in args.testcases.resolve().glob('*/*')
                         if p.name in ('program.data', 'expected.txt', 'metrics.json')]
        dependencies += list((args.deps.resolve() / 'asap7/lib').glob('*.lib'))
        dependencies += [args.deps.resolve() / p for p in
                         ('yosys/bin/yosys', 'yosys/bin/yosys-abc', 'opensta/bin/sta')]
        save(out / 'snapshot.json', {
            'revision': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT,
                                                text=True).strip(),
            'diff': subprocess.check_output(['git', 'diff', 'HEAD', '--', 'rtl', 'verilog'],
                                            cwd=args.source, text=True).strip(),
            'testcases': str(args.testcases.resolve()), 'deps': str(args.deps.resolve()),
            'configuration': 'Unmodified student_top defaults; no parameter projection',
            'sha256': {str(p): digest(p) for p in dependencies}})
        return
    snapshot = json.loads((out / 'snapshot.json').read_text())

    def verify():
        assert all(digest(Path(p)) == h for p, h in snapshot['sha256'].items())

    verify()
    result = {'completed': False, 'passed': False,
              'snapshot_sha256': digest(out / 'snapshot.json')}
    report_path = out / (args.phase + '-results.json')
    assert not report_path.exists(), report_path
    save(report_path, result)
    try:
        if args.phase in ('screen', 'suite'):
            sim = out / 'official/sim'
            if not sim.exists():
                run([sys.executable, '-B', out / 'framework/scripts/build.py',
                     '--filelist', out / 'source/verilog/filelist.f', '--out', out / 'official',
                     '--jobs', '2', '--verilator', shutil.which('verilator')], out / 'build.log', 600)
            result.update(sim_sha256=digest(sim), cases=[])
            for case in sorted(Path(snapshot['testcases']).iterdir()):
                if not (case / 'program.data').exists():
                    continue
                if args.phase == 'screen' and not case.name.startswith('perf_'):
                    continue
                expected = int((case / 'expected.txt').read_text())
                log = out / (args.phase + '-' + case.name + '.log')
                run([sim, case / 'program.data', expected, '30000000', '10'], log, 1200)
                match = re.fullmatch(r'PASS cycles=(\d+) result=(\d+) expected=(\d+)\s*', log.read_text())
                assert match and int(match[2]) == int(match[3]) == expected, log
                row = {'name': case.name, 'cycles': int(match[1]), 'log_sha256': digest(log)}
                if case.name.startswith('perf_'):
                    n = json.loads((case / 'metrics.json').read_text())['dynamic_instructions']
                    row.update(dynamic_instructions=n, ipc=n / row['cycles'])
                result['cases'].append(row)
                save(report_path, result)
                print('PASS', case.name, row['cycles'], flush=True)
            perf = [row['ipc'] for row in result['cases'] if 'ipc' in row]
            assert len(perf) == 6 and len(result['cases']) == (6 if args.phase == 'screen' else 25)
            result['ipc_geomean'] = math.exp(sum(map(math.log, perf)) / len(perf))
        else:
            deps = Path(snapshot['deps'])
            run([sys.executable, '-B', out / 'framework/scripts/synth.py',
                 '--filelist', out / 'source/verilog/filelist.f', '--out', out / 'ppa',
                 '--mode', 'opt', '--clock-period', '2.0',
                 '--abc-driving-cell', 'INVx1_ASAP7_75t_R', '--abc-load-ff', '5.0',
                 '--yosys', deps / 'yosys/bin/yosys', '--abc', deps / 'yosys/bin/yosys-abc',
                 '--sta', deps / 'opensta/bin/sta', '--asap7-lib', deps / 'asap7/lib'],
                out / 'ppa.log', 7500)
            report = json.loads((out / 'ppa/opt/report.json').read_text())
            sys.path.insert(0, str(ROOT / 'tools'))
            from run_synthesis import validate_report
            validate_report(report, 'opt', 2.0)
            result['report'] = report
            print('PASS PPA', report['area']['area_um2'],
                  report['timing']['estimated_fmax_mhz'], flush=True)
        verify()
        result.update(completed=True, passed=True, sources_unchanged=True)
    finally:
        save(report_path, result)


if __name__ == '__main__':
    main()
