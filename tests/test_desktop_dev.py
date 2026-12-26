import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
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

    def test_reuse_requires_verified_format_source_and_version(self):
        sha = 'a' * 40
        name = assets.desktop_asset(self.p, 'flatpak', self.version)
        value = 'sha256:' + 'b' * 64
        info = dict(source=sha, shared='revision', version=self.version, run=12, assets={name:value})
        draft = dict(draft=True, target_commitish=sha, body=json.dumps(info),
                     assets=[dict(name=name, state='uploaded', digest=value)])
        run = dict(conclusion='success', head_sha=sha)
        with patch.object(assets, 'sha', sha), patch.object(assets, 'api', return_value=run):
            def reuse(fmt='flatpak', revision='revision', version=self.version):
                return assets.reusable(self.p, draft, revision, fmt, version)
            self.assertTrue(reuse())
            self.assertFalse(reuse(fmt='appimage'))
            self.assertFalse(reuse(revision='new'))
            self.assertFalse(reuse(version='1.2.3-dev.5'))
            run['conclusion'] = 'failure'
            self.assertFalse(reuse())
            run['conclusion'] = 'success'
            draft['assets'][0]['digest'] = 'different'
            self.assertFalse(reuse())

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
