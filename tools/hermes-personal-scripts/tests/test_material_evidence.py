# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import argparse, importlib.util, json, os, sqlite3, sys, tempfile, unittest
from pathlib import Path
from contextlib import closing
sys.dont_write_bytecode = True
MODULE = os.environ.get('MATERIAL_GATE_MODULE') or str((Path(__file__).resolve().parents[2]/'lawyer-os/scripts/material_read_gate_check.py'))
spec = importlib.util.spec_from_file_location('material_gate', MODULE)
gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
HEAD = '| 材料名称 | 路径 | 页/张 | 已读页码 | 状态 |\n|---|---|---|---|---|\n'

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        self.scope = self.root/'materials'; self.scope.mkdir()
        self.table = self.root/'_材料清点.md'; self.out = self.root/'evidence.json'
        self.source = self.scope/'A.pdf'; self.source.write_bytes(b'synthetic pdf content')
        os.utime(self.source, (1000000000,)*2)
        self.table.write_text(HEAD+'| A | A.pdf | 2 | 1-2 | 已读（实质） |\n', encoding='utf-8')
        self.old_home = os.environ.get('HERMES_HOME'); os.environ['HERMES_HOME'] = str(self.root/'hermes')
    def tearDown(self):
        if self.old_home is None: os.environ.pop('HERMES_HOME',None)
        else: os.environ['HERMES_HOME'] = self.old_home
        self.tmp.cleanup()
    def generate(self, **kw):
        args=argparse.Namespace(file=str(self.table),scope_dir=str(self.scope),out=str(self.out),user_authorized='',previous_evidence='',authorization_evidence='')
        for k,v in kw.items():setattr(args,k,str(v))
        return gate.run(args)
    def verify(self, **kw):
        return gate.validate_material_evidence(self.out,scope_dir=kw.get('scope_dir',self.scope),table_path=kw.get('table_path',self.table))
    def saved(self):return json.loads(self.out.read_text(encoding='utf-8'))
    def save(self,d):self.out.write_text(json.dumps(d,ensure_ascii=False),encoding='utf-8')
    def auth(self,role='user',quote='先按已读部分分析',paths=None):
        from datetime import datetime,timezone
        self.generate();d=self.saved();home=Path(os.environ['HERMES_HOME']);home.mkdir(exist_ok=True)
        with closing(sqlite3.connect(home/'state.db')) as c, c:
            c.execute('create table messages (id integer, session_id text, role text, content text)')
            c.execute('insert into messages values (1,?,?,?)',('fixture',role,quote))
        a={'schema':'material-read-authorization/v1','quote':quote,'source':{'session_id':'fixture','message_id':1},'scope_root':str(self.scope),'table_sha256':d['table_sha256'],'material_snapshot_sha256':d['material_snapshot_sha256'],'authorized_paths':paths or ['A.pdf'],'recorded_at':datetime.now(timezone.utc).isoformat()}
        p=self.root/'authorization.json';p.write_text(json.dumps(a,ensure_ascii=False),encoding='utf-8');return p
    def partial(self):self.table.write_text(HEAD+'| A | A.pdf | 2 | 1 | 部分 |\n',encoding='utf-8')
    def test_generate_and_verify(self):
        r,c=self.generate();self.assertEqual(c,0);self.assertTrue(self.out.exists());self.assertTrue(self.verify()['release_ready'])
    def test_content_change_same_mtime(self):
        self.generate();st=self.source.stat();self.source.write_bytes(b'changed bytes');os.utime(self.source,ns=(st.st_atime_ns,st.st_mtime_ns))
        with self.assertRaises(ValueError):self.verify()
    def test_mtime_only(self):
        self.generate();os.utime(self.source,(self.table.stat().st_mtime+50,)*2);self.assertTrue(self.verify()['release_ready'])
    def test_previous_mtime_only(self):
        self.generate();os.utime(self.source,(self.table.stat().st_mtime+50,)*2);r,c=self.generate(previous_evidence=self.out);self.assertEqual(c,0);self.assertTrue(self.verify()['release_ready'])
    def test_previous_change_not_reendorsed(self):
        self.generate();self.source.write_bytes(b'new material');r,c=self.generate(previous_evidence=self.out);self.assertNotEqual(c,0);self.assertFalse(self.saved()['release_ready'])
    def test_added_material(self):
        self.generate();(self.scope/'B.pdf').write_bytes(b'new')
        with self.assertRaises(ValueError):self.verify()
    def test_deleted_material(self):
        self.generate();self.source.unlink()
        with self.assertRaises(ValueError):self.verify()
    def test_table_changed(self):
        self.generate();self.table.write_text(self.table.read_text(encoding='utf-8')+'\n',encoding='utf-8')
        with self.assertRaises(ValueError):self.verify()
    def test_wrong_scope(self):
        self.generate()
        with self.assertRaises(ValueError):self.verify(scope_dir=self.root)
    def test_wrong_table(self):
        self.generate()
        with self.assertRaises(ValueError):self.verify(table_path=self.root/'wrong.md')
    def test_missing_receipt(self):
        with self.assertRaises(ValueError):self.verify()
    def test_forged_ready_for_partial(self):
        self.partial();self.generate();d=self.saved();d['release_ready']=True;d['exit_code']=0;d['gate']='open';self.save(d)
        with self.assertRaises(ValueError):self.verify()
    def test_raw_authorization_not_evidence(self):
        self.partial();r,c=self.generate(user_authorized='继续');self.assertNotEqual(c,0);self.assertFalse(self.saved()['release_ready'])
    def test_source_bound_partial(self):
        self.partial();a=self.auth();r,c=self.generate(authorization_evidence=a);self.assertEqual(c,0);self.assertTrue(self.verify()['release_ready']);self.assertEqual(self.saved()['passed'],0)
    def test_non_user_source(self):
        self.partial();a=self.auth(role='assistant');r,c=self.generate(authorization_evidence=a);self.assertNotEqual(c,0)
    def test_quote_not_in_source(self):
        self.partial();a=self.auth();d=json.loads(a.read_text(encoding='utf-8'));d['quote']='我同意所有材料';a.write_text(json.dumps(d),encoding='utf-8');self.assertNotEqual(self.generate(authorization_evidence=a)[1],0)
    def test_authorization_other_scope(self):
        self.partial();a=self.auth();d=json.loads(a.read_text(encoding='utf-8'));d['scope_root']=str(self.root);a.write_text(json.dumps(d),encoding='utf-8');self.assertNotEqual(self.generate(authorization_evidence=a)[1],0)
    def test_authorization_other_paths(self):
        self.partial();a=self.auth(paths=['B.pdf']);self.assertNotEqual(self.generate(authorization_evidence=a)[1],0)
    def test_output_does_not_overwrite_table(self):
        before=self.table.read_bytes();self.assertNotEqual(self.generate(out=self.table)[1],0);self.assertEqual(self.table.read_bytes(),before)
    def test_output_does_not_overwrite_material(self):
        before=self.source.read_bytes();self.assertNotEqual(self.generate(out=self.source)[1],0);self.assertEqual(self.source.read_bytes(),before)
    def test_output_inside_scope(self):
        self.out=self.scope/'_阅读检查.json';self.assertEqual(self.generate()[1],0);self.assertTrue(self.verify()['release_ready'])
    def test_future_timestamp(self):
        self.generate();d=self.saved();d['checked_at']='2999-01-01T00:00:00+00:00';self.save(d)
        with self.assertRaises(ValueError):self.verify()
    def test_failed_receipt_invalidates_previous(self):
        self.generate();self.partial();self.assertNotEqual(self.generate()[1],0)
        with self.assertRaises(ValueError):self.verify()
    def test_generated_snapshot_paths_cannot_escape(self):
        self.generate();d=self.saved();d['materials'][0]['path']='../outside';self.save(d)
        with self.assertRaises(ValueError):self.verify()
    def test_previous_verified_authorization_reused(self):
        self.partial();a=self.auth();self.assertEqual(self.generate(authorization_evidence=a)[1],0)
        self.assertEqual(self.generate(previous_evidence=self.out)[1],0);self.assertTrue(self.verify()['authorization_verified'])
    def test_shared_consumer(self):
        self.generate()
        qp=os.environ.get('QUALITY_STATE_MODULE') or str((Path(__file__).resolve().parents[2]/'scripts/lawyer_quality_state.py'))
        spec=importlib.util.spec_from_file_location('quality',qp);quality=importlib.util.module_from_spec(spec);spec.loader.exec_module(quality)
        quality._material_gate_path=lambda: Path(MODULE)
        self.assertTrue(quality.validate_material_evidence(self.out,scope_dir=self.scope,table_path=self.table)['release_ready'])
        self.source.write_bytes(b'changed')
        with self.assertRaises(ValueError):quality.validate_material_evidence(self.out,scope_dir=self.scope,table_path=self.table)
    def test_malformed_authorization_source(self):
        self.partial();a=self.auth();d=json.loads(a.read_text(encoding='utf-8'));d['source']='invalid';a.write_text(json.dumps(d),encoding='utf-8')
        self.assertNotEqual(self.generate(authorization_evidence=a)[1],0)
    def test_generation_detects_concurrent_change(self):
        original=gate._snapshot;calls=[0]
        def changing(*args,**kw):
            calls[0]+=1
            if calls[0]==2:self.source.write_bytes(b'changed while checking')
            return original(*args,**kw)
        gate._snapshot=changing
        try:self.assertNotEqual(self.generate()[1],0)
        finally:gate._snapshot=original
        self.assertFalse(self.saved()['release_ready'])
    def test_authorization_message_removed(self):
        self.partial();a=self.auth();self.assertEqual(self.generate(authorization_evidence=a)[1],0)
        with closing(sqlite3.connect(Path(os.environ['HERMES_HOME'])/'state.db')) as c,c:c.execute('delete from messages')
        with self.assertRaises(ValueError):self.verify()
    def test_failed_output_never_reopens(self):
        self.partial();self.generate();d=self.saved();d['release_ready']=True;self.save(d)
        with self.assertRaises(ValueError):self.verify()
    def test_previous_verify_without_write(self):
        self.out=self.scope/'_阅读检查.json';self.generate();before=self.out.read_bytes()
        self.assertEqual(self.generate(out='',previous_evidence=self.out)[1],0);self.assertEqual(self.out.read_bytes(),before)
    def test_concurrent_output_preserved(self):
        original=gate._atomic_evidence
        def conflicting(path,data,expected_raw):
            Path(path).write_text('other writer',encoding='utf-8');return original(path,data,expected_raw)
        gate._atomic_evidence=conflicting
        try:self.assertNotEqual(self.generate()[1],0)
        finally:gate._atomic_evidence=original
        self.assertEqual(self.out.read_text(encoding='utf-8'),'other writer')

if __name__=='__main__':unittest.main()
