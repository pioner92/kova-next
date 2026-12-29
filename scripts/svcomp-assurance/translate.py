#!/usr/bin/env python3
"""Conservative deterministic scalar C/LP64 → Kova mapper, no expected verdict input.
Clang's typed AST fixes integer promotions and usual arithmetic conversions. All arithmetic
retains original signed width. Only simple terminal printf of an integer is represented by
returning that value; no intervening control flow/effectful calls allowed. Signed narrowing
is supported only if a syntax-directed exact constant evaluation establishes representability.
That evaluator never substitutes arithmetic in emitted code. Unsupported constructs fail closed.
"""
import json,sys,subprocess,re,pathlib
T={'short':'i16','unsigned short':'u16','int':'i32','unsigned int':'u32','long':'i64','long long':'i64','unsigned long':'u64','unsigned long long':'u64'}
class Unsupported(Exception):pass
def need(c,s):
 if not c:raise Unsupported(s)
def ty(n):
 s=n.get('type',{}).get('qualType');need(s in T,f'unsupported type {s}');return T[s]
def bounds(t):
 n=int(t[1:]);return (-(1<<(n-1)),(1<<(n-1))-1) if t[0]=='i' else (0,(1<<n)-1)
def fit(v,t):
 l,h=bounds(t);return v is not None and l<=v<=h
def norm(v,t):
 if v is None:return None
 if t[0]=='u':return v%(1<<int(t[1:]))
 return v if fit(v,t) else None
