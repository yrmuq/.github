import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import assets
import development
import project
import release


class Desktop(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(temp))
        self.version = '1.2.3-dev.4'
        self.enterContext(patch.dict(os.environ, DEV_VERSION=self.version, CHANNEL='test',
                                     ARCH='x86_64', FORMAT='appimage', FLATPAK='true'))
        self.xml = Path('demo.metainfo.xml')
        self.p = dict(name='Demo', id='org.example.demo', profile='desktop', ecosystem='cargo',
                      desktop={'numbered_dev': True}, architectures=['x86_64'],
                      versions=['VERSION', 'Cargo.toml', 'Cargo.lock', str(self.xml)])
        Path('VERSION').write_text('1.2.3\n')
        Path('Cargo.toml').write_text('[package]\nname = "demo"\nversion = "1.2.3"\n')
        Path('Cargo.lock').write_text('[[package]]\nname = "demo"\nversion = "1.2.3"\n')
        self.xml.write_text('<component><id>org.example.demo</id><releases>\n'
                            '    <release version="1.2.3"/>\n  </releases></component>')
        Path('dist').mkdir()

    def test_build_and_draft(self):
        with patch.object(development, 'development_version', return_value=self.version), \
             patch.object(development, 'output') as output:
            development.prepare(self.p, 'plan')
            output.assert_called_once_with(version=self.version)
        development.prepare(self.p, 'inject')
        for path in self.p['versions']:
            self.assertIn(self.version, Path(path).read_text())
        for ext in ['AppImage', 'flatpak']:
            os.environ['FORMAT'] = ext.lower()
            Path(f'dist/Demo-x86_64.{ext}').write_text(ext)
            development.prepare(self.p, 'rename')
        names = assets.files(self.p)
        self.assertEqual(set(names), {f'Demo-{self.version}-x86_64.{e}' for e in ('AppImage', 'flatpak')})
        os.environ['FLATPAK'] = 'false'
        self.assertEqual(list(assets.files(self.p)), [f'Demo-{self.version}-x86_64.AppImage'])
        self.assertEqual(assets.desktop_asset(self.p, 'appimage'), 'Demo-x86_64.AppImage')
        for name in ['Demo-x86_64.AppImage', 'Demo-x86_64.AppImage.zsync', 'Demo-x86_64.flatpak', 'Demo.flatpakref']:
            Path('dist', name).write_text(name)
        self.assertTrue(all('-dev.' not in name for name in assets.files(self.p, stable=True)))

    def test_stable_metadata(self):
        release.write_versions(self.p, '1.3.0')
        after = self.xml.read_text()
        self.assertLess(after.index('1.3.0'), after.index('1.2.3'))
        release.write_versions(self.p, '1.3.0')
        self.assertEqual(self.xml.read_text(), after)
        for text in [after.replace('org.example.demo', 'other'), after.replace('releases', 'history')]:
            with self.assertRaises(ValueError):
                release.update_metainfo(text, self.p['id'], '1.4.0')

    def test_compatibility_and_limits(self):
        self.p['desktop'].clear()
        with self.assertRaises(ValueError):
            development.prepare(self.p, 'inject')
        self.p['desktop']['numbered_dev'] = True
        for key, value in [('ARCH','aarch64'), ('CHANNEL','stable'), ('DEV_VERSION','1.2.3-dev.0')]:
            with patch.dict(os.environ, {key: value}), self.assertRaises(ValueError):
                development.prepare(self.p, 'inject')

    def test_verified_run(self):
        workflows = [dict(path=f'yrmuq/.github/.github/workflows/{name}.yml@main', sha='revision')
                     for name in ('dev-draft', 'packages', 'appimage-smoke')]
        run = dict(head_repository=dict(full_name='owner/app'), head_branch='dev', head_sha='source',
                   event='push', conclusion='success', referenced_workflows=workflows)
        with patch.object(assets, 'sha', 'source'), patch.object(assets, 'repo', 'owner/app'):
            self.assertTrue(assets.verified_run(run, 'revision'))
            self.assertFalse(assets.verified_run(run, 'new'))
            for key, value in [('head_sha', 'other'), ('event', 'pull_request'), ('conclusion', 'failure'),
                               ('head_repository', dict(full_name='other/app')), ('referenced_workflows', [])]:
                self.assertFalse(assets.verified_run(dict(run, **{key: value}), 'revision'))

    def test_reuse_only_matching_archives(self):
        name = assets.desktop_asset(self.p, 'appimage', self.version)
        package = Path('old.zip')
        with zipfile.ZipFile(package, 'w') as archive:
            archive.writestr(name, b'verified')
        item = dict(name='package-x86_64-appimage', id=11, digest=assets.digest(package), expired=False)

        def download(*args, stdout, **kwargs):
            stdout.write(package.read_bytes())

        with patch.object(assets.sp, 'run', side_effect=download):
            self.assertFalse(assets.restore(item, 'other.AppImage'))
            self.assertFalse(assets.restore(dict(item, digest='invalid'), name))
            self.assertFalse(assets.restore(dict(item, expired=True), name))
            with patch.object(assets, 'verified_run', return_value=True), \
                 patch.object(assets, 'api', side_effect=[dict(workflow_runs=[dict(id=12)]),
                                                         dict(artifacts=[item])]), \
                 patch.dict(os.environ, TARGETS='["appimage","flatpak"]'), \
                 patch.object(assets, 'output') as output:
                assets.reuse(self.p, 'revision', self.version)
                output.assert_called_once_with(reused='["appimage"]')
                self.assertEqual(Path('dist', name).read_bytes(), b'verified')

    def test_images_and_cancellation(self):
        workflows = project.ROOT / '.github/workflows'
        test = project.yaml(workflows / 'appimage-smoke.yml')['jobs']['native']
        images = project.yaml(project.ROOT / 'desktop/compose.yaml')['services']
        self.assertEqual(set(test['strategy']['matrix']['image']), set(images))
        for name, tag in [('ubuntu','26.04'), ('fedora','45')]:
            self.assertTrue(images[name]['image'].startswith(f'{name}:{tag}@'))
            self.assertRegex(images[name]['image'], r'@sha256:[0-9a-f]{64}$')
        build = project.yaml(workflows / 'packages.yml')['jobs']['build']
        self.assertIn("inputs.mode == 'dev'", build['concurrency']['cancel-in-progress'])
        publish = project.yaml(workflows / 'dev-draft.yml')['jobs']['publish']
        self.assertNotIn('cancel-in-progress', publish['concurrency'])

    def test_isolated_desktop_contract(self):
        p = dict(self.p, inputs=[], formats=['flatpak', 'appimage'],
                 commands=dict.fromkeys(('check', 'appimage', 'flatpak', 'test', 'upgrade'), 'true'))
        p['desktop'].update(title='Demo', remote='demo', key='demo.gpg', key_sha256='0'*64,
                            url='https://example.org/demo/', config='demo/settings', manifest='manifest')
        Path('manifest').write_text('app-id: org.example.demo\nruntime: org.kde.Platform\n')
        project.validate(p)
        for value in (p['id'], '../bad', 'demo', None):
            p['desktop']['dev_id'] = value
            with self.assertRaisesRegex(ValueError, 'CI-PROFILE-042'):
                project.validate(p)
        p['desktop']['dev_id'] = 'org.example.demo.Dev'
        project.validate(p)
        for channel, title in [('stable', 'Demo'), ('test', 'Demo dev')]:
            with patch.dict(os.environ, CHANNEL=channel), patch.object(project.sp, 'run') as command:
                project.run_commands(p, ['test'])
                self.assertEqual(command.call_args.kwargs['env']['X11_TITLE'], title)
        steps = project.yaml(project.ROOT / '.github/workflows/packages.yml')['jobs']['build']['steps']
        step, = [s for s in steps if 'desktop/coexist.sh' in s.get('run', '')]
        self.assertIn("steps.project.outputs.isolated == 'true'", step['if'])
        self.assertIn("inputs.mode != 'stable'", step['if'])
