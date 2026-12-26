import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import npm_recovery as recovery
import project


class NpmRecovery(unittest.TestCase):
    def setUp(self):
        self.project = dict(profile='library', ecosystem='npm')
        self.state = dict(run='101', schema=1, source='a'*40, tag='v1.2.3', commit='b'*40,
                          id=17, assets={'bundle':'sha256:example'})
        self.run = dict(repository={'full_name':'owner/project'}, path='.github/workflows/release.yml',
                        head_branch='main', event='workflow_dispatch', conclusion='success', head_sha='a'*40)
        self.live = dict(tag_name='v1.2.3', id=17, draft=False, prerelease=False, target_commitish='b'*40,
                         assets=[dict(name='bundle', state='uploaded', digest='sha256:example')])
        self.artifact = dict(id=202, name='npm-package', expired=False, digest='sha256:'+'1'*64,
                             workflow_run={'head_sha':'a'*40})
        responses = {'actions/runs/101':self.run, 'releases/latest':self.live,
                     'git/ref/heads/main':{'object':{'sha':'b'*40}},
                     'actions/runs/101/artifacts?name=npm-package':{'artifacts':[self.artifact]}}
        self.enterContext(patch.multiple(recovery, repo='owner/project', api=responses.__getitem__,
                          git=lambda *args: 'a'*40 if args[-1].endswith('^') else 'b'*40,
                          changed=lambda *args: False))

    def test_only_original_package(self):
        self.assertEqual(recovery.verify(self.project, '101', self.state)['artifact'], 202)
        for obj, change in [(self.run, dict(event='pull_request')), (self.live, dict(tag_name='v1.2.4')),
                            (self.live, dict(assets=[])), (self.state, dict(run='102')),
                            (self.artifact, dict(expired=True)), (self.artifact, dict(digest='')),
                            (self.artifact, dict(workflow_run={'head_sha':'c'*40}))]:
            with self.subTest(change=change), patch.dict(obj, change), self.assertRaises(ValueError):
                recovery.verify(self.project, '101', self.state)
        with patch.object(recovery, 'changed', return_value=True), self.assertRaises(ValueError):
            recovery.verify(self.project, '101', self.state)

    def test_skipped_android_does_not_skip_npm(self):
        jobs = project.yaml('.github/workflows/release.yml')['jobs']
        self.assertEqual(jobs['prepare']['if'], "inputs.npm_recovery_run == ''")
        self.assertIn('always() && !cancelled()', jobs['npm']['if'])
        self.assertIn("needs.files.result == 'success'", jobs['npm']['if'])
        self.assertIn("needs.recover_npm.result == 'success'", jobs['npm']['if'])
        self.assertIn("needs.prepare.outputs.ecosystem != 'npm'", jobs['publish']['if'])
        self.assertEqual(jobs['recover_npm']['permissions'], {'contents':'read','actions':'read'})
