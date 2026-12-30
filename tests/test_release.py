"""Use disposable git history and in-memory GitHub records, without a remote deployment."""
import contextlib
import json
import os
from pathlib import Path

import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import release
from project import changed, git


class Release(unittest.TestCase):
    def setUp(self):
        stack=self.enterContext(contextlib.ExitStack())
        root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(contextlib.chdir(root))
        git('init','--initial-branch=main','--quiet')
        git('config','user.name','fixture')
        git('config','user.email','fixture@example.invalid')
        git('init','--bare','--quiet','origin.git')
        git('remote','add','origin',str(root/'origin.git'))
        self.files=['VERSION','Cargo.toml','Cargo.lock']
        Path('VERSION').write_text('1.0.0\n')
        Path('Cargo.toml').write_text('[package]\nname = "example"\nversion = "1.0.0"\n')
        Path('Cargo.lock').write_text('[[package]]\nname = "example"\nversion = "1.0.0"\n')
        git('add',*self.files)
        git('commit','-qm','Initial')
        git('tag','v1.0.0')
        Path('README.md').write_text('Maintenance')
        git('add','README.md')
        git('commit','-qm','Maintenance')
        self.assertFalse(changed('v1.0.0','HEAD'))
        Path('Cargo.lock').write_text(Path('Cargo.lock').read_text()+'\n[[package]]\nname = "other"\nversion = "1.1.1"\n')
        git('commit','-qam','Fix dependency')
        git('push','-q','origin','main')
        self.head=git('rev-parse','HEAD')
        self.records=[dict(draft=False,prerelease=False,tag_name='v1.0.0')]
        self.project=dict(versions=self.files,profile='desktop',ecosystem='cargo',formats=['appimage','flatpak'],architectures=['x86_64'])
        stack.enter_context(patch.dict(os.environ,GITHUB_OUTPUT='outputs',GITHUB_RUN_ID='1'))
        stack.enter_context(patch.multiple(release,source=self.head,mode='patch',event='schedule',
                            ROOT=root,repo='test/demo',api=self.api,releases=lambda:self.records))

    def api(self,path,method='GET',data=None):
        if path=='releases/latest':
            return self.records[0]
        if path == 'git/commits/'+self.head:
            return dict(tree=dict(sha=git('rev-parse',self.head+'^{tree}')))
        if path.startswith('commits/'):
            return [dict(merged_at='date',merge_commit_sha=self.head,user=dict(login='renovate[bot]'),
                         head=dict(sha=self.head, repo=dict(full_name='test/demo')),
                         base=dict(ref='main',repo=dict(full_name='test/demo')))]
        if path=='releases' and method=='POST':
            self.records.append(dict(data,id=12))
        elif path=='releases/12':
            if data:
                self.records[-1]['tag_name']=data.get('tag_name','untagged-placeholder')
                self.records[-1].update(data)
        else:
            raise AssertionError(path)
        return self.records[-1]

    def test_manual_patch_requires_review_even_for_a_fix_with_an_add_subject(self):
        git('switch','-q','-c','dev')
        Path('app.rs').write_text('fn refresh() {}')
        git('add','app.rs')
        git('commit','-qm','Add missing refresh after reconnect')
        git('switch','-q','main')
        git('merge','--no-ff','-q','dev','-m','Merge dev')
        git('push','-q','origin','main')
        head=git('rev-parse','HEAD')
        with patch.multiple(release,source=head,event='workflow_dispatch'), patch.object(release,'check_premerge') as gate:
            with patch.dict(os.environ,FIXES_ONLY='false'), self.assertRaisesRegex(ValueError,'confirmation'):
                release.prepare(self.project)
            self.assertEqual(len(self.records),1)
            gate.reset_mock()
            with patch.dict(os.environ,FIXES_ONLY='true'):
                release.prepare(self.project)
            gate.assert_called_once_with(self.project)
        state=release.draft_state(self.records[-1])
        self.assertEqual((state['source'],state['mode'],state['tag']),(head,'patch','v1.0.1'))

    def test_owner_patch_only_for_exact_key_transition(self):
        self.project['desktop'] = dict(key_transition={'from':'v1.0.0','to':'v1.0.1','owner_patch':True})
        with patch.dict(os.environ,GITHUB_ACTOR='test'), patch.object(release,'event','workflow_dispatch'):
            self.assertTrue(release.owner_patch(self.project,'v1.0.0','v1.0.1'))
            self.assertFalse(release.owner_patch(self.project,'v1.0.0','v1.0.2'))
            self.assertFalse(release.owner_patch(self.project,'v0.9.9','v1.0.1'))
            with patch.dict(os.environ,GITHUB_ACTOR='other'):
                self.assertFalse(release.owner_patch(self.project,'v1.0.0','v1.0.1'))
        self.assertFalse(release.owner_patch(self.project,'v1.0.0','v1.0.1'))

    def test_manual_patch_skips_maintenance_only_diff(self):
        git('tag','v1.0.1')
        self.records[0]['tag_name']='v1.0.1'
        Path('README.md').write_text('Instructions')
        git('commit','-qam','Add instructions')
        git('push','-q','origin','main')
        with patch.multiple(release,source=git('rev-parse','HEAD'),event='workflow_dispatch'):
            release.prepare(self.project)
        self.assertEqual(len(self.records),1)
        self.assertFalse(Path('outputs').exists())

    def test_premerge_uses_the_same_coverage_as_the_source_scan(self):
        for ecosystem, cargo in [('npm','false'), ('cargo','true')]:
            for first in (True, False):
                with self.subTest(ecosystem=ecosystem, first=first), patch.object(release,'run') as command:
                    release.check_premerge(dict(ecosystem=ecosystem), first)
                    self.assertEqual(command.call_args.kwargs['env']['CARGO'], cargo)
                    self.assertEqual(command.call_args.args[2:], (self.head,'first') if first else (self.head,))

    def test_package_only_weekly_checks_and_retry(self):
        self.project.update(profile='docker',formats=['docker'],versions=['VERSION'],architectures=['x86_64','aarch64'],
                            docker=dict(variants={'default':'Dockerfile'},refresh_stage='packages'))
        git('tag','v1.0.1',self.head)
        self.records[0]['tag_name']='v1.0.1'
        def reports(refresh):
            return json.dumps([dict(tag='v1.0.1',commit=self.head,targets=dict(
                default=dict(key='1'*64 if flag else '',refresh=flag))) for flag in [False,refresh]])
        with patch.dict(os.environ,UBUNTU_REPORTS=reports(False)):
            release.prepare(self.project)
        self.assertEqual(len(self.records),1)
        with patch.object(release,'event','workflow_dispatch'), patch.object(release,'mode','minor'), \
                patch('ubuntu.verified_plan',return_value={'default/arm64': {'refresh':True}}), \
                patch.dict(os.environ,UBUNTU_REPORTS=reports(True)):
            release.prepare(self.project)
        self.assertEqual(len(self.records),1)
        with patch.dict(os.environ,UBUNTU_REPORTS=reports(True)):
            release.prepare(self.project)
        self.assertEqual(len(self.records),2)
        state=release.draft_state(self.records[-1])
        self.assertEqual(state['tag'],'v1.0.2')
        self.assertTrue(state['ubuntu_plan']['default/arm64']['refresh'])
        git('fetch','-q','--tags','origin')
        with patch.dict(os.environ,UBUNTU_REPORTS=reports(False)):
            release.prepare(self.project)
        self.assertEqual(len(self.records),2)
        plans=[line for line in Path('outputs').read_text().splitlines() if line.startswith('ubuntu_plan=')]
        self.assertEqual(len(plans),2)
        self.assertEqual(plans[0],plans[1])

    def test_exact_weekly_reservation(self):
        release.prepare(self.project)
        state=release.draft_state(self.records[-1])
        self.assertEqual(state['source'],self.head)
        self.assertEqual(state['mode'],'weekly')
        self.assertEqual(state['tag'],'v1.0.1')
        self.assertEqual(git('rev-parse','HEAD^'),self.head)
        self.assertEqual(Path('VERSION').read_text(),'1.0.1\n')
        self.assertIn('version = "1.1.1"',Path('Cargo.lock').read_text())
        self.assertEqual(set(git('diff','--name-only','HEAD^','HEAD').splitlines()),set(self.files))
        self.assertIn('ready=true',Path('outputs').read_text())
        git('fetch','-q','--tags','origin')
        release.prepare(self.project)
        self.assertEqual(len(self.records),2)

    def test_reservation_rejects_another_run_and_mismatched_ref(self):
        release.prepare(self.project)
        git('fetch','-q','--tags','origin')
        with patch.dict(os.environ,GITHUB_RUN_ID='2'), patch.object(release,'event','workflow_dispatch'), \
             patch.object(release,'mode','patch'), self.assertRaises(ValueError):
            state=release.draft_state(self.records[-1])
            state.update(mode='patch',ref=f"reserved/patch/{self.head}/{state['tag']}")
            self.records[-1]['body']=json.dumps(state)
            release.prepare(self.project)
        with patch.object(release,'event','workflow_dispatch'), patch.object(release,'mode','patch'), \
             self.assertRaises(ValueError):
            state.update(ref='reserved/unrelated')
            self.records[-1]['body']=json.dumps(state)
            release.prepare(self.project)

    def test_verify_only_the_reserved_tag(self):
        state=dict(commit='b'*40,ref='reserved/patch/source/v1.0.1',id=10)
        check=dict(event='workflow_dispatch',head_sha=state['commit'],actor=dict(login='github-actions[bot]'),
                   head_branch=state['ref'],conclusion='success')
        with patch.object(release,'run'), patch.object(release.time,'sleep') as sleep, \
             patch.object(release,'api',side_effect=[
                 dict(workflow_runs=[dict(check,head_branch='main'),dict(check,actor=dict(login='user'))]),
                 dict(workflow_runs=[check])]):
            release.verified_version(state)
            sleep.assert_called_once()

    def test_published_docker_retry_preserves_existing_bytes(self):
        dist=Path('dist')
        dist.mkdir()
        (dist/'images.json').write_text('{}')
        record=dict(draft=False,id=3,tag_name='v1.0.1',target_commitish=self.head,assets=[])
        with patch.dict(os.environ,RID='3',COMMIT=self.head,RUNNER_TEMP='.'), \
             patch.object(release,'api',return_value=record), patch.object(release,'upload') as upload:
            with self.assertRaisesRegex(ValueError,'CI-RELEASE-004'):
                release.stage(dict(profile='docker'))
            record['assets']=[dict(name=f.name,state='uploaded',digest=release.digest(f)) for f in dist.iterdir()]
            release.stage(dict(profile='docker'))
            upload.assert_not_called()

    def test_repair_untagged_reservation_on_original_retry_only(self):
        release.prepare(self.project)
        r=self.records[-1]
        state=release.draft_state(r)
        git('fetch','-q','--tags','origin')
        git('switch','--detach','-q',self.head)
        r.update(tag_name='untagged-placeholder',prerelease=False,assets=[],author={'login':'github-actions[bot]'})
        self.assertIsNone(release.draft_state(r))
        with patch.dict(os.environ,GITHUB_RUN_ATTEMPT='2'):
            with patch.dict(os.environ,GITHUB_RUN_ID='2'), self.assertRaises(ValueError):
                release.prepare(self.project)
            r['assets']=[{'name':'existing'}]
            with self.assertRaises(ValueError):
                release.prepare(self.project)
            r['assets']=[]
            r['body']=json.dumps(dict(state,deploying=True))
            with self.assertRaises(ValueError):
                release.prepare(self.project)
            r['body']=json.dumps(state)
            release.prepare(self.project)
        self.assertEqual(len(self.records),2)
        self.assertEqual(release.draft_state(r),dict(state,revision=self.head))
        self.assertEqual(r['tag_name'],'v1.0.1')

    def test_rebuild_version_tree(self):
        import version
        release.prepare(self.project)
        s=release.draft_state(self.records[-1])
        git('fetch','-q','--tags','origin')
        with patch.object(version,'read',return_value=self.project), patch.dict(os.environ,
                GITHUB_SHA=s['commit'],RID='12',GITHUB_REF_NAME=s['ref'],GITHUB_REF_TYPE='tag',
                GITHUB_ACTOR='github-actions[bot]',GITHUB_EVENT_NAME='workflow_dispatch'):
            for invalid in [dict(GITHUB_ACTOR='other'),dict(GITHUB_REF_TYPE='branch'),
                            dict(GITHUB_REF_NAME=s['ref']+'0'),dict(GITHUB_SHA=self.head)]:
                with patch.dict(os.environ,**invalid), self.assertRaises(ValueError):
                    version.check()
            version.check()

    def test_interrupted_reservations_resume_only_in_the_original_run(self):
        release.prepare(self.project)
        complete = self.records.pop()
        state = release.draft_state(complete)
        git('fetch','-q','--tags','origin')
        git('switch','--detach','-q',self.head)
        with patch.dict(os.environ,GITHUB_RUN_ATTEMPT='2'):
            with patch.dict(os.environ,GITHUB_RUN_ID='2'), self.assertRaisesRegex(ValueError,'CI-PUBLISH-017'):
                release.prepare(self.project)
            self.assertEqual(len(self.records),1)
            release.prepare(self.project)
            self.assertEqual(release.draft_state(self.records[-1]),state)
            draft = self.records[-1]
            initial = dict(state)
            del initial['id']
            draft.update(body=json.dumps(initial), assets=[], prerelease=False, author=dict(login='other'))
            with self.assertRaisesRegex(ValueError,'CI-PUBLISH-039'):
                release.prepare(self.project)
            draft['author']['login']='github-actions[bot]'
            release.prepare(self.project)
            self.assertEqual(release.draft_state(draft),state)
            self.assertEqual(len(self.records),2)

    def test_owner_security_approval_requires_the_exact_commit_and_advisory(self):
        approval = dict(commit_id=self.head, author_association='OWNER', user=dict(login='test'),
                        body=f'Approve security patch {self.head} CVE-2026-1234')
        for change in (None, {}, dict(body='security fix'), dict(user=dict(login='someone')),
                       dict(commit_id='f'*40), dict(author_association='CONTRIBUTOR')):
            def api(path):
                if path.endswith('/pulls'):
                    return []
                self.assertIn(f'commits/{self.head}/comments', path)
                return [] if change is None else [dict(approval, **change)]
            with self.subTest(change=change), patch.object(release,'api',side_effect=api):
                self.assertEqual(release.weekly('v1.0.0',self.head),change == {})

    def test_stable_metainfo_uses_reservation_date(self):
        file=Path('app.metainfo.xml')
        self.project['id']='demo'
        file.write_text('<component><id>demo</id><releases></releases></component>')
        self.project['versions'].append(str(file))
        release.prepare(self.project)
        state=release.draft_state(self.records[-1])
        self.assertIn(f'<release version="1.0.1" date="{state["date"]}"/>',file.read_text())
        self.assertEqual(release.reservation_at(state['commit'])['date'],state['date'])

    def test_weekly_rejects_orphan_reservations(self):
        git('tag','reserved/patch/'+self.head+'/v1.0.1')
        release.prepare(self.project)
        self.assertEqual(len(self.records),1)
        self.assertFalse(Path('outputs').exists())

    def test_weekly_rejects_unreviewed_merge_content(self):
        def different_tree(path):
            if path.startswith('git/commits/'):
                return dict(tree=dict(sha='a'*40))
            return self.api(path)
        with patch.object(release,'api',side_effect=different_tree):
            self.assertFalse(release.weekly('v1.0.0',self.head))

    def test_missing_proof_skips(self):
        with patch.object(release,'weekly',return_value=False):
            release.prepare(self.project)
        self.assertEqual(len(self.records),1)
        self.assertFalse(Path('outputs').exists())

    def test_npm_library_avoids_published_versions_and_updates_manifests(self):
        import io
        Path('package.json').write_text(json.dumps(dict(name='@yrmuq/demo',version='1.0.0'),indent=2)+'\n')
        Path('package-lock.json').write_text(json.dumps(dict(name='@yrmuq/demo',version='1.0.0',packages={'':{'version':'1.0.0'}}),indent=2)+'\n')
        git('add','package.json','package-lock.json')
        git('commit','-qm','Add npm manifests')
        git('push','-q','origin','main')
        head=git('rev-parse','HEAD')
        npm_project=dict(versions=['VERSION','package.json','package-lock.json'],profile='library',ecosystem='npm',formats=['bundle'],architectures=['x86_64'])
        payload=io.BytesIO(json.dumps(dict(versions={'1.0.0':{},'1.0.1':{},'1.0.2':{}})).encode())
        payload.__enter__=lambda s:s
        payload.__exit__=lambda s,*a:False
        with patch.multiple(release,source=head,event='schedule'), patch.object(release,'weekly',return_value=True), patch('urllib.request.urlopen',return_value=payload):
            release.prepare(npm_project)
        state=release.draft_state(self.records[-1])
        self.assertEqual(state['tag'],'v1.0.3')
        self.assertEqual(json.loads(Path('package.json').read_text())['version'],'1.0.3')
        self.assertEqual(json.loads(Path('package-lock.json').read_text())['packages']['']['version'],'1.0.3')
        self.assertIn('ecosystem=npm',Path('outputs').read_text())

    def test_cargo_workspace_updates_workspace_manifest_and_all_member_locks(self):
        Path('crates/core').mkdir(parents=True)
        Path('crates/gui').mkdir(parents=True)
        Path('Cargo.toml').write_text('[workspace]\nmembers = ["crates/core", "crates/gui"]\n\n[workspace.package]\nversion = "1.0.0"\n')
        Path('crates/core/Cargo.toml').write_text('[package]\nname = "demo-core"\nversion.workspace = true\n')
        Path('crates/gui/Cargo.toml').write_text('[package]\nname = "demo"\nversion.workspace = true\n')
        Path('Cargo.lock').write_text(
            '[[package]]\nname = "demo"\nversion = "1.0.0"\n\n'
            '[[package]]\nname = "demo-core"\nversion = "1.0.0"\n\n'
            '[[package]]\nname = "other"\nversion = "1.1.1"\n'
        )
        git('add','Cargo.toml','Cargo.lock','crates')
        git('commit','-qm','Convert to workspace')
        git('push','-q','origin','main')
        head=git('rev-parse','HEAD')
        with patch.multiple(release,source=head,event='schedule'), patch.object(release,'weekly',return_value=True):
            release.prepare(self.project)
        state=release.draft_state(self.records[-1])
        self.assertEqual(state['tag'],'v1.0.1')
        self.assertIn('version = "1.0.1"',Path('Cargo.toml').read_text())
        lock=Path('Cargo.lock').read_text()
        self.assertIn('name = "demo"\nversion = "1.0.1"',lock)
        self.assertIn('name = "demo-core"\nversion = "1.0.1"',lock)
        self.assertIn('name = "other"\nversion = "1.1.1"',lock)
