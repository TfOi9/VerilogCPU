#!/usr/bin/env python3
"""Exercise packaging integrity on private clones; never alter the real run."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    path.write_text(json.dumps(value, indent=2)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--script', type=Path, required=True)
    parser.add_argument('--real-run', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    script, real, out = args.script.resolve(), args.real_run.resolve(), args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    original = {str(p): digest(p) for p in real.rglob('*') if p.is_file() and
                '/official/' not in str(p) and '/ppa/' not in str(p)}
    real_suite = json.loads((real/'suite-results.json').read_text())
    expected_ipc = real_suite['ipc_geomean']
    result = dict(completed=False, passed=False, synthetic_controls=True,
                  script_sha256=digest(script), original_source_unchanged=False, tests=[])

    def rebase(value, run):
        if isinstance(value, str):
            return str(run)+value[len(str(real)):] if value.startswith(str(real)) else value
        if isinstance(value, list):
            return [rebase(item, run) for item in value]
        if isinstance(value, dict):
            return {rebase(key, run): rebase(item, run) for key, item in value.items()}
        return value

    def clone(name):
        run = out/name/'synthetic-run'
        run.mkdir(parents=True)
        for path in real.iterdir():
            if path.is_file() and path.suffix in ('.json', '.log', '.py'):
                shutil.copy2(path, run/path.name)
        for folder in ('source', 'framework'):
            shutil.copytree(real/folder, run/folder)
        (run/'official').mkdir()
        shutil.copy2(real/'official/sim', run/'official/sim')
        (run/'ppa/opt').mkdir(parents=True)
        shutil.copy2(real/'ppa/opt/report.json', run/'ppa/opt/report.json')
        shutil.copytree(real/'ppa/opt/ram', run/'ppa/opt/ram',
                        ignore=shutil.ignore_patterns('prepared.json'))
        for path in list(run.glob('*.json'))+[run/'ppa/opt/report.json']:
            save(path, rebase(json.loads(path.read_text()), run))
        bind_snapshot(run)
        return run

    def bind_snapshot(run):
        for phase in ('screen', 'suite', 'ppa'):
            path = run/(phase+'-results.json')
            report = json.loads(path.read_text())
            report['snapshot_sha256'] = digest(run/'snapshot.json')
            save(path, report)

    def change_report(run, mutate):
        raw = run/'ppa/opt/report.json'
        report = json.loads(raw.read_text())
        mutate(report)
        save(raw, report)
        path = run/'ppa-results.json'
        receipt = json.loads(path.read_text())
        receipt['report'] = report
        save(path, receipt)

    def check(name, run, error=None, optimized=False):
        package = out/name/'package'
        package.parent.mkdir(parents=True, exist_ok=True)
        command = ['timeout', '-k', '5', '60', sys.executable, '-B']
        if optimized:
            command.append('-O')
        command += [str(script), '--run', str(run), '--out', str(package), '--require-ipc-area']
        started = time.monotonic()
        process = subprocess.run(command, capture_output=True, text=True)
        log = package.parent/'run.log'
        log.write_text(process.stdout+process.stderr)
        if error:
            assert process.returncode not in (0, 124, 137), log
            assert error in log.read_text() and not package.exists(), log
        else:
            assert process.returncode == 0, log
            manifest = json.loads((package/'manifest.json').read_text())
            assert manifest['ipc_area_verified'] is True and manifest['full_goal_qualified'] is False
            assert manifest['metrics']['ipc_geomean'] == expected_ipc
            assert all(digest(package/p) == h for p, h in manifest['files_sha256'].items())
        receipt = dict(name=name, negative_control=bool(error), passed=True,
                       command=command, returncode=process.returncode,
                       elapsed_seconds=time.monotonic()-started, log_sha256=digest(log))
        save(package.parent/'receipt.json', receipt)
        result['tests'].append(receipt)

    try:
        check('real-fallback', real)
        check('neutral-clone', clone('neutral-clone'))
        run = clone('forged-summary-ipc')
        path = run/'suite-results.json'
        report = json.loads(path.read_text()); report['ipc_geomean'] = 9.9; save(path, report)
        check('forged-summary-ipc', run, 'summary IPC mismatch')
        check('forged-summary-ipc-optimized', run, 'summary IPC mismatch', optimized=True)
        run = clone('wrong-snapshot-source-path')
        path = run/'snapshot.json'; report = json.loads(path.read_text())
        key = str(run/'source/rtl/student_top.v')
        report['sha256'][str(real/'source/rtl/student_top.v')] = report['sha256'].pop(key)
        save(path, report); bind_snapshot(run)
        check('wrong-snapshot-source-path', run, 'snapshot file set mismatch: source')
        run = clone('wrong-source-bytes')
        path = run/'source/rtl/student_top.v'
        text = path.read_text()
        match = re.search(r'parameter PHYS_REGS = (\d+),', text); assert match
        count = int(match[1]); replacement = count-1 if count > 33 else count+1
        path.write_text(text[:match.start(1)]+str(replacement)+text[match.end(1):])
        check('wrong-source-bytes', run, 'snapshot hash mismatch')
        run = clone('wrong-ppa-inputs')
        def wrong_input(report):
            report['inputs'][0]['path'] = str(real/'source/rtl/rv32im_decoder.v')
            report['inputs'][0]['sha256'] = digest(real/'source/rtl/rv32im_decoder.v')
        change_report(run, wrong_input)
        check('wrong-ppa-inputs', run, 'PPA input set mismatch')
        run = clone('wrong-ppa-constraints')
        change_report(run, lambda report: report['abc_constraints'].update(output_load_ff=0))
        check('wrong-ppa-constraints', run, 'wrong PPA constraints')
        run = clone('extra-source-file'); (run/'source/rtl/unfrozen.v').write_text('module unfrozen; endmodule\n')
        check('extra-source-file', run, 'snapshot file set mismatch: source')
        run = clone('missing-framework-file'); (run/'framework/scripts/build.py').unlink()
        check('missing-framework-file', run, 'snapshot file set mismatch: framework')
        assert all(digest(Path(p)) == h for p, h in original.items())
        result.update(completed=True, passed=True, original_source_unchanged=True)
    finally:
        save(out/'results.json', result)
    print('PASS package integrity:', len(result['tests']), 'controls; real fallback unchanged', out)


if __name__ == '__main__':
    main()
