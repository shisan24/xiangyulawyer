# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import hashlib, importlib.util, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path
from docx import Document
sys.dont_write_bytecode=True
ROOT=Path(os.environ.get('DELIVERY_TEST_ROOT') or Path(__file__).resolve().parents[2])
sys.path.insert(0,str(ROOT/'scripts'));sys.path.insert(0,str(ROOT/'scripts'/'mail'))
import lawyer_quality_state as quality
CG=ROOT/'skills/legal/contract-review-delivery/scripts/case_gate.py'
READER=ROOT/'lawyer-os/scripts/material_read_gate_check.py'
SAMPLES=Path(r'[本地路径]')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()

class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.inputs=self.root/'inputs';self.inputs.mkdir();self.src=self.inputs/'source.docx'
        self.report=self.root/'review.docx';self.gate=self.root/'gate.json';self.evidence=self.root/'reading.json';self.table=self.root/'_材料清点.md';self.qa=self.root/'qa.md'
        for p,text in [(self.src,'第一条 服务义务：双方按约履行。'),(self.report,'审查意见：核对服务条款及代理立场。')]:
            d=Document();d.add_paragraph(text);d.save(p)
        self.table.write_text('| 材料名称 | 路径 | 页/张 | 已读页码 | 状态 |\n|---|---|---|---|---|\n| source | source.docx | 1 | 全文 | 已读（实质） |\n',encoding='utf-8')
        r=self.call(READER,['--file',self.table,'--scope-dir',self.inputs,'--out',self.evidence,'--json']);self.assertEqual(r.returncode,0,r.stdout)
        snap=json.loads(self.evidence.read_text(encoding='utf-8'))['material_snapshot_sha256']
        self.qa.write_text(f'clause_trace 通过\nstance_consistency 通过\n结论：通过\n复核方：合成复核模型（独立上下文：是）\n独立执行记录：synthetic-fixture-not-real-review\n{sha(self.src)}\n{sha(self.report)}\n{snap}\n',encoding='utf-8')
    def tearDown(self):self.tmp.cleanup()
    def call(self,script,args):
        return subprocess.run([sys.executable,'-B',str(script)]+[str(x) for x in args],capture_output=True,text=True,encoding='utf-8',errors='replace')
    def generate(self,omit=None,profile='contract_review'):
        options={'--source':self.src,'--profile':profile,'--samples':SAMPLES,'--qa':self.qa,'--out':self.gate,'--material-evidence':self.evidence,'--material-scope':self.inputs,'--material-table':self.table}
        options.pop(omit,None)
        return self.call(CG,[self.report]+[x for pair in options.items() for x in pair])
    def register(self,preview=False):
        args=[self.root,'--gate',self.gate,'--qa',self.qa,'--note','合成测试本机交付']
        if preview:args+=['--preview']
        return self.call(ROOT/'scripts/mail/mark_handled.py',args)
    def ready(self):
        r=self.generate();self.assertEqual(r.returncode,0,r.stdout+r.stderr);g=json.loads(r.stdout);self.assertTrue(g['release_ready'],r.stdout)
        r=self.register();self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def send(self,attachment=None):
        return self.call(ROOT/'scripts/mail/send_checked.py',[self.root,'--to','邮箱','--subject','synthetic','--body','fixture','--attach',attachment or self.report,'--dry-run'])
    def test_review_without_clean_or_ledger(self):
        self.ready();rec=json.loads((self.root/'_处理回执.json').read_text(encoding='utf-8'))
        self.assertEqual([a['role'] for a in rec['version_evidence']['artifacts']],['path'])
    def test_missing_material_evidence(self):
        r=self.generate(omit='--material-evidence');self.assertNotEqual(r.returncode,0);self.assertFalse(json.loads(r.stdout)['release_ready'])
    def test_missing_material_scope(self):self.assertNotEqual(self.generate(omit='--material-scope').returncode,0)
    def test_unclosed_manual_review(self):
        self.qa.write_text(self.qa.read_text(encoding='utf-8').replace('clause_trace 通过','clause_trace 待核'),encoding='utf-8');self.assertNotEqual(self.generate().returncode,0)
    def test_qa_without_material_digest(self):
        snap=json.loads(self.evidence.read_text(encoding='utf-8'))['material_snapshot_sha256'];self.qa.write_text(self.qa.read_text(encoding='utf-8').replace(snap,''),encoding='utf-8');self.assertNotEqual(self.generate().returncode,0)
    def test_source_outside_read_scope(self):
        p=self.root/'other.docx';p.write_bytes(self.src.read_bytes());self.src=p;self.assertNotEqual(self.generate().returncode,0)
    def test_material_changed_registration_rejected(self):
        self.assertEqual(self.generate().returncode,0);self.src.write_bytes(self.src.read_bytes()+b'changed');self.assertNotEqual(self.register().returncode,0)
    def test_material_changed_resume_invalid(self):
        self.ready();self.src.write_bytes(self.src.read_bytes()+b'changed');r=quality.inspect_receipt(self.root);self.assertNotEqual(r['version_state'],'current_version_matched')
    def test_material_changed_send_rejected(self):
        self.ready();self.src.write_bytes(self.src.read_bytes()+b'changed');r=self.send();self.assertNotEqual(r.returncode,0);self.assertIn('材料',r.stdout)
    def test_valid_send_dry_run(self):
        self.ready();r=self.send();self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn('DRY-RUN OK',r.stdout)
    def test_original_source_not_external_attachment(self):
        self.ready();self.assertNotEqual(self.send(self.src).returncode,0)
    def test_qa_changed_after_registration(self):
        self.ready();self.qa.write_text(self.qa.read_text(encoding='utf-8')+'\nchanged\n',encoding='utf-8');self.assertNotEqual(self.send().returncode,0)
    def test_gate_replaced_after_registration(self):
        self.ready();d=json.loads(self.gate.read_text(encoding='utf-8'));d['new_note']='changed';self.gate.write_text(json.dumps(d),encoding='utf-8');self.assertNotEqual(self.send().returncode,0)
    def test_missing_material_reference_not_downgraded(self):
        self.assertEqual(self.generate().returncode,0);d=json.loads(self.gate.read_text(encoding='utf-8'));d.pop('material_binding');self.gate.write_text(json.dumps(d),encoding='utf-8');self.assertNotEqual(self.register().returncode,0)
    def test_common_does_not_bypass_material(self):
        r=self.generate(omit='--material-evidence',profile='common');self.assertNotEqual(r.returncode,0)
    def test_legacy_receipt_history_kept_but_cannot_resend(self):
        g={'ok':True,'release_ready':True,'profile':'common','path':str(self.report),'sha256':sha(self.report),'artifact_hashes':{'document':sha(self.report)},'required_checks':['file_integrity','placeholder_scan'],'checks':[{'id':x,'status':'pass'} for x in ['file_integrity','placeholder_scan']]}
        self.gate.write_text(json.dumps(g),encoding='utf-8')
        bound=quality.validate_gate(self.gate,self.root,register=True,require_material=False)
        rec={'status':'completed','state':'qa_passed','full_gate_binding':True,'version_evidence':bound,'qa_path':str(self.qa),'qa_evidence':{'sha256':sha(self.qa)}}
        (self.root/'_处理回执.json').write_text(json.dumps(rec),encoding='utf-8')
        history=quality.inspect_receipt(self.root);self.assertEqual(history['version_state'],'current_version_matched');self.assertEqual(history['material_state'],'historical_unbound');self.assertFalse(history['current_release_ready'])
        self.assertNotEqual(self.register().returncode,0);self.assertNotEqual(self.send().returncode,0)
    def test_profile_fixed_tables_equal(self):
        spec=importlib.util.spec_from_file_location('cg',CG);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
        self.assertEqual(mod.PROFILES,quality.PROFILE_REQUIRED)
    def load_cg(self):
        spec=importlib.util.spec_from_file_location('cg_test',CG);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
    def test_negative_manual_conclusions(self):
        m=self.load_cg()
        for line in ['clause_trace 已核，但不符合要求','stance_consistency 已核，结论错误','clause_trace unclosed','clause_trace not closed']:
            cid=line.split()[0];self.assertFalse(m.manual_closed(cid,line),line)
        self.assertTrue(m.manual_closed('clause_trace','clause_trace 已核对通过'))
    def test_old_schema_with_valid_materials_rejected_for_new_action(self):
        self.assertEqual(self.generate().returncode,0);original=json.loads(self.gate.read_text(encoding='utf-8'))
        for schema in [None,'unknown/v999']:
            d=dict(original)
            if schema is None:d.pop('schema')
            else:d['schema']=schema
            self.gate.write_text(json.dumps(d),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'lawyer-gate/v2'):quality.validate_gate(self.gate,self.root,register=True)
    def test_review_reduced_check_set_rejected(self):
        self.assertEqual(self.generate().returncode,0);d=json.loads(self.gate.read_text(encoding='utf-8'));d['required_checks']=['file_integrity'];self.gate.write_text(json.dumps(d),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'检查集'):quality.validate_gate(self.gate,self.root,register=True)
    def test_registration_lock_rechecks_qa_version(self):
        from contextlib import contextmanager
        self.assertEqual(self.generate(omit='--qa',profile='common').returncode,0)
        spec=importlib.util.spec_from_file_location('mh_lock_test',ROOT/'scripts/mail/mark_handled.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        @contextmanager
        def changing_lock(path):
            self.qa.write_text(self.qa.read_text(encoding='utf-8').replace('独立执行记录：synthetic-fixture-not-real-review',''),encoding='utf-8');yield
        m.file_lock=changing_lock
        delivery=self.root/'delivery.txt';delivery.write_text('synthetic evidence',encoding='utf-8')
        code=m.main([str(self.root),'--gate',str(self.gate),'--qa',str(self.qa),'--delivered-evidence',str(delivery),'--note','fixture'])
        self.assertNotEqual(code,0);self.assertFalse((self.root/'_处理回执.json').exists())
    def test_registration_lock_rechecks_delivery_evidence(self):
        from contextlib import contextmanager
        self.assertEqual(self.generate(omit='--qa',profile='common').returncode,0)
        spec=importlib.util.spec_from_file_location('mh_delivery_test',ROOT/'scripts/mail/mark_handled.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        delivery=self.root/'delivery.txt';delivery.write_text('synthetic evidence',encoding='utf-8')
        @contextmanager
        def changing_lock(path):
            delivery.write_text('changed',encoding='utf-8');yield
        m.file_lock=changing_lock
        code=m.main([str(self.root),'--gate',str(self.gate),'--qa',str(self.qa),'--delivered-evidence',str(delivery),'--note','fixture'])
        self.assertNotEqual(code,0);self.assertFalse((self.root/'_处理回执.json').exists())
    def test_qa_changed_between_gate_and_registration(self):
        self.assertEqual(self.generate().returncode,0);self.qa.write_text(self.qa.read_text(encoding='utf-8')+'\nchanged',encoding='utf-8');r=self.register();self.assertNotEqual(r.returncode,0);self.assertIn('复核记录',r.stderr)
    def test_resaving_receipt_keeps_delivery_history(self):
        self.ready();p=self.root/'_处理回执.json';r=json.loads(p.read_text(encoding='utf-8'));r['deliveries']=[{'status':'attempted','delivery_id':'fixture'}];p.write_text(json.dumps(r),encoding='utf-8')
        self.assertEqual(self.register().returncode,0);self.assertEqual(json.loads(p.read_text(encoding='utf-8'))['deliveries'],r['deliveries'])

if __name__=='__main__':unittest.main()
