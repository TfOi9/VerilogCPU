from pathlib import Path
import json,hashlib,math,re,subprocess,difflib
B=Path('/private/tmp/verilogcpu-ipc112-20261022/fetch-bypass-credit-line128')
A=B.with_name(B.name+'-audit')
R=Path('/Users/zhaoruicheng/Downloads/VerilogCPU')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def load(p):return json.loads(p.read_text())
snapshot=load(B/'snapshot.json')
snapshotsha=sha(B/'snapshot.json')
assert all(sha(Path(p))==h for p,h in snapshot['sha256'].items())
evidence={str(B/'snapshot.json'):snapshotsha}
summary={'snapshot_sha256':snapshotsha,'snapshot_dependencies_verified':len(snapshot['sha256']),'cases':{},'sources_unchanged':True}
cases=Path(snapshot['testcases'])
for phase in ['screen','suite','ppa']:
 p=B/(phase+'-results.json');j=load(p)
 assert j['completed'] is True and j['passed'] is True and j['sources_unchanged'] is True
 assert j['snapshot_sha256']==snapshotsha
 evidence[str(p)]=sha(p)
 if phase!='ppa':
  assert j['sim_sha256']==sha(B/'official/sim')
  rows=j['cases'];assert len(rows)==(6 if phase=='screen' else 25)
  assert len({r['name'] for r in rows})==len(rows)
  for row in rows:
   log=B/(phase+'-'+row['name']+'.log');receipt=log.with_suffix('.exit.json');rc=load(receipt)
   assert rc['returncode']==0
   assert sha(log)==row['log_sha256']==rc['log_sha256']
   m=re.fullmatch(r'PASS cycles=(\d+) result=(\d+) expected=(\d+)\s*',log.read_text())
   assert m and int(m[1])==row['cycles'] and int(m[2])==int(m[3])==int((cases/row['name']/'expected.txt').read_text())
   for p in [log,receipt,log.with_suffix('.command.json')]:evidence[str(p)]=sha(p)
   if row['name'].startswith('perf_'):
    ins=load(cases/row['name']/'metrics.json')['dynamic_instructions']
    assert ins==row['dynamic_instructions'] and row['ipc']==ins/row['cycles']
  perf=[r['ipc'] for r in rows if 'ipc' in r];assert len(perf)==6
  ipc=math.exp(sum(map(math.log,perf))/6);assert ipc==j['ipc_geomean']
  summary['cases'][phase]={'count':len(rows),'ipc_geomean':ipc,'cycles':{r['name']:r['cycles'] for r in rows}}
 else:
  report=load(B/'ppa/opt/report.json');assert report==j['report']
  assert report['mode']=='opt' and report['timing']['timing_analyzed'] is True and report['timing']['clock_period_ns']==2.0
  assert report['abc_constraints']=={'driving_cell':'INVx1_ASAP7_75t_R','output_load_ff':5.0}
  for item in report['inputs']+report['libraries']:assert sha(Path(item['path']))==item['sha256']
  inputs=[(B/'source/verilog'/l.strip()).resolve() for l in (B/'source/verilog/filelist.f').read_text().splitlines() if l.strip()]
  inputs.append(B/'framework/scripts/ram/sram_fakeram.sv')
  assert {(i['path'],i['sha256']) for i in report['inputs']}=={(str(p),sha(p)) for p in inputs}
  area=report['area'];timing=report['timing']
  fields=['area_um2','logic_area_um2','sequential_area_um2','combinational_area_um2','sram_area_um2']
  assert all(math.isfinite(area[k]) and area[k]>0 for k in fields)
  assert math.isclose(area['area_um2'],area['logic_area_um2']+area['sram_area_um2'],rel_tol=1e-6)
  assert math.isclose(area['logic_area_um2'],area['sequential_area_um2']+area['combinational_area_um2'],rel_tol=1e-6)
  assert math.isclose(area['sram_area_um2'],sum(x['area_um2'] for x in area['sram_instances']),rel_tol=1e-6)
  assert timing['critical_paths'] and math.isfinite(timing['estimated_fmax_mhz']) and timing['estimated_fmax_mhz']>0
  summary['ppa']={k:area[k] for k in fields}
  summary['ppa'].update(estimated_fmax_mhz=timing['estimated_fmax_mhz'],tools=report['tools'])
  evidence[str(B/'ppa/opt/report.json')]=sha(B/'ppa/opt/report.json')
