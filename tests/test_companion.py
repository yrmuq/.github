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

    def test_reuse(self):
        import json
        sha = 'a'*40
        version = '0.1.0-dev.2'
        name = 'demo-0.1.0-dev.2.apk'
        self.enterContext(patch.object(companion,'sha',sha))
        info = dict(source=sha,version=version,shared='revision',client=sha,image=sha,assets={name:'digest'},
                    run=1,images={'example':['ref']})
        draft = dict(draft=True,target_commitish=sha,body=json.dumps(info),
                     assets=[dict(name=name,state='uploaded',digest='digest')])
        with patch.object(companion,'api',return_value={'head_sha':sha,'conclusion':'success'}), \
                patch.object(companion,'manifests',return_value=['ref']):
            def reuse(number=version):
                return companion.reusable(draft,self.spec,'revision',number)
            self.assertEqual(reuse(),dict(client=sha,assets=info['assets'],image=sha,images=info['images']))
            self.assertFalse(reuse('0.1.0-dev.3'))
            draft['assets'][0]['digest']='other'
            self.assertEqual(reuse(),dict(image=sha,images=info['images']))
            draft['assets'][0]['digest']='digest'
            with patch.object(companion, 'manifests',return_value=['new']):
                self.assertEqual(reuse(),dict(client=sha,assets=info['assets']))
            with patch.object(companion,'sha','b'*40):
                self.assertFalse(reuse())
            self.assertFalse(companion.reusable(draft,self.spec,'outdated',version))

    def test_promote_only_the_published_transaction(self):
        import tempfile
        import registry
        with tempfile.TemporaryDirectory() as tmp, patch.object(registry, 'manifests',return_value=['ref']):
            file = Path(tmp)/'images.json'
            file.write_text('{"image":["ref"]}')
            release = dict(draft=False,prerelease=False,tag_name='v1.0.0',target_commitish='sha',
                           assets=[dict(name=file.name,state='uploaded',digest=registry.digest(file))])
            args = release,file,'v1.0.0','sha','image',['default']
            self.assertEqual(registry.verified_targets(*args),{'image':['ref']})
            release['draft']=True
            with self.assertRaises(ValueError):
                registry.verified_targets(*args)
            release['draft']=False
            file.write_text('{}')
            with self.assertRaises(ValueError):
                registry.verified_targets(*args)

    def test_archive_layout(self):
        import tempfile
        from registry import archive_folder
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('metadata.json','image.tar'):
                (root/name).touch()
            self.assertEqual(archive_folder(root,'default','amd64',1),root)
            with self.assertRaises(ValueError):
                archive_folder(root,'default','amd64',2)
            nested = root/'oci-default-amd64'
            nested.mkdir()
            for name in ('metadata.json','image.tar'):
                (root/name).rename(nested/name)
            for count in (1,2):
                self.assertEqual(archive_folder(root,'default','amd64',count),nested)
