#!/usr/bin/env python3
"""Check held and newly promoted S1 metadata after WB success and refill error."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import time


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out', type=Path)
    parser.add_argument('--fixture', type=Path)
    parser.add_argument('--new-fixture', type=Path)
    parser.add_argument('--ram', type=Path)
    args = parser.parse_args()
    root = args.source_root.resolve()
    out = args.out or root/'build'/('cache-error-replay-'+str(time.time_ns()))
    out.mkdir(parents=True, exist_ok=False)
    cache = root/'rtl/rv32_l1_data_cache.v'
    held_tb = (args.fixture or root/'tb/rv32_cache_error_replay_tb.v').resolve()
    new_tb = (args.new_fixture or root/'tb/rv32_cache_error_new_s1_tb.v').resolve()
    ram = (args.ram or root.parent/'RISC-V-CPU-2026/scripts/ram/sram_fakeram.sv').resolve()
    inputs = (cache, held_tb, new_tb, ram, Path(__file__))
    result = {'completed': False, 'passed': False,
              'source_sha256': {str(p): digest(p) for p in inputs}, 'tests': []}
    try:
        fixed = """m_replay <= m_delivery && m_last &&
                (m_delivery_error || (s1_valid && (NUM_SETS < 4 ||
                    s1_set[BANK_BITS-1:0] == miss_index[BANK_BITS-1:0])));"""
        missing_error = """m_replay <= refill_install && s1_valid &&
                (NUM_SETS < 4 || s1_set[BANK_BITS-1:0] == miss_index[BANK_BITS-1:0]);"""
        old_s1_guard = """m_replay <= m_delivery && m_last && s1_valid &&
                (m_delivery_error || NUM_SETS < 4 ||
                    s1_set[BANK_BITS-1:0] == miss_index[BANK_BITS-1:0]);"""
        text = cache.read_text()
        pattern = r'm_replay\s*<=\s*m_delivery\s*&&\s*m_last\s*&&.*?;'
        matches = list(re.finditer(pattern, text, re.S))
        assert len(matches) == 1
        normalize = lambda s: re.sub(r'\s+', '', s)
        assert normalize(matches[0].group()) == normalize(fixed), 'unexpected replay guard'
        mutants = {}
        for label, replacement in (('missing-error', missing_error), ('old-s1-valid', old_s1_guard)):
            path = out/(label+'.v')
            path.write_text(text[:matches[0].start()]+replacement+text[matches[0].end():])
            mutants[label] = path
        cases = (('held', held_tb, 'rv32_cache_error_replay_tb', 'missing-error',
                  'held S1 rewrote clean victim after refill error', 'PASS held-S1 WB-success refill-error'),
                 ('new', new_tb, 'rv32_cache_error_new_s1_tb', 'old-s1-valid',
                  'new S1 rewrote clean victim after refill error', 'PASS new-S1 WB-success refill-error'))
        for case, tb, top, mutant_name, count_failure, success in cases:
            for negative, mshrs, ways, sets, error in itertools.product(
                    (False, True), (2, 4), (1, 2), (2, 4, 8), (0, 1)):
                label = f'{case}-{ "negative" if negative else "positive"}-m{mshrs}-w{ways}-s{sets}-e{error}'
                sim = out/label
                commands = [['iverilog', '-g2012', '-s', top, '-P', f'{top}.WAYS={ways}',
                             '-P', f'{top}.SETS={sets}', '-P', f'{top}.SECOND_WB_ERROR={error}',
                             '-P', f'{top}.MSHRS={mshrs}', '-o', sim, ram,
                             mutants[mutant_name] if negative else cache, tb], ['vvp', '-N', sim]]
                receipts = []
                for phase, cmd in zip(('build', 'run'), commands):
                    command = ['timeout', '-k', '2', '30', *map(str, cmd)]
                    start = time.monotonic()
                    run = subprocess.run(command, cwd=root, capture_output=True, text=True)
                    log = out/(label+'-'+phase+'.log')
                    log.write_text(run.stdout+run.stderr)
                    receipts.append({'command': command, 'exit_code': run.returncode,
                                     'elapsed_seconds': time.monotonic()-start,
                                     'log': str(log), 'log_sha256': digest(log)})
                    if phase == 'run' and negative:
                        diagnostic = 'wrong error ownership' if error else count_failure
                        assert run.returncode == 1 and diagnostic in run.stdout, log
                    else:
                        assert run.returncode == 0 and 'FAIL' not in run.stdout and 'ERROR_' not in run.stdout, log
                        if phase == 'run':
                            assert success in run.stdout, log
                result['tests'].append({'name': label, 'passed': True,
                                        'negative_control': negative,
                                        'mutant': mutant_name if negative else None,
                                        'receipts': receipts})
        assert all(digest(Path(p)) == h for p, h in result['source_sha256'].items())
        result.update(completed=True, passed=True)
    finally:
        (out/'results.json').write_text(json.dumps(result, indent=2)+'\n')
    positives = sum(not case['negative_control'] for case in result['tests'])
    print(f'PASS Cache error replay: {positives} positives and {len(result["tests"])-positives} rejected mutants', out, flush=True)


if __name__ == '__main__':
    main()
