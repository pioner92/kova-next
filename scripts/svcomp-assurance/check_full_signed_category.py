#!/usr/bin/env python3
"""Strict complete official 15-task signedintegeroverflow-regression gate.
Requires explicit terminal signed narrowing profile, and never drops a file.
Default translator still refuses implementation-defined conversions. The special
profile is permitted ONLY when original shape proves no subsequent arithmetic.
"""
import argparse,collections,hashlib,json,pathlib,re,sys
from run import P,D,REF,expected,sha,prover_result
from run_narrowing_profile import eligible

def main():
 ap=argparse.ArgumentParser();ap.add_argument('overflow');ap.add_argument('narrowing');opt=ap.parse_args();normal=P/opt.overflow;special=P/opt.narrowing;problems=[];passed=[]
 tree=json.loads((P/'signedintegeroverflow-regression.json').read_text());official_paths={x['path'] for x in tree if x['name'].endswith('.yml')};assert len(official_paths)==15
 manifests=json.loads((P/'source-sha.json').read_text());assert all(sha(P/'source'/p)==h for p,h in manifests.items()),'pinned source hash mismatch'
 ys=sorted(D.glob('*.yml'));assert {str(y.relative_to(P/'source')) for y in ys}==official_paths,'official corpus census drift'
 rows=json.loads((normal/'manifest.json').read_text());nr=json.loads((special/'manifest.json').read_text());counts=collections.Counter(r['task'] for r in rows)
 if len(rows)!=15 or set(counts)!=official_paths or any(v!=1 for v in counts.values()):problems.append('normal 15-task census mismatch')
 if len(nr)!=1 or nr[0].get('task') not in official_paths:problems.append('special profile census mismatch')
 nmap={r['task']:r for r in rows};smap={r['task']:r for r in nr};narrowing_used=0;total_uncached=total_cold=total_warm=0
 toolmeta=json.loads((normal/'metadata.json').read_text())
 for y in ys:
  task=str(y.relative_to(P/'source'));src,es=expected(y);verdict='SAFE' if es else 'UNSAFE';r=nmap.get(task)
  if r is None:problems.append(f'{task}: missing row');continue
  if r.get('expected')!=verdict or r.get('official_input')!=str(src.relative_to(P/'source')) or r.get('source_sha256')!=sha(src) or r.get('yaml_sha256')!=sha(y) or r.get('property_sha256')!=sha(P/'source/c/properties/no-overflow.prp') or r.get('data_model')!='LP64':problems.append(f'{task}: metadata drift');continue
  if task in smap:
   # Explicit, narrow profile for out-of-range signed cast with terminal use.
   z=smap[task];folder=special/y.stem
   try:s,t,v=eligible(src)
   except Exception as e:problems.append(f'{task}: profile no longer eligible: {e}');continue
   gen=f'pub fn check() i64 {{\n    let v1: {s} = {v}\n    let v2: {t} = {t}.wrap(v1)\n    let local0: {t} = v2\n    return i64(local0)\n}}\n'
   data_model_expected=int(v)%(1<<int(t[1:]));data_model_expected-=1<<int(t[1:]) if data_model_expected>=(1<<(int(t[1:])-1)) else 0
   oracle=json.loads((folder/'c-original-witness.json').read_text());native=json.loads((folder/'kova-native.json').read_text());cvalue=(folder/'c-original-witness.stdout').read_text().strip();kvalue=(folder/'kova-native.stdout').read_text().strip()
   flags=(r['status']=='UNSUPPORTED' and r.get('oracle')=='SAFE' and es and z.get('match') is True and z.get('official_expected')==verdict and z.get('source_sha256')==sha(src) and z.get('official_yaml_sha256')==sha(y) and z.get('compiler_sha256')==toolmeta['compiler_sha256'] and z.get('prover_sha256')==toolmeta['proof_sha256'] and z.get('generated_sha256')==sha(folder/'check.kova') and (folder/'check.kova').read_text()==gen and oracle['exit']==0 and 'runtime error:' not in (folder/'c-original-witness.stderr').read_text() and native['exit']==0 and z.get('actual_c_value')==z.get('actual_kova_value')==cvalue==kvalue==str(data_model_expected))
   if not flags:problems.append(f'{task}: profile evidence mismatch');continue
   rr=z;narrowing_used+=1
  else:
   folder=normal/y.stem;rr=r
   if r.get('status')!='MATCH' or r.get('expected')!=r.get('oracle') or r.get('expected')!=r.get('native') or (es and not r.get('output_equal')) or sha(folder/'check.kova')!=r.get('generated_sha256') or sha(folder/'mapping.json')!=r.get('mapping_sha256'):
    problems.append(f'{task}: unadmitted/missing evidence');continue
  result=json.loads((folder/'proof-uncached.json').read_text());v,j=prover_result(result['exit'],(folder/'proof-uncached.stdout').read_text());sm=j.get('summary',{});ps=j.get('results',[])
  if not (v==verdict==rr['kprove']==rr.get('cold_cache_verdict')==rr.get('warm_cache_verdict') and sm==rr.get('proof_summary') and sm.get('cache_hits')==0 and sm.get('solver')=='both' and sm.get('vcs_total',0)>0 and sm.get('error',1)==sm.get('unknown',1)==sm.get('unsupported',1)==0 and len(ps)==1 and ps[0]['function']=='check' and ((es and sm['smt_proved']==1 and ps[0]['status']=='proved') or (not es and sm['refuted']==1 and ps[0]['status']=='refuted'))):problems.append(f'{task}: invalid uncached proof receipt');continue
  for stage in ('cold_cache','warm_cache'):
   z=json.loads((folder/(stage+'.json')).read_text());s,_=prover_result(z['exit'],(folder/(stage+'.stdout')).read_text())
   if s!=verdict:problems.append(f'{task}: {stage} mismatch')
  if not es:
   proof=ps[0];maps=json.loads((folder/'mapping.json').read_text());source_lines={src.read_bytes()[:m['source_range']['begin']['offset']].count(b'\n')+1 for m in maps if m['target_line']==proof['line']};u=re.search(r':(\d+):(\d+): runtime error:',(folder/'clang-ubsan.stderr').read_text());
   if not u or int(u[1]) not in source_lines:problems.append(f'{task}: witness location mismatch');continue
  passed.append({'task':task,'expected':verdict,'profile':'explicit-target-terminal-narrowing' if task in smap else 'conservative-checked-scalar','vcs':sm['vcs_total']});total_uncached+=rr['uncached_ms'];total_cold+=rr['cold_cache_ms'];total_warm+=rr['warm_cache_ms']
 if len(passed)!=15 or narrowing_used!=1:problems.append('complete profile gate not achieved')
 result={'official_commit':REF,'category_directory':'c/signedintegeroverflow-regression','property':'no-overflow','official_task_count':15,'matched':len(passed),'expected_safe':sum(x['expected']=='SAFE' for x in passed),'expected_unsafe':sum(x['expected']=='UNSAFE' for x in passed),'unsupported':15-len(passed),'target_terminal_narrowing_cases':narrowing_used,'uncached_ms':total_uncached,'cold_cache_ms':total_cold,'warm_cache_ms':total_warm,'passed':not problems,'problems':problems,'cases':passed};print(json.dumps(result,indent=2));return 0 if not problems else 1
if __name__=='__main__':sys.exit(main())
