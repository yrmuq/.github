import contextlib
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import project
import wrapper


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.files = ['Demo.flatpak', 'a.b.c.flatpakref']
        self.note = wrapper.marker('a'*64, 'b'*64)
        self.release = dict(id=30, tag_name='v1.2.3.4', draft=False, prerelease=False,
                            assets=[], body=self.note)
        sums = ''.join(f'{"a"*64}  {name}\n' for name in self.files)
        for name in self.files+['SHA256SUMS']:
            digest = hashlib.sha256(sums.encode()).hexdigest() if name == 'SHA256SUMS' else 'a'*64
            self.release['assets'].append(dict(name=name, digest='sha256:'+digest, size=1, state='uploaded'))

    def test_exact_inputs_and_digests(self):
        self.assertTrue(wrapper.complete(self.release, self.files, self.note))
        self.assertFalse(wrapper.complete(self.release, self.files, wrapper.marker('a'*64, 'c'*64)))
        self.release['assets'][0]['digest'] = 'sha256:'+'f'*64
        self.assertFalse(wrapper.complete(self.release, self.files, self.note))
        self.release['assets'].pop()
        self.assertFalse(wrapper.complete(self.release, self.files, self.note))

    def test_block_withdrawn_schedule(self):
        self.release['body'] += '<!-- withdrawn v2.0.0.1 40 -->'
        with patch.dict(os.environ, TITLE='Demo', APP='a.b.c', WITHDRAW='', VERSION='2.0.0.1',
                        RPM_SHA='a'*64, WRAPPER='b'*64, EVENT='schedule'), \
             patch.object(wrapper, 'run', return_value=json.dumps([self.release])):
            with self.assertRaisesRegex(ValueError, 'CI-WRAP-007'):
                wrapper.select()

    def test_allow_only_new_verified_release_after_withdrawal(self):
        tag = 'v2.0.0.1'
        old = dict(body=f'<!-- withdrawn {tag} 40 -->')
        self.assertTrue(wrapper.held([old], tag, None))
        self.assertTrue(wrapper.held([old], tag, dict(id=40)))
        self.assertFalse(wrapper.held([old], tag, dict(id=41)))

    def test_withdrawal_recovers_after_latest_changed(self):
        self.release['body'] += '<!-- withdrawn v2.0.0.1 40 -->'
        bad = dict(self.release, tag_name='v2.0.0.1', id=40)
        calls = []
        def api(*args):
            calls.append(args)
            return json.dumps([bad] if '--paginate' in args else self.release)
        with patch.dict(os.environ, TITLE='Demo', APP='a.b.c', WITHDRAW='a'*64, FALLBACK='v1.2.3.4',
                        GOOD_ID='30', BAD_ID='40', GOOD_DIGEST='a'*64, BAD_TAG='v2.0.0.1'), \
             patch.object(wrapper, 'latest', return_value=self.release), patch.object(wrapper, 'record_withdrawal'), patch.object(wrapper, 'run', side_effect=api):
            wrapper.withdraw()
        self.assertEqual(len([c for c in calls if 'DELETE' in c]), 1)
        self.assertFalse(any('PATCH' in c for c in calls))

    def test_protect_replacement(self):
        with patch.dict(os.environ, TITLE='Demo', APP='a.b.c', WITHDRAW='f'*64, FALLBACK='v1.2.3.4'), \
             patch.object(wrapper, 'latest', return_value=self.release), \
             patch.object(wrapper, 'run', return_value=json.dumps([self.release])):
            with self.assertRaisesRegex(ValueError, 'CI-WRAP-006'):
                wrapper.select()

    def test_only_flatpak(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(tmp))
        Path('key').write_bytes(b'key')
        Path('lib.yml').touch()
        Path('app.yml').write_text('app-id: a.b.c\nruntime: org.freedesktop.Platform\n'
                                   'runtime-version: "26.08"\nmodules: [lib.yml]\n')
        p = dict(profile='flatpak-wrapper', name='Demo', id='a.b.c', ecosystem='rpm',
                 formats=['flatpak'], versions=[], architectures=['x86_64'], inputs=['app.yml'],
                 commands=dict.fromkeys(('check','resolve','prepare','test'), 'true'),
                 desktop=dict(manifest='app.yml', libraries='lib.yml', key='key', remote='demo',
                              url='https://owner.github.io/demo/', key_sha256=hashlib.sha256(b'key').hexdigest()))
        project.validate(p)
        with self.assertRaisesRegex(ValueError, 'CI-WRAP-001'):
            project.validate(dict(p, formats=['appimage','flatpak']))
        Path('key').write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError, 'CI-WRAP-002'):
            project.validate(p)

    def test_resume_selection_and_deploy(self):
        self.release['body'] += '<!-- withdrawn v2.0.0.1 40 -->'
        bad = dict(self.release, tag_name='v2.0.0.1', id=40,
                   assets=[dict(self.release['assets'][0], digest='sha256:'+'f'*64)])
        with patch.dict(os.environ, TITLE='Demo', APP='a.b.c', WITHDRAW='f'*64, FALLBACK='v1.2.3.4',
                        GOOD_ID='30', BAD_ID='40', GOOD_DIGEST='a'*64, BAD_TAG='v2.0.0.1'), \
             patch.object(wrapper, 'pages', return_value=[[self.release, bad]]), \
             patch.object(wrapper, 'output') as report, patch.object(wrapper, 'latest', return_value=self.release):
            wrapper.select()
            self.assertEqual(report.call_args_list[0].kwargs['bad_id'],40)
            wrapper.before_deploy()
            self.release['body'] = ''
            with self.assertRaisesRegex(ValueError, 'CI-WRAP-009'):
                wrapper.before_deploy()

    def test_durable_hold_and_downgrade(self):
        with patch.object(wrapper, 'run', return_value='refs/tags/withdrawn/v1.2.3.4/30'):
            self.assertTrue(wrapper.withdrawn('v1.2.3.4', self.release))
            self.assertFalse(wrapper.withdrawn('v1.2.3.4', dict(id=31)))
        wrapper.check_version('v1.2.10.0', self.release)
        with self.assertRaisesRegex(ValueError, 'CI-WRAP-014'):
            wrapper.check_version('v1.2.3.3', self.release)

    def test_only_skip_matching_live_release(self):
        self.release['body'] += '<!-- flatpak ' + 'c'*64 + ' -->'
        with patch.dict(os.environ, TITLE='Demo', APP='a.b.c', URL='https://owner.github.io/demo/',
                        WITHDRAW='', VERSION='1.2.3.4', RPM_SHA='a'*64, WRAPPER='b'*64, EVENT='schedule'), \
             patch.object(wrapper, 'pages', return_value=[[self.release]]), \
             patch.object(wrapper, 'withdrawn', return_value=False), \
             patch.object(wrapper, 'output') as report, patch.object(wrapper, 'latest', return_value=self.release), \
             patch.object(wrapper, 'run', side_effect=['c'*64,'d'*64]):
            wrapper.select()
            self.assertEqual(report.call_args_list[0].kwargs['exists'],'true')
            wrapper.select()
            self.assertEqual(report.call_args_list[2].kwargs['exists'],'false')

    def test_refuse_changed_replacement(self):
        with patch.dict(os.environ, REPLACE='29', TAG='v1.2.3.4', GITHUB_EVENT_NAME='workflow_dispatch'), \
             patch.object(wrapper, 'pages', return_value=[[self.release]]), \
             patch.object(wrapper, 'latest', return_value=self.release), patch.object(wrapper, 'run') as api:
            with self.assertRaisesRegex(ValueError, 'CI-WRAP-015'):
                wrapper.replace()
            api.assert_not_called()
            os.environ['REPLACE']='30'
            wrapper.replace()
            self.assertIn('DELETE',api.call_args.args)
