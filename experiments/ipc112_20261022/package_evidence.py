#!/usr/bin/env python3
"""Archive a frozen experiment without combining metrics from different sources."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path
import shutil
import tarfile


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


def verify_snapshot(run, snapshot):
    hashes = snapshot['sha256']
    for folder in ('source', 'framework'):
        base = run/folder
        actual = {str(p) for p in base.rglob('*') if p.is_file()}
        recorded = {name for name in hashes if Path(name).is_relative_to(base)}
        require(actual == recorded, 'snapshot file set mismatch: '+folder)
        for name in actual:
            require(Path(name).resolve().is_relative_to(base), 'external source symlink: '+name)
    require(str(run/'measure.py') in hashes, 'snapshot missing local measurement script')
    for name, expected in hashes.items():
        require(digest(Path(name)) == expected, 'snapshot hash mismatch: '+name)


def verify_receipt(log):
    receipt = read(log.with_suffix('.exit.json'))
    require(receipt['returncode'] == 0, 'failed receipt: '+str(log))
    require(digest(log) == receipt['log_sha256'], 'receipt hash mismatch: '+str(log))
    return log.read_text()


def verify_run(run, snapshot, reports):
    snapshot_hash = digest(run/'snapshot.json')
    for phase in ('screen', 'suite', 'ppa'):
        report = reports[phase]
        require(all(report.get(key) is True for key in
                    ('completed', 'passed', 'sources_unchanged')), 'incomplete phase: '+phase)
        require(report['snapshot_sha256'] == snapshot_hash, 'phase snapshot mismatch: '+phase)
    simulator_hash = digest(run/'official/sim')
    require(reports['screen']['sim_sha256'] == reports['suite']['sim_sha256'] == simulator_hash,
            'simulator hash mismatch')
    verify_receipt(run/'build.log')
    testcases = Path(snapshot['testcases']).resolve()
    suite_names = {p.name for p in testcases.iterdir() if (p/'program.data').is_file()}
    perf_names = {name for name in suite_names if name.startswith('perf_')}
    require(len(suite_names) == 25 and len(perf_names) == 6, 'unexpected testcase set')
    cycles = {}
    for phase, names in (('screen', perf_names), ('suite', suite_names)):
        rows = reports[phase]['cases']
        require(len(rows) == len(names) and {row['name'] for row in rows} == names,
                'case coverage mismatch: '+phase)
        measured = []
        cycles[phase] = {}
        for row in rows:
            case = testcases/row['name']
            for filename in ('program.data', 'expected.txt'):
                require(str(case/filename) in snapshot['sha256'], 'unfrozen testcase: '+str(case))
            log = run/(phase+'-'+row['name']+'.log')
            text = verify_receipt(log)
            require(digest(log) == row['log_sha256'], 'case log mismatch: '+str(log))
            match = re.fullmatch(r'PASS cycles=(\d+) result=(\d+) expected=(\d+)\s*', text)
            require(match is not None, 'invalid PASS record: '+str(log))
            count = int(match[1])
            require(count > 0 and count == row['cycles'], 'cycle mismatch: '+str(log))
            require(int(match[2]) == int(match[3]) == int((case/'expected.txt').read_text()),
                    'result mismatch: '+str(log))
            if row['name'] in perf_names:
                require(str(case/'metrics.json') in snapshot['sha256'], 'unfrozen instruction count')
                instructions = read(case/'metrics.json')['dynamic_instructions']
                require(instructions > 0 and instructions == row['dynamic_instructions'],
                        'instruction count mismatch: '+row['name'])
                ipc = instructions/count
                require(row['ipc'] == ipc, 'case IPC mismatch: '+row['name'])
                measured.append(ipc)
                cycles[phase][row['name']] = count
        ipc = math.exp(sum(map(math.log, measured))/6)
        require(math.isfinite(reports[phase]['ipc_geomean']) and
                abs(ipc-reports[phase]['ipc_geomean']) < 1e-12, 'summary IPC mismatch: '+phase)
    require(cycles['screen'] == cycles['suite'], 'screen/suite cycle mismatch')
    verify_receipt(run/'ppa.log')
    report = read(run/'ppa/opt/report.json')
    require(report == reports['ppa']['report'], 'raw PPA report mismatch')
    require(report['mode'] == 'opt' and report['abc_constraints'] ==
            {'driving_cell': 'INVx1_ASAP7_75t_R', 'output_load_ff': 5.0}, 'wrong PPA constraints')
    filelist = run/'source/verilog/filelist.f'
    inputs = []
    for line in filelist.read_text().splitlines():
        entry = line.split('#', 1)[0].strip()
        if entry:
            path = (filelist.parent/entry).resolve()
            require(str(path) in snapshot['sha256'] and path.is_relative_to(run/'source'),
                    'unfrozen RTL input: '+str(path))
            inputs.append(path)
    inputs.append(run/'framework/scripts/ram/sram_fakeram.sv')
    require(len(inputs) == len(set(inputs)), 'duplicate RTL input')
    expected = {(str(p), digest(p)) for p in inputs}
    require(len(report['inputs']) == len(expected) and
            {(item['path'], item['sha256']) for item in report['inputs']} == expected,
            'PPA input set mismatch')
    libs = sorted((Path(snapshot['deps']).resolve()/'asap7/lib').glob('*.lib'))
    require(len(libs) == 5 and all(str(p) in snapshot['sha256'] for p in libs),
            'missing frozen official libraries')
    libs += sorted((run/'ppa/opt/ram').glob('*.lib'))
    require(len(libs) > 5, 'missing generated SRAM libraries')
    expected = {(str(p), digest(p)) for p in libs}
    require(len(report['libraries']) == len(expected) and
            {(item['path'], item['sha256']) for item in report['libraries']} == expected,
            'PPA library set mismatch')
    area, timing = report['area'], report['timing']
    keys = ('area_um2', 'logic_area_um2', 'sequential_area_um2',
            'combinational_area_um2', 'sram_area_um2')
    require(all(math.isfinite(area[k]) and area[k] > 0 for k in keys), 'invalid PPA area')
    require(math.isclose(area['area_um2'], area['logic_area_um2']+area['sram_area_um2'], rel_tol=1e-6)
            and math.isclose(area['logic_area_um2'], area['sequential_area_um2']+
                             area['combinational_area_um2'], rel_tol=1e-6), 'inconsistent PPA area')
    require(area['sram_instances'] and report['sram_model']['estimated'] is True and
            math.isclose(area['sram_area_um2'], sum(x['area_um2'] for x in area['sram_instances']),
                         rel_tol=1e-6), 'invalid SRAM accounting')
    require(timing['timing_analyzed'] is True and timing['clock_period_ns'] == 2.0 and
            timing['critical_paths'], 'missing official timing analysis')
    require(all(math.isfinite(timing[k]) for k in
                ('estimated_fmax_mhz', 'minimum_period_ns', 'worst_setup_slack_ns')) and
            timing['estimated_fmax_mhz'] > 0 and timing['minimum_period_ns'] > 0,
            'invalid timing metrics')
    require(ipc >= 1.12 and area['area_um2'] <= 36000, 'IPC/area targets not met')
    return ipc, area['area_um2'], timing['estimated_fmax_mhz']


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--require-ipc-area', action='store_true')
    args = parser.parse_args()
    run, out = args.run.resolve(), args.out.resolve()
    require(not out.exists(), 'output already exists: '+str(out))
    snapshot = json.loads((run/'snapshot.json').read_text())
    verify_snapshot(run, snapshot)
    reports = {}
    for phase in ('screen', 'suite', 'ppa'):
        path = run/(phase+'-results.json')
        if path.exists():
            reports[phase] = json.loads(path.read_text())
    ipc = reports.get('suite', {}).get('ipc_geomean')
    ppa = reports.get('ppa', {}).get('report', {})
    area = ppa.get('area', {}).get('area_um2')
    fmax = ppa.get('timing', {}).get('estimated_fmax_mhz')
    if args.require_ipc_area:
        ipc, area, fmax = verify_run(run, snapshot, reports)
    out.mkdir(parents=True)
    for path in run.iterdir():
        if path.is_file() and path.suffix in ('.json', '.log', '.py'):
            shutil.copy2(path, out/path.name)
    (out/'source.patch').write_text(snapshot['diff'].rstrip()+'\n')
    for folder in ('source', 'framework'):
        with tarfile.open(out/(folder+'.tar.gz'), 'w:gz') as archive:
            archive.add(run/folder, arcname=folder)
    selected = ('report.json', 'report.txt', 'area.json', 'stat.json',
                'timing_values.json', 'timing_checks.rpt', 'timing.log',
                'timing.tcl', 'synth.ys', 'constraints.sdc', 'abc.constr',
                'timing.rpt', 'critical_paths.json', 'clock_checks.rpt', 'timing.json')
    if (run/'ppa/opt').exists():
        (out/'ppa').mkdir()
        for name in selected:
            source = run/'ppa/opt'/name
            if source.exists():
                shutil.copy2(source, out/'ppa'/name)
        if (run/'ppa/opt/ram').exists():
            shutil.copytree(run/'ppa/opt/ram', out/'ppa/ram',
                            ignore=shutil.ignore_patterns('prepared.json'))
    verify_snapshot(run, snapshot)
    manifest = {
        'completed': True,
        'scope': 'Frozen source and raw evidence archive; not full parameter qualification',
        'original_run': str(run), 'base_revision': snapshot['revision'],
        'ipc_area_verified': args.require_ipc_area,
        'verification_scope': ('Frozen source/framework, raw cases, binary identity and official PPA'
                               if args.require_ipc_area else 'Archive integrity only; metrics unverified'),
        'full_goal_qualified': False,
        'metrics': {'ipc_geomean': ipc, 'area_um2': area, 'fmax_mhz': fmax},
        'source_sha256': {str(p.relative_to(run/'source')): digest(p)
                          for p in (run/'source').rglob('*') if p.is_file()},
        'files_sha256': {str(p.relative_to(out)): digest(p)
                         for p in out.rglob('*') if p.is_file()},
        'large_raw_files_retained': {str(p): digest(p) for p in (run/'ppa/opt').rglob('*')
                                     if p.is_file() and p.stat().st_size > 1000000},
    }
    (out/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    print(json.dumps({'archive': str(out), 'metrics': manifest['metrics'],
                      'ipc_area_verified': args.require_ipc_area}), flush=True)


if __name__ == '__main__':
    main()
