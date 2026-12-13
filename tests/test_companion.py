from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import companion
import project


class Distribution(unittest.TestCase):
    def setUp(self):
        self.spec = dict(name='demo',directory='mobile',format='apk',certificate='a'*64)
        self.fixture = project.yaml('tests/container/project.yml')
        self.fixture['docker']['companion'] = self.spec
        self.fixture['commands']['companion'] = 'printf client > client.bin'

    def test_contract(self):
        project.validate(self.fixture)
        self.assertEqual(companion.filename(self.spec,'v1.2.3'),'demo-v1.2.3.apk')
        self.spec['certificate'] = 'bad'
        with self.assertRaises(ValueError):
            project.validate(self.fixture)

    def test_partial(self):
        self.assertEqual(companion.changes(['mobile/app'], 'mobile'), (False,True))
        self.assertEqual(companion.changes(['server'], 'mobile'), (True,False))
        self.assertEqual(companion.changes(['mobile/app','mobile2/app'], 'mobile'), (True,True))

    def test_reuse(self):
        import json
        sha = 'a'*40
        name = 'demo-dev.apk'
        info = dict(source=sha,shared='revision',client=sha,image=sha,assets={name:'digest'},
                    run=1,images={'example':['ref']})
        draft = dict(target_commitish=sha,body=json.dumps(info),
                     assets=[dict(name=name,state='uploaded',digest='digest')])
        with patch.object(companion,'api',return_value={'conclusion':'success'}), \
                patch.object(companion,'manifests',return_value=['ref']), \
                patch.object(companion,'git',return_value='server') as git:
            self.assertEqual(companion.reusable(draft,self.spec,'revision'),dict(client=sha,assets=info['assets']))
            draft['assets'][0]['digest']='other'
            self.assertFalse(companion.reusable(draft,self.spec,'revision'))
            git.return_value='mobile/app'
            self.assertEqual(companion.reusable(draft,self.spec,'revision'),dict(image=sha,images=info['images']))
            self.assertFalse(companion.reusable(draft,self.spec,'outdated'))
