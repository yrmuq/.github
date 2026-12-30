"""Exercise the shared n8n packer without downloading dependencies."""
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'ci/n8n'


class N8nPackage(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.manifest = dict(name='@yrmuq/n8n-nodes-demo', version='1.2.3-dev.1',
                             files=['dist', 'assets'], main='dist/Demo.node.js',
                             n8n=dict(nodes=['dist/Demo.node.js'], credentials=['dist/Demo.credentials.js']))
        self.write('VERSION', self.manifest['version'])
        self.write('node_modules/n8n-workflow/index.js', 'exports.host = true;')
        for path in ('README.md', 'LICENSE', 'assets/logo.webp', 'assets/screenshot.webp',
                     'dist/Demo.node.json', 'dist/icon.svg'):
            self.write(path, 'fixture')
        self.write('dist/Demo.node.json', json.dumps({'node': self.manifest['name'] + '.demo'}))
        for suffix in ('node', 'credentials'):
            self.write(f'dist/Demo.{suffix}.js',
                       'require("n8n-workflow"); const dev = require("../package.json").name.endsWith("-dev");'
                       'exports.Demo = class {description = {icon:"file:icon.svg", name:dev?"demoDev":"demo",'
                       'displayName:dev?"Demo dev":"Demo"}};')

    def write(self, name, data):
        file = self.work / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(data)

    def invoke(self, *args):
        self.write('package.json', json.dumps(self.manifest, indent=2) + '\n')
        return subprocess.run(args, cwd=self.work, capture_output=True, text=True,
                              env=dict(os.environ, npm_config_offline='true', TMPDIR=str(self.work)))

    def test_artifacts(self):
        result = self.invoke('bash', SCRIPTS/'package.sh')
        self.assertEqual(result.returncode, 0, result.stderr)
        for folder, prefix in [('npm-dist', 'package'), ('dist', self.manifest['name'] + '-dev')]:
            archive, = (self.work/folder).iterdir()
            with tarfile.open(archive) as package:
                files = package.getnames()
                self.assertIn(prefix+'/dist/Demo.node.js', files)
                self.assertIn(prefix+'/assets/logo.webp', files)
                self.assertFalse(any('node_modules/' in f or f.endswith(('.tgz', '.tar.gz')) for f in files))
        self.assertIn('CI-NODE-003', self.invoke('bash', SCRIPTS/'package.sh').stderr)

    def test_bad_icon(self):
        (self.work/'dist/icon.svg').unlink()
        self.assertIn('CI-NODE-002', self.invoke('bash', SCRIPTS/'package.sh').stderr)

    def test_missing_dependency_cannot_load_from_parent(self):
        self.write('node_modules/helper/index.js', 'exports.ok = true;')
        self.manifest['dependencies'] = {'helper': '1.0.0'}
        self.write('installed/package.json', json.dumps(self.manifest))
        for path in ('README.md', 'LICENSE', 'assets/logo.webp', 'assets/screenshot.webp'):
            self.write('installed/' + path, 'fixture')
        self.assertIn('CI-NODE-004', self.invoke('node', SCRIPTS/'check.mjs', 'verify', 'installed').stderr)