class Translator:
 def __init__(self):self.code=[];self.env={};self.values={};self.ops=[];self.n=0
 def tmp(self,t,e,v,n):
  self.n+=1;name='v'+str(self.n);self.code.append(f'    let {name}: {t} = {e}');return (name,t,v)
 def record(self,n,t,op):
  self.ops.append({'kind':op,'type':t,'source_range':n.get('range',{}),'target_line':len(self.code)+2})
 def expr(self,n):
  c=n.get('inner',[]);k=n['kind'];t=ty(n)
  if k=='IntegerLiteral':
   v=int(n['value']);need(fit(v,t),'out of range literal');return self.tmp(t,str(v),v,n)
  if k=='DeclRefExpr':
   name=n['referencedDecl']['id'];need(name in self.env,'unbound decl');r=self.env[name];need(r[1]==t,'ref type mismatch');return (r[0],t,self.values[name])
  if k in ('ParenExpr','ImplicitCastExpr','CStyleCastExpr'):
   need(len(c)==1,'cast arity');a,s,v=self.expr(c[0]);
   if k=='ParenExpr' or n.get('castKind') in ('LValueToRValue','NoOp'):
    need(s==t,'identity cast changed width');return a,t,v
   need(n.get('castKind')=='IntegralCast','cast kind '+str(n.get('castKind')))
   if s==t:return a,t,v
   if t[0]=='i':
    sl,sh=bounds(s);tl,th=bounds(t)
    need(tl<=sl and sh<=th or fit(v,t),f'implementation-defined or unproven signed conversion {s}->{t}')
    cast=f'{t}({a})';cv=v
   else:cast=f'{t}.wrap({a})';cv=norm(v,t)
   self.record(n,t,'IntegralCast');return self.tmp(t,cast,cv,n)
  if k=='BinaryOperator':
   op=n['opcode'];need(op in ('+','-','*','/','%'),'binary '+op);need(len(c)==2,'binary arity')
   a,s,x=self.expr(c[0]);b,u,y=self.expr(c[1]);need(s==t==u,'C promotion width mismatch')
   need(t[0]=='i','unsigned arithmetic not yet supported')
   v=None
   if x is not None and y is not None:
    if op=='+':v=x+y
    elif op=='-':v=x-y
    elif op=='*':v=x*y
    elif y!=0 and not(x==bounds(t)[0] and y==-1):
     q=(abs(x)//abs(y))*(-1 if (x<0)!=(y<0) else 1);v=q if op=='/' else x-q*y
   self.record(n,t,op);return self.tmp(t,f'{a} {op} {b}',norm(v,t),n)
  if k=='UnaryOperator':
   op=n['opcode'];need(op=='-' and len(c)==1,'unary '+op);need(t[0]=='i','unsigned negation unsupported');a,s,v=self.expr(c[0]);need(s==t,'unary type mismatch');self.record(n,t,op);return self.tmp(t,f'-{a}',norm(-v if v is not None else None,t),n)
  raise Unsupported('expression '+k)
 def translate(self,ast):
  mains=[n for n in ast['inner'] if n.get('name')=='main' and n.get('kind')=='FunctionDecl' and any(x['kind']=='CompoundStmt' for x in n.get('inner',[]))]
  need(len(mains)==1,'ambiguous or missing main');m=mains[0];need(len(m['inner'])==1 and m['inner'][0]['kind']=='CompoundStmt','main parameters/attributes unsupported')
  body=m['inner'][0]['inner'];need(len(body)>=2 and body[-1]['kind']=='ReturnStmt' and body[-2]['kind']=='CallExpr','expected terminal printf then return')
  ret=body[-1]['inner'];need(len(ret)==1 and ret[0]['kind']=='IntegerLiteral' and ret[0]['value']=='0' and ty(ret[0])=='i32','main return is not literal 0')
  updated={n['inner'][0]['referencedDecl']['id'] for n in body[:-2] if n['kind']=='UnaryOperator' and n.get('opcode') in ('++','--') and len(n.get('inner',[]))==1 and n['inner'][0]['kind']=='DeclRefExpr'}
  for n in body[:-2]:
   if n['kind']=='DeclStmt':
    for child in n['inner']:
     need(child['kind']=='VarDecl' and len(child.get('inner',[]))==1,'unsupported declaration');need(child.get('storageClass') is None,'storage class unsupported');s=ty(child);a,t,v=self.expr(child['inner'][0]);need(s==t,'decl conversion missing');name='local'+str(len(self.env));self.code.append(f'    {"var" if child["id"] in updated else "let"} {name}: {t} = {a}');self.env[child['id']]=(name,t,v);self.values[child['id']]=v
   elif n['kind']=='UnaryOperator' and n['opcode'] in ('++','--'):
    c=n['inner'];need(len(c)==1 and c[0]['kind']=='DeclRefExpr','update requires local');name=c[0]['referencedDecl']['id'];need(name in self.env,'unbound update');a,t,_=self.env[name];need(t in ('i32','i64') and ty(n)==t,'update promotion unsupported');v=self.values[name];op=n['opcode'][0];self.record(n,t,n['opcode']);self.code.append(f'    {a} {op}= 1');self.values[name]=norm((v+1 if op=='+' else v-1) if v is not None else None,t)
   else:raise Unsupported('statement '+n['kind'])
  c=body[-2]['inner'];need(len(c)==3,'terminal printf arity')
  x=c[0]
  while x['kind']=='ImplicitCastExpr' and len(x['inner'])==1:x=x['inner'][0]
  need(x['kind']=='DeclRefExpr' and x['referencedDecl']['name']=='printf','terminal call not printf')
  x=c[1]
  while x['kind']=='ImplicitCastExpr' and len(x['inner'])==1:x=x['inner'][0]
  need(x['kind']=='StringLiteral' and x['value'] in ('"%d\\n"','"%ld\\n"','"value %hu"'),'printf format unsupported')
  a,t,v=self.expr(c[2]);need(t in ('i32','i64'),'printf argument unsupported');self.code.append(f'    return i64({a})' if t!='i64' else f'    return {a}')
  return 'pub fn check() i64 {\n'+'\n'.join(self.code)+'\n}\n',self.ops

def run(p):
 r=subprocess.run(['/usr/bin/clang','-x','c','-Xclang','-ast-dump=json','-fsyntax-only',str(p)],capture_output=True,text=True);need(r.returncode==0,'clang AST parse failed: '+r.stderr[-500:]);return Translator().translate(json.loads(r.stdout))
if __name__=='__main__':
 try:
  source,ops=run(pathlib.Path(sys.argv[1]));print(source,end='')
 except Unsupported as e: print('UNSUPPORTED:',e,file=sys.stderr);sys.exit(3)
