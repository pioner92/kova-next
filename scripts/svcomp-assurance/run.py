#!/usr/bin/env python3
import argparse,collections,hashlib,json,os,pathlib,re,subprocess,sys,time
from translate import run,Unsupported
P=pathlib.Path('.').resolve(); ROOT=pathlib.Path(os.environ.get('KOVA_LANG_ROOT',str(pathlib.Path(__file__).resolve().parents[2]))).resolve()
COMP=pathlib.Path(os.environ.get('KOVA_COMPILER',str(ROOT/'kova_fork/src_work/kova-out/release/kova_proved'))).resolve(); INST=pathlib.Path(os.environ.get('KPROVE',str(ROOT/'kprove/kova-out/release/kprove'))).resolve()
REF='7efe28dd29576b46927b7a34e8f742bd90966a75'; D=P/'source/c/signedintegeroverflow-regression'
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def call(args,folder,stem,env=None,timeout=20):
 start=time.monotonic()
 try:
  x=subprocess.run([str(a) for a in args],cwd=folder,env=env,capture_output=True,text=True,timeout=timeout)
  rc=x.returncode;out=x.stdout;err=x.stderr
 except subprocess.TimeoutExpired as e:
  rc=124;out=e.stdout.decode(errors='replace') if isinstance(e.stdout,bytes) else (e.stdout or '');err=(e.stderr.decode(errors='replace') if isinstance(e.stderr,bytes) else (e.stderr or ''))+'\nTIMEOUT'
 dt=1000*(time.monotonic()-start);(folder/(stem+'.stdout')).write_text(out);(folder/(stem+'.stderr')).write_text(err)
 result={'args':[str(a) for a in args],'exit':rc,'ms':dt,'stdout':stem+'.stdout','stderr':stem+'.stderr'};(folder/(stem+'.json')).write_text(json.dumps(result,indent=2));return result,out,err

def expected(yaml):
 s=yaml.read_text();f=re.search(r"^input_files: '([^']+)'$",s,re.M);need=f and re.search(r'^  data_model: LP64$',s,re.M);assert need,'YAML shape unknown';m=re.search(r'^  - property_file: (../properties/no-overflow.prp)\n    expected_verdict: (true|false)$',s,re.M);assert m,'property missing';return D/f.group(1),m.group(2)=='true'

