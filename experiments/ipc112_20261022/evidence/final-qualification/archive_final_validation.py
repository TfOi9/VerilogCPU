import hashlib
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path('/Users/zhaoruicheng/.codex/worktrees/ipc112-f400/VerilogCPU')
BASE = Path('/private/tmp/verilogcpu-ipc112-20261022')
OUT = ROOT/'experiments/ipc112_20261022/evidence/final-qualification'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


audit_path = BASE/'resume-final-audit.json'
audit = read(audit_path)
assert audit['completed'] and audit['passed'] and audit['qualification_complete']
for name, expected in audit['evidence_sha256'].items():
    assert sha(Path(name)) == expected, name
for name, expected in audit['source_sha256'].items():
    assert sha(ROOT/name) == expected, name
assert not OUT.exists(), OUT
OUT.mkdir()
originals = {}


def copy(source, relative):
    target = OUT/relative
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    assert sha(source) == sha(target)
    originals[str(relative)] = {'path': str(source), 'sha256': sha(source)}


copy(audit_path, 'final-audit.json')
matrix_path = BASE/'resume-final-error-prf56-matrix.json'
copy(matrix_path, 'parameter-matrix.json')
matrix = read(matrix_path)
logs = sorted({Path(row['log']) for row in matrix['checks']} |
              {Path(row['log']) for group in matrix['functional'] for row in group['results']})
matrix_root = BASE/'resume-final-error-prf56-matrix'
members = {}
with tarfile.open(OUT/'matrix-logs.tar.gz', 'w:gz', compresslevel=6) as archive:
    for path in logs:
        name = str(path.relative_to(matrix_root))
        expected = audit['evidence_sha256'][str(path)]
        assert sha(path) == expected
        archive.add(path, arcname=name, recursive=False)
        members[name] = {'path': str(path), 'sha256': expected}
with tarfile.open(OUT/'matrix-logs.tar.gz', 'r:gz') as archive:
    assert set(archive.getnames()) == set(members)
    for member in archive:
        assert hashlib.sha256(archive.extractfile(member).read()).hexdigest() == members[member.name]['sha256']
for path in (BASE/'resume-final-error-prf56-gates').iterdir():
    if path.is_file() and path.suffix in ('.json', '.log'):
        copy(path, Path('gates')/path.name)
for path in (BASE/'final-error-replay-prf56-retirement').iterdir():
    if path.is_file() and path.suffix in ('.json', '.log'):
        copy(path, Path('retirement')/path.name)
review = Path('/private/tmp/verilogcpu-timing-resume-audit-20261022/current')
for name in ('review.md', 'analysis.json', 'provenance.json', 'baseline-comparison.json'):
    copy(review/name, Path('independent-review')/name)
with tarfile.open(OUT/'independent-review/cones.tar.gz', 'w:gz') as archive:
    for name in ('cone', 'fetch-cone'):
        archive.add(review/name, arcname=name)
copy(Path('/private/tmp/verilogcpu-audit-identity-root-check/results.json'), 'audit-controls.json')
copy(BASE/'resume-package-controls/results.json', 'package-controls.json')
for name in ('measure.py', 'audit_final.py', 'test_audit_final.py', 'qualify_retirement.py',
             'package_evidence.py', 'test_package_evidence.py'):
    copy(ROOT/'experiments/ipc112_20261022'/name, Path('audit-tools')/name)
copy(Path(__file__), 'archive_final_validation.py')
manifest = dict(completed=True, passed=True, qualification_complete=True,
    scope=audit['scope'], metrics=audit['metrics'], source_sha256=audit['source_sha256'],
    source_and_ppa_bundle='../resumed-qualified-candidate/manifest.json',
    original_files=originals, matrix_log_members=members,
    files_sha256={str(p.relative_to(OUT)): sha(p) for p in OUT.rglob('*') if p.is_file()})
(OUT/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
print(json.dumps(dict(archive=str(OUT), files=len(manifest['files_sha256']),
                     matrix_logs=len(members), bytes=sum(p.stat().st_size for p in OUT.rglob('*') if p.is_file()))))
