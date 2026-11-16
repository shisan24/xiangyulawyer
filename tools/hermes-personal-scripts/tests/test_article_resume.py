# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import datetime,importlib.util,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.dont_write_bytecode=True
H=Path(__file__).resolve().parents[2];ROOT=Path(os.environ.get('CD_STAGE') or H)
sys.path.insert(0,str(ROOT/'scripts'))
import article_resume as resume
spec=importlib.util.spec_from_file_location('fixture_qc',resume.QC_SCRIPT);qc=importlib.util.module_from_spec(spec);spec.loader.exec_module(qc)

class ResumeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.day='2026-11-02';self.render=self.root/'台账'/self.day;self.render.mkdir(parents=True)
        self.draft=self.render/'文章.md';self.draft.write_text('# 合成测试标题\n\n合成正文，非真实文章。',encoding='utf-8')
        self.html=self.render/'推送内容.html';self.cover=self.render/'封面.png';self.html.write_bytes(b'synthetic html');self.cover.write_bytes(b'synthetic cover')
        self.qdir=self.render/'qc';self.qdir.mkdir();self.a=self.qdir/'A.json';self.b=self.qdir/'B.json'
    def tearDown(self):self.tmp.cleanup()
    def run_resume(self,**kw):return resume.inspect_resume(self.day,self.root,**kw)
    def receipts(self):
        for p,kind,need,rid in [(self.a,qc.KIND_A,qc.CHECKS_A,'synthetic-A'),(self.b,qc.KIND_B,qc.CHECKS_B,'synthetic-B')]:
            r={'schema_version':1,'kind':kind,'review_mode':'independent_agent','author_session_id':'local-synthetic-author','reviewer_session_id':rid,'reviewer':rid,'reviewed_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'article_sha256':qc.sha256_of(self.draft),'title':'合成标题','digest':'合成摘要','decision':'approved','unresolved':[],'isolation':{'blind':True,'saw_peer_report':False,'inputs':['synthetic-only']},'checks':{k:{'status':'passed','notes':'仅为合成回归样本的说明，不是真实独立复核结论'} for k in need},'scores':{k:8 for k in need}}
            if kind==qc.KIND_A:r['sources']=[{'claim':'synthetic','source':'synthetic','location':'fixture','status':'verified_current'}]
            else:r['presentation_sha256']=qc.presentation_sha256(str(self.html),str(self.cover))
            p.write_text(json.dumps(r,ensure_ascii=False),encoding='utf-8')
    def test_valid_pair_is_not_push_permission(self):
        self.receipts();r=self.run_resume();self.assertTrue(r['qc_pair_valid'],r['qc_errors']);self.assertFalse(r['push_authorized']);self.assertFalse(r['delivery_verified']);self.assertTrue(r['source_recheck_required'])
    def test_missing_qc(self):self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_one_receipt(self):self.receipts();self.b.unlink();self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_changed_draft(self):self.receipts();self.draft.write_text('changed',encoding='utf-8');self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_changed_cover(self):self.receipts();self.cover.write_bytes(b'changed');self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_changed_html(self):self.receipts();self.html.write_bytes(b'changed');self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_title_override(self):self.receipts();self.assertFalse(self.run_resume(title='新标题')['qc_pair_valid'])
    def test_missing_cover(self):self.receipts();self.cover.unlink();self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_same_reviewer(self):
        self.receipts();r=json.loads(self.b.read_text(encoding='utf-8'));r['reviewer_session_id']='synthetic-A';self.b.write_text(json.dumps(r),encoding='utf-8');self.assertFalse(self.run_resume()['qc_pair_valid'])
    def test_ambiguous_drafts(self):
        (self.render/'另一稿.md').write_text('synthetic',encoding='utf-8');r=self.run_resume(draft_dir=self.render);self.assertEqual(r['next_action'],'resolve_draft_selection')
    def test_no_draft_rendered_exists(self):self.draft.unlink();self.assertEqual(self.run_resume()['next_action'],'locate_saved_draft')
    def test_no_prior_artifacts(self):
        self.draft.unlink();self.html.unlink();self.cover.unlink();self.assertEqual(self.run_resume()['next_action'],'read_prior_run_and_prepare_draft')
    def test_bad_date(self):
        with self.assertRaises(ValueError):resume.inspect_resume('../bad',self.root)
    def test_read_only(self):
        self.receipts();before={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()};self.run_resume();after={str(p):p.read_bytes() for p in self.root.rglob('*') if p.is_file()};self.assertEqual(before,after)
    def test_permission_failure_not_missing(self):
        old=Path.open
        def unreadable(p,*a,**kw):
            if p==self.draft:raise PermissionError('synthetic denied')
            return old(p,*a,**kw)
        with patch.object(Path,'open',unreadable):
            with self.assertRaises(PermissionError):self.run_resume()
    def test_ledger_only_lead(self):
        (self.root/'台账/已发.md').write_text('- 2026-11-02 synthetic id\n',encoding='utf-8');r=self.run_resume();self.assertTrue(r['local_delivery_leads']);self.assertFalse(r['delivery_verified'])
    def test_unreadable_draft_directory(self):
        with patch.object(resume.os,'scandir',side_effect=PermissionError('synthetic denied')):
            with self.assertRaises(PermissionError):self.run_resume(draft_dir=self.root)
    def test_multiple_qc_sets_not_auto_selected(self):
        self.receipts();other=self.root/'drafts';other.mkdir();p=other/'文章.md';p.write_bytes(self.draft.read_bytes());q=other/'qc';q.mkdir()
        (q/'A.json').write_bytes(self.a.read_bytes());(q/'B.json').write_bytes(self.b.read_bytes())
        self.assertEqual(self.run_resume(draft=p)['next_action'],'resolve_qc_selection')
    def test_no_local_state_files_created(self):
        self.receipts();names={str(p) for p in self.root.rglob('*')};self.run_resume();self.assertEqual(names,{str(p) for p in self.root.rglob('*')})

if __name__=='__main__':unittest.main()
