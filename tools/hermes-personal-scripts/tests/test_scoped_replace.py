# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import copy, hashlib, importlib.util, json, os, sys, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
sys.dont_write_bytecode = True
ROOT = Path(os.environ.get('CLOSEOUT_TEST_ROOT') or r'[本地路径]'); ROOT.mkdir(parents=True, exist_ok=True)
MODULE = Path(os.environ.get('SCOPED_DEPLOY_MODULE') or Path.home()/'hermes-agent-self-evolution/safe_deploy.py')
if not MODULE.exists(): MODULE = Path(r'[本地路径]')
spec = importlib.util.spec_from_file_location('scoped_deploy', MODULE)
sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)

class ScopedReplacementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT)
        self.path = Path(self.tmp.name)/'scripts/check.py'; self.path.parent.mkdir()
        self.old = 'import os\n\ndef skills_health(home):\n    value = "long duplicate implementation"\n    return value\n\ndef other():\n    return 7\n'
        self.new = 'import os\n\ndef skills_health(home):\n    return "shared"\n\ndef other():\n    return 7\n'
        self.path.write_text(self.old, encoding='utf-8', newline='\n')
        self.evidence = {'schema': 'python-function-replacement/v1', 'target': str(self.path.resolve()),
            'baseline_file_sha256': sd.sha_file(self.path), 'baseline_text_sha256': sd.sha_text(self.old),
            'candidate_text_sha256': sd.sha_text(self.new), 'functions': ['skills_health'],
            'authorization': {'caller_verified': True, 'quote': 'synthetic replacement authorization',
                              'source': 'synthetic unit fixture', 'scope': 'replace named function only'}}
    def tearDown(self): self.tmp.cleanup()
    def screen(self, e=None, new=None):
        return sd.screen_script_replace(self.path, self.old, new or self.new, self.evidence if e is None else e)
    def test_authorized_exact_function(self): self.assertEqual(self.screen()['status'], 'pass')
    def test_old_mode_still_refuses_shrink(self): self.assertEqual(sd.screen_script_content(self.path, self.old, self.new)['status'], 'refuse')
    def test_no_evidence(self): self.assertEqual(self.screen({})['status'], 'refuse')
    def test_wrong_target(self):
        e=copy.deepcopy(self.evidence); e['target']=str(self.path.parent/'other.py'); self.assertEqual(self.screen(e)['status'],'refuse')
    def test_hash_fields(self):
        for key in ['baseline_file_sha256','baseline_text_sha256','candidate_text_sha256']:
            with self.subTest(key=key):
                e=copy.deepcopy(self.evidence);e[key]='0'*64;self.assertEqual(self.screen(e)['status'],'refuse')
    def test_caller_verification_required(self):
        e=copy.deepcopy(self.evidence);e['authorization']['caller_verified']=False;self.assertEqual(self.screen(e)['status'],'refuse')
    def test_user_quote_required(self):
        e=copy.deepcopy(self.evidence);e['authorization']['quote']='';self.assertEqual(self.screen(e)['status'],'refuse')
    def test_unknown_function(self):
        e=copy.deepcopy(self.evidence);e['functions']=['missing'];self.assertEqual(self.screen(e)['status'],'refuse')
    def test_change_other_function(self):
        n=self.new.replace('return 7','return 8');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_change_import(self):
        n=self.new.replace('import os','import sys');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_change_outside_comment(self):
        n='# unrelated\n'+self.new;e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_signature_change(self):
        n=self.new.replace('(home):','(home, force=False):');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_duplicate_function(self):
        n=self.new+'\ndef skills_health(home):\n    return "shadow"\n';e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_new_authority_phrase_still_blocked(self):
        n=self.new.replace('return "shared"','# 可以直接改\n    return "shared"');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'defer')
    def test_bad_syntax_still_blocked(self):
        n=self.new.replace('return "shared"','return (');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_missing_reference_still_blocked(self):
        n=self.new.replace('return "shared"','# [missing](references/absent.md)\n    return "shared"');e=copy.deepcopy(self.evidence);e['candidate_text_sha256']=sd.sha_text(n)
        self.assertEqual(self.screen(e,n)['status'],'refuse')
    def test_deploy_and_guarded_restore(self):
        backup=self.path.parent/'backup.py'
        r=sd.deploy(self.path,self.old,self.new,backup_path=backup,mode='script_replace',replacement_evidence=self.evidence)
        self.assertTrue(r['ok'],r);self.assertEqual(self.path.read_text(encoding='utf-8'),self.new)
        self.assertEqual(backup.read_text(encoding='utf-8'),self.old)
        self.assertTrue(sd.restore(self.path,backup,r['sha_after'])['ok'])
    def test_disk_drift(self):
        self.path.write_text(self.old+'# changed\n',encoding='utf-8')
        self.assertEqual(self.screen()['status'],'refuse')
    def test_critical_raw_byte_drift_preserved(self):
        original=sd.tempfile.mkstemp
        changed=self.old.replace('\n','\r\n').encode()
        def drift(*a,**kw):
            result=original(*a,**kw);self.path.write_bytes(changed);return result
        with patch.object(sd.tempfile,'mkstemp',drift):
            r=sd.deploy(self.path,self.old,self.new,backup_path=self.path.parent/'backup.py',mode='script_replace',replacement_evidence=self.evidence)
        self.assertFalse(r['ok']);self.assertEqual(self.path.read_bytes(),changed)

if __name__=='__main__': unittest.main()
