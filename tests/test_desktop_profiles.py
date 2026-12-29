import contextlib
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ci'))
import assets
import project
import recovery


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'desktop/{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DesktopProfiles(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(work))

    def test_interrupted_transfer_stays_incomplete_and_resumes(self):
        draft = {}
        expected = {'Demo.AppImage':'sha256:1', 'Demo.flatpak':'sha256:2'}
        def api(path, method='GET', data=None):
            if path == 'git/ref/heads/dev':
                return {'object':{'sha':'source'}}
            if method == 'POST':
                draft.update(id=7, assets=[], html_url='test')
            if data:
                draft.update(data)
            return copy.deepcopy(draft)
        sent = []
        def upload(argv, **kwargs):
            name=Path(argv[4]).name
            sent.append(name)
            if len(sent)==2:
                raise OSError('transfer stopped')
            draft['assets'].append(dict(name=name, state='uploaded', digest=expected[name]))
        with patch.object(assets, 'api', side_effect=api), patch.object(assets, 'git', return_value='revision'), \
             patch.object(assets, 'draft_state', side_effect=lambda: draft or None), \
             patch.object(assets, 'repo', 'org/demo'), patch.object(assets, 'sha', 'source'), \
             patch.object(assets, 'files', return_value=expected), patch.object(assets.sp, 'run', side_effect=upload), \
             patch.dict(os.environ, GITHUB_RUN_ID='1', DEV_VERSION='1.0.0-dev.1'):
            with self.assertRaises(OSError):
                assets.dev({'profile':'desktop'}, 'push')
            self.assertEqual(json.loads(draft['body']), {'status':'uploading','run':'1'})
            self.assertIn('incomplete', draft['name'])
            assets.dev({'profile':'desktop'}, 'push')
        self.assertEqual(sent, ['Demo.AppImage','Demo.flatpak','Demo.flatpak'])
        self.assertEqual(json.loads(draft['body'])['assets'], expected)
        self.assertNotIn('incomplete', draft['name'])

    def test_only_app_failures_with_healthy_baseline_are_confirmed(self):
        for bad, good, accepted in [(70,0,True), (71,0,True), (1,0,False), (71,71,False), (70,1,False)]:
            data = dict(bad={'tag':'v1.0.0'}, prior={'tag':'v0.9.9'})
            with self.subTest(bad=bad, good=good), patch.object(recovery, 'select', return_value=data), \
                 patch.object(recovery,'failed_launches',return_value=[('flatpak','wayland')]), \
                 patch.object(recovery,'probe',side_effect=[bad,good]), patch.object(recovery,'output') as report:
                if not accepted:
                    with self.assertRaises(ValueError):
                        recovery.confirm({'profile':'desktop'},'v1.0.0')
                    report.assert_not_called()
                else:
                    recovery.confirm({'profile':'desktop'},'v1.0.0')
                    record = json.loads(report.call_args.kwargs['evidence'])
                    self.assertEqual((record['signal'],record['session']), (bad,'wayland'))

    def test_real_profile_rejects_lost_opt_out_and_cross_channel_writes(self):
        profile=load_script('profile').profile
        folder=Path('packaging/tests')
        folder.mkdir(parents=True)
        for ext in ('json','toml'):
            file=Path('demo/config.'+ext)
            state=Path('state')
            sample=dict(config=dict(autostart=False),filename='history.json',state=[dict(message='old')])
            (folder/'profile.json').write_text(json.dumps(sample))
            profile('seed', file, state, 'Russian', 640)
            profile('seed', Path('demo-dev')/file.name, state, 'English', 640)
            profile('check', file, state, 'Russian', 640)
            file.write_text(file.read_text().replace('false', 'true'))
            with self.assertRaises(ValueError):
                profile('check', file, state, 'Russian', 640)
            profile('seed', file, state, 'Russian', 640)
            (state/'demo/history.json').write_text('[]')
            with self.assertRaises(ValueError):
                profile('check', file, state, 'Russian', 640)

    def test_launcher_and_toolchains(self):
        launcher=load_script('cargo-package').render_launcher
        text='Name=demo\nName[ru]=Демо\nIcon=demo\nExec=demo %U\nStartupWMClass=demo\n'
        self.assertEqual(launcher(text,'demo',False),text)
        self.assertEqual(launcher(text,'demo',True), 'Name=demo dev\nName[ru]=Демо dev\nIcon=demo-dev\nExec=demo-dev %U\nStartupWMClass=demo-dev\n')
        steps=project.yaml(ROOT/'.github/workflows/packages.yml')['jobs']['build']['steps']
        setup, = [s for s in steps if s.get('uses','').startswith('actions/setup-node@')]
        self.assertIn("profile == 'desktop'", setup['if'])
        self.assertRegex(setup['with']['node-version'],r'^26[.]\d+[.]\d+$')
        versions=json.loads((ROOT/'desktop/toolchains.json').read_text())
        self.assertRegex(versions['rust'], r'^1[.]\d+[.]\d+$')
