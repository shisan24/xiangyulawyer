# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import argparse,contextlib,importlib.util,io,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,Mock

TARGET=Path(os.environ.get('OCR_RESUME_TEST_TARGET') or str(Path(__file__).resolve().parents[2]/'skills/productivity/document-extract/scripts/paddleocr_vl_api.py'))
spec=importlib.util.spec_from_file_location('ocr_resume_tested',TARGET)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
REMOTE={'url':'https://example.invalid/result','total_pages':1,'extracted_pages':1}

class OCRResume(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.src=self.root/'synthetic.pdf';self.src.write_bytes(b'synthetic only')
        self.out=self.root/'out'
        self.args=argparse.Namespace(file_path=str(self.src),outdir=str(self.out),model=m.MODEL,resume_job=None,request_timeout=1,max_wait=1)
        self.quiet=contextlib.redirect_stdout(io.StringIO());self.quiet.__enter__();self.addCleanup(self.quiet.__exit__,None,None,None)
        self.err=contextlib.redirect_stderr(io.StringIO());self.err.__enter__();self.addCleanup(self.err.__exit__,None,None,None)
    def state(self):return json.loads((self.out/'ocr-job.json').read_text(encoding='utf-8'))
    def write(self,state):
        self.out.mkdir(exist_ok=True);m._write_state(self.out/'ocr-job.json',state)
    def existing(self,status='waiting'):
        self.write({'version':1,'source':m._source_identity(str(self.src)),'model':m.MODEL,'job_id':'12345','status':status})
    @staticmethod
    def save(url,directory,timeout):
        (Path(directory)/'doc_0.md').write_text('synthetic recognized page',encoding='utf-8');return 1
    def test_submit_recorded_before_poll_and_completed_no_network(self):
        def poll(*args):self.assertEqual(self.state()['job_id'],'12345');return REMOTE
        with patch.object(m,'submit_job',return_value='12345') as post,patch.object(m,'poll_job',side_effect=poll),patch.object(m,'save_results',side_effect=self.save):
            self.assertEqual(m.run_resumable(self.args),0);post.assert_called_once()
        with patch.object(m,'submit_job') as post,patch.object(m,'poll_job') as get:
            self.assertEqual(m.run_resumable(self.args),0);post.assert_not_called();get.assert_not_called()
    def test_pending_timeout_then_resume_without_post(self):
        self.existing()
        with patch.object(m,'submit_job') as post,patch.object(m,'poll_job',side_effect=TimeoutError):
            self.assertEqual(m.run_resumable(self.args),3);post.assert_not_called()
        self.assertEqual(self.state()['status'],'interrupted')
        with patch.object(m,'submit_job') as post,patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=self.save):
            self.assertEqual(m.run_resumable(self.args),0);post.assert_not_called()
    def test_submit_timeout_unknown_and_no_second_post(self):
        with patch.object(m,'submit_job',side_effect=m.requests.Timeout) as post:
            self.assertEqual(m.run_resumable(self.args),3);self.assertEqual(m.run_resumable(self.args),2);post.assert_called_once()
        self.assertEqual(self.state()['status'],'submission_unknown')
    def test_hard_interruption_submitting_record_prevents_new_post(self):
        self.existing();s=self.state();s.update(job_id=None,status='submitting');self.write(s)
        with patch.object(m,'submit_job') as post:self.assertEqual(m.run_resumable(self.args),2);post.assert_not_called()
    def test_changed_source_refused(self):
        self.existing();self.src.write_bytes(b'changed')
        with patch.object(m,'submit_job') as post,patch.object(m,'poll_job') as get:
            self.assertEqual(m.run_resumable(self.args),2);post.assert_not_called();get.assert_not_called()
    def test_changed_model_refused(self):
        self.existing();self.args.model='other'
        with patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),2);get.assert_not_called()
    def test_resume_id_conflict_refused(self):
        self.existing();self.args.resume_job='9999'
        with patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),2);get.assert_not_called()
    def test_explicit_resume_without_source_never_posts(self):
        self.args.file_path=None;self.args.resume_job='12345'
        with patch.object(m,'submit_job') as post,patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=self.save):
            self.assertEqual(m.run_resumable(self.args),0);post.assert_not_called()
    def test_invalid_resume_id_refused(self):
        self.args.resume_job='../abc'
        with patch.object(m,'submit_job') as post:self.assertEqual(m.run_resumable(self.args),2);post.assert_not_called()
    def test_failed_job_not_resubmitted(self):
        self.existing()
        with patch.object(m,'poll_job',side_effect=m.RemoteJobFailed),patch.object(m,'submit_job') as post:
            self.assertEqual(m.run_resumable(self.args),1);self.assertEqual(self.state()['status'],'remote_failed')
            self.assertEqual(m.run_resumable(self.args),1);post.assert_not_called()
    def test_download_timeout_retains_id_and_no_complete(self):
        self.existing()
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=m.requests.Timeout):
            self.assertEqual(m.run_resumable(self.args),3)
        self.assertEqual(self.state()['job_id'],'12345');self.assertEqual(self.state()['status'],'interrupted')
        self.assertFalse((self.out/'doc_0.md').exists())
    def test_partial_staged_download_not_published(self):
        self.existing()
        def incomplete(url,folder,t):self.save(url,folder,t);raise OSError()
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=incomplete):self.assertEqual(m.run_resumable(self.args),1)
        self.assertFalse((self.out/'doc_0.md').exists())
    def test_output_conflict_preserved(self):
        self.existing();p=self.out/'doc_0.md';p.write_text('manual baseline')
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=self.save):self.assertEqual(m.run_resumable(self.args),1)
        self.assertEqual(p.read_text(),'manual baseline');self.assertNotEqual(self.state()['status'],'completed')
    def test_output_modified_after_completion_refused(self):
        self.existing()
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=self.save):self.assertEqual(m.run_resumable(self.args),0)
        (self.out/'doc_0.md').write_text('edited')
        with patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),2);get.assert_not_called()
    def test_unbound_existing_outputs_preserved(self):
        self.out.mkdir();(self.out/'doc_0.md').write_text('existing')
        with patch.object(m,'submit_job') as post:self.assertEqual(m.run_resumable(self.args),2);post.assert_not_called()
    def test_live_lock_blocks_second_worker(self):
        self.out.mkdir()
        with m._job_lock(self.out),patch.object(m,'submit_job') as post:self.assertEqual(m.run_resumable(self.args),2);post.assert_not_called()
    def test_unknown_state_fails(self):
        response=Mock(status_code=200);response.json.return_value={'data':{'state':'unexpected'}}
        with patch.object(m.requests,'get',return_value=response) as get:
            with self.assertRaises(ValueError):m.poll_job('12345',{},1,1)
        self.assertIn('timeout',get.call_args.kwargs)
    def test_poll_deadline_is_finite(self):
        with patch.object(m.time,'monotonic',side_effect=[0,2]),patch.object(m.requests,'get') as get:
            with self.assertRaises(TimeoutError):m.poll_job('12345',{},1,1)
            get.assert_not_called()
    def test_remote_failure_not_completed(self):
        response=Mock(status_code=200);response.json.return_value={'data':{'state':'failed','errorMsg':'server diagnostic'}}
        with patch.object(m.requests,'get',return_value=response):
            with self.assertRaises(m.RemoteJobFailed):m.poll_job('12345',{},1,1)
    def test_result_path_cannot_escape(self):
        for name in ['../outside','[本地路径]','/outside']:
            with self.subTest(name=name),self.assertRaises(ValueError):m._safe_child(self.root,name)
    def test_empty_result_is_not_success(self):
        response=Mock();response.text=''
        with patch.object(m.requests,'get',return_value=response):
            with self.assertRaises(ValueError):m.save_results('url',str(self.out),1)
    def test_nonpositive_and_nonfinite_timeouts_refused(self):
        for value in ['0','-1','nan','inf']:
            with self.subTest(value=value),self.assertRaises(argparse.ArgumentTypeError):m._positive(value)
    def test_done_partial_remote_pages_refused(self):
        response=Mock(status_code=200);response.json.return_value={'data':{'state':'done','extractProgress':{'totalPages':2,'extractedPages':1,'startTime':'test','endTime':'test'},'resultUrl':{'jsonUrl':'url'}}}
        with patch.object(m.requests,'get',return_value=response):
            with self.assertRaises(ValueError):m.poll_job('12345',{},1,1)
    def test_download_pages_must_match_remote(self):
        self.existing()
        with patch.object(m,'poll_job',return_value={'url':'url','total_pages':2,'extracted_pages':2}),patch.object(m,'save_results',side_effect=self.save):self.assertEqual(m.run_resumable(self.args),1)
        self.assertFalse((self.out/'doc_0.md').exists());self.assertNotEqual(self.state()['status'],'completed')
    def test_source_changes_during_upload_id_preserved_not_completed(self):
        def upload(*args):self.src.write_bytes(b'changed during upload');return '12345'
        with patch.object(m,'submit_job',side_effect=upload),patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),1);get.assert_not_called()
        self.assertEqual(self.state()['job_id'],'12345');self.assertNotEqual(self.state()['status'],'completed')
    def test_source_changes_during_download_not_completed(self):
        self.existing()
        def download(url,directory,timeout):self.src.write_bytes(b'changed during download');return self.save(url,directory,timeout)
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=download):self.assertEqual(m.run_resumable(self.args),1)
        self.assertNotEqual(self.state()['status'],'completed')
    def test_upload_source_changed_id_only_cannot_bypass_even_if_source_restored(self):
        def upload(*args):self.src.write_bytes(b'changed during upload');return '12345'
        with patch.object(m,'submit_job',side_effect=upload):self.assertEqual(m.run_resumable(self.args),1)
        self.src.write_bytes(b'synthetic only');self.args.file_path=None;self.args.resume_job='12345'
        with patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),2);get.assert_not_called()
        self.assertTrue(self.state()['source_changed'])
    def test_bound_source_changed_id_only_refused(self):
        self.existing();self.src.write_bytes(b'new baseline');self.args.file_path=None;self.args.resume_job='12345'
        with patch.object(m,'poll_job') as get:self.assertEqual(m.run_resumable(self.args),2);get.assert_not_called()
    def test_bound_completed_checks_source_even_without_argument(self):
        self.existing()
        with patch.object(m,'poll_job',return_value=REMOTE),patch.object(m,'save_results',side_effect=self.save):self.assertEqual(m.run_resumable(self.args),0)
        self.src.write_bytes(b'new baseline');self.args.file_path=None;self.args.resume_job='12345'
        self.assertEqual(m.run_resumable(self.args),2)

if __name__=='__main__':unittest.main()
