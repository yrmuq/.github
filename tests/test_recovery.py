import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import project
import recovery
import registry


class Recovery(unittest.TestCase):
    def setUp(self):
        self.state = dict(schema=1, mode='minor', id=3, run='25', source='a'*40, commit='b'*40,
                          tag='v1.1.0', ref='reserved/minor/'+'a'*40+'/v1.1.0')
        self.record = dict(draft=True, id=3, target_commitish='b'*40, tag_name='v1.1.0',
                           body=json.dumps(self.state), assets=[])
        self.run = dict(status='completed', head_sha='a'*40, head_branch='main',
                        path='.github/workflows/release.yml')
        self.removed = []

    def api(self, path, method='GET'):
        if method == 'DELETE':
            self.removed.append(path)
            return
        return {'releases/3':self.record, 'actions/runs/25':self.run,
                'git/ref/heads/main':{'object':{'sha':'a'*40}},
                'git/ref/tags/'+self.state['ref']:{'object':{'sha':'b'*40}}}[path]

    def cancel(self, profile):
        with patch.object(recovery, 'api', side_effect=self.api), \
             patch.object(recovery, 'git', side_effect=lambda *a: 'b'*40 if a[0]=='rev-parse' else ''), \
             patch.object(recovery, 'read', return_value=profile), patch.object(recovery, 'repo','demo/app'):
            recovery.cancel(3, 'b'*40)

    def test_only_the_original_completed_run_can_cancel(self):
        self.run['head_sha']='c'*40
        with self.assertRaisesRegex(ValueError,'CI-RELEASE-001'):
            self.cancel({'profile':'desktop'})
        self.assertFalse(self.removed)
        self.run['head_sha']='a'*40
        self.cancel({'profile':'desktop'})
        self.assertEqual(self.removed,['releases/3','git/refs/tags/'+self.state['ref']])

    def test_unfinished_reservation_can_only_be_freed_before_builds(self):
        partial = dict(self.state)
        partial.pop('id')
        self.record.update(body=json.dumps(partial),author={'login':'github-actions[bot]'})
        job = {'name':'release / prepare / prepare', 'conclusion':'success'}
        def api(path, method='GET'):
            if '/jobs?' in path:
                return dict(jobs=[job], total_count=1)
            if path == 'git/ref/heads/main':
                return {'object':{'sha':'c'*40}}
            return self.api(path,method)
        def local(*args):
            return {'rev-parse':'b'*40,'merge-base':'a'*40}.get(args[0],'')
        with patch.object(recovery,'reservation_at',return_value=partial), \
             patch.object(recovery,'api',side_effect=api), patch.object(recovery,'git',side_effect=local), \
             patch.object(recovery,'releases',return_value=[]), patch.object(recovery,'changed',return_value=False), \
             patch.object(recovery,'read',return_value={'profile':'desktop'}):
            for rid in (0, 3):
                with self.assertRaisesRegex(ValueError,'CI-RECOVERY-025'):
                    recovery.cancel(rid, 'b'*40)
            self.assertFalse(self.removed)
            job['conclusion'] = 'failure'
            with patch.object(recovery,'changed',return_value=True), self.assertRaisesRegex(ValueError,'CI-RECOVERY-003'):
                recovery.cancel(0, 'b'*40)
            recovery.cancel(0,'b'*40)
            self.assertEqual(self.removed,['git/refs/tags/'+partial['ref']])
            self.removed.clear()
            recovery.cancel(3,'b'*40)
            self.assertEqual(self.removed,['releases/3','git/refs/tags/'+partial['ref']])

    def test_externally_visible_versions_block_cancellation(self):
        with patch.object(recovery,'npm_versions',return_value=['v1.1.0']), self.assertRaisesRegex(ValueError,'CI-RELEASE-002'):
            self.cancel({'profile':'library','ecosystem':'npm'})
        for status, error in [(0,''),(1,'registry timed out')]:
            with patch.object(registry.sp,'run',return_value=subprocess.CompletedProcess([],status,stderr=error)), \
                 self.assertRaisesRegex(ValueError,'CI-DOCKER-004'):
                self.cancel({'profile':'docker','docker':{'variants':{'default':'Dockerfile'}}})
        self.assertFalse(self.removed)

    def test_suspension_requires_exclusive_ownership(self):
        entry={'name':'digest','metadata':{'container':{'tags':['v1.0.0','commit','latest']}}}
        self.assertTrue(registry.can_retire(entry,'v1.0.0','commit','digest',suspend=True))
        entry['metadata']['container']['tags'].append('healthy')
        self.assertFalse(registry.can_retire(entry,'v1.0.0','commit','digest',suspend=True))

    def test_newest_previous_stable_is_selected(self):
        def release(n):
            return dict(tag_name=f'v1.0.{n}',published_at=f'2026-01-0{n}',draft=False,prerelease=False)
        with patch.object(recovery,'api',return_value=release(3)), \
             patch.object(recovery,'releases',return_value=[release(1),release(2)]), \
             patch.object(recovery,'identity',side_effect=lambda r:r['tag_name']):
            self.assertEqual(recovery.select('v1.0.3')['prior'],'v1.0.2')

    def test_flatpak_recovery_verifies_upgrade_and_deployed_install(self):
        jobs=project.yaml('.github/workflows/recover.yml')['jobs']
        self.assertIn('verify.sh restore',str(jobs['restore']))
        self.assertIn('verify.sh deployed',str(jobs['verify']))
        self.assertIn('verify',jobs['withdraw']['needs'])
        self.assertIn("needs.verify.result == 'success'",jobs['withdraw']['if'])

    def test_native_service_requires_successful_baseline(self):
        p = dict(profile='docker',docker=dict(probe='probe.sh'))
        with patch.object(recovery,'select',side_effect=lambda tag:dict(bad='new',prior='old')), \
                patch.dict(recovery.os.environ,PROBE_ARCH='arm64'), patch.object(recovery,'output') as report:
            for codes, error in [([1], '027'), ([42,1], '013'), ([0], '027')]:
                with patch.object(recovery,'probe',side_effect=codes), self.assertRaisesRegex(ValueError,'CI-RECOVERY-'+error):
                    recovery.confirm(p,'v1.0.1')
            report.assert_not_called()
            with patch.object(recovery,'probe',side_effect=[42,0]):
                recovery.confirm(p,'v1.0.1')
            evidence=json.loads(report.call_args.kwargs['evidence'])
            self.assertEqual((evidence['arch'],evidence['signal']), ('arm64',42))
