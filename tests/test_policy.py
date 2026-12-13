import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import project
import assets


class Policy(unittest.TestCase):
    def test_infrastructure(self):
        p = project.read()
        self.assertEqual(p['profile'],'infrastructure')
        with self.assertRaises(ValueError):
            project.validate(dict(p, formats=['appimage']))
        with self.assertRaises(ValueError):
            project.validate(dict(p, inputs=['../outside']))

    def test_workflow_pins(self):
        for f in Path('.github/workflows').glob('*.yml'):
            for line in f.read_text().splitlines():
                if 'uses: ' in line and 'uses: ./' not in line and 'uses: yrmuq/.github/' not in line:
                    self.assertRegex(line, '@[0-9a-f]{40} # v', f.name)

    def test_draft_retained(self):
        release = dict(id=11,tag_name='dev',draft=True,target_commitish='a'*40,body='{}',assets=[])
        with patch.object(assets,'releases',return_value=[release]), patch.object(assets,'api',return_value=release) as api:
            assets.cleanup('b'*40)
            api.assert_called_once_with('releases/11')
        self.assertFalse(assets.reusable({}, release, 'f'*40))

    def test_desktop_contract(self):
        p = dict(project.read(), profile='desktop',formats=['appimage','flatpak'],
                 architectures=['x86_64'], versions=['renovate.json'],
                 desktop=dict(title='test',manifest='default.json',remote='example',key='test.gpg',
                              url='https://example.com/app/',key_sha256='a'*64,config='app/settings'),
                 commands=dict.fromkeys(['appimage','flatpak','test','upgrade','check'],'true'))
        with patch.object(project,'yaml',return_value={'app-id':p['id'],'runtime':'org.freedesktop.Platform','runtime-version':'26.08'}):
            project.validate(p)
            with self.assertRaises(ValueError):
                project.validate(dict(p,id='other'))
