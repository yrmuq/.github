"""Exercise the opt-in version gate without publishing a release or writing live statuses."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import project
import release


class VersionStatus(unittest.TestCase):
    def setUp(self):
        self.state = dict(commit='b'*40, ref='reserved/minor/' + 'a'*40 + '/v1.1.0',
                          revision='c'*40, id=12)
        self.run = dict(id=19, path='.github/workflows/version.yml', event='workflow_dispatch',
                        actor=dict(login='github-actions[bot]'), head_sha=self.state['commit'],
                        head_branch=self.state['ref'], status='completed', conclusion='success')
        self.jobs = [dict(name='version / ' + job, conclusion='success') for job in ['verify', 'report']]

    def test_exact_dispatch_on_retry(self):
        responses = [dict(workflow_run_id=19), dict(self.run, status='queued', conclusion=None),
                     self.run, dict(jobs=self.jobs)]
        with patch.object(release, 'api', side_effect=responses) as api, patch.object(release.time, 'sleep'):
            release.verified_status(self.state)
        self.assertEqual(api.call_args_list[0].args, ('actions/workflows/version.yml/dispatches', 'POST',
                         dict(ref=self.state['ref'], inputs=dict(reservation='12', revision='c'*40),
                              return_run_details=True)))
        self.assertEqual([x.args[0] for x in api.call_args_list[1:]],
                         ['actions/runs/19', 'actions/runs/19', 'actions/runs/19/jobs'])

    def test_wrong_run_and_skipped_report_fail_closed(self):
        for result in [dict(id=18), dict(path='other'), dict(event='push'), dict(head_branch='main'),
                       dict(head_sha='a'*40), dict(actor=dict(login='user')), dict(conclusion='failure')]:
            with self.subTest(result=result), patch.object(release, 'api', side_effect=[
                    dict(workflow_run_id=19), dict(self.run, **result)]), self.assertRaises(ValueError):
                release.verified_status(self.state)
        for jobs in [[], self.jobs[:1], [self.jobs[0], dict(self.jobs[1], conclusion='skipped')]]:
            with patch.object(release, 'api', side_effect=[dict(workflow_run_id=19), self.run,
                                                          dict(jobs=jobs)]), self.assertRaisesRegex(ValueError, '037'):
                release.verified_status(self.state)
        with patch.object(release, 'api', return_value=None), self.assertRaisesRegex(ValueError, '034'):
            release.verified_status(self.state)

    def test_report_only_after_read_only_verification(self):
        jobs = project.yaml('.github/workflows/version-status.yml')['jobs']
        self.assertEqual(jobs['verify']['permissions'], {'contents':'read'})
        self.assertEqual(jobs['report']['permissions'], {'statuses':'write'})
        self.assertEqual(jobs['report']['needs'], 'verify')
        self.assertNotIn('if', jobs['report'])
        step, = jobs['report']['steps']
        self.assertNotIn('uses', step)
        env = dict(os.environ, GITHUB_SERVER_URL='https://github.com', GITHUB_REPOSITORY='owner/test',
                   GITHUB_SHA=self.state['commit'], GITHUB_RUN_ID='19', GITHUB_RUN_ATTEMPT='1')
        status = dict(id=25, context='check', state='success', creator=dict(login='github-actions[bot]'),
                      target_url='https://github.com/owner/test/actions/runs/19/attempts/1')
        mock = """
gh() {
  case "$2" in
    "repos/owner/test/statuses/$GITHUB_SHA")
      [[ "$*" == *"context=check -f state=success"* ]] || return 1
      echo 25 ;;
    "repos/owner/test/commits/$GITHUB_SHA/statuses") echo "$RESPONSE" ;;
    *) return 1 ;;
  esac
}
"""
        for changes in [{}, dict(id=24), dict(context='other'), dict(state='pending'),
                        dict(target_url='another attempt'), dict(creator=dict(login='user'))]:
            with self.subTest(changes=changes):
                env['RESPONSE'] = json.dumps([dict(status, **changes), dict(status, id=23)])
                result = subprocess.run(['bash', '-c', mock + step['run']], env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, not changes, result.stderr)

    def test_documented_caller_enables_only_isolated_reporting(self):
        profile = project.read()
        example = Path('README.md').read_text().split('### Protected version updates')[1].split('```yaml')[1].split('```')[0]
        caller = json.loads(subprocess.check_output(['yq', '-o=json', '.'], input=example, text=True))
        self.assertEqual(caller['permissions'], {})
        with patch.object(project, 'local', side_effect=Path), patch.object(project, 'yaml', return_value=caller):
            project.validate(dict(profile, version_status=True))
            caller['jobs']['version']['permissions']['contents'] = 'write'
            with self.assertRaisesRegex(ValueError, '041'):
                project.validate(dict(profile, version_status=True))

    def test_opt_in_requires_matching_caller(self):
        profile = project.read()
        project.validate(dict(profile, version_status=False))
        with self.assertRaisesRegex(ValueError, '040'):
            project.validate(dict(profile, version_status='false'))
        with patch.object(project, 'local', side_effect=Path), patch.object(project, 'yaml', return_value={'jobs':{}}):
            with self.assertRaisesRegex(ValueError, '041'):
                project.validate(dict(profile, version_status=True))
