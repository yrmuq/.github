import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
from android import version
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
        from unittest.mock import patch
        with patch('project.local'):
            validate(p)
            with self.assertRaises(ValueError):
                validate(dict(p,architectures=['x86_64']))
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
