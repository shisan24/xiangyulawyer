# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import argparse,contextlib,hashlib,importlib.util,io,json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.dont_write_bytecode=True
H=Path(__file__).resolve().parents[2];S=Path(os.environ.get('CLOSEOUT_TEST_ROOT') or r'[本地路径]');S.mkdir(parents=True,exist_ok=True)
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
G=load('edge_gate_tests',H/'lawyer-os/scripts/tests/test_material_read_gate.py')
E=load('edge_evidence_tests',H/'scripts/tests/test_material_evidence.py')
R=load('edge_resume_tests',H/'scripts/tests/test_article_resume.py')

class MaterialEdges(unittest.TestCase):
    setUp=G.GateTests.setUp;tearDown=G.GateTests.tearDown
    file=G.GateTests.file;run_gate=G.GateTests.run_gate;good=G.GateTests.good
    def test_A01_empty_reason_and_closed(self):
        r,c=self.run_gate();self.assertEqual(c,2);self.assertFalse(r['release_ready']);self.assertIn('empty_inventory',r['reason'])
    def test_A02_exact_unlisted_path(self):
        self.file('A.pdf');b=self.file('B.pdf');r,c=self.run_gate(self.good());self.assertEqual(c,1)
        self.assertIn(str(b),r['scope']['not_in_table']);self.assertTrue(any(x['code']=='unlisted_material' and x['path']==str(b) for x in r['diagnostics']))
    def test_A03_same_name_exact_path(self):
        self.file('a/A.pdf');b=self.file('b/A.pdf');r,c=self.run_gate(self.good('a/A.pdf'));self.assertEqual(c,1)
        self.assertEqual(r['scope']['not_in_table'],[str(b)])
    def test_A04_scope_failure_is_explicit(self):
        self.file('A.pdf');r,c=self.run_gate(self.good(),scope=self.root/'absent');self.assertEqual(c,2);self.assertFalse(r['release_ready']);self.assertTrue(r['diagnostics'])
    def test_A08_missing_second_page(self):
        self.file('A.pdf');r,c=self.run_gate('| A | A.pdf | 2 | 1 | 已读 |\n');self.assertEqual(c,1)
        self.assertTrue(any('[2]' in x['detail'] for x in r['diagnostics']))
    def test_A09_missing_coverage_basis(self):
        self.file('A.pdf');r,c=self.run_gate('| A | A.pdf | — | | 已读 |\n');self.assertNotEqual(c,0)
        self.assertTrue(any('有效总页数' in x['detail'] for x in r['diagnostics']))
    def test_A13_absolute_outside_never_opened(self):
        outside=self.root.parent/(self.root.name+'-outside.pdf');outside.write_bytes(b'synthetic outside')
        original=Path.open;reads=[]
        def opened(path,*a,**kw):
            if path.resolve()==outside.resolve():reads.append(str(path));raise AssertionError('outside content accessed')
            return original(path,*a,**kw)
        try:
            with patch.object(Path,'open',opened):r,c=self.run_gate(self.good(str(outside)))
            self.assertEqual(c,2);self.assertFalse(r['release_ready']);self.assertEqual(reads,[])
        finally:outside.unlink()
    def test_A14_escaped_display_windows_subpath(self):
        self.file('sub/nested/A.pdf');r,c=self.run_gate('| 合同\\|附件 | sub\\nested\\A.pdf | 2 | 全文 | 已读 |\n')
        self.assertEqual(c,0);self.assertEqual(r['total'],1);self.assertEqual(r['scope']['not_in_table'],[])
    def test_A15_exclusion_is_not_implemented_and_stays_closed(self):
        self.file('A.pdf');self.file('B.pdf');r,c=self.run_gate(self.good()+'| 排除：据合成范围清单 | B.pdf | 2 | | 排除 |\n')
        self.assertNotEqual(c,0);self.assertFalse(r['release_ready'])

class TextEvidenceEdge(unittest.TestCase):
    setUp=E.EvidenceTests.setUp;tearDown=E.EvidenceTests.tearDown
    generate=E.EvidenceTests.generate;verify=E.EvidenceTests.verify;saved=E.EvidenceTests.saved
    def test_A10_text_coverage_and_hash(self):
        self.source.unlink();self.source=self.scope/'A.txt';self.source.write_text('synthetic text',encoding='utf-8');os.utime(self.source,(1000000000,)*2)
        self.table.write_text(E.HEAD+'| A | A.txt | — | 全文 | 已读（实质） |\n',encoding='utf-8')
        r,c=self.generate();self.assertEqual(c,0);self.assertTrue(self.verify()['release_ready'])
        self.assertIn(hashlib.sha256(self.source.read_bytes()).hexdigest(),json.dumps(self.saved()))

class ArticleEdges(unittest.TestCase):
    setUp=R.ResumeTests.setUp;tearDown=R.ResumeTests.tearDown;receipts=R.ResumeTests.receipts
    def test_D03_both_receipts_reject_changed_draft(self):
        self.receipts();self.draft.write_text('new synthetic draft',encoding='utf-8')
        errors=R.qc.validate_pair(str(self.draft),'合成标题','合成摘要',str(self.a),str(self.b),html=str(self.html),cover=str(self.cover),require_presentation=True)
        hashes=[x for x in errors if 'article_sha256' in x];self.assertEqual(len(hashes),2,errors)
    def test_D01_invalid_completion_cli_is_read_only(self):
        briefs=self.root/'briefs';briefs.mkdir();(briefs/(self.day+'.md')).write_text('synthetic brief',encoding='utf-8')
        (briefs/(self.day+'.complete.json')).write_text(json.dumps({'schema_version':1,'date':self.day,'status':'completed','completed_at':'2000-01-01T00:00:00+00:00','hashes':{}}),encoding='utf-8')
        before={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()}
        r=subprocess.run([sys.executable,'-B',str(H/'scripts/wechat_daily_column_prep.py'),'--resume','--date',self.day,'--ops',str(self.root),'--brief-dir',str(briefs)],capture_output=True,text=True,encoding='utf-8',timeout=60)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr);payload=json.loads(r.stdout)
        self.assertFalse(payload['upstream_completion_verified']);self.assertFalse(payload['push_authorized'])
        after={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.root.rglob('*') if p.is_file()};self.assertEqual(before,after)

if __name__=='__main__':unittest.main()
