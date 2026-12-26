import contextlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import library
import release
import project
from project import git


class Library(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(root))
        git('init', '-q', '-b', 'dev')
        git('config', 'user.name', 'fixture')
        git('config', 'user.email', 'fixture@example.invalid')
        self.p = dict(profile='library', ecosystem='npm', assets=['demo.tar.gz'],
                      versions=['VERSION', 'package.json', 'package-lock.json'], formats=['bundle'],
                      name='demo', architectures=['x86_64'], inputs=[])
        Path('VERSION').write_text('1.0.0')
        Path('package.json').write_text('{"version":"1.0.0"}')
        Path('package-lock.json').write_text('{"version":"1.0.0","packages":{"":{}}}')
        git('add', '.')
        git('commit', '-qm', 'Initial')
        git('update-ref', 'refs/remotes/origin/main', 'HEAD')
        self.enterContext(patch.dict(os.environ, GITHUB_OUTPUT='outputs', DEV_VERSION='1.0.0-dev.1'))

    def commit(self, path):
        Path(path).write_text('change')
        git('add', path)
        git('commit', '-qm', 'Change '+path)

    def test_counter(self):
        self.commit('node.ts')
        with patch.object(release, 'releases', return_value=[]):
            self.assertEqual(release.development_version(), '0.0.0-dev.1')
        with patch.object(release, 'releases', return_value=[dict(draft=False, prerelease=False)]), \
             patch.object(release, 'api', return_value={'tag_name':'v1.0.0'}) as latest:
            self.assertEqual(release.development_version(), '1.0.0-dev.1')
            self.commit('README.md')
            self.assertEqual(release.development_version(), '1.0.0-dev.1')
            self.commit('icon.svg')
            self.assertEqual(release.development_version(), '1.0.0-dev.2')
            git('update-ref', 'refs/remotes/origin/main', 'HEAD')
            latest.return_value = {'tag_name':'v1.0.1'}
            self.commit('test.ts')
            self.assertEqual(release.development_version(), '1.0.1-dev.1')

    def test_bundle(self):
        head = git('rev-parse', 'HEAD')
        library.prepare(self.p, 'inject')
        version = '1.0.0-dev.1'
        self.assertEqual(Path('VERSION').read_text().strip(), version)
        self.assertEqual(json.loads(Path('package.json').read_text())['version'], version)
        self.assertEqual(json.loads(Path('package-lock.json').read_text())['packages']['']['version'], version)
        self.assertEqual(git('rev-parse', 'HEAD'), head)
        Path('dist').mkdir()
        Path('dist/demo.tar.gz').write_text('archive')
        library.prepare(self.p, 'rename')
        self.assertEqual(Path('dist/demo-1.0.0-dev.1.tar.gz').read_text(), 'archive')

    def test_caller(self):
        Path(".github").mkdir()
        Path(".github/project.yml").write_text("profile: library")
        dev = {'on':{'push':{'paths-ignore':project.IGNORED}}}
        release = {'on':{'schedule':[{'cron':'0 17 * * 5'}]}}
        with patch.object(project, 'yaml', side_effect=[dev, release]):
            project.plan(self.p)
        with patch.object(project, 'yaml', side_effect=[dev, {'on':{'schedule':[]}}]):
            with self.assertRaisesRegex(ValueError, 'Release schedule'):
                project.plan(self.p)
        with patch.object(project, 'yaml', return_value={'on':{'push':{'paths-ignore':[]}}}):
            with self.assertRaisesRegex(ValueError, 'development filters'):
                project.plan(self.p)
