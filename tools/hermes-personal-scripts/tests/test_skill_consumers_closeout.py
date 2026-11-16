# © 2026 xiangyulawyer · github.com/shisan24/xiangyulawyer · 未经许可不得转载，引用请署名
import contextlib, importlib.util, io, json, os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.dont_write_bytecode=True
H=Path(__file__).resolve().parents[2];S=Path(os.environ.get('CLOSEOUT_TEST_ROOT') or r'[本地路径]');S.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(H/'scripts'));sys.path.insert(0,str(H/'hermes-agent'))
import skill_inventory
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
ops=module('closeout_ops',Path(os.environ.get('CLOSEOUT_OPS') or H/'scripts/lawyer_ops.py'))
guard=module('closeout_guard',H/'skills/skill-manager/scripts/registry_guard.py')

class ConsumerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(dir=S);self.base=Path(self.tmp.name);self.home=self.base/'active';self.home.mkdir()
        (self.home/'skills').mkdir();(self.home/'config.yaml').write_text('skills:\n  disabled: []\n',encoding='utf-8')
        (self.home/'lawyer-workbench.json').write_text('{}',encoding='utf-8')
        self.registries([])
    def tearDown(self):self.tmp.cleanup()
    def skill(self,rel,name,home=None):
        p=(home or self.home)/'skills'/rel/'SKILL.md';p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(f'---\nname: {name}\ndescription: synthetic fixture\n---\n# Method\n',encoding='utf-8');return p
    def registries(self,names,disabled=()):
        text='| name | path | status |\n|---|---|---|\n'+''.join(f'| `{n}` | `skills/{n}` | '+('禁用' if n in disabled else '启用')+' |\n' for n in names)
        for rel in ['capabilities/references/current-catalog.md','skill-manager/references/skill-registry.md']:
            p=self.home/'skills'/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(text,encoding='utf-8')
    def run_guard(self):
        output=self.base/'guard-result.json'
        with patch.object(sys,'argv',['registry_guard.py','--home',str(self.home),'--json',str(output)]),contextlib.redirect_stdout(io.StringIO()):
            code=guard.main()
        return code,json.loads(output.read_text(encoding='utf-8'))
    def test_both_consume_same_inventory(self):
        self.skill('one','one');self.registries(['one']);real=skill_inventory.collect_skill_inventory;calls=[]
        def spy(home):calls.append(str(home));return real(home)
        with patch.object(skill_inventory,'collect_skill_inventory',spy),patch.object(guard,'collect_skill_inventory',spy):
            self.assertEqual(ops.skills_health(self.home),'');code,report=self.run_guard()
        self.assertEqual(code,0);self.assertEqual(len(calls),2);self.assertEqual(report['counts']['live_total'],1)
    def test_added_skill_missing_both_tables(self):
        self.skill('nested/new','new');code,r=self.run_guard();self.assertEqual(code,1)
        for reg in r['registries'].values():self.assertEqual(reg['missing_from_registry'],['new'])
        self.assertEqual(r['loader_inventory']['entries'][0]['relative_path'],'nested/new')
    def test_removed_skill_reported(self):
        self.registries(['removed']);code,r=self.run_guard();self.assertEqual(code,1)
        for reg in r['registries'].values():self.assertEqual(reg['registry_extra_live'],['removed'])
    def test_archive_disabled_supports(self):
        self.skill('one','one');self.skill('.archive/old','old');self.skill('one/references/package','package')
        self.skill('one/scripts/helper','helper');self.registries(['one'],disabled=['one'])
        (self.home/'config.yaml').write_text('skills:\n  disabled: [one]\n',encoding='utf-8')
        code,r=self.run_guard();self.assertEqual(code,0);self.assertEqual(r['counts']['live_total'],1)
        self.assertEqual(r['loader_inventory']['counts']['static_enabled_windows'],0);self.assertEqual(ops.skills_health(self.home),'')
    def test_other_profile_and_plugin_roots_not_counted(self):
        self.skill('one','one');self.skill('one','one',self.base/'profiles/other');self.skill('one','one',self.base/'plugins/vendor')
        self.registries(['one']);code,r=self.run_guard();self.assertEqual(code,0);self.assertEqual(r['counts']['live_total'],1)
    def test_ambiguous_names_reported(self):
        self.skill('a','same');self.skill('b','same');self.registries(['same'])
        code,r=self.run_guard();self.assertEqual(code,1);self.assertTrue(r['loader_inventory']['issues'])
        self.assertIn('ambiguous_name',ops.skills_health(self.home))
    def test_scan_error_reaches_both_consumers(self):
        su=skill_inventory._loader();original=su.os.walk
        def walk(*a,**kw):
            if kw.get('onerror'):
                e=PermissionError('synthetic blocked');e.filename='blocked';kw['onerror'](e);return iter([])
            return original(*a,**kw)
        with patch.object(su.os,'walk',walk):
            code,r=self.run_guard();self.assertEqual(code,1);self.assertFalse(r['loader_inventory']['scan_complete'])
            with self.assertRaisesRegex(ValueError,'未覆盖'):ops.skills_health(self.home)
    def test_read_error_reaches_both_consumers(self):
        p=self.skill('one','one');self.registries(['one']);original=Path.read_text
        def read(path,*a,**kw):
            if path==p:raise PermissionError('synthetic blocked')
            return original(path,*a,**kw)
        with patch.object(Path,'read_text',read):
            code,r=self.run_guard();self.assertEqual(code,1);self.assertFalse(r['loader_inventory']['scan_complete'])
            with self.assertRaisesRegex(ValueError,'未覆盖'):ops.skills_health(self.home)
    def test_invalid_config_main_nonzero(self):
        (self.home/'config.yaml').write_text('false',encoding='utf-8')
        with patch.dict(os.environ,{'HERMES_HOME':str(self.home)}),contextlib.redirect_stderr(io.StringIO()),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ops.main(['skills','--preview']),1)
    def test_existing_junction_matches_actual_loader(self):
        # Read-only comparison includes the real Windows junctions; no ACL or link creation.
        inv=skill_inventory.collect_skill_inventory(H);su=skill_inventory._loader()
        self.assertEqual({r['path'] for r in inv['entries']},{str(p) for p in su.iter_skill_index_files(H/'skills','SKILL.md')})

if __name__=='__main__':unittest.main()
