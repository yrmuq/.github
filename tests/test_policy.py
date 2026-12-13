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

    def test_versions(self):
        from release import allocate
        self.assertEqual(allocate(None,'minor',[]),'v0.1.0')
        occupied=['v1.0.0','retired/v1.0.2','reserved/source/v1.0.4']
        for mode in ('patch','weekly'):
            self.assertEqual(allocate('v1.0.0',mode,occupied),'v1.0.5')
        self.assertEqual(allocate('v1.0.0','major',occupied),'v2.0.0')
        with self.assertRaises(ValueError):
            allocate('v1.0.0','minor',['v1.1.0'])

    def test_weekly(self):
        import release
        with patch.object(release,'git',return_value='feature\ndependency'), patch.object(release,'changed',return_value=True), patch.object(release,'api',return_value=[]):
            self.assertFalse(release.weekly('v1.0.0','candidate'))

    def test_docker_stage(self):
        import tempfile
        p=dict(project.read(), profile='docker',formats=['docker'],architectures=['x86_64','aarch64'],
               versions=['renovate.json'],commands={'check':'true','test':'true'})
        with tempfile.NamedTemporaryFile(dir='.',mode='w') as f:
            p['docker']={'variants':{'default':Path(f.name).name}, 'license':'MIT'}
            f.write('FROM ubuntu:26.04@sha256:'+'1'*64+'\n')
            f.flush()
            project.validate(p)
            f.write('FROM ubuntu:latest\n')
            f.flush()
            with self.assertRaises(ValueError):
                project.validate(p)

    def test_withdrawal_requires_matching_evidence(self):
        import recovery
        with patch.dict(os.environ,FIRST='wrong',SECOND='different'):
            with self.assertRaises(ValueError):
                recovery.verified()
        with patch.object(recovery,'api',return_value={'draft':False,'body':'{}'}) as api:
            with self.assertRaises(ValueError):
                recovery.cancel(10,'a'*40)
            api.assert_called_once_with('releases/10')

    def test_retire_only_the_broken_oci_index(self):
        from registry import can_retire
        tags=['v1.0.0','commit']
        entry={'name':'digest','metadata':{'container':{'tags':tags}}}
        self.assertTrue(can_retire(entry,*tags,'digest'))
        self.assertFalse(can_retire(entry,*tags,'other'))
        tags.append('latest')
        self.assertFalse(can_retire(entry,'v1.0.0','commit','digest'))
