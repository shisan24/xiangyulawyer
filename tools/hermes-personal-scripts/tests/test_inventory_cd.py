# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import importlib.util,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.dont_write_bytecode=True
H=Path(__file__).resolve().parents[2];S=Path(os.environ.get('CD_STAGE') or H)
sys.path.insert(0,str(H/'hermes-agent'));sys.path.insert(0,str(S/'scripts'))
loader=S/'hermes-agent/agent/skill_utils.py'
spec=importlib.util.spec_from_file_location('inventory_su',loader);su=importlib.util.module_from_spec(spec);spec.loader.exec_module(su)
from skill_inventory import collect_skill_inventory

class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.home=Path(self.tmp.name);(self.home/'skills').mkdir();(self.home/'config.yaml').write_text('skills:\n  disabled: []\n',encoding='utf-8')
    def tearDown(self):self.tmp.cleanup()
    def skill(self,path,name='sample',extra=''):
        p=self.home/'skills'/path/'SKILL.md';p.parent.mkdir(parents=True,exist_ok=True);p.write_text(f'---\nname: {name}\ndescription: example skill\n{extra}---\n# Method\n',encoding='utf-8');return p
    def scan(self):return collect_skill_inventory(self.home,_skill_utils=su)
    def test_one(self):self.skill('a');self.assertEqual(self.scan()['counts']['scanned'],1)
    def test_ignored_archive(self):self.skill('.archive/a');self.assertEqual(self.scan()['counts']['scanned'],0)
    def test_support_dirs(self):
        self.skill('a');self.skill('a/references/child','child');self.skill('a/scripts/child','child');self.assertEqual(self.scan()['counts']['scanned'],1)
    def test_category_scripts_not_support(self):
        self.skill('scripts/child','child');self.assertEqual(self.scan()['counts']['scanned'],1)
    def test_same_name(self):
        self.skill('a');self.skill('b',extra='version: 2\n');self.assertTrue(any(x['code']=='ambiguous_name' for x in self.scan()['issues']))
    def test_disabled(self):
        self.skill('a');(self.home/'config.yaml').write_text('skills:\n  disabled: [sample]\n',encoding='utf-8');self.assertTrue(self.scan()['entries'][0]['disabled'])
    def test_platform(self):
        self.skill('a',extra='platforms: [macos]\n');self.assertFalse(self.scan()['entries'][0]['platform_matches'])
    def test_missing_root(self):
        with self.assertRaises(ValueError):collect_skill_inventory(self.home/'missing',_skill_utils=su)
    def test_invalid_disabled(self):
        (self.home/'config.yaml').write_text('skills:\n  disabled: wrong\n',encoding='utf-8')
        with self.assertRaises(ValueError):self.scan()
    def test_falsey_config_types_rejected(self):
        for value in ['[]','false','0',"''"]:
            with self.subTest(value=value):
                (self.home/'config.yaml').write_text(value,encoding='utf-8')
                with self.assertRaises(ValueError):self.scan()
    def test_empty_config_defaults_are_explicit(self):
        (self.home/'config.yaml').write_text('',encoding='utf-8');self.assertTrue(self.scan()['scan_complete'])
    def test_read_error(self):
        p=self.skill('a');old=Path.read_text
        def read(path,*a,**kw):
            if path==p:raise PermissionError('fixture denied')
            return old(path,*a,**kw)
        with patch.object(Path,'read_text',read):self.assertFalse(self.scan()['scan_complete'])
    def test_scan_error_reported(self):
        original=su.os.walk
        def walk(*a,**kw):
            # The loader stopped passing onerror; report through it only when a caller does.
            err=PermissionError('fixture denied');err.filename='blocked'
            if kw.get('onerror'):kw['onerror'](err)
            return iter([])
        with patch.object(su.os,'walk',walk):
            result=self.scan();self.assertFalse(result['scan_complete']);self.assertEqual(result['issues'][0]['code'],'scan_unreadable')
    def test_legacy_onerror_loader_branch(self):
        from skill_inventory import _index_paths
        class Stub:
            calls=[]
            @staticmethod
            def iter_skill_index_files(root,filename,onerror=None):
                Stub.calls.append(onerror is not None)
                err=PermissionError('fixture denied');err.filename='blocked';onerror(err)
                return iter([])
        issues=[]
        self.assertEqual(_index_paths(Stub,self.home/'skills','SKILL.md',issues.append),[])
        self.assertEqual(Stub.calls,[True])
        self.assertEqual([type(x).__name__ for x in issues],['PermissionError'])
    def test_no_onerror_loader_probe_branch(self):
        from skill_inventory import _index_paths
        class Stub:
            EXCLUDED_SKILL_DIRS=frozenset({'.archive'});SKILL_SUPPORT_DIRS=frozenset({'references'})
            @staticmethod
            def iter_skill_index_files(root,filename):return iter([])
        def walk(*a,**kw):
            if kw.get('onerror'):
                err=PermissionError('fixture denied');err.filename='blocked';kw['onerror'](err)
            return iter([])
        issues=[]
        with patch.object(os,'walk',walk):
            self.assertEqual(_index_paths(Stub,self.home/'skills','SKILL.md',issues.append),[])
        self.assertEqual([type(x).__name__ for x in issues],['PermissionError'])
    def test_legacy_iterator_signature(self):
        self.skill('a');self.assertEqual(len(list(su.iter_skill_index_files(self.home/'skills','SKILL.md'))),1)
    def test_actual_loader_set_equal(self):
        inv=collect_skill_inventory(H,_skill_utils=su);self.assertTrue(inv['scan_complete'])
        self.assertEqual({x['path'] for x in inv['entries']},{str(x) for x in su.iter_skill_index_files(H/'skills','SKILL.md')})

if __name__=='__main__':unittest.main()
