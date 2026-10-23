#!/usr/bin/env python3
"""Archive completed local qualification without conflating 400 and 500 MHz."""
import argparse
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[2]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(chunk)
    return result.hexdigest()


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def resolve_source(name):
    path = Path(name)
    return (path if path.is_absolute() else ROOT / path).resolve()


def completed(report, label):
    require(report.get('completed') is True and report.get('passed') is True,
            'incomplete or failed report: ' + str(label))
    if 'sources_unchanged' in report:
        require(report['sources_unchanged'] is True, 'source drift: ' + str(label))
    if 'returncode' in report:
        require(report['returncode'] == 0, 'failed process: ' + str(label))


def load_audit_helpers():
    sys.dont_write_bytecode = True
    directory = ROOT / 'experiments/ipc112_20261022'
    sys.path.insert(0, str(directory))
    spec = importlib.util.spec_from_file_location('score104_audit_helpers',
                                                 directory / 'audit_final.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def preflight(args):
    """Validate finished evidence before creating any archive directory."""
    audit = read(args.audit)
    completed(audit, args.audit)
    require(audit.get('qualification_complete') is True, 'audit is not complete')
    require(audit['targets'] == dict(ipc_geomean_min=1.12, area_um2_max=36000,
                                   fmax_mhz_min=400), 'unexpected audit thresholds')
    observed = {args.audit: digest(args.audit)}

    def verify(path, expected=None):
        path = path.resolve()
        actual = digest(path)
        require(expected is None or actual == expected, 'hash mismatch: ' + str(path))
        if path in observed:
            require(observed[path] == actual, 'evidence changed: ' + str(path))
        observed[path] = actual
        return actual

    def verify_sources(hashes):
        for name, expected in hashes.items():
            verify(resolve_source(name), expected)

    verify_sources(audit['source_sha256'])
    verify_sources(audit['evidence_sha256'])
    expected_source = {str(p.relative_to(args.run / 'source')): digest(p)
                       for folder in ('rtl', 'verilog')
                       for p in (args.run / 'source' / folder).rglob('*') if p.is_file()}
    require(audit['source_sha256'] == expected_source,
            'audit source set differs from the frozen selected source')
    gate_reports = {}
    for name in ('complete-unit-lint', 'parameter-matrix'):
        path = args.gates / (name + '.exit.json')
        report = read(path)
        completed(report, path)
        verify(path, audit['evidence_sha256'][str(path)])
        verify_sources(report['source_sha256'])
        log = args.gates / (name + '.log')
        verify(log, report['log_sha256'])
        require(audit['evidence_sha256'][str(log)] == report['log_sha256'],
                'gate log is not bound to audit: ' + name)
        gate_reports[name] = report
    matrix = read(args.matrix)
    retirement = read(args.retirement / 'results.json')
    suite = read(args.run / 'suite-results.json')
    for path, report in ((args.matrix, matrix),
                         (args.retirement / 'results.json', retirement),
                         (args.run / 'suite-results.json', suite)):
        completed(report, path)
        verify(path, audit['evidence_sha256'][str(path)])
    verify_sources(matrix['source_sha256'])
    verify_sources(retirement['source_sha256'])
    helpers = load_audit_helpers()
    helpers.verify_matrix_identity(matrix, args.run / 'source',
                                   [row['name'] for row in suite['cases']])
    helpers.verify_retirement_identity(retirement, args.run / 'source')
    require(all(row['passed'] and row['returncode'] == 0 for row in matrix['checks']),
            'failed matrix check')
    require(all(group['completed'] and group['passed'] and
                all(row['passed'] for row in group['results'])
                for group in matrix['functional']), 'failed matrix functional case')
    matrix_logs = sorted({resolve_source(row['log']) for row in matrix['checks']} |
                         {resolve_source(row['log']) for group in matrix['functional']
                          for row in group['results']})
    require(len(matrix_logs) == 624, 'matrix must contain 381 + 243 distinct logs')
    for log in matrix_logs:
        require(log.is_relative_to(args.matrix_root), 'matrix log escapes its root')
        verify(log, audit['evidence_sha256'][str(log)])
    matrix_reuse = {}
    uses_matrix_verifier = any(Path(x).name == 'verify_completed_matrix.py'
                              for x in gate_reports['parameter-matrix']['command'])
    require(not uses_matrix_verifier or args.matrix_verification is not None,
            'matrix revalidation gate requires its verification report')
    if args.matrix_verification:
        report = read(args.matrix_verification)
        completed(report, args.matrix_verification)
        verify(args.matrix_verification)
        require(report['matrix_rerun'] is False and report['makefile_is_matrix_dependency'] is False,
                'matrix revalidation scope differs')
        require(report['selected_candidate'] == args.run.name and
                report['original_matrix']['path'] == str(args.matrix), 'matrix revalidation target differs')
        verify(args.matrix, report['original_matrix']['sha256'])
        verify_sources(report['source_sha256'])
        verify_sources(report['supplemental_source_sha256'])
        verify_sources(report['verification_source_sha256'])
        verify_sources(report['evidence_sha256'])
        require(report['counts'] == dict(configurations=81, checks=381,
                    functional_configurations=9, functional_program_runs=243, distinct_logs=624),
                'matrix revalidation coverage differs')
        require(report['log_sha256'] == {str(p): observed[p] for p in matrix_logs},
                'matrix revalidation logs differ from audited matrix logs')
        require(report['makefile_edit']['reconstruction_verified'] is True and
                report['makefile_edit']['added_lines'] == 3 and
                report['makefile_edit']['original_sha256'] ==
                report['makefile_edit']['reconstructed_original_sha256'],
                'matrix revalidation omitted exact Makefile edit proof')
        command = gate_reports['parameter-matrix']['command']
        require(sum(Path(x).name == 'verify_completed_matrix.py' for x in command) == 1 and
                command.count('--out') == 1 and
                Path(command[command.index('--out') + 1]).resolve() == args.matrix_verification,
                'new matrix gate is not bound to the declared revalidation report')
        gate_text = (args.gates / 'parameter-matrix.log').read_text()
        require('VERIFICATION_SHA256=' + digest(args.matrix_verification) in gate_text and
                'VERIFIER_SHA256=' + digest(Path(__file__).with_name('verify_completed_matrix.py')) in gate_text,
                'matrix gate log does not bind the verifier and report hashes')
        original_gate = Path(report['original_gate']['path'])
        matrix_reuse['verification.json'] = args.matrix_verification
        require(len(report['executed_smoke_images_sha256']) == 18,
                'matrix revalidation does not bind 18 executed smoke images')
        for name, expected in report['executed_smoke_images_sha256'].items():
            path = Path(name).resolve()
            require(path.is_relative_to(args.matrix_root), 'smoke image escapes matrix root')
            verify(path, expected)
            matrix_reuse['executed-smoke-images/' + str(path.relative_to(args.matrix_root))] = path
        for name in ('parameter-matrix', 'complete-unit-lint'):
            path = original_gate.with_name(name + '.exit.json')
            receipt = read(path)
            require(receipt['completed'] is True and receipt['passed'] is False,
                    'historical Makefile gate is not a failed or drifted attempt')
            verify(path)
            log = path.with_name(name + '.log')
            verify(log, receipt['log_sha256'])
            matrix_reuse['historical/' + path.name] = path
            matrix_reuse['historical/' + log.name] = log
    if args.lint_top_fix:
        report = read(args.lint_top_fix / 'results.json')
        completed(report, args.lint_top_fix / 'results.json')
        require(len(report['checks']) == 3 and all(r['returncode'] == 0 and
                '--top-module' in r['command'] and 'rv32_completion_writeback_network' in r['command']
                for r in report['checks']), 'targeted completion lint repair did not pass')
        for path in sorted(args.lint_top_fix.iterdir()):
            require(path.suffix in ('.json', '.log') and path.is_file(), 'unexpected lint repair evidence')
            verify(path)
            matrix_reuse['targeted-lint/' + path.name] = path
    require(len(retirement['tests']) == 6 and
            all(row['passed'] for row in retirement['tests']), 'retirement incomplete')
    for path in sorted(args.retirement.glob('*.exit.json')):
        receipt = read(path)
        require(receipt['returncode'] == 0, 'failed retirement receipt: ' + str(path))
        verify(path)
        verify(path.with_name(path.name.replace('.exit.json', '.log')),
               receipt['log_sha256'])
    for row in retirement['tests']:
        log = args.retirement / (row['bench'] + '-' + str(row['seed']) + '.log')
        verify(log, row['log_sha256'])
        require('PASS core ' in log.read_text(), 'missing retirement PASS: ' + str(log))
    ppa = read(args.run / 'ppa/opt/report.json')
    metrics = dict(ipc_geomean=suite['ipc_geomean'], area_um2=ppa['area']['area_um2'],
                   fmax_mhz=ppa['timing']['estimated_fmax_mhz'])
    require(audit['metrics'] == metrics, 'audit metrics differ from the frozen reports')
    require(metrics['ipc_geomean'] > 1.12 and metrics['area_um2'] < 36000 and
            metrics['fmax_mhz'] >= 400, 'selected candidate fails strict IPC/area or 400 MHz')
    delivery_info = verify_delivery(args, helpers, verify, verify_sources)
    focused = {}
    for name, path in (('selector-strict', args.selector_focused),
                       ('selector-driver-controls', args.driver_controls),
                       ('archive-controls', args.archive_controls)):
        if path is None:
            continue
        report = read(path / 'results.json')
        completed(report, path / 'results.json')
        verify(path / 'results.json')
        if 'source_sha256' in report:
            verify_sources(report['source_sha256'])
        if 'driver_sha256' in report:
            verify(ROOT / 'tools/test_completion_cyclic_select.py', report['driver_sha256'])
        if 'cases' in report:
            require(all(row['actual_accepted'] == row['expected_accepted']
                        for row in report['cases']), 'driver selfcheck did not reject expected failures')
        if 'tests' in report:
            require(report['tests'] and all(row['passed'] is True for row in report['tests']),
                    'archive controls did not pass')
        for receipt_path in path.glob('*.exit.json'):
            receipt = read(receipt_path)
            verify(receipt_path)
            verify(receipt_path.with_name(receipt_path.name.replace('.exit.json', '.log')),
                   receipt['log_sha256'])
        if 'checks' in report:
            for row in report['checks']:
                require(row['passed'] is True, 'failed focused check')
                verify(path / (row['name'] + '.log'), row['log_sha256'])
        focused[name] = path
    historical = {}
    if args.historical_gates:
        for name in ('complete-unit-lint', 'parameter-matrix'):
            path = args.historical_gates / (name + '.exit.json')
            report = read(path)
            require(report.get('completed') is True and report.get('passed') is False and
                    report.get('returncode') == -15 and report.get('sources_unchanged') is False,
                    'historical gate is not the recorded stopped/source-drift attempt')
            verify(path)
            log = args.historical_gates / (name + '.log')
            verify(log, report['log_sha256'])
            historical['gates/' + path.name] = path
            historical['gates/' + log.name] = log
    if args.historical_matrix:
        report = read(args.historical_matrix)
        require(report.get('completed') is False or report.get('passed') is False,
                'historical matrix is not an incomplete/failed attempt')
        verify(args.historical_matrix)
        historical['parameter-matrix.json'] = args.historical_matrix
    return audit, gate_reports, matrix_logs, observed, delivery_info, focused, historical, matrix_reuse



def verify_delivery(args, helpers, verify, verify_sources):
    """Bind a completed native delivery to selected RTL and exact official input."""
    delivery_build = read(args.delivery / 'default-build.exit.json')
    completed(delivery_build, args.delivery / 'default-build.exit.json')
    verify_sources(delivery_build['source_sha256'])
    helpers.verify_rtl_identity(delivery_build['source_sha256'], args.run / 'source')
    verify(args.delivery / 'default-build.log', delivery_build['log_sha256'])
    smoke = read(args.delivery / 'stdin-smoke-02.json')
    completed(smoke, args.delivery / 'stdin-smoke-02.json')
    verify(args.delivery / 'stdin-smoke-02.json')
    verify(args.run / 'snapshot.json', smoke['source_snapshot_sha256'])
    verify(args.delivery / 'default-build.exit.json', smoke['default_build_receipt_sha256'])
    require(smoke['previous_attempt']['receipt'] == 'stdin-smoke.json',
            'unexpected previous delivery receipt')
    verify(args.delivery / 'stdin-smoke.json', smoke['previous_attempt']['sha256'])
    verify(args.code, smoke['code_sha256'])
    require(smoke['output_error'] is None and smoke['stdout'] == smoke['expected'],
            'delivery smoke output differs')
    snapshot = read(args.run / 'snapshot.json')
    case = Path(smoke['case']).resolve()
    require(case.parent == Path(snapshot['testcases']).resolve(),
            'delivery smoke case is outside the frozen testcase root')
    for name in ('program.data', 'expected.txt'):
        verify(case / name, snapshot['sha256'][str(case / name)])
    require(Path(smoke['stdin_file']).name == smoke['stdin_file'], 'invalid stdin filename')
    verify(args.delivery / smoke['stdin_file'], smoke['stdin_sha256'])
    recipe = smoke['stdin_recipe']
    require(recipe['method'] == 'official oj_io.prepare_case', 'unexpected stdin recipe')
    verify(case / 'program.data', recipe['program_data_sha256'])
    oj_io_path = Path(recipe['framework']).resolve() / 'scripts/oj_io.py'
    verify(oj_io_path, recipe['oj_io_sha256'])
    spec = importlib.util.spec_from_file_location('score104_oj_io', oj_io_path)
    oj_io = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oj_io)
    stdin, expected = oj_io.prepare_case(case, recipe['max_cycles'], recipe['latency'])
    require((args.delivery / smoke['stdin_file']).read_bytes() == stdin.encode() and
            smoke['expected'] == expected, 'stdin does not match the declared official recipe')
    delivery_info = dict(passed_receipt='stdin-smoke-02.json',
        excluded_previous_receipt='stdin-smoke.json', code_sha256=smoke['code_sha256'],
        stdin_file=smoke['stdin_file'], stdin_sha256=smoke['stdin_sha256'],
        oj_io_original=str(oj_io_path),
        scope='Default build and one native stdin smoke; earlier harness receipt retained, not counted as passing')
    return delivery_info

