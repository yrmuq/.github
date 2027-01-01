import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import project
import assets


class Policy(unittest.TestCase):
    def test_infrastructure(self):
        p = project.read()
        self.assertEqual(p['profile'],'infrastructure')
        with self.assertRaises(ValueError):
            project.validate(dict(p, formats=['appimage']))
        with self.assertRaises(ValueError):
            project.validate(dict(p, inputs=['../outside']))

    def test_container_release_checkouts(self):
        for name in ('oci', 'companion', 'docker-dev', 'docker-release', 'docker-upload', 'docker-recover',
                     'trivy', 'trivy-scan', 'reserve', 'version-status', 'ubuntu', 'sync-dev', 'validate'):
            jobs = project.yaml(f'.github/workflows/{name}.yml')['jobs']
            for job in jobs.values():
                for step in job.get('steps', []):
                    if not step.get('uses', '').startswith('actions/checkout@'):
                        continue
                    options = step.get('with', {})
                    self.assertIs(options.get('sparse-checkout-cone-mode'), False, name)
                    self.assertIn('!**/*.[eE][nN][vV]*', options['sparse-checkout'].splitlines(), name)

    def test_database_policy_is_shared(self):
        for name in ('trivy-scan', 'oci','trivy-recheck-release'):
            jobs = project.yaml(f'.github/workflows/{name}.yml')['jobs']
            steps = jobs['image' if name=='trivy-recheck-release' else 'scan']['steps']
            prepare = next(i for i,s in enumerate(steps) if s.get('uses')=='./shared-ci/security')
            self.assertTrue(steps[prepare+1]['uses'].startswith('aquasecurity/trivy-action@'))
            self.assertIn('security/database.mjs record',str(steps[prepare+2:]))
        for name in ('reserve','android-release','docker-release','docker-upload','release','npm-release'):
            self.assertIn('TRIVY_EVIDENCE_DIR', Path(f'.github/workflows/{name}.yml').read_text())

    def test_workflow_pins(self):
        for f in Path('.github/workflows').glob('*.yml'):
            for line in f.read_text().splitlines():
                if line.lstrip(' -').startswith('uses: ') and 'uses: ./' not in line and 'uses: yrmuq/.github/' not in line:
                    self.assertRegex(line, '@[0-9a-f]{40} # v', f.name)

    def test_node_for_shared_checks(self):
        for workflow, job in [('validate', 'check'), ('trivy-scan', 'scan'), ('oci', 'scan'),
                              ('reserve', 'prepare'), ('verify-packages', 'gear-lever')]:
            with self.subTest(workflow=workflow):
                steps = project.yaml(f'.github/workflows/{workflow}.yml')['jobs'][job]['steps']
                setup, = [s for s in steps if s.get('uses', '').startswith('actions/setup-node@')]
                self.assertRegex(setup['with']['node-version'], r'^26[.]\d+[.]\d+$')
                self.assertFalse(setup['with']['package-manager-cache'])

    def test_oci_gate_retains_each_digests_evidence(self):
        scan = project.yaml('.github/workflows/oci.yml')['jobs']['scan']
        publish, = [s for s in scan['steps'] if s.get('uses', '').startswith('actions/upload-artifact@')]
        self.assertIn("inputs.mode == 'report'", publish['if'])
        self.assertIn("inputs.mode == 'stable'", publish['if'])
        self.assertIn("inputs.mode == 'premerge'", publish['if'])
        self.assertEqual(publish['with']['path'], 'report/')
        for axis in ['variant', 'arch']:
            self.assertIn('matrix.' + axis, publish['with']['name'])
        self.assertTrue(any('cp metadata.json report/metadata.json' in s.get('run', '') for s in scan['steps']))

    def test_oci_build_cancellation(self):
        workflow = project.yaml('.github/workflows/oci.yml')
        self.assertNotIn('concurrency', workflow)
        group = workflow['jobs']['image']['concurrency']
        self.assertEqual(group['cancel-in-progress'], "${{ inputs.mode == 'dev' }}")
        for key in ('github.ref', 'github.run_id', 'matrix.variant', 'matrix.arch'):
            self.assertIn(key, group['group'])
        upload = project.yaml('.github/workflows/docker-upload.yml')['jobs']['publish']
        self.assertFalse(upload['concurrency'].get('cancel-in-progress', False))

    def test_draft_retained(self):
        release = dict(id=11,tag_name='dev',draft=True,target_commitish='a'*40,body='{}',assets=[])
        with patch.object(assets,'releases',return_value=[release]), patch.object(assets,'api',return_value=release) as api:
            assets.cleanup('b'*40)
            api.assert_called_once_with('releases/11')

    def test_stable_upgrade_and_native_test_use_desktop_title(self):
        p = dict(profile='desktop',desktop={'title':'tray-panel'},
                 commands=dict.fromkeys(['upgrade','test'],'test "$X11_TITLE" = tray-panel'))
        with patch.dict(os.environ,clear=True):
            project.run_commands(p,['upgrade','test'])
            self.assertNotIn('X11_TITLE',os.environ)

    def test_desktop_contract(self):
        p = dict(project.read(), profile='desktop',formats=['appimage','flatpak'],
                 architectures=['x86_64'], versions=['renovate.json'],
                 desktop=dict(title='test',manifest='default.json',remote='example',key='test.gpg',
                              url='https://example.com/app/',key_sha256='a'*64,config='app/settings'),
                 commands=dict.fromkeys(['appimage','flatpak','test','upgrade','check'],'true'))
        with patch.object(project,'yaml',return_value={'app-id':p['id'],'runtime':'org.freedesktop.Platform','runtime-version':'26.08'}):
            project.validate(p)
            with self.assertRaises(ValueError):
                project.validate(dict(p,id='other'))

    def test_versions(self):
        from release import allocate
        for mode in ('minor','patch'):
            self.assertEqual(allocate(None,mode,['dev']),'v0.1.0')
        self.assertEqual(allocate(None,'major',['dev']),'v1.0.0')
        with self.assertRaisesRegex(ValueError,'CI-PUBLISH-003'):
            allocate(None,'major',['reserved/major/source/v1.0.0'])
        occupied=['v1.0.0','retired/v1.0.2','reserved/source/v1.0.4']
        for mode in ('patch','weekly'):
            self.assertEqual(allocate('v1.0.0',mode,occupied),'v1.0.5')
        self.assertEqual(allocate('v1.0.0','major',occupied),'v2.0.0')
        with self.assertRaises(ValueError):
            allocate('v1.0.0','minor',['v1.1.0'])

    def test_weekly(self):
        import release
        with patch.object(release,'git',return_value='feature\ndependency'), patch.object(release,'changed',return_value=True), patch.object(release,'api',return_value=[]):
            self.assertFalse(release.weekly('v1.0.0','candidate'))

    def test_docker_stage(self):
        import tempfile
        p=dict(project.read(), profile='docker',formats=['docker'],architectures=['x86_64','aarch64'],
               versions=['renovate.json'],commands={'check':'true','test':'true'})
        with tempfile.NamedTemporaryFile(dir='.',mode='w') as f:
            p['docker']={'variants':{'default':Path(f.name).name}, 'license':'MIT'}
            f.write('FROM ubuntu:26.04@sha256:'+'1'*64+'\n')
            f.flush()
            project.validate(p)
            p['docker']['refresh_stage']='packages'
            with self.assertRaisesRegex(ValueError, 'refresh stage'):
                project.validate(p)
            del p['docker']['refresh_stage']
            f.write('FROM ubuntu:latest\n')
            f.flush()
            with self.assertRaises(ValueError):
                project.validate(p)

    def test_compact_ubuntu_image(self):
        project.validate(project.yaml('tests/container/project.yml'))
        base = 'FROM ubuntu:26.04@sha256:' + '1' * 64 + ' AS packages'
        root = 'COPY --from=packages / /'
        final = 'FROM scratch AS final'
        stages = project.ubuntu_stages('\n'.join([base, final, '', '# runtime', root, 'CMD ["/bin/sh"]']))
        self.assertEqual(stages, [base.removeprefix('FROM ')])
        for dockerfile in [
                [final, root], [base, final], [base, final, 'RUN true', root],
                [base, final, 'COPY --from=external / /'],
                [base, final, 'COPY --from=packages /usr/ /'],
                [base, final, 'COPY --from=packages / /rootfs'],
                [base, final, root, base], [base, final, root, 'FROM scratch', root],
                ['FROM ubuntu:latest AS packages', final, root],
                ['FROM alpine', base, final, root]]:
            with self.subTest(dockerfile=dockerfile), self.assertRaisesRegex(ValueError, 'CI-PROFILE-0(32|48)'):
                project.ubuntu_stages('\n'.join(dockerfile))

    def test_withdrawal_requires_matching_evidence(self):
        import recovery
        with patch.dict(os.environ,FIRST='wrong',SECOND='different'):
            with self.assertRaises(ValueError):
                recovery.verified()
        with patch.object(recovery,'api',return_value={'draft':False,'body':'{}'}) as api:
            with self.assertRaises(ValueError):
                recovery.cancel(10,'a'*40)
            api.assert_called_once_with('releases/10')

    def test_retire_only_the_broken_oci_index(self):
        from registry import can_retire
        tags=['v1.0.0','commit']
        entry={'name':'digest','metadata':{'container':{'tags':tags}}}
        self.assertTrue(can_retire(entry,*tags,'digest'))
        self.assertFalse(can_retire(entry,*tags,'other'))
        tags.append('latest')
        self.assertFalse(can_retire(entry,'v1.0.0','commit','digest'))

    def test_published_retry_only_finishes_cleanup(self):
        import release
        r = {'id':12,'draft':False,'target_commitish':'a'*40,'tag_name':'v1.0.0'}
        with patch.dict(os.environ, RID='12', COMMIT='a'*40), patch.object(release,'cleanup') as cleanup, patch.object(release,'api',side_effect=[r,{'object':{'sha':'a'*40}}]) as api:
            release.publish({'profile':'cli'})
            cleanup.assert_called_once_with('a'*40)
            self.assertEqual(api.call_count,2)

    def test_crash_requires_reproducible_baseline(self):
        import recovery
        evidence={'bad':{},'prior':{'id':1}}
        with patch.object(recovery,'select',return_value=evidence),patch.object(recovery,'probe',side_effect=[0,139,139]),patch.object(recovery,'output') as report:
            with self.assertRaises(ValueError):
                recovery.confirm({'profile':'desktop'},'v1.0.0')
            report.assert_not_called()
