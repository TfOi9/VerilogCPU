#!/usr/bin/env python3
"""Test qualification identities against real receipts and in-memory schema fixtures.

This script never creates a qualification report. Complete synthetic matrix data is
used only to exercise the identity helper; it is never passed to the final audit.
"""
import argparse
import contextlib
import copy
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

import audit_final as audit


class IdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = ARGS.run / 'source'
        cls.current = json.loads((ARGS.retirement / 'results.json').read_text())
        cls.old = json.loads((ARGS.old_retirement / 'results.json').read_text())
        cls.matrix = json.loads(ARGS.matrix.read_text())
        cls.cases = [row['name'] for row in json.loads((ARGS.run / 'suite-results.json').read_text())['cases']]
        cls.fixture = cls.schema_fixture()

    @classmethod
    def schema_fixture(cls):
        """Identity-only, in-memory fixture; not measured or qualifying evidence."""
        report = copy.deepcopy(cls.matrix)
        parameters = lambda config: dict(zip(audit.MATRIX_PARAMETERS, config))
        report['checks'] = []
        for config in itertools.product((1, 2, 4), (1, 2, 4), (48, 64, 96), (16, 32, 64)):
            for stage in ('iverilog-2005', 'parameter-startup', 'verilator', 'yosys'):
                report['checks'].append(dict(parameters(config), stage=stage))
        report['checks'] += [dict(stage='generate-' + str(seed)) for seed in audit.SEEDS]
        for config in audit.REPRESENTATIVES:
            for stage in ('core-build', 'official-build', 'functional'):
                report['checks'].append(dict(parameters(config), stage=stage))
            for seed in audit.SEEDS:
                report['checks'].append(dict(parameters(config), stage='retirement-' + str(seed), seed=seed))
        sources, headers = audit.selected_sources(cls.source)
        value = hashlib.sha256()
        for path in sources + headers:
            value.update(path.name.encode() + b'\0' + path.read_bytes())
        report['functional'] = []
        for fe, be, phys, rob in audit.REPRESENTATIVES:
            report['functional'].append(dict(
                rtl_sha256=value.hexdigest(), testcases_revision=report['testcases_revision'],
                mode='all', case_filter=None, all_performance=True, phys_regs=phys, rob_entries=rob,
                results=[dict(fe_width=fe, be_width=be, phys_regs=phys, rob_entries=rob, case=name)
                         for name in cls.cases + ['smoke_accumulate', 'smoke_core_ooo']]))
        # There are intentionally no fabricated completed/passed or check result fields.
        report['completed'] = report['passed'] = False
        return report

    def test_current_retirement_identity(self):
        self.assertTrue(self.current['completed'] and self.current['passed'])
        audit.verify_retirement_identity(self.current, self.source)

    def test_real_old_fallback_is_valid_but_wrong_source(self):
        self.assertTrue(self.old['completed'] and self.old['passed'] and self.old['sources_unchanged'])
        self.assertEqual(len(self.old['tests']), 6)
        for name, expected in self.old['source_sha256'].items():
            self.assertEqual(audit.digest(Path(name)), expected)
        with self.assertRaisesRegex(ValueError, 'RTL identity hashes'):
            audit.verify_retirement_identity(self.old, self.source)
        old_with_current_config = copy.deepcopy(self.old)
        old_with_current_config['configuration'] = copy.deepcopy(self.current['configuration'])
        with self.assertRaisesRegex(ValueError, 'RTL identity hashes'):
            audit.verify_retirement_identity(old_with_current_config, self.source)

    def test_retirement_exact_source_set(self):
        for suffix in ('student_top.v', 'rv32im_defs.vh'):
            report = copy.deepcopy(self.current)
            del report['source_sha256'][next(p for p in report['source_sha256'] if p.endswith('/' + suffix))]
            with self.subTest(missing=suffix), self.assertRaisesRegex(ValueError, 'file set'):
                audit.verify_retirement_identity(report, self.source)
        for key in ('/another/source/rtl/extra.v', '/another/source/rtl/student_top.v'):
            report = copy.deepcopy(self.current)
            report['source_sha256'][key] = '0' * 64
            with self.subTest(extra=key), self.assertRaises(ValueError):
                audit.verify_retirement_identity(report, self.source)

    def test_retirement_exact_parameters(self):
        for key in audit.PARAMETERS:
            report = copy.deepcopy(self.current)
            report['configuration'][key] += 1
            with self.subTest(parameter=key), self.assertRaisesRegex(ValueError, 'configuration'):
                audit.verify_retirement_identity(report, self.source)
        report = copy.deepcopy(self.current)
        report['configuration']['UNEXPECTED'] = 1
        with self.assertRaisesRegex(ValueError, 'configuration'):
            audit.verify_retirement_identity(report, self.source)

    def test_retirement_exact_bench_seed_coverage(self):
        for mutation in ('duplicate', 'bench', 'seed'):
            report = copy.deepcopy(self.current)
            if mutation == 'duplicate':
                report['tests'][-1] = copy.deepcopy(report['tests'][0])
            else:
                report['tests'][0][mutation] = 'wrong' if mutation == 'bench' else 1
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, 'bench/seed'):
                audit.verify_retirement_identity(report, self.source)

    def test_actual_matrix_source_identity(self):
        audit.verify_rtl_identity(self.matrix['source_sha256'], self.source)
        # All completed functional groups must already name the selected RTL bytes.
        expected = self.fixture['functional'][0]['rtl_sha256']
        self.assertTrue(all(group['rtl_sha256'] == expected for group in self.matrix['functional']))

    def test_schema_fixture_identity_only(self):
        self.assertFalse(self.fixture['completed'])
        audit.verify_matrix_identity(self.fixture, self.source, self.cases)

    def test_matrix_exact_configurations(self):
        for key in ('matrix', 'representatives'):
            report = copy.deepcopy(self.fixture)
            report[key][-1] = copy.deepcopy(report[key][0])
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'configurations'):
                audit.verify_matrix_identity(report, self.source, self.cases)
        report = copy.deepcopy(self.fixture)
        report['seeds'][-1] = report['seeds'][0]
        with self.assertRaisesRegex(ValueError, 'seeds'):
            audit.verify_matrix_identity(report, self.source, self.cases)

    def test_matrix_exact_check_identities(self):
        for mutation in ('duplicate', 'stage', 'config', 'seed'):
            report = copy.deepcopy(self.fixture)
            if mutation == 'duplicate':
                report['checks'][-1] = copy.deepcopy(report['checks'][0])
            elif mutation == 'stage':
                report['checks'][0]['stage'] = 'unrecognized'
            elif mutation == 'config':
                report['checks'][0]['FE_WIDTH'] = 3
            else:
                report['checks'][-1]['seed'] = audit.SEEDS[0]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                audit.verify_matrix_identity(report, self.source, self.cases)

    def test_matrix_functional_identities(self):
        for mutation in ('rtl', 'duplicate_group', 'duplicate_case', 'mixed_config'):
            report = copy.deepcopy(self.fixture)
            if mutation == 'rtl':
                report['functional'][0]['rtl_sha256'] = '0' * 64
            elif mutation == 'duplicate_group':
                report['functional'][-1] = copy.deepcopy(report['functional'][0])
            elif mutation == 'duplicate_case':
                report['functional'][0]['results'][-1] = copy.deepcopy(report['functional'][0]['results'][0])
            else:
                report['functional'][0]['results'][0]['fe_width'] = 4
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                audit.verify_matrix_identity(report, self.source, self.cases)

    def test_optimized_python_is_rejected(self):
        result = subprocess.run([sys.executable, '-O', audit.__file__],
                                capture_output=True, text=True, timeout=30)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('do not use -O', result.stderr)

    def test_full_audit_rejects_incomplete_gate_with_relative_cli_paths(self):
        gates = ARGS.out / 'incomplete-gates'
        gates.mkdir()
        for name in ('complete-unit-lint.exit.json', 'complete-unit-lint.log'):
            shutil.copy2(ARGS.gates / name, gates / name)
        receipt = json.loads((ARGS.gates / 'parameter-matrix.exit.json').read_text())
        # Preserve the real in-progress receipt when available. If rerun after the
        # matrix finishes, this is an explicit negative control, never evidence.
        receipt.update(completed=False, passed=False)
        audit.save(gates / 'parameter-matrix.exit.json', receipt)
        output = ARGS.out / 'must-not-qualify.json'
        pairs = {'--run': ARGS.run, '--gates': gates, '--matrix': ARGS.matrix,
                 '--retirement': ARGS.retirement, '--out': output}
        argv = ['audit_final.py'] + [value for key, path in pairs.items()
                                    for value in (key, os.path.relpath(path, Path.cwd()))]
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(AssertionError) as caught:
                audit.main()
        self.assertEqual(str(caught.exception), str((gates / 'parameter-matrix.exit.json').resolve()))
        self.assertFalse(output.exists())


def main():
    global ARGS
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'run', 'retirement', 'old-retirement', 'matrix', 'gates', 'out'):
        parser.add_argument('--' + name, type=Path, required=True)
    ARGS = parser.parse_args()
    for key, value in vars(ARGS).items():
        setattr(ARGS, key, value.resolve())
    ARGS.out.mkdir(parents=True, exist_ok=False)
    audit.ROOT = ARGS.repo
    paths = [ARGS.retirement / 'results.json', ARGS.old_retirement / 'results.json',
             ARGS.run / 'snapshot.json', ARGS.run / 'suite-results.json']
    before = {str(p): audit.digest(p) for p in paths}
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(IdentityTests))
    unchanged = all(audit.digest(Path(path)) == value for path, value in before.items())
    report = dict(completed=True, passed=result.wasSuccessful() and unchanged,
                  qualification_complete=False, scope='Audit identity tests, not CPU qualification',
                  tests_run=result.testsRun, failures=len(result.failures), errors=len(result.errors),
                  input_evidence_sha256=before, original_evidence_unchanged=unchanged)
    audit.save(ARGS.out / 'results.json', report)
    return int(not report['passed'])


if __name__ == '__main__':
    raise SystemExit(main())