def make_tar(target, members):
    """Archive text evidence and verify every member without extracting it."""
    with target.open('wb') as raw:
        with gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as zipped:
            with tarfile.open(fileobj=zipped, mode='w') as archive:
                for name, item in sorted(members.items()):
                    source = Path(item['original'])
                    require(not source.is_symlink(), 'source symlink: ' + str(source))
                    info = archive.gettarinfo(str(source), arcname=name)
                    require(info.isfile(), 'not a regular archive member: ' + str(source))
                    info.uid = info.gid = 0
                    info.uname = info.gname = ''
                    info.mtime = 0
                    with source.open('rb') as stream:
                        archive.addfile(info, stream)
    with tarfile.open(target, 'r:gz') as archive:
        require(set(archive.getnames()) == set(members), 'archive member set mismatch')
        for member in archive:
            actual = hashlib.sha256(archive.extractfile(member).read()).hexdigest()
            require(actual == members[member.name]['sha256'], 'archive member hash mismatch')
    for item in members.values():
        require(digest(Path(item['original'])) == item['sha256'], 'source changed during tar')



def verify_index_target(args):
    """Do not attach qualification to a differently named selected candidate."""
    if args.index:
        require(args.index.is_file() and args.out.is_relative_to(args.index.parent),
                'archive must be under the existing index directory')
        require(read(args.index)['selected_candidate']['name'] == args.run.name,
                'index selected candidate differs from the archived run')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--gates', type=Path, required=True)
    parser.add_argument('--matrix', type=Path, required=True)
    parser.add_argument('--matrix-root', type=Path)
    parser.add_argument('--retirement', type=Path, required=True)
    parser.add_argument('--delivery', type=Path)
    parser.add_argument('--code', type=Path, default=ROOT / 'code')
    parser.add_argument('--selector-focused', type=Path)
    parser.add_argument('--driver-controls', type=Path)
    parser.add_argument('--archive-controls', type=Path)
    parser.add_argument('--matrix-verification', type=Path)
    parser.add_argument('--lint-top-fix', type=Path)
    parser.add_argument('--historical-gates', type=Path)
    parser.add_argument('--historical-matrix', type=Path)
    parser.add_argument('--audit', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--index', type=Path)
    args = parser.parse_args()
    for name, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, name, value.resolve())
    args.matrix_root = args.matrix_root or args.matrix.with_suffix('')
    args.delivery = args.delivery or args.run.with_name(args.run.name + '-delivery')
    require(not args.out.exists(), 'output already exists')
    verify_index_target(args)
    audit, gates, matrix_logs, observed, delivery_info, focused, historical, matrix_reuse = preflight(args)
    work = args.out.with_name(args.out.name + '.partial-' + uuid.uuid4().hex[:8])
    work.mkdir(parents=True)
    originals = {}

    def copy(source, relative):
        expected = digest(source)
        target = work / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        require(digest(source) == expected == digest(target), 'copy hash mismatch')
        originals[str(relative)] = dict(original=str(source), sha256=expected)
        return target

    def member(path):
        return dict(original=str(path), sha256=digest(path), bytes=path.stat().st_size)

    try:
        package_script = ROOT / 'experiments/ipc112_20261022/package_evidence.py'
        command = [sys.executable, '-B', str(package_script), '--run', str(args.run),
                   '--out', str(work / 'frozen-run'), '--require-ipc-area']
        start = time.monotonic()
        process = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=180)
        (work / 'package.log').write_text(process.stdout + process.stderr)
        save(work / 'package.exit.json', dict(command=command, returncode=process.returncode,
             timeout_seconds=180, elapsed_seconds=time.monotonic() - start,
             script_sha256=digest(package_script), log_sha256=digest(work / 'package.log')))
        require(process.returncode == 0, 'frozen run package verification failed')
        package = read(work / 'frozen-run/manifest.json')
        require(package['ipc_area_verified'] is True, 'package omitted IPC/area verification')
        for name, expected in package['files_sha256'].items():
            require(digest(work / 'frozen-run' / name) == expected, 'package artifact drift')
        copy(args.audit, 'final-audit.json')
        copy(args.matrix, 'parameter-matrix.json')
        for name in gates:
            for suffix in ('.exit.json', '.log'):
                copy(args.gates / (name + suffix), Path('gates') / (name + suffix))
        for path in sorted(args.retirement.iterdir()):
            if path.is_file() and path.suffix in ('.json', '.log', '.words', '.trace', '.result'):
                copy(path, Path('retirement') / path.name)
        for name in ('default-build.exit.json', 'default-build.log',
                     'stdin-smoke.json', 'stdin-smoke-02.json', delivery_info['stdin_file']):
            copy(args.delivery / name, Path('delivery') / name)
        copy(Path(delivery_info['oj_io_original']), 'delivery/oj_io.py')
        for name, path in historical.items():
            copy(path, Path('historical-stopped') / name)
        if historical:
            save(work / 'historical-stopped/status.json', dict(passed=False,
                 status='stopped_for_driver_fix', qualified=False,
                 reason='The negative-control driver previously accepted a watchdog FAIL prefix. Root stopped the old gates after its correction; exit -15 and source drift are preserved, not counted as passing.'))
        for name, path in matrix_reuse.items():
            copy(path, Path('matrix-revalidation') / name)
        if matrix_reuse:
            save(work / 'matrix-revalidation/scope.json', dict(matrix_rerun=False,
                 historical_gates_qualified=False,
                 targeted_lint_scope='Recorded three-command repair check; original report has no source hash. Full new unit/lint gate is the qualification evidence.',
                 scope='Exact completed matrix dependencies, coverage and logs were revalidated after only three Makefile lint top-module additions. Original failed or source-drift gates are retained, never counted as passing.'))
        focused_members = {}
        for name, path in focused.items():
            copy(path / 'results.json', Path('focused') / name / 'results.json')
            members = {p.name: member(p) for p in sorted(path.iterdir())
                       if p.is_file() and not p.is_symlink() and
                       p.suffix in ('.json', '.log', '.v', '.py')}
            make_tar(work / 'focused' / name / 'raw-evidence.tar.gz', members)
            save(work / 'focused' / name / 'members.json', members)
            focused_members[name] = dict(original_root=str(path), files=len(members),
                                         scope='Final focused evidence; do not add historical precursor counts')
        matrix_members = {str(path.relative_to(args.matrix_root)): member(path)
                          for path in matrix_logs}
        make_tar(work / 'matrix-logs.tar.gz', matrix_members)
        save(work / 'matrix-log-members.json', matrix_members)
        maintenance = {}
        for gate in gates.values():
            for name, expected in gate['source_sha256'].items():
                path = resolve_source(name)
                if not path.is_relative_to(ROOT):
                    continue
                relative = path.relative_to(ROOT)
                if relative.parts[0] in ('rtl', 'verilog'):
                    continue
                require(digest(path) == expected, 'maintenance source drift: ' + name)
                maintenance[str(relative)] = member(path)
        for name in ('measure.py', 'audit_final.py', 'test_audit_final.py',
                     'package_evidence.py', 'test_package_evidence.py', 'qualify_retirement.py'):
            path = ROOT / 'experiments/ipc112_20261022' / name
            maintenance[str(path.relative_to(ROOT))] = member(path)
        maintenance[str(Path(__file__).resolve().relative_to(ROOT))] = member(Path(__file__).resolve())
        control_script = Path(__file__).with_name('test_archive_final_qualification.py')
        maintenance[str(control_script.resolve().relative_to(ROOT))] = member(control_script)
        matrix_verifier = Path(__file__).with_name('verify_completed_matrix.py')
        maintenance[str(matrix_verifier.resolve().relative_to(ROOT))] = member(matrix_verifier)
        make_tar(work / 'maintenance-sources.tar.gz', maintenance)
        save(work / 'maintenance-sources.json', dict(scope='Gate-hashed tests, tools and Makefile plus audit/archive tools; RTL and framework are in frozen-run',
             files=maintenance, archive_sha256=digest(work / 'maintenance-sources.tar.gz')))
        large = dict(package['large_raw_files_retained'])
        for base in (args.matrix_root, args.retirement):
            for path in base.rglob('*'):
                if path.is_file() and not path.is_symlink() and (
                        path.stat().st_size > 1000000 or path.suffix == '.vvp' or
                        path.name in ('sim', 'core_tb')) and path.suffix != '.log':
                    large[str(path)] = digest(path)
        large[str(args.run / 'official/sim')] = digest(args.run / 'official/sim')
        large[str(args.code)] = digest(args.code)
        save(work / 'external-generated-files.json', dict(scope='Retained externally; no binaries, mapped netlists or compiler objects copied into archive', files_sha256=large))
        for path, expected in observed.items():
            require(digest(path) == expected, 'verified evidence changed during archive: ' + str(path))
        target_met = audit['metrics']['fmax_mhz'] >= 500
        qualification = dict(completed=True, archive_integrity_verified=True,
            local_400mhz_qualification_passed=True, full_goal_qualified=target_met,
            scope=audit['scope'], selected_candidate=args.run.name,
            audit_targets=audit['targets'], metrics=audit['metrics'],
            score104_target=dict(ipc_geomean_exclusive_min=1.12, area_um2_exclusive_max=36000,
                                 fmax_mhz_min=500, met=target_met),
            official_programs=25, matrix_checks=381, matrix_program_runs=243,
            selected_retirement_traces=6, source_sha256=audit['source_sha256'],
            original_audit=dict(path=str(args.audit), sha256=digest(args.audit)),
            delivery=delivery_info,
            focused_evidence=focused_members, historical_records_qualified=False,
            matrix_revalidation=(dict(report='matrix-revalidation/verification.json',
                 sha256=digest(args.matrix_verification), matrix_rerun=False)
                 if args.matrix_verification else None),
            original_files=originals, maintenance_source_files=len(maintenance),
            matrix_log_files=len(matrix_members), external_generated_files=len(large),
            files_sha256={str(path.relative_to(work)): digest(path)
                          for path in sorted(work.rglob('*')) if path.is_file()})
        save(work / 'qualification.json', qualification)
        for name, expected in qualification['files_sha256'].items():
            require(digest(work / name) == expected, 'final archive hash mismatch: ' + name)
        work.rename(args.out)
    except Exception as error:
        save(work / 'archive-failure.json', dict(completed=False, passed=False,
             error=type(error).__name__ + ': ' + str(error)))
        raise
    if args.index:
        index = read(args.index)
        index['final_qualification'] = dict(path=str((args.out / 'qualification.json').relative_to(args.index.parent)),
            sha256=digest(args.out / 'qualification.json'), local_400mhz_qualification_passed=True,
            full_goal_qualified=target_met, metrics=audit['metrics'])
        index['local_400mhz_qualification_passed'] = True
        index['full_goal_qualified'] = target_met
        index['selected_candidate'].update(qualification_status='complete_for_400mhz',
            qualification_artifact=index['final_qualification']['path'],
            full_goal_qualified=target_met)
        index['files_sha256'] = {str(path.relative_to(args.index.parent)): digest(path)
                                for path in sorted(args.index.parent.rglob('*'))
                                if path.is_file() and path != args.index}
        save(args.index, index)
    print(json.dumps(dict(archive=str(args.out), local_400mhz_qualification_passed=True,
                         score104_target_met=target_met, metrics=audit['metrics'],
                         files=len(qualification['files_sha256']), matrix_logs=len(matrix_members))))


if __name__ == '__main__':
    main()
