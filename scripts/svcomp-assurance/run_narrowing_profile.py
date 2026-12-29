#!/usr/bin/env python3
"""Separate explicit terminal signed narrowing on Clang LP64, NOT the default corpus mapper.
SV-COMP no-overflow excludes conversions. If a standalone terminal cast has
no subsequent signed arithmetic, any permitted value or signal preserves the
property. On tested Clang arm64 LP64 the specific value corresponds to truncating
wrap; we require actual original C witness and native Kova output match.
"""
import argparse,json,os,pathlib,re,subprocess,sys
from translate import T,Translator,Unsupported,need,ty,fit
from run import P,ROOT,COMP,INST,D,expected,call,prover_result,sha

def peel(n):
 while n['kind'] in ('ImplicitCastExpr','ParenExpr') and len(n.get('inner',[]))==1:n=n['inner'][0]
 return n

def eligible(src):
 r=subprocess.run(['/usr/bin/clang','-x','c','-Xclang','-ast-dump=json','-fsyntax-only',str(src)],capture_output=True,text=True);need(r.returncode==0,'AST parse failed');ast=json.loads(r.stdout)
 mains=[n for n in ast['inner'] if n.get('name')=='main' and n.get('kind')=='FunctionDecl' and any(x['kind']=='CompoundStmt' for x in n.get('inner',[]))];need(len(mains)==1,'main');body=mains[0]['inner'][0]['inner'];need(len(body)==3 and [x['kind'] for x in body]==['DeclStmt','CallExpr','ReturnStmt'],'not sole terminal conversion')
 decls=body[0]['inner'];need(len(decls)==1 and decls[0]['kind']=='VarDecl','not sole scalar');decl=decls[0];need(len(decl['inner'])==1,'initializer');cast=decl['inner'][0];need(cast['kind']=='ImplicitCastExpr' and cast['castKind']=='IntegralCast' and len(cast['inner'])==1,'not integral cast');lit=cast['inner'][0];need(lit['kind']=='IntegerLiteral','not literal-only conversion');t,s=ty(cast),ty(lit);need(t in ('i16','i32') and s in ('i32','i64') and int(t[1:])<int(s[1:]),'not signed narrowing');v=int(lit['value']);need(not fit(v,t),'not out of range');need(ty(decl)==t,'declaration type mismatch');c=body[1]['inner'];need(len(c)==3 and peel(c[0])['referencedDecl']['name']=='printf' and peel(c[1])['value']=='"%d\\n"' and t=='i32' and peel(c[2])['referencedDecl']['id']==decl['id'],'only terminal direct printf can observe cast');r=body[2]['inner'];need(len(r)==1 and r[0]['kind']=='IntegerLiteral' and r[0]['value']=='0','nonliteral result');return s,t,v

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--prover',type=pathlib.Path,default=INST);ap.add_argument('--out',default='narrowing-profile');a=ap.parse_args();out=P/a.out;out.mkdir(exist_ok=False);rows=[];candidates=[]
 for y in sorted(D.glob('*.yml')):
  src,e=expected(y)
  try:s,t,v=eligible(src)
  except (Unsupported,ValueError,KeyError,IndexError) as ex:candidates.append({'task':y.name,'eligible':False,'reason':str(ex)});continue
  candidates.append({'task':y.name,'eligible':True});folder=out/y.stem;folder.mkdir();k=f'pub fn check() i64 {{\n    let v1: {s} = {v}\n    let v2: {t} = {t}.wrap(v1)\n    let local0: {t} = v2\n    return i64(local0)\n}}\n';(folder/'check.kova').write_text(k);(folder/'native.kova').write_text('import std\nimport std::stdout\n\n'+k+'\nfn main(io: std::Io) !std::IoError {\n    try stdout::print("${check()}\\n", io)\n}\n');env=os.environ.copy();env['KOVA_CACHE']='0';env['KPROVE_CACHE_DIR']=str(folder/'cache')
  cc,_,_=call(['/usr/bin/clang','-O0','-fsanitize=signed-integer-overflow','-fno-sanitize-recover=signed-integer-overflow',src,'-o','oracle'],folder,'clang-build');need(cc['exit']==0,'compilation failed');cr,cout,cerr=call([folder/'oracle'],folder,'c-original-witness');pr,pout,_=call([a.prover,'--json','--no-cache','--solver=both','check.kova'],folder,'proof-uncached',env);vr,parsed=prover_result(pr['exit'],pout);nr,no,ne=call([COMP,'run','--release','--no-cache','native.kova'],folder,'kova-native',env)
  match=e and cr['exit']==0 and 'runtime error' not in cerr and vr=='SAFE' and nr['exit']==0 and no.strip()==cout.strip();row={'task':str(y.relative_to(P/'source')),'property':'no-overflow','official_expected':'SAFE' if e else 'UNSAFE','source_sha256':sha(src),'official_yaml_sha256':sha(y),'generated_sha256':sha(folder/'check.kova'),'actual_c_value':cout.strip(),'actual_kova_value':no.strip(),'kprove':vr,'proof_summary':parsed.get('summary'),'proof_results':parsed.get('results'),'uncached_ms':pr['ms'],'match':bool(match),'scope':'explicit clang two-complement narrow; applicable because no subsequent arithmetic and SV-COMP excludes conversions from overflow'}
  for stage in ('cold_cache','warm_cache'):
   z,zo,_=call([a.prover,'--json','--solver=both','check.kova'],folder,stage,env);rs,pj=prover_result(z['exit'],zo);row[stage+'_ms']=z['ms'];row[stage+'_verdict']=rs;row[stage+'_cache_hits']=pj.get('summary',{}).get('cache_hits');row['match']=row['match'] and rs==vr
  row['prover_sha256']=sha(a.prover);row['compiler_sha256']=sha(COMP);rows.append(row)
 (out/'eligibility.json').write_text(json.dumps(candidates,indent=2));(out/'manifest.json').write_text(json.dumps(rows,indent=2));print(json.dumps(rows,indent=2));return 0 if len(candidates)==15 and len(rows)==1 and rows[0]['match'] else 1
if __name__=='__main__':sys.exit(main())
