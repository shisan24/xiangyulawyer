# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import importlib.util,json,os,sys,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.dont_write_bytecode=True
H=Path(__file__).resolve().parents[2];S=Path(os.environ.get('ROUTING_CAPABILITY_TEST_ROOT') or r'[本地路径]');S.mkdir(parents=True,exist_ok=True)
def module(name,rel):
    path=S/'candidate'/rel if (S/'candidate'/rel).exists() and not os.environ.get('ROUTING_TEST_LIVE') else H/rel
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);sys.modules[name]=m;spec.loader.exec_module(m);return m
b=module('catalog_bound_test','plugins/ops-lite/bounding.py')
measure=module('page_measure_test','skills/office-pyword/scripts/measure_docx_pages.py')

class CatalogTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory(dir=S);self.root=Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def bound(self,text,tool='skills_list'):
        cfg=b.resolve_config(None);digest=b.content_hash(text);spill=b.write_spill(self.root,text,digest)
        return b.build_replacement(tool,text,{},spill,digest,cfg=cfg,budget=4000,is_error=False)[0]
    def catalog(self):
        return {'success':True,'skills':[{'name':'synthetic-long-skill-name-'+str(i),'description':'合成触发：只审、修改、核对与例外条件。'*10,'category':'synthetic-category'} for i in range(100)],'count':100,'hint':'Use the exact skill name and complete trigger conditions.'}
    def test_catalog_identity_lossless(self):
        d=self.catalog();self.assertEqual(json.loads(self.bound(json.dumps(d,ensure_ascii=False))),d)
    def test_namespaced_tool_identity_lossless(self):
        d=self.catalog();self.assertEqual(json.loads(self.bound(json.dumps(d,ensure_ascii=False),'mcp__hermes_tools__skills_list')),d)
    def test_nested_json_catalog_preserved(self):
        d={'result':json.dumps(self.catalog(),ensure_ascii=False)};self.assertEqual(json.loads(self.bound(json.dumps(d,ensure_ascii=False))),d)
    def test_small_untouched(self):
        text='{"success":true,"skills":[]}';self.assertEqual(self.bound(text),text)
    def test_unstructured_diagnostic_keeps_generic_bounding(self):
        text='synthetic diagnostic '*1000;self.assertLess(len(self.bound(text)),len(text))
    def test_generic_tool_still_bounds(self):
        text=json.dumps({'content':'A\n'*15000});out=self.bound(text,'read_file');self.assertLess(len(out),len(text));self.assertIn('_ops_lite',out)
    def test_actual_original_catalog_lossless(self):
        if not (S/'tool-probes.json').exists():self.skipTest('Optional captured runtime catalog fixture not supplied')
        probes=json.loads((S/'tool-probes.json').read_text(encoding='utf-8'));text=Path(probes['skills_list']['spill']).read_text(encoding='utf-8')
        self.assertEqual(json.loads(self.bound(text)),json.loads(text))
    def test_real_hook_repeated_and_cross_session_catalogs(self):
        # Import the unchanged real hook; only its data paths/config are isolated.
        code=H/'plugins/ops-lite/__init__.py'
        candidate=S/'candidate/plugins/ops-lite'
        directory=candidate if candidate.exists() and not os.environ.get('ROUTING_TEST_LIVE') else H/'plugins/ops-lite'
        spec=importlib.util.spec_from_file_location('isolated_ops_hook',code,submodule_search_locations=[str(directory)])
        plugin=importlib.util.module_from_spec(spec);sys.modules[spec.name]=plugin;spec.loader.exec_module(plugin)
        spill=self.root/'spill';spill.mkdir();ledger=[]
        plugin._config=lambda:plugin.bounding.resolve_config(None)
        plugin._spill_dir=lambda:spill;plugin._record=lambda row:ledger.append(row)
        raw=json.dumps(self.catalog(),ensure_ascii=False)
        for session in ['first-session','first-session','second-session']:
            out=plugin.bound_result({'tool_name':'skills_list','args':{},'session_id':session,'result':raw})
            self.assertEqual(json.loads(out or raw),json.loads(raw))
        self.assertFalse(any(row.get('mode')=='repeat' for row in ledger))

class WordPageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=S);self.root=Path(self.tmp.name);self.source=self.root/'source.docx'
        with zipfile.ZipFile(self.source,'w') as z:
            z.writestr('[Content_Types].xml','<Types/>');z.writestr('word/document.xml','<document/>')
        self.doc=SimpleNamespace(ComputeStatistics=lambda _:2,ExportAsFixedFormat=lambda path,fmt:Path(path).write_bytes(b'synthetic pdf'),Close=lambda *a,**k:None)
        self.kwargs=[];self.closed=[]
        def opened(*a,**kw):self.kwargs.append(kw);return self.doc
        self.app=SimpleNamespace(Name='Microsoft Word',Version='synthetic',FullName=r'[本地路径] Files\Microsoft Office\WINWORD.EXE',Documents=SimpleNamespace(Open=opened),Quit=lambda:self.closed.append('app'))
        self.doc.Close=lambda *a,**kw:self.closed.append('doc')
        # Isolate both the legacy Dispatch and the new DispatchEx entry points.
        self.legacy_patch=patch('win32com.client.Dispatch',side_effect=lambda *a,**kw:self.app)
        self.legacy_patch.start();self.addCleanup(self.legacy_patch.stop)
        self.snapshot_count=0
        def processes():
            self.snapshot_count+=1
            return {} if self.snapshot_count==1 else {42:self.app.FullName}
        self.process_patch=patch.object(measure,'_office_processes',side_effect=processes)
        self.process_patch.start();self.addCleanup(self.process_patch.stop)
    def tearDown(self):self.tmp.cleanup()
    def test_read_only_and_macro_security(self):
        with patch('win32com.client.DispatchEx',return_value=self.app):result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result[1],2);self.assertIs(self.kwargs[0]['ReadOnly'],True);self.assertIs(self.kwargs[0]['AddToRecentFiles'],False)
        self.assertEqual(self.app.AutomationSecurity,3);self.assertEqual(self.closed,['doc','app'])
    def test_wrong_engine_never_opens(self):
        self.app.Name='Kingsoft WPS';self.app.FullName=r'[本地路径]'
        with patch('win32com.client.DispatchEx',return_value=self.app):result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result,(None,None));self.assertEqual(self.kwargs,[]);self.assertEqual(self.closed,['app'])
    def test_export_failure_closes_owned_instance(self):
        def failed(*a,**kw):raise RuntimeError('synthetic failure')
        self.doc.ExportAsFixedFormat=failed
        with patch('win32com.client.DispatchEx',return_value=self.app):result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result,(None,None));self.assertEqual(self.closed,['doc','app'])
    def test_bad_zip_does_not_launch_word(self):
        self.source.write_bytes(b'not a docx')
        with patch('win32com.client.DispatchEx') as launch:result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result,(None,None));launch.assert_not_called()
    def test_existing_pdf_not_overwritten(self):
        pdf=self.root/'word_render.pdf';pdf.write_bytes(b'prior owned output')
        with patch('win32com.client.DispatchEx') as launch:result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result,(None,None));launch.assert_not_called();self.assertEqual(pdf.read_bytes(),b'prior owned output')
    def test_ambiguous_new_process_does_not_open_source(self):
        with patch.object(measure,'_office_processes',side_effect=[{}, {1:'WINWORD.EXE',2:'WINWORD.EXE'}]),patch('win32com.client.DispatchEx',return_value=self.app):
            result=measure.export_word(str(self.source),str(self.root))
        self.assertEqual(result,(None,None));self.assertEqual(self.kwargs,[]);self.assertEqual(self.closed,['app'])

if __name__=='__main__':unittest.main()
