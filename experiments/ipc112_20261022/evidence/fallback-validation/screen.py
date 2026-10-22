#!/usr/bin/env python3
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import time

BASE = Path(__file__).resolve().parent
ROOT = BASE / 'source'
CASES = ROOT.parent / 'RISC-V-CPU-2026-Testcases'

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def save(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n')

def run(cmd, cwd, logfile, seconds):
    command = ['timeout', '-k', '5', str(seconds), *map(str, cmd)]
    save(logfile.with_suffix('.command.json'), command)
    start = time.monotonic()
    with logfile.open('w') as output:
        code = subprocess.run(command, cwd=cwd, stdout=output, stderr=subprocess.STDOUT).returncode
    save(logfile.with_suffix('.exit.json'), {'returncode': code, 'seconds': time.monotonic()-start,
         'log_sha256': sha(logfile)})
    if code or re.search(r'(?m)^(ERROR|FAIL|%Error)\b', logfile.read_text()):
        raise RuntimeError(str(logfile))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('name')
    ap.add_argument('--bht-xor', action='store_true')
    ap.add_argument('--btb-xor', action='store_true')
    ap.add_argument('--weak-reset', action='store_true')
    ap.add_argument('--existing', action='store_true')
    args = ap.parse_args()
    out = BASE / args.name
    if not args.existing:
        out.mkdir(exist_ok=False)
        for folder in ('rtl', 'verilog'):
            shutil.copytree(BASE/'baseline'/folder,out/folder)
        p = out/'rtl/rv32_branch_predictor.v'
        s = p.read_text()
        if args.bht_xor:
            s = s.replace('bht[early_pc[7:2]]', 'bht[early_pc[7:2] ^ early_pc[13:8]]')
            s = s.replace('bht[query_pc_value[7:2]]', 'bht[query_pc_value[7:2] ^ query_pc_value[13:8]]')
            s = s.replace('update_lane_index*32 + 2 +: 6];',
                'update_lane_index*32 + 2 +: 6] ^ update_pc_i[\n                update_lane_index*32 + 8 +: 6];')
        if args.btb_xor:
            s = s.replace('early_index = early_pc[5:2];', 'early_index = early_pc[5:2] ^ early_pc[9:6];')
            s = s.replace('query_btb_index = query_pc_value[5:2];',
                'query_btb_index = query_pc_value[5:2] ^ query_pc_value[9:6];')
            s = s.replace('sequential_update_lane_index*32 + 2 +: 4]]',
                'sequential_update_lane_index*32 + 2 +: 4] ^ update_pc_i[\n                        sequential_update_lane_index*32 + 6 +: 4]]')
        if args.weak_reset:
            s = s.replace("bht[sequential_state_index] <= 2'b00;", "bht[sequential_state_index] <= 2'b01;")
        p.write_text(s)
    sources = [(out/'verilog'/line.strip()).resolve() for line in (out/'verilog/filelist.f').read_text().splitlines() if line.strip()]
    manifest = {str(p.relative_to(out)): sha(p) for p in sorted((out/'rtl').glob('*'))}
    save(out/'manifest.json',manifest)
    result={'completed':False,'passed':False,'manifest_sha256':sha(out/'manifest.json'), 'cases':[]}
    try:
        if not (out/'sim').exists():
            run(['verilator','--cc','--exe','--build','--trace','--assert',
                 '-DRV32_TEST_WATCHDOG','-Wall','-Wno-fatal','--top-module','student_top',
                 '--Mdir',out/'obj','-o',out/'sim','-j','2','-I'+str(out/'rtl'),
                 '-CFLAGS','-std=c++17',ROOT/'third_party/cpu2026/scripts/ram/sram_fakeram.sv',
                 *sources,ROOT/'third_party/cpu2026/scripts/sim.cpp'],out,out/'build.log',600)
        for case in sorted(CASES.glob('perf_*')):
            expected=int((case/'expected.txt').read_text())
            log=out/(case.name+'.log')
            run([out/'sim',case/'program.data',str(expected),'3000000','10'],out,log,120)
            m=re.fullmatch(r'PASS cycles=(\d+) result=(\d+) expected=(\d+)\s*',log.read_text())
            assert m and int(m[2])==int(m[3])==expected
            ins=json.loads((case/'metrics.json').read_text())['dynamic_instructions']
            result['cases'].append({'name':case.name,'cycles':int(m[1]),'dynamic_instructions':ins,
                'ipc':ins/int(m[1]),'log_sha256':sha(log)})
            print(args.name,case.name,m[1],flush=True)
        result['ipc_geomean']=math.exp(sum(math.log(row['ipc']) for row in result['cases'])/6)
        result['source_unchanged']=all(sha(out/p)==h for p,h in manifest.items())
        assert result['source_unchanged']
        result.update(completed=True,passed=True)
        print(args.name,'IPC',result['ipc_geomean'],flush=True)
    finally:
        save(out/'results.json',result)

if __name__=='__main__':main()
