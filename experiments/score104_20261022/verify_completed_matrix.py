#!/usr/bin/env python3
"""Revalidate a completed matrix after a Makefile-only lint entry change."""
import argparse
import hashlib
import importlib.util
import re
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive_final_qualification as archive

ROOT = archive.ROOT


def verify_makefile_edit(content, original_hash):
    addition = b'\t\t--top-module rv32_completion_writeback_network \\\n'
    archive.require(content.count(addition) == 3, 'expected exactly three completion top-module lines')
    reconstructed = hashlib.sha256(content.replace(addition, b'')).hexdigest()
    archive.require(reconstructed == original_hash,
                    'Makefile drift is not exactly the three completion lint top-module additions')
    return dict(added_lines=3, original_sha256=original_hash,
                current_sha256=hashlib.sha256(content).hexdigest(),
                reconstructed_original_sha256=reconstructed,
                reconstruction_verified=True)


def check_log(text, label):
    """Matrix runs contain no expected negative cases."""
    for line in text.splitlines():
        if re.fullmatch(r'Results: \d+ passed, 0 failed; .+', line):
            continue
        archive.require(not re.search(r'\b(?:fail(?:ed|ure)?|fatal|error|timeout)\b|timed out|Traceback',
                                      line, re.IGNORECASE),
                        'unexpected failure diagnostic in ' + str(label) + ': ' + line[:240])


def command_value(command, option):
    archive.require(command.count(option) == 1, 'missing or repeated matrix option: ' + option)
    index = command.index(option)
    archive.require(index + 1 < len(command), 'missing option value: ' + option)
    return command[index + 1]


def verify_input_identity(row, group, image, expected):
    data = 'CPU2026-OJ 1\n{} {}\n{}\n'.format(group['max_cycles'], group['latency'], image.rstrip())
    archive.require(hashlib.sha256(data.encode()).hexdigest() == row['input_sha256'],
                    'executed input identity differs: ' + row['case'])
    archive.require(row['expected'] == expected, 'expected result identity differs: ' + row['case'])