def prover_result(rc,out):
 try:x=json.loads(out);ss=x['summary'];res=x['results'];ok= x['exit_code']==rc and ss['solver']=='both' and len(res)==1 and res[0].get('function')=='check'
 except Exception:return 'ERROR',{}
 if not ok:return 'ERROR',x
 s=res[0].get('status');vcs=res[0].get('vcs_checked',0)
 if rc==0 and s=='proved' and vcs>0 and ss['smt_proved']==1:return 'SAFE',x
 if rc==1 and s=='refuted' and res[0].get('vc_kind') in ('overflow','div-overflow','rem-overflow') and vcs>0:return 'UNSAFE',x
 return 'UNKNOWN' if rc in (2,3,124) else 'ERROR',x

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--prover',type=pathlib.Path,default=INST);ap.add_argument('--out',default='results');args=ap.parse_args();out=P/args.out;out.mkdir(exist_ok=False)
 expected_hashes=json.loads((P/'source-sha.json').read_text());assert all(sha(P/'source'/p)==h for p,h in expected_hashes.items()),'source hash mismatch'
 metadata={'official_commit':REF,'kova_next_source':subprocess.check_output(['git','-C',str(ROOT),'rev-parse','HEAD'],text=True).strip(),'compiler_path':str(COMP),'compiler_sha256':sha(COMP),'proof_path':str(args.prover),'proof_sha256':sha(args.prover),'clang':subprocess.check_output(['clang','--version'],text=True),'z3':subprocess.check_output(['z3','--version'],text=True),'cvc5':subprocess.check_output(['cvc5','--version'],text=True),'properties_scope':'signed-integer overflow only, LP64; terminal printf and main return literal 0; all source tasks selected before results','environment':os.uname()._asdict() if hasattr(os.uname(),'_asdict') else list(os.uname()),'gate':'Nonzero for mismatch, unresolved, unsupported; no green aggregate if unseen or omitted.'};(out/'metadata.json').write_text(json.dumps(metadata,indent=2))
 rows=[]
 for y in sorted(D.glob('*.yml')):
  src,e=expected(y);folder=out/y.stem;folder.mkdir();r={'task':str(y.relative_to(P/'source')),'official_input':str(src.relative_to(P/'source')),'source_sha256':sha(src),'yaml_sha256':sha(y),'expected':'SAFE' if e else 'UNSAFE','property_sha256':sha(P/'source/c/properties/no-overflow.prp'),'data_model':'LP64'}
  # Actual original .i input compiled and executed independently, no translated code here.
  cc,_,_=call(['/usr/bin/clang','-O0','-fsanitize=signed-integer-overflow','-fno-sanitize-recover=signed-integer-overflow',src,'-o','oracle'],folder,'clang-build')
  if cc['exit']==0:
   oracle,oo,oe=call([folder/'oracle'],folder,'clang-ubsan');r['oracle']= 'SAFE' if oracle['exit']==0 and 'runtime error:' not in oe else ('UNSAFE' if re.search(r'runtime error: (signed integer overflow:|division of .* cannot be represented|negation of .* cannot be represented)',oe) else 'UNKNOWN');r['oracle_result']=oo.strip();r['oracle_ms']=oracle['ms']
  else:r['oracle']='ERROR'
  try:
   src_k,ops=run(src)
  except Unsupported as ex:
   r.update(status='UNSUPPORTED',reason=str(ex));rows.append(r);print(y.stem,'UNSUPPORTED',str(ex),flush=True);continue
  (folder/'check.kova').write_text(src_k);(folder/'mapping.json').write_text(json.dumps(ops,indent=2));r['generated_sha256']=sha(folder/'check.kova');r['mapping_sha256']=sha(folder/'mapping.json')
  env=os.environ.copy();env['KPROVE_CACHE_DIR']=str(folder/'cache');env['KOVA_CACHE']='0'
  pro,po,pe=call([args.prover,'--json','--solver=both','--no-cache','check.kova'],folder,'proof-uncached',env);verdict,parsed=prover_result(pro['exit'],po);r['kprove']=verdict;r['uncached_ms']=pro['ms'];r['proof_summary']=parsed.get('summary',{});r['proof_results']=parsed.get('results',[])
  native='import std\nimport std::stdout\n\n'+src_k+'\nfn main(io: std::Io) !std::IoError {\n    try stdout::print("${check()}\\n", io)\n}\n';(folder/'native.kova').write_text(native)
  nr,no,ne=call([COMP,'run','--release','--no-cache','native.kova'],folder,'kova-native',env)
  if nr['exit']==0 and re.fullmatch(r'-?\d+',no.strip()):r['native']='SAFE';r['native_value']=int(no.strip())
  elif re.search(r'panic: (integer overflow|division overflow|signed.*overflow)',ne,re.I):r['native']='UNSAFE'
  else:r['native']='UNKNOWN'
  if e and r['oracle']=='SAFE':
   expected_val=re.search(r'(-?\d+)\s*$',r['oracle_result']);r['output_equal']=bool(expected_val and r.get('native_value')==int(expected_val[1]))
  else:r['output_equal']=None
  r['status']='MATCH' if r['expected']==r.get('oracle')==verdict==r['native'] and (not e or r['output_equal']) else ('FALSE_PROVED' if not e and verdict=='SAFE' else 'MISMATCH')
  # Warm/cold cache measurement, never used to override uncached verdict. Both solver setting.
  for stage in ('cold_cache','warm_cache'):
   v,stdout,_=call([args.prover,'--json','--solver=both','check.kova'],folder,stage,env);rs,pr=prover_result(v['exit'],stdout);r[stage+'_ms']=v['ms'];r[stage+'_verdict']=rs;r[stage+'_cache_hits']=pr.get('summary',{}).get('cache_hits');
   if rs!=verdict:r['status']='CACHE_MISMATCH'
  rows.append(r);print(y.stem,r['expected'],r['oracle'],r['kprove'],r['native'],r['status'],flush=True)
 (out/'manifest.json').write_text(json.dumps(rows,indent=2));summary={'candidates':len(rows),'expected_counts':dict(collections.Counter(r['expected'] for r in rows)),'status_counts':dict(collections.Counter(r['status'] for r in rows)),'supported':sum('kprove' in r for r in rows),'uncached_total_ms':sum(r.get('uncached_ms',0) for r in rows),'cold_total_ms':sum(r.get('cold_cache_ms',0) for r in rows),'warm_total_ms':sum(r.get('warm_cache_ms',0) for r in rows),'strict_all_pass':all(x['status']=='MATCH' for x in rows)};(out/'summary.json').write_text(json.dumps(summary,indent=2));print(json.dumps(summary,indent=2));return 0 if summary['strict_all_pass'] else 1
if __name__=='__main__':sys.exit(main())
