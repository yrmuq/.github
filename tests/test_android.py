import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
from unittest.mock import patch
from android import names, previous_assets, version
from assets import android_packages
from project import validate, yaml


class Android(unittest.TestCase):
    def test_number(self):
        for old, changed, expected in [('',True,1),('0.0.0-dev.20',True,1),
                ('0.1.0-dev.20',False,20),('0.1.0-dev.20',True,21)]:
            self.assertEqual(version('0.1.0',old,changed),'0.1.0-dev.'+str(expected))

    def test_profile(self):
        p=dict(profile='android',name='phone',id='app.example',ecosystem='gradle',
               architectures=['universal'],formats=['apk'],versions=['VERSION'],inputs=[],
               commands=dict.fromkeys(('check','apk','test'),'true'),
               android=dict(activity='.Main',dev=dict(alias='dev',certificate='a'*64),
                            release=dict(alias='release',certificate='b'*64)))
        with patch('project.local'):
            validate(p)
            with self.assertRaises(ValueError):
                validate(dict(p,architectures=['x86_64']))
            for invalid in [[], ['foss'], ['full', 'full'], ['full', '../bad']]:
                with self.assertRaises(ValueError):
                    validate(dict(p, android=dict(p['android'], flavors=invalid)))
            p['android']['flavors'] = ['full', 'foss']
            validate(p)
            p['android']['release']=p['android']['dev']
            with self.assertRaises(ValueError):
                validate(p)

    def test_boundaries(self):
        jobs=yaml('.github/workflows/android.yml')['jobs']
        for job in ['build','test']:
            self.assertNotIn('secrets.',str(jobs[job]))
        self.assertNotIn('project.py run',str(jobs['sign']))
        self.assertEqual(jobs['test']['needs'],'sign')
        self.assertNotIn('concurrency',jobs['sign'])

    def test_android_security(self):
        jobs=yaml('.github/workflows/trivy-scan.yml')['jobs']
        self.assertIn('androidDependencyReport',str(jobs['dependencies']))
        self.assertIn('resolved/gradle.lockfile',str(jobs['scan']))
        import recovery
        evidence=dict(bad={'tag':'v1.0.0'},prior={'tag':'v0.9.0'})
        with patch.object(recovery,'select',return_value=evidence), patch.object(recovery,'output') as report:
            with patch.object(recovery,'probe',side_effect=[134,0]):
                recovery.confirm({'profile':'android'},'v1.0.0')
                report.assert_called_once()
            with patch.object(recovery,'probe',return_value=134), self.assertRaises(ValueError):
                recovery.confirm({'profile':'android'},'v1.0.0')

    def test_android_distribution_names(self):
        p = dict(name='Phone', android={})
        self.assertEqual(android_packages(p, '1.0.0'), ['Phone-1.0.0.apk'])
        p['android']['flavors'] = ['full', 'foss']
        self.assertEqual(android_packages(p, '1.0.0'), ['Phone-1.0.0.apk', 'Phone-foss-1.0.0.apk'])
        dev = '1.0.0-dev.1'
        with patch.dict('os.environ', INCLUDE_FOSS='false'):
            self.assertEqual(names(p, dev), ['Phone-1.0.0-dev.1.apk'])
        with patch.dict('os.environ', INCLUDE_FOSS='true'):
            self.assertEqual(names(p, dev), ['Phone-1.0.0-dev.1.apk', 'Phone-foss-1.0.0-dev.1.apk'])

    def test_preserve_verified_arm64_upgrade(self):
        p = dict(name='Phone', android=dict(flavors=['full','foss']))
        version = '0.0.0-dev.50'
        item = dict(name='Phone-arm64-v8a-' + version + '.apk', digest='sha256:' + 'b'*64, state='uploaded')
        release = dict(assets=[item])
        self.assertEqual(list(previous_assets(p, release, version, optional=True)), [('', item)])
        with self.assertRaises(ValueError):
            list(previous_assets(p, release, version))
        item['digest'] = ''
        with self.assertRaises(ValueError):
            list(previous_assets(p, release, version, optional=True))
        release['assets'] = [dict(name=name, digest='sha256:' + 'c'*64, state='uploaded')
                             for name in android_packages(p, '1.0.0')]
        self.assertEqual([suffix for suffix, _ in previous_assets(p, release, '1.0.0')], ['', '-foss'])
        release['assets'].pop()
        with self.assertRaises(ValueError):
            list(previous_assets(p, release, '1.0.0'))

    def test_publish_requires_both_tested_hashes(self):
        import android
        p = dict(name='Phone', android=dict(flavors=['full','foss']))
        with patch.dict('os.environ', GITHUB_SHA='a'*40, VERSION_NAME='0.0.0-dev.1',
                        INCLUDE_FOSS='true', TESTED='sha256:'+'1'*64), \
                patch.object(android, 'draft_state', return_value=(None,{})), \
                patch.object(android, 'development_base', return_value='0.0.0'), \
                patch.object(android, 'api', return_value={'object': {'sha':'a'*40}}) as api, \
                patch.object(android, 'digest', side_effect=['sha256:'+'1'*64, 'sha256:'+'2'*64]):
            with self.assertRaisesRegex(ValueError, 'CI-ANDROID-008'):
                android.publish(p)
            api.assert_called_once_with('git/ref/heads/dev')