def verify(args):
    helpers = archive.load_audit_helpers()
    observed = {}

    def observe(path, expected=None):
        path = path.resolve()
        actual = archive.digest(path)
        archive.require(expected is None or actual == expected, 'hash mismatch: ' + str(path))
        archive.require(path not in observed or observed[path] == actual,
                        'file changed during verification: ' + str(path))
        observed[path] = actual
        return actual

    report = archive.read(args.matrix)
    archive.completed(report, args.matrix)
    observe(args.matrix)
    snapshot_path = args.run / 'snapshot.json'
    snapshot = archive.read(snapshot_path)
    observe(snapshot_path)
    testcase_root = Path(snapshot['testcases']).resolve()
    supplemental_sources = {}
    for name in ('build.py', 'fakeram.py', 'toolchain.py', 'oj_io.py'):
        frozen = args.run / 'framework/scripts' / name
        live = args.framework / 'scripts' / name
        expected = snapshot['sha256'][str(frozen)]
        observe(frozen, expected)
        supplemental_sources[str(live)] = observe(live, expected)
    spec = importlib.util.spec_from_file_location('matrix_official_io', args.framework / 'scripts/oj_io.py')
    oj_io = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(oj_io)
    suite_path = args.run / 'suite-results.json'
    suite = archive.read(suite_path)
    archive.completed(suite, suite_path)
    observe(suite_path)
    archive.require(len(suite['cases']) == 25, 'expected 25 selected official programs')
    helpers.verify_matrix_identity(report, args.run / 'source', [r['name'] for r in suite['cases']])
    archive.require(len(report['checks']) == 381 and len(report['functional']) == 9,
                    'matrix scope is not 381 checks and nine functional configurations')
    sources = {}
    for name, expected in report['source_sha256'].items():
        path = archive.resolve_source(name)
        archive.require(path not in sources, 'duplicate normalized dependency: ' + name)
        sources[path] = observe(path, expected)
    archive.require(ROOT / 'Makefile' not in sources, 'Makefile is an actual matrix dependency')
    source_rtl, headers = helpers.selected_sources(args.run / 'source')
    expected_sources = {p.resolve() for p in source_rtl + headers + [
        args.framework / 'scripts/ram/sram_fakeram.sv', args.framework / 'scripts/sim.cpp',
        ROOT / 'tb/rv32_cpu_core_width_tb.v'] + sorted((ROOT / 'tools').glob('*.py'))}
    archive.require(set(sources) == expected_sources,
                    'actual matrix dependency set differs from the unchanged driver recipe')
    original_gate = archive.read(args.original_gate)
    archive.require(original_gate.get('completed') is True and original_gate.get('returncode') == 0,
                    'original matrix process is incomplete or failed')
    observe(args.original_gate)
    original_log = args.original_gate.with_name(
        args.original_gate.name.replace('.exit.json', '.log'))
    observe(original_log, original_gate['log_sha256'])
    original_text = original_log.read_text()
    check_log(original_text, original_log)
    archive.require('PASS parameter matrix; ' + str(args.matrix) in original_text,
                    'original matrix gate lacks the exact completed matrix PASS')
    command = original_gate['command']
    archive.require(sum(Path(x).name == 'run_parameter_matrix.py' for x in command) == 1,
                    'original gate did not invoke the matrix driver')
    for option, expected in (('--filelist', args.run / 'source/verilog/filelist.f'),
                             ('--report', args.matrix), ('--build-root', args.matrix_root),
                             ('--framework', args.framework), ('--testcases', testcase_root)):
        archive.require(archive.resolve_source(command_value(command, option)) == expected,
                        'original gate target differs: ' + option)
    archive.require('--all-performance' in command, 'original gate omitted all performance cases')
    changed = {}
    for name, old_hash in original_gate['source_sha256'].items():
        path = archive.resolve_source(name)
        current = observe(path)
        if current != old_hash:
            changed[str(path)] = dict(original_sha256=old_hash, current_sha256=current)
    archive.require(set(changed) == {str(ROOT / 'Makefile')},
                    'original gate has source drift beyond the Makefile lint entry')
    archive.require(original_gate.get('passed') is False and
                    original_gate.get('sources_unchanged') is False,
                    'original source-drift receipt is inconsistent')
    makefile_edit = verify_makefile_edit((ROOT / 'Makefile').read_bytes(),
        changed[str(ROOT / 'Makefile')]['original_sha256'])

    logs = {}

    def verify_log(row):
        path = archive.resolve_source(row['log'])
        archive.require(path.is_relative_to(args.matrix_root), 'log escapes matrix root')
        archive.require(str(path) not in logs, 'duplicate matrix log: ' + str(path))
        logs[str(path)] = observe(path)
        text = path.read_text()
        check_log(text, path)
        return text

    for row in report['checks']:
        archive.require(row.get('passed') is True and row.get('returncode') == 0 and
                        row.get('error') is None, 'failed matrix check: ' + row['stage'])
        text = verify_log(row)
        if row['stage'].startswith('retirement-'):
            marker = 'PASS core FE={FE_WIDTH} BE={BE_WIDTH} PHYS={PHYS_REGS} ROB={ROB_ENTRIES} seed={seed} '.format(**row)
            archive.require(text.count(marker) == 1, 'missing or duplicate retirement PASS')
    smoke_images = {}
    for group in report['functional']:
        archive.completed(group, 'matrix functional group')
        archive.require(len(group['results']) == 27, 'functional group does not have 27 programs')
        archive.require(group['max_cycles'] == report['max_cycles'] and group['latency'] == report['latency'],
                        'functional input limits differ from the matrix')
        for row in group['results']:
            archive.require(row.get('passed') is True and row.get('error') is None and
                            isinstance(row.get('cycles'), int) and row['cycles'] > 0,
                            'failed functional program: ' + row['case'])
            text = verify_log(row)
            expected = str(row['expected']) + '\nCPU2026 cycles=' + str(row['cycles']) + '\n'
            archive.require(text == expected, 'functional output/cycles differ: ' + row['case'])
            if row['case'] in ('smoke_accumulate', 'smoke_core_ooo'):
                name = row['case'][6:]
                config_root = args.matrix_root / '{}x{}-p{}-r{}'.format(
                    row['fe_width'], row['be_width'], row['phys_regs'], row['rob_entries'])
                image_path = config_root / 'images' / (name + '-widths') / (name + '.image')
                smoke_images[str(image_path)] = observe(image_path)
                verify_input_identity(row, group, image_path.read_text(), 5050 if name == 'accumulate' else 42)
            else:
                case = testcase_root / row['case']
                for name in ('program.data', 'expected.txt'):
                    observe(case / name, snapshot['sha256'][str(case / name)])
                data, answer = oj_io.prepare_case(case, group['max_cycles'], group['latency'])
                archive.require(hashlib.sha256(data.encode()).hexdigest() == row['input_sha256'] and
                                int(answer.strip()) == row['expected'],
                                'official executed input/expected identity differs: ' + row['case'])
    archive.require(len(logs) == 624, 'expected 624 distinct matrix logs')
    script_paths = [Path(__file__).resolve(), Path(archive.__file__).resolve(),
                    ROOT / 'experiments/ipc112_20261022/audit_final.py']
    verifier_sources = {str(path): observe(path) for path in script_paths}
    for path, expected in observed.items():
        archive.require(archive.digest(path) == expected, 'evidence changed during verification: ' + str(path))
    return dict(completed=True, passed=True, sources_unchanged=True,
        scope='Revalidation of an already completed matrix, not a matrix rerun. Recorded build dependencies, frozen framework script identity, exact executed input bytes, coverage and raw logs are checked. The original process succeeded; its broad gate failed only because of the three-line Makefile lint edit.',
        matrix_rerun=False, selected_candidate=args.run.name,
        original_matrix=dict(path=str(args.matrix), sha256=observed[args.matrix]),
        original_gate=dict(path=str(args.original_gate), sha256=observed[args.original_gate],
                           passed=original_gate['passed'], sources_unchanged=original_gate['sources_unchanged'],
                           returncode=original_gate['returncode']),
        makefile_is_matrix_dependency=False, original_gate_drift=changed,
        makefile_edit=makefile_edit,
        dependency_recipe='run_parameter_matrix.py: selected RTL, adjacent headers, framework RAM and sim.cpp, width TB and tools/*.py. Root Makefile is not in this set.',
        supplemental_source_sha256=supplemental_sources,
        executed_smoke_images_sha256=smoke_images,
        historical_dependency_limit='The original matrix did not record start/end hashes of smoke C sources, startup.S, link.ld or runtime.c. Saved smoke image bytes are instead bound to each executed input_sha256; this report does not claim historical C/runtime source identity.',
        counts=dict(configurations=81, checks=381, functional_configurations=9,
                    functional_program_runs=243, distinct_logs=624),
        source_sha256={str(path): value for path, value in sources.items()},
        verification_source_sha256=verifier_sources,
        log_sha256=logs, evidence_sha256={str(path): value for path, value in observed.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--matrix', type=Path, required=True)
    parser.add_argument('--matrix-root', type=Path)
    parser.add_argument('--original-gate', type=Path, required=True)
    parser.add_argument('--framework', type=Path, default=ROOT.parent / 'RISC-V-CPU-2026')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    for name, value in vars(args).items():
        if isinstance(value, Path):
            setattr(args, name, value.resolve())
    args.matrix_root = args.matrix_root or args.matrix.with_suffix('')
    archive.require(not args.out.exists(), 'verification output already exists')
    try:
        result = verify(args)
    except Exception as error:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        archive.save(args.out, dict(completed=True, passed=False, matrix_rerun=False,
                                   error=type(error).__name__ + ': ' + str(error)))
        raise
    args.out.parent.mkdir(parents=True, exist_ok=True)
    archive.save(args.out, result)
    print('PASS completed matrix revalidation; 381 checks, 243 program runs, 624 logs; ' + str(args.out))
    print('VERIFICATION_SHA256=' + archive.digest(args.out))
    print('VERIFIER_SHA256=' + archive.digest(Path(__file__).resolve()))


if __name__ == '__main__':
    main()
