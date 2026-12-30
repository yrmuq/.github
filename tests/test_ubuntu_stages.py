"""Use fixture metadata and a simulated BuildKit exporter. Never publish or pull images."""
import contextlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import ubuntu
import ubuntu_stages as stages


class StageInventory(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(root))
        self.base = 'FROM ubuntu:26.04@sha256:' + 'f'*64 + ' AS '
        self.step = '\nRUN --mount=type=bind,source=key.txt,target=/key apt-get upgrade -y\n'
        self.file = Path('Dockerfile')
        self.spec = dict(variants={'default':'Dockerfile'}, refresh_input='key.txt')
        self.recipe = '# syntax=docker/dockerfile:1.7\n' + self.base + 'builder' + self.step + self.base + 'runtime' + self.step
        self.file.write_text(self.recipe)
        self.old = [dict(key='',packages={'cargo':'1.4-1'}),dict(key='a'*64,packages={'bash':'5.2'})]
        self.ref = 'ghcr.io/a/b@sha256:'+'5'*64

    def test_select_only_explicit_stages(self):
        self.assertEqual(len(stages.stages(self.spec,'default')),2)
        for text in [self.base+'runtime'+self.step, self.recipe.replace(self.step,'\n',1),
                     self.base+'runtime'+self.step+'FROM scratch\nCOPY --from=runtime / /\n']:
            self.file.write_text(text)
            self.assertEqual(stages.stages(self.spec,'default'),[])
        self.assertEqual(stages.stages(dict(refresh_stage='builder'),'default'),[])

    def test_compact_fixture_preserves_runtime_selection(self):
        import project
        root = Path(__file__).resolve().parents[1]
        with contextlib.chdir(root):
            p = project.yaml('tests/container/project.yml')
            project.validate(p)
            parts = stages.stages(p['docker'],'default')
            self.assertEqual(len(parts),2)
            self.assertIn('FROM scratch',parts[-1])
            self.assertIn('COPY --from=builder',parts[-1])
            self.assertIn('COPY --from=packages / /',parts[-1])
            self.assertIn('install -y --no-install-recommends jq',parts[0])
            self.assertNotIn('install -y --no-install-recommends jq',parts[1])

    def test_bounded_verified_labels(self):
        self.old[0]['packages'] = {'libtest'+str(i): '1:2.3~rc+4' for i in range(500)}
        labels = stages.labels(self.old)
        self.assertGreater(len(labels),1)
        self.assertTrue(all(len(k)+len(v)<3000 for k,v in labels.items()))
        self.assertEqual(stages.inventory(labels),self.old)
        del labels[stages.PREFIX+'1']
        with self.assertRaisesRegex(ValueError,'CI-APT-014'):
            stages.inventory(labels)
        with self.assertRaisesRegex(ValueError,'CI-APT-013'):
            stages.labels(self.old*15)
        for name in ('--help','$(id)','bad\nname'):
            self.old[0]['packages'] = {name:'1'}
            with self.assertRaisesRegex(ValueError,'CI-APT-015'):
                stages.inventory(stages.labels(self.old))

    def test_match_exact_source(self):
        row = dict(platform=dict(os='linux',architecture='amd64'),digest=self.ref.split('@')[1])
        labels = stages.labels(self.old)
        labels.update({'org.opencontainers.image.revision':'sha','org.opencontainers.image.version':'v1.0.0',
                       'org.opencontainers.image.source':'https://github.com/a/b'})
        config = dict(architecture='amd64',config=dict(Labels=labels))
        def lookup():
            with patch.object(ubuntu,'repo','a/b'), patch.object(ubuntu,'run',side_effect=[
                    json.dumps(dict(manifests=[row])),json.dumps(config)]):
                return ubuntu.target('ghcr.io/a/b',[self.ref],'amd64','v1.0.0','sha',2)
        self.assertEqual(lookup(), (self.ref,'',self.old))
        labels['org.opencontainers.image.source']='https://github.com/a/other'
        with self.assertRaisesRegex(ValueError,'CI-APT-004'):
            lookup()

    def test_builder_only_plan_and_reuse(self):
        def policy(names):
            self.assertEqual(names,['cargo'])
            return 'cargo:\n  Installed: (none)\n  Candidate: 1.4-2\n  Version table:'
        decisions = stages.plan(self.ref,self.old,2,[],True,policy)
        self.assertEqual(decisions[0]['expected'],{'cargo':'1.4-2'})
        self.assertEqual(decisions[1],dict(key='a'*64,expected={}))
        profile=dict(architectures=['x86_64'],docker=self.spec)
        record=dict(tag='v1.0.0',commit='sha',targets=dict(default=dict(key='',refresh=True,stages=decisions)))
        approved=ubuntu.verified_plan(profile,{'amd64':record},'v1.0.0','sha',True)
        self.assertEqual(approved['default/amd64']['stages'],decisions)
        with self.assertRaisesRegex(ValueError,'CI-APT-008'):
            ubuntu.verified_plan(profile,{'amd64':record},'v1.0.0','sha',False)
        self.old[0].update(key=decisions[0]['key'],packages={'cargo':'1.4-2'})
        clean=stages.plan(self.ref,self.old,2,[],True,policy)
        self.assertEqual(clean[0],dict(key=decisions[0]['key'],expected={}))
        self.assertEqual(stages.plan(self.ref,self.old,2,[],False,self.fail),clean)
        runtime=stages.plan(self.ref,self.old,2,[('bash','5.3')],True,policy)
        self.assertEqual(runtime[0],clean[0])
        self.assertNotEqual(runtime[1]['key'],clean[1]['key'])
        with self.assertRaisesRegex(ValueError,'CI-APT-025'):
            stages.plan(self.ref,self.old,2,[('bash','5.1')],True,policy)

    def test_unknown_legacy_and_incomplete_lookups(self):
        self.assertFalse(any(d['expected'] for d in stages.plan(self.ref,[],2,[],True,self.fail)))
        for report in ('', 'cargo:\n  Installed: (none)\n  Candidate: (none)'):
            with self.assertRaisesRegex(ValueError,'CI-APT-017'):
                stages.plan(self.ref,self.old,2,[],True,lambda _:report)
        with self.assertRaisesRegex(ValueError,'CI-APT-019'):
            stages.verify_plan([dict(key='',expected={})]*2,True,True)

    def test_full_report_and_reservation(self):
        tags = dict(tag_name='v1.0.0',target_commitish='a'*40,draft=False,prerelease=False)
        profile = dict(architectures=['x86_64'],docker=self.spec)
        labels = stages.labels(self.old)
        labels.update({'org.opencontainers.image.revision':tags['target_commitish'],
                       'org.opencontainers.image.version':tags['tag_name'],
                       'org.opencontainers.image.source':'https://github.com/a/b'})
        index = dict(manifests=[dict(digest=self.ref.split('@')[1],platform=dict(os='linux',architecture='amd64'))])
        config = dict(architecture='amd64',config=dict(Labels=labels))
        responses = ['',json.dumps(index),json.dumps(config),
                     '0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.',
                     'cargo:\n  Installed: (none)\n  Candidate: 1.4-2']
        with patch.multiple(ubuntu,repo='a/b',releases=lambda:[tags],api=lambda _:tags,
                            verified_targets=lambda *args:{'ghcr.io/a/b':[self.ref]}), \
                patch.object(ubuntu,'run',side_effect=responses) as execute:
            report=ubuntu.plan(profile,'amd64',True)
            for call in execute.call_args_list[-2:]:
                self.assertIn(self.ref,call.args)
                self.assertIn('--error-on=any update',call.args[call.args.index('-ec')+1])
        decision=ubuntu.verified_plan(profile,{'amd64':report},'v1.0.0','a'*40,True)['default/amd64']
        self.assertTrue(decision['refresh'])
        self.assertEqual(decision['stages'][0]['expected'],{'cargo':'1.4-2'})
        self.assertFalse(decision['stages'][1]['expected'])

    def test_status_fields_only(self):
        data = 'Package: gcc\nArchitecture: amd64\nVersion: 1:15.2.0-1\nStatus: install ok installed\nDescription: unrelated'
        self.assertEqual(stages.installed(data,'amd64'),{'gcc':'1:15.2.0-1'})
        with self.assertRaisesRegex(ValueError,'CI-APT-021'):
            stages.installed(data,'arm64')
        with self.assertRaisesRegex(ValueError,'CI-APT-015'):
            stages.installed(data+'\n\nPackage: broken','amd64')

    def test_exact_inputs_and_rebuilt_versions(self):
        calls=[]
        def execute(args, input, text, check):
            self.assertTrue(text and check)
            calls.append(input)
            if '--cache-to' in args:
                return
            folder=Path(args[args.index('--output')+1].split('dest=')[1])
            for i,(name,version) in enumerate([('cargo','1.4-2'),('bash','5.2')]):
                (folder/str(i)).write_text('Package: '+name+'\nStatus: install ok installed\n'
                    'Version: '+version+'\nArchitecture: amd64\nDescription: no metadata export\n')
        args=['docker','buildx','build','--file','Dockerfile','--cache-to','type=gha']
        items=[dict(key='1'*64,expected={'cargo':'1.4-2'}),dict(key='',expected={})]
        with patch.object(stages.sp,'run',side_effect=execute), patch.object(stages,'newer',side_effect=lambda a,b:a>b):
            out=stages.build(args.copy(),stages.stages(self.spec,'default'),items,'amd64')
            self.assertEqual(out[0]['packages'], {'cargo':'1.4-2'})
            self.assertTrue(calls[0].startswith(calls[1]+'\nFROM scratch'))
            self.assertEqual(calls[1].count('ARG YRMUQ_APT_'),1)
            self.assertIn('ARG YRMUQ_APT_0=',calls[1])
            self.assertEqual(self.file.read_text(),self.recipe)
            items[0]['expected']={'cargo':'1.4-3'}
            with self.assertRaisesRegex(ValueError,'CI-APT-022'):
                stages.build(args.copy(),stages.stages(self.spec,'default'),items,'amd64')
            self.assertEqual(len(calls),3)

    def test_single_stage_inventory_and_upgrade(self):
        self.file.write_text(self.base+'packages\nRUN apt-get upgrade -y\n')
        spec = dict(variants={'default':'Dockerfile'}, refresh_stage='packages', record_packages=True)
        self.assertEqual(stages.stages(spec,'default'),[self.file.read_text()])
        old = self.old[-1:]
        self.assertEqual(stages.inventory(stages.labels(old)),old)
        plan = stages.plan(self.ref,old,1,[('bash','5.3')],True,self.fail)
        self.assertEqual(plan[0]['expected'],{'bash':'5.3'})
        stages.verify_plan(plan,True,True,single=True)
        p = dict(architectures=['x86_64'], docker=spec)
        report = dict(tag='v1.0.0',commit='sha',targets=dict(default=dict(key='',refresh=True,stages=plan)))
        manual = ubuntu.verified_plan(p,{'amd64':report},'v1.0.0','sha',False)
        self.assertEqual(manual['default/amd64']['stages'],plan)
        with self.assertRaisesRegex(ValueError,'CI-APT-019'):
            stages.verify_plan(plan,True,False,single=True)
        with self.assertRaisesRegex(ValueError,'CI-APT-025'):
            stages.plan(self.ref,old,1,[('bash','5.2')],True,self.fail)