for name in ['build','ppa']:
 log=B/(name+'.log');receipt=B/(name+'.exit.json');rc=load(receipt)
 assert rc['returncode']==0 and rc['log_sha256']==sha(log)
 for p in [log,receipt,B/(name+'.command.json')]:evidence[str(p)]=sha(p)
changed=[];patch=[]
for folder in ['rtl','verilog']:
 for p in sorted((B/'source'/folder).rglob('*')):
  if not p.is_file():continue
  name=str(p.relative_to(B/'source'))
  before=subprocess.check_output(['git','show','505ebdf:'+name],cwd=R);after=p.read_bytes()
  assert (A/'source'/name).read_bytes()==after
  if before!=after:
   changed.append(name)
   patch.append(''.join(difflib.unified_diff(before.decode().splitlines(keepends=True),after.decode().splitlines(keepends=True),fromfile='a/'+name,tofile='b/'+name)))
assert changed==['rtl/rv32_fetch_pipeline.v','rtl/rv32_l1_instruction_cache.v']
summary.update(changed_from_505ebdf=changed,load_store_queue_matches_505ebdf=True,no_new_banked_load_value_change=True)
qa=load(A/'source/qa/results.json')
assert qa['completed'] is True and qa['passed'] is True and len(qa['tests'])==57
assert all(x['passed'] for x in qa['tests'])
for p,h in load(A/'qa-source-manifest.json').items():assert sha(Path(p))==h
summary['fetch_qa']={'completed':True,'passed':True,'checks':57}
ret=load(A/'retirement/results.json')
assert ret['completed'] is True and ret['passed'] is True and ret['sources_unchanged'] is True
assert {(x['bench'],x['seed']) for x in ret['tests']}=={(b,s) for b in ['rv32_cpu_core_width_tb','rv32_cpu_core_tagged_tb'] for s in [9217,9218,9219]}
for p,h in ret['source_sha256'].items():assert sha(Path(p))==h
for row in ret['tests']:
 log=A/'retirement'/(row['bench']+'-'+str(row['seed'])+'.log');receipt=log.with_suffix('.exit.json');rc=load(receipt)
 assert rc['returncode']==0 and 'PASS core ' in log.read_text() and sha(log)==rc['log_sha256']==row['log_sha256']
for p in (A/'retirement').glob('*.exit.json'):assert load(p)['returncode']==0
summary['retirement']={'completed':True,'passed':True,'checks':6,'configuration':ret['configuration'],'scope':'Selected width/capacity/recovery/LVB/fetch defaults under ordered and tagged test memory models; not every student_top memory option'}
for d in [A/'retirement',A/'source/qa']:
 for p in d.rglob('*'):
  if p.is_file() and p.suffix in ('.json','.log','.words','.trace','.result'):evidence[str(p)]=sha(p)
summary['meets_ipc_area']=summary['cases']['suite']['ipc_geomean']>=1.12 and summary['ppa']['area_um2']<=36000
summary['meets_400mhz']=summary['ppa']['estimated_fmax_mhz']>=400
summary.update(completed=True,passed=True,qualification_complete=False,scope='Fallback IPC/area evidence audit; Fmax below target and no full current matrix claim',evidence_sha256=evidence)
(A/'baseline-relative.patch').write_text(''.join(patch))
summary['baseline_patch_sha256']=sha(A/'baseline-relative.patch')
summary['audit_script_sha256']=sha(Path(__file__))
(A/'evidence-audit.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps({k:v for k,v in summary.items() if k not in ['cases','evidence_sha256']},indent=2))
