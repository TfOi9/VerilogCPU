#!/usr/bin/env python3
"""Bind complete correctness and PPA evidence to one selected RTL snapshot."""
import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import sys

from measure import ROOT, digest, save


PARAMETERS = ('FE_WIDTH', 'BE_WIDTH', 'PHYS_REGS', 'ROB_ENTRIES',
              'RECOVERY_WIDTH', 'LOAD_VALUE_ENTRIES',
              'FETCH_LINE_BUFFER_ENTRIES', 'FETCH_LINE_BUFFER_SRAM')
MATRIX_PARAMETERS = PARAMETERS[:4]
SEEDS = (0x2401, 0x2402, 0x2403)
BENCHES = ('rv32_cpu_core_width_tb', 'rv32_cpu_core_tagged_tb')
REPRESENTATIVES = (
    (1, 1, 48, 16), (1, 2, 64, 32), (1, 4, 96, 64),
    (2, 1, 64, 64), (2, 2, 96, 16), (2, 4, 48, 32),
    (4, 1, 96, 32), (4, 2, 48, 64), (4, 4, 64, 16),
)
RETIREMENT_EXCLUDES = {'rv32_l1_instruction_cache.v', 'rv32_l1_data_cache.v',
                       'rv32_l1_cache_axi_bridge.v'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def selected_sources(source):
    source = source.resolve()
    filelist = source / 'verilog/filelist.f'
    sources = []
    for line in filelist.read_text().splitlines():
        entry = line.split('#', 1)[0].strip()
        if entry:
            path = (filelist.parent / entry).resolve()
            require(path.is_relative_to(source / 'rtl') and
                    path.suffix in ('.v', '.sv') and path.is_file(),
                    'invalid selected RTL entry: ' + entry)
            require(path not in sources, 'duplicate selected RTL entry: ' + entry)
            sources.append(path)
    require(sources, 'empty selected RTL filelist')
    headers = sorted({p for src in sources for p in src.parent.glob('*.vh')})
    return sources, headers


def verify_rtl_identity(hashes, source, retirement=False):
    """Compare logical RTL names and bytes, even when receipts use another root."""
    source = source.resolve()
    sources, headers = selected_sources(source)
    expected = {str(p.relative_to(source)): digest(p) for p in sources + headers
                if not retirement or p.name not in RETIREMENT_EXCLUDES}
    actual = {}
    for name, value in hashes.items():
        path = Path(name)
        path = (path if path.is_absolute() else ROOT / path).resolve()
        if 'rtl' not in path.parts or path.suffix not in ('.v', '.sv', '.vh'):
            continue
        # A report may use an isolated checkout; its root is not the RTL identity.
        index = len(path.parts) - 1 - path.parts[::-1].index('rtl')
        key = str(Path(*path.parts[index:]))
        require(key not in actual, 'duplicate normalized RTL identity: ' + key)
        actual[key] = value
    require(actual.keys() == expected.keys(), 'RTL identity file set differs from selected source')
    require(actual == expected, 'RTL identity hashes differ from selected source')


def verify_retirement_identity(report, source):
    # qualify_retirement hashes student_top for defaults although it is not compiled.
    verify_rtl_identity(report['source_sha256'], source, retirement=True)
    text = (source / 'rtl/student_top.v').read_text()
    config = {}
    for name in PARAMETERS:
        match = re.search(r'parameter\s+' + name + r'\s*=\s*(\d+)\s*,', text)
        require(match is not None, 'missing selected parameter: ' + name)
        config[name] = int(match[1])
    require(report['configuration'] == config, 'retirement configuration differs from selected defaults')
    identities = [(row['bench'], row['seed']) for row in report['tests']]
    expected = set(itertools.product(BENCHES, SEEDS))
    require(len(identities) == len(expected) and set(identities) == expected,
            'retirement bench/seed identities are incomplete or duplicated')


def matrix_config(row):
    return tuple(row[name] for name in MATRIX_PARAMETERS)


def verify_matrix_identity(report, source, official_cases):
    verify_rtl_identity(report['source_sha256'], source)
    require(report['schema_version'] == 1 and report['phase'] == 'all' and
            report['focused_config'] is None and report['all_performance'] is True,
            'matrix run does not cover the complete schema-1 scope')
    matrix = set(itertools.product((1, 2, 4), (1, 2, 4), (48, 64, 96), (16, 32, 64)))
    for name, expected in (('matrix', matrix), ('representatives', set(REPRESENTATIVES))):
        rows = report[name]
        require(all(set(row) == set(MATRIX_PARAMETERS) for row in rows),
                'unexpected matrix parameter keys: ' + name)
        require(len(rows) == len(expected) and {matrix_config(row) for row in rows} == expected,
                'missing or duplicate matrix configurations: ' + name)
    require(report['seeds'] == list(SEEDS), 'matrix seeds differ')
    expected_checks = {(stage, config) for config in matrix for stage in
                       ('iverilog-2005', 'parameter-startup', 'verilator', 'yosys')}
    expected_checks.update(('generate-' + str(seed), None) for seed in SEEDS)
    expected_checks.update((stage, config) for config in REPRESENTATIVES for stage in
                          ('core-build', 'official-build', 'functional',
                           *('retirement-' + str(seed) for seed in SEEDS)))
    identities = []
    for row in report['checks']:
        present = set(row) & set(MATRIX_PARAMETERS)
        require(not present or present == set(MATRIX_PARAMETERS), 'partial matrix check configuration')
        config = matrix_config(row) if present else None
        identities.append((row['stage'], config))
        if row['stage'].startswith('retirement-'):
            require(row.get('seed') in SEEDS and row['stage'] == 'retirement-' + str(row['seed']),
                    'matrix retirement seed differs from check name')
    require(len(identities) == len(expected_checks) and set(identities) == expected_checks,
            'missing, duplicated, or unexpected matrix check identities')
    sources, headers = selected_sources(source)
    rtl_hash = hashlib.sha256()
    for path in sources + headers:
        rtl_hash.update(path.name.encode() + b'\0' + path.read_bytes())
    cases = set(official_cases) | {'smoke_accumulate', 'smoke_core_ooo'}
    require(len(cases) == 27, 'expected 25 official programs plus two smoke programs')
    configurations = []
    for group in report['functional']:
        require(group['rtl_sha256'] == rtl_hash.hexdigest(), 'functional RTL digest differs')
        require(group['mode'] == 'all' and group['case_filter'] is None and
                group['all_performance'] is True, 'functional scope differs')
        require(group['testcases_revision'] == report['testcases_revision'], 'functional testcase revision differs')
        rows = group['results']
        group_configs = {(row['fe_width'], row['be_width'], row['phys_regs'], row['rob_entries'])
                         for row in rows}
        require(len(group_configs) == 1, 'functional group mixes configurations')
        config = next(iter(group_configs))
        require((group['phys_regs'], group['rob_entries']) == config[2:], 'functional group capacity differs')
        require(len(rows) == len(cases) and {row['case'] for row in rows} == cases,
                'functional case identities are incomplete or duplicated')
        configurations.append(config)
    require(len(configurations) == len(REPRESENTATIVES) and set(configurations) == set(REPRESENTATIVES),
            'functional representative identities are incomplete or duplicated')


def main():
    require(__debug__, "audit requires Python assertions; do not use -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--gates', type=Path, required=True)
    parser.add_argument('--matrix', type=Path, required=True)
    parser.add_argument('--retirement', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    for name in ('run', 'gates', 'matrix', 'retirement', 'out'):
        setattr(args, name, getattr(args, name).resolve())
    evidence = {}

    def read(path):
        evidence[str(path)] = digest(path)
        return json.loads(path.read_text())

    def passed(path):
        report = read(path)
        assert report.get('completed') is True and report.get('passed') is True, path
        if 'sources_unchanged' in report:
            assert report['sources_unchanged'] is True, path
        if 'returncode' in report:
            assert report['returncode'] == 0, path
        return report

    def verify(hashes):
        for name, expected in hashes.items():
            path = Path(name)
            assert digest(path if path.is_absolute() else ROOT/path) == expected, name

    assert not args.out.exists(), args.out
    snapshot = read(args.run / 'snapshot.json')
    verify(snapshot['sha256'])
    for folder in ('rtl', 'verilog'):
        live = {p.relative_to(ROOT) for p in (ROOT / folder).rglob('*') if p.is_file()}
        frozen = {p.relative_to(args.run / 'source')
                  for p in (args.run / 'source' / folder).rglob('*') if p.is_file()}
        assert live == frozen, folder
        for name in live:
            assert digest(ROOT / name) == digest(args.run / 'source' / name), name
    for name in ('complete-unit-lint', 'parameter-matrix'):
        gate = passed(args.gates / (name + '.exit.json'))
        verify(gate['source_sha256'])
        log = args.gates / (name + '.log')
        assert digest(log) == gate['log_sha256'], log
        evidence[str(log)] = digest(log)
    screen = passed(args.run / 'screen-results.json')
    suite = passed(args.run / 'suite-results.json')
    ppa = passed(args.run / 'ppa-results.json')
    for phase in (screen, suite, ppa):
        assert phase['snapshot_sha256'] == digest(args.run / 'snapshot.json')
    matrix = passed(args.matrix)
    retirement = passed(args.retirement / 'results.json')
    verify(matrix['source_sha256'])
    verify(retirement['source_sha256'])
    verify_retirement_identity(retirement, args.run / 'source')
    verify_matrix_identity(matrix, args.run / 'source', [row['name'] for row in suite['cases']])
    assert len(suite['cases']) == 25 and len(screen['cases']) == 6
    assert screen['sim_sha256'] == suite['sim_sha256'] == digest(args.run / 'official/sim')
    for phase, data in (('screen', screen), ('suite', suite)):
        assert len({row['name'] for row in data['cases']}) == len(data['cases'])
        for row in data['cases']:
            log = args.run / (phase + '-' + row['name'] + '.log')
            receipt = read(log.with_suffix('.exit.json'))
            assert receipt['returncode'] == 0, log
            assert digest(log) == receipt['log_sha256'] == row['log_sha256'], log
            match = re.fullmatch(r'PASS cycles=(\d+) result=(\d+) expected=(\d+)\s*',
                                 log.read_text())
            case = Path(snapshot['testcases']) / row['name']
            assert match and int(match[1]) == row['cycles'], log
            assert int(match[2]) == int(match[3]) == int((case/'expected.txt').read_text())
            if row['name'].startswith('perf_'):
                instructions = read(case/'metrics.json')['dynamic_instructions']
                assert instructions == row['dynamic_instructions']
                assert row['ipc'] == instructions/row['cycles']
    for name in ('build', 'ppa'):
        receipt = read(args.run / (name + '.exit.json'))
        assert receipt['returncode'] == 0, name
        assert digest(args.run / (name + '.log')) == receipt['log_sha256'], name
    measured = [x for x in suite['cases'] if 'ipc' in x]
    assert len(measured) == 6 and all(x['name'].startswith('perf_') for x in measured)
    assert {x['name']: x['cycles'] for x in measured} == {
        x['name']: x['cycles'] for x in screen['cases']}
    ipc = math.exp(sum(math.log(x['ipc']) for x in measured) / 6)
    assert abs(ipc - suite['ipc_geomean']) < 1e-12
    assert len(matrix['checks']) == 381 and len(matrix['functional']) == 9
    assert len(matrix['matrix']) == 81 and matrix['all_performance'] is True
    assert all(x['passed'] and x['returncode'] == 0 for x in matrix['checks'])
    assert all(x['completed'] and x['passed'] and len(x['results']) == 27
               and all(row['passed'] for row in x['results']) for x in matrix['functional'])
    matrix_logs = [row['log'] for row in matrix['checks']]
    matrix_logs += [row['log'] for group in matrix['functional'] for row in group['results']]
    for name in matrix_logs:
        log = Path(name)
        log = (log if log.is_absolute() else ROOT / log).resolve()
        evidence[str(log)] = digest(log)
    assert len(retirement['tests']) == 6 and all(x['passed'] for x in retirement['tests'])
    for test in retirement['tests']:
        log = args.retirement / (test['bench'] + '-' + str(test['seed']) + '.log')
        receipt = read(log.with_suffix('.exit.json'))
        assert receipt['returncode'] == 0, log
        assert digest(log) == receipt['log_sha256'] == test['log_sha256'], log
        assert 'PASS core ' in log.read_text(), log
    report = read(args.run / 'ppa/opt/report.json')
    assert report == ppa['report']
    sys.path.insert(0, str(ROOT / 'tools'))
    from run_synthesis import validate_report
    validate_report(report, 'opt', 2.0)
    assert report['abc_constraints'] == {
        'driving_cell': 'INVx1_ASAP7_75t_R', 'output_load_ff': 5.0}
    inputs, _ = selected_sources(args.run / 'source')
    inputs.append(args.run / 'framework/scripts/ram/sram_fakeram.sv')
    assert {(x['path'], x['sha256']) for x in report['inputs']} == {
        (str(p), digest(p)) for p in inputs}
    for item in report['inputs'] + report['libraries']:
        assert digest(Path(item['path'])) == item['sha256'], item['path']
    metrics = dict(ipc_geomean=ipc, area_um2=report['area']['area_um2'],
                   fmax_mhz=report['timing']['estimated_fmax_mhz'])
    assert ipc >= 1.12 and metrics['area_um2'] <= 36000 and metrics['fmax_mhz'] >= 400, metrics
    result = dict(completed=True, passed=True, qualification_complete=True,
        scope='Local RTL correctness and official synthesis/STA; no physical implementation or OJ submission',
        targets=dict(ipc_geomean_min=1.12, area_um2_max=36000, fmax_mhz_min=400),
        metrics=metrics, configuration=retirement['configuration'],
        official_programs=25, matrix_checks=381, matrix_program_runs=243,
        representative_configurations=9, selected_retirement_traces=6,
        source_sha256={str(p.relative_to(ROOT)): digest(p)
                       for folder in ('rtl', 'verilog') for p in (ROOT / folder).rglob('*') if p.is_file()},
        evidence_sha256=evidence)
    save(args.out, result)
    print(json.dumps(dict(completed=True, passed=True, metrics=metrics)), flush=True)


if __name__ == '__main__':
    main()
