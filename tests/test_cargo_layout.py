import contextlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ci'))
import project


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f'desktop/cargo/{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DesktopProfiles(unittest.TestCase):
    def setUp(self):
        work = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(work))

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
        launcher=load_script('package').render_launcher
        text='Name=demo\nName[ru]=Демо\nIcon=demo\nExec=demo %U\nStartupWMClass=demo\n'
        self.assertEqual(launcher(text,'demo',False),text)
        self.assertEqual(launcher(text,'demo',True), 'Name=demo dev\nName[ru]=Демо dev\nIcon=demo-dev\nExec=demo-dev %U\nStartupWMClass=demo-dev\n')
        versions = json.loads((ROOT/'desktop/cargo/toolchain.json').read_text())
        self.assertRegex(versions['rust'], r'^1[.]\d+[.]\d+$')

    def test_cargo_builds_require_an_explicit_layout(self):
        for ecosystem in ('cargo', 'python'):
            old = dict(profile='desktop', ecosystem=ecosystem, desktop={'numbered_dev':True})
            self.assertFalse(project.cargo_layout(old))
        self.assertFalse(project.cargo_layout(dict(profile='docker',ecosystem='cargo')))
        self.assertTrue(project.cargo_layout(dict(profile='desktop',desktop={'package_layout':'cargo'})))
        steps = project.yaml(ROOT/'.github/workflows/packages.yml')['jobs']['build']['steps']
        switch, = [s['run'] for s in steps if 'desktop/cargo/coexist.sh' in s.get('run','')]
        self.assertIn('steps.project.outputs.cargo_layout', switch)
        self.assertIn('bash shared-ci/desktop/coexist.sh', switch)
