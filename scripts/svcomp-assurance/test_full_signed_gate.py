#!/usr/bin/env python3
import json,pathlib,subprocess,tempfile,shutil,unittest,sys
P=pathlib.Path('.').resolve(); normal='replay-overflow'; profile='replay-narrowing'
class SignedGate(unittest.TestCase):
 def run_control(self,mutator):
  with tempfile.TemporaryDirectory(prefix='signed-gate-red.') as tmp:
   t=pathlib.Path(tmp)
   for name in ('source','source-sha.json','signedintegeroverflow-regression.json'):(t/name).symlink_to(P/name)
   for name in (normal,profile):shutil.copytree(P/name,t/name,ignore=shutil.ignore_patterns('cache','kova-out','oracle'))
   mutator(t)
   p=subprocess.run([sys.executable,str(P/'check_full_signed_category.py'),normal,profile],cwd=t,capture_output=True,text=True)
   return p.returncode,p.stdout,p.stderr
 def change(self,t,which,func):
  f=t/which/'manifest.json';x=json.loads(f.read_text());func(x);f.write_text(json.dumps(x))
 def test_green(self):self.assertEqual(self.run_control(lambda t:None)[0],0)
 def test_missing_case(self):self.assertNotEqual(self.run_control(lambda t:self.change(t,normal,lambda x:x.pop()))[0],0)
 def test_false_proved(self):
  def change(x):next(z for z in x if z['expected']=='UNSAFE')['kprove']='SAFE'
  self.assertNotEqual(self.run_control(lambda t:self.change(t,normal,change))[0],0)
 def test_no_terminal_profile(self):self.assertNotEqual(self.run_control(lambda t:self.change(t,profile,lambda x:x.clear()))[0],0)
 def test_profile_requires_actual_oracle(self):self.assertNotEqual(self.run_control(lambda t:self.change(t,profile,lambda x:x[0].update(actual_c_value='0')))[0],0)
 def test_profile_must_have_uncached_proof(self):self.assertNotEqual(self.run_control(lambda t:self.change(t,profile,lambda x:x[0]['proof_summary'].update(cache_hits=1)))[0],0)
 def test_warm_mismatch(self):self.assertNotEqual(self.run_control(lambda t:self.change(t,normal,lambda x:x[0].update(warm_cache_verdict='UNKNOWN')))[0],0)
if __name__=='__main__':unittest.main(verbosity=2)
