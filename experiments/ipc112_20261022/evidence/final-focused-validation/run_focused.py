#!/usr/bin/env python3
import datetime,hashlib,json,os,re,subprocess,time
from pathlib import Path
root=Path(__file__).resolve().parent
started=time.monotonic();deadline=started+180
hash_file=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
receipt=json.loads((root/'source-receipt.json').read_text())
result={'completed':False,'passed':False,'start_time':datetime.datetime.now().astimezone().isoformat(),'deadline_seconds':180,'commands':[],'source_receipt':str(root/'source-receipt.json')}
def save():(root/'results.json').write_text(json.dumps(result,indent=2)+'\n')
commands=[('memory',['make','memory-unit']),('deep',['make','deep-unit']),('handoff',['make','lsq-handoff-unit']),('store-confirm',['make','store-confirm-unit']),('tier3',['python3','-B','tools/test_tier3_paths.py','--waiters','2','--out','build/tier3-focused'])]
env=os.environ.copy();env['GIT_DIR']='/Users/zhaoruicheng/Downloads/VerilogCPU/.git'
try:
 save()
 for label,command in commands:
  seconds=int(deadline-time.monotonic())
  if seconds<=0:break
  cmd=['timeout','-k','3',str(seconds),*command]
  log=root/(label+'.log');begin=time.monotonic()
  with log.open('w') as stream:p=subprocess.run(cmd,cwd=root,env=env,stdout=stream,stderr=subprocess.STDOUT)
  text=log.read_text();bad=bool(re.search(r'(?m)^(ERROR|FAIL|FATAL|%Error)\b',text))
  result['commands'].append({'label':label,'command':cmd,'exit_code':p.returncode,'elapsed_seconds':time.monotonic()-begin,'log':str(log),'log_sha256':hash_file(log),'passed':p.returncode==0 and not bad})
  save();print(label,p.returncode,'elapsed',round(time.monotonic()-begin,2),flush=True)
  if p.returncode in (124,137):break
 result['sources_unchanged']=all(hash_file(root/name)==value and hash_file(Path(receipt['upstream_source_root'])/name)==value for name,value in receipt['source_sha256'].items())
 result['fixture_sources_unchanged']=all(hash_file(root/name)==value for name,value in receipt['fixture_sha256'].items())
 result['completed']=len(result['commands'])==len(commands)
 result['passed']=result['completed'] and result['sources_unchanged'] and result['fixture_sources_unchanged'] and all(c['passed'] for c in result['commands'])
 result['component_results']=[]
 for path in sorted((root/'build').rglob('results.json')):
  value=json.loads(path.read_text());result['component_results'].append({'path':str(path),'sha256':hash_file(path),'completed':value.get('completed'),'passed':value.get('passed'),'cases':len(value.get('tests',value.get('cases',[])))})
 assert all(x['completed'] and x['passed'] for x in result['component_results'])
finally:
 result['end_time']=datetime.datetime.now().astimezone().isoformat();result['elapsed_seconds']=time.monotonic()-started;save()
print('FINAL',result['completed'],result['passed'],result['elapsed_seconds'],flush=True)
