#!/usr/bin/env python3
"""Exercise archive guards with synthetic files and the unchanged audit helpers."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('archive_under_test',
                                             HERE / 'archive_final_qualification.py')
archive = importlib.util.module_from_spec(spec)
spec.loader.exec_module(archive)
sys.path.insert(0, str(HERE))
import verify_completed_matrix as matrix_verifier


def expect_failure(function, message):
    try:
        function()
    except ValueError as error:
        if message not in str(error):
            raise AssertionError('wrong rejection: ' + str(error)) from error
        return str(error)
    raise AssertionError('invalid evidence was accepted')


def delivery_fixture(base, framework):
    run = base / 'selected'
    delivery = base / 'delivery'
    case = base / 'testcases/fixture'
    for path in (run / 'source/rtl', run / 'source/verilog', delivery, case,
                 base / 'framework/scripts'):
        path.mkdir(parents=True)
    rtl = run / 'source/rtl/minimal.v'
    rtl.write_text('module minimal; endmodule\n')
    (run / 'source/verilog/filelist.f').write_text('../rtl/minimal.v\n')
    (case / 'program.data').write_text('@0\n13 00 00 00\n')
    (case / 'expected.txt').write_text('0\n')
    (delivery / 'default-build.log').write_text('synthetic build completed\n')
    (base / 'code').write_text('synthetic executable identity only\n')
    oj_io = base / 'framework/scripts/oj_io.py'
    shutil.copy2(framework / 'scripts/oj_io.py', oj_io)
    build = dict(completed=True, passed=True, sources_unchanged=True, returncode=0,
                 source_sha256={str(rtl): archive.digest(rtl)},
                 log_sha256=archive.digest(delivery / 'default-build.log'))
    archive.save(delivery / 'default-build.exit.json', build)
    archive.save(delivery / 'stdin-smoke.json', dict(completed=True, passed=False,
                 reason='synthetic previous harness failure'))
    archive.save(run / 'snapshot.json', dict(testcases=str(case.parent),
                 sha256={str(case / name): archive.digest(case / name)
                         for name in ('program.data', 'expected.txt')}))
    (delivery / 'fixture.stdin').write_text('CPU2026-OJ 1\n10000000 10\n@0\n13 00 00 00\n')
    smoke = dict(completed=True, passed=True, returncode=0, output_error=None,
                 stdout='0\n', expected='0\n', case=str(case),
                 source_snapshot_sha256=archive.digest(run / 'snapshot.json'),
                 default_build_receipt_sha256=archive.digest(delivery / 'default-build.exit.json'),
                 previous_attempt=dict(receipt='stdin-smoke.json',
                     sha256=archive.digest(delivery / 'stdin-smoke.json')),
                 code_sha256=archive.digest(base / 'code'), stdin_file='fixture.stdin',
                 stdin_sha256=archive.digest(delivery / 'fixture.stdin'),
                 stdin_recipe=dict(method='official oj_io.prepare_case',
                     framework=str(base / 'framework'), max_cycles=10000000, latency=10,
                     oj_io_sha256=archive.digest(oj_io),
                     program_data_sha256=archive.digest(case / 'program.data')))
    archive.save(delivery / 'stdin-smoke-02.json', smoke)
    args = SimpleNamespace(run=run, delivery=delivery, code=base / 'code')

    def verify(path, expected=None):
        value = archive.digest(path)
        archive.require(expected is None or expected == value,
                        'hash mismatch: ' + str(path))
        return value

    def verify_sources(hashes):
        for name, expected in hashes.items():
            verify(Path(name), expected)

    def check():
        return archive.verify_delivery(args, archive.load_audit_helpers(), verify,
                                       verify_sources)

    return args, smoke, build, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--framework', type=Path,
                        default=ROOT.parent / 'RISC-V-CPU-2026')
    args = parser.parse_args()
    archive.require(not args.out.exists(), 'results already exist')
    results = []
    with tempfile.TemporaryDirectory(prefix='score104-archive-controls-') as temporary:
        base = Path(temporary).resolve()

        def run(name, function):
            try:
                detail = function()
                results.append(dict(name=name, passed=True, detail=detail))
            except Exception as error:
                results.append(dict(name=name, passed=False,
                                    error=type(error).__name__ + ': ' + str(error)))

        run('completed-positive', lambda: archive.completed(
            dict(completed=True, passed=True, sources_unchanged=True, returncode=0), 'fixture'))
        for field, value in (('completed', False), ('passed', False),
                             ('sources_unchanged', False), ('returncode', 1)):
            report = dict(completed=True, passed=True, sources_unchanged=True, returncode=0)
            report[field] = value
            run('reject-' + field, lambda report=report: expect_failure(
                lambda: archive.completed(report, 'fixture'),
                {'sources_unchanged': 'source drift', 'returncode': 'failed process'}.get(
                    field, 'incomplete or failed')))

        def tar_test(bad=False):
            source = base / ('bad-source' if bad else 'source')
            source.write_text('source evidence\n')
            item = dict(original=str(source), sha256='0' * 64 if bad else archive.digest(source))
            call = lambda: archive.make_tar(source.with_suffix('.tar.gz'), {'member': item})
            return expect_failure(call, 'archive member hash mismatch') if bad else call()

        run('tar-content-positive', tar_test)
        run('reject-tar-member-hash', lambda: tar_test(True))

        def delivery_test(name, mutation=None, expected=None):
            fixture, smoke, build, check = delivery_fixture(base / name, args.framework)
            if mutation:
                mutation(fixture, smoke, build)
                archive.save(fixture.delivery / 'stdin-smoke-02.json', smoke)
            return expect_failure(check, expected) if expected else check()

        run('delivery-positive', lambda: delivery_test('positive'))

        def wrong_rtl(fixture, smoke, build):
            alternate = fixture.run.parent / 'other/rtl/minimal.v'
            alternate.parent.mkdir(parents=True)
            alternate.write_text('module minimal; wire different; endmodule\n')
            build['source_sha256'] = {str(alternate): archive.digest(alternate)}
            archive.save(fixture.delivery / 'default-build.exit.json', build)
            smoke['default_build_receipt_sha256'] = archive.digest(
                fixture.delivery / 'default-build.exit.json')

        run('reject-other-rtl-with-consistent-receipt', lambda: delivery_test(
            'wrong-rtl', wrong_rtl, 'RTL identity hashes differ'))

        def tamper_stdin(fixture, smoke, build):
            (fixture.delivery / smoke['stdin_file']).write_text('CPU2026-OJ 1\n10000000 10\n@0\nff\n')

        run('reject-stdin-hash', lambda: delivery_test('stdin-hash', tamper_stdin, 'hash mismatch'))

        def tamper_stdin_and_hash(fixture, smoke, build):
            tamper_stdin(fixture, smoke, build)
            smoke['stdin_sha256'] = archive.digest(fixture.delivery / smoke['stdin_file'])

        run('reject-stdin-content-with-consistent-hash', lambda: delivery_test(
            'stdin-content', tamper_stdin_and_hash, 'stdin does not match'))
        run('reject-stdin-recipe-latency', lambda: delivery_test(
            'latency', lambda f, s, b: s['stdin_recipe'].update(latency=11), 'stdin does not match'))
        run('reject-stdin-serializer-hash', lambda: delivery_test(
            'serializer', lambda f, s, b: s['stdin_recipe'].update(oj_io_sha256='0' * 64),
            'hash mismatch'))
        run('reject-stdin-filename-escape', lambda: delivery_test(
            'stdin-path', lambda f, s, b: s.update(stdin_file='../fixture.stdin'),
            'invalid stdin filename'))
        run('reject-case-outside-frozen-root', lambda: delivery_test(
            'case-root', lambda f, s, b: s.update(case=str(f.run.parent / 'other/fixture')),
            'outside the frozen testcase root'))
        run('reject-program-recipe-hash', lambda: delivery_test(
            'program-hash', lambda f, s, b: s['stdin_recipe'].update(program_data_sha256='0' * 64),
            'hash mismatch'))
        run('reject-default-build-receipt-hash', lambda: delivery_test(
            'build-receipt', lambda f, s, b: s.update(default_build_receipt_sha256='0' * 64),
            'hash mismatch'))

        index = base / 'evidence/index.json'
        index.parent.mkdir()
        archive.save(index, dict(selected_candidate=dict(name='selected')))
        index_args = SimpleNamespace(index=index, out=index.parent / 'archive', run=base / 'selected')
        run('index-positive', lambda: archive.verify_index_target(index_args))
        run('reject-index-candidate-mismatch', lambda: expect_failure(
            lambda: archive.verify_index_target(SimpleNamespace(
                index=index, out=index.parent / 'archive', run=base / 'other')),
            'selected candidate differs'))
        run('reject-index-output-outside-root', lambda: expect_failure(
            lambda: archive.verify_index_target(SimpleNamespace(
                index=index, out=base / 'elsewhere', run=base / 'selected')),
            'under the existing index'))

        def incomplete_audit():
            audit = base / 'incomplete-audit.json'
            archive.save(audit, dict(completed=False, passed=False))
            output = base / 'must-not-exist'
            command = [sys.executable, '-B', str(HERE / 'archive_final_qualification.py')]
            for option in ('run', 'gates', 'matrix', 'retirement'):
                command += ['--' + option, str(base / option)]
            command += ['--audit', str(audit), '--out', str(output)]
            process = subprocess.run(command, capture_output=True, text=True, timeout=15)
            if process.returncode == 0 or output.exists() or list(base.glob('must-not-exist.partial-*')):
                raise AssertionError('incomplete audit created an archive')
            if 'incomplete or failed report' not in process.stderr:
                raise AssertionError('unexpected rejection: ' + process.stderr)
            return 'rejected before creating final or partial archive'

        run('reject-incomplete-audit-before-output', incomplete_audit)

        original = b'all:\n\ttrue\n'
        addition = b'\t\t--top-module rv32_completion_writeback_network \\\n'
        original_hash = hashlib.sha256(original).hexdigest()
        run('makefile-exact-three-lines-positive', lambda: matrix_verifier.verify_makefile_edit(
            original + addition * 3, original_hash))
        run('reject-makefile-only-two-lines', lambda: expect_failure(
            lambda: matrix_verifier.verify_makefile_edit(original + addition * 2, original_hash),
            'exactly three'))
        run('reject-makefile-unrelated-edit', lambda: expect_failure(
            lambda: matrix_verifier.verify_makefile_edit(original + addition * 3 + b'# extra\n', original_hash),
            'not exactly'))
        run('matrix-zero-fail-summary-positive', lambda: matrix_verifier.check_log(
            'PASS FE=1 BE=1 fixture cycles=1\nResults: 27 passed, 0 failed; fixture.json\n', 'fixture'))
        for text in ('FAIL watchdog', '%Error: unsupported', 'Results: 26 passed, 1 failed; fixture.json',
                     'TimeoutExpired: timed out'):
            run('reject-matrix-log-' + text.split()[0], lambda text=text: expect_failure(
                lambda: matrix_verifier.check_log(text, 'fixture'), 'unexpected failure diagnostic'))
        input_group = dict(max_cycles=100, latency=10)
        input_row = dict(case='smoke_fixture', expected=42,
                         input_sha256=hashlib.sha256(b'CPU2026-OJ 1\n100 10\n@0\n00\n').hexdigest())
        run('matrix-executed-input-positive', lambda: matrix_verifier.verify_input_identity(
            input_row, input_group, '@0\n00\n', 42))
        run('reject-matrix-executed-image', lambda: expect_failure(
            lambda: matrix_verifier.verify_input_identity(input_row, input_group, '@0\n01\n', 42),
            'executed input identity differs'))
        run('reject-matrix-executed-latency', lambda: expect_failure(
            lambda: matrix_verifier.verify_input_identity(input_row, dict(max_cycles=100, latency=11),
                                                          '@0\n00\n', 42),
            'executed input identity differs'))
        run('reject-matrix-expected-answer', lambda: expect_failure(
            lambda: matrix_verifier.verify_input_identity(input_row, input_group, '@0\n00\n', 43),
            'expected result identity differs'))

    passed = all(row['passed'] for row in results)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    archive.save(args.out, dict(completed=True, passed=passed,
        scope='Synthetic archive, delivery and matrix revalidation controls only; delivery checks call the unchanged audit RTL identity helper and a copied official serializer. No CPU simulation or PPA is performed.',
        source_sha256={str(path): archive.digest(path) for path in (
            Path(__file__).resolve(), HERE / 'archive_final_qualification.py',
            HERE / 'verify_completed_matrix.py',
            ROOT / 'experiments/ipc112_20261022/audit_final.py',
            args.framework.resolve() / 'scripts/oj_io.py')},
        tests=results))
    print(json.dumps(dict(completed=True, passed=passed, tests=len(results), out=str(args.out))))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
