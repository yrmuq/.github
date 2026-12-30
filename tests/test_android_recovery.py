"""The first Android publication may correct only a rejected caller."""
from pathlib import Path
import contextlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import release
from project import git


class AndroidCaller(unittest.TestCase):
    def setUp(self):
        self.enterContext(contextlib.chdir(self.enterContext(tempfile.TemporaryDirectory())))
        git('init','--initial-branch=main','--quiet')
        git('config','user.name','fixture')
        git('config','user.email','fixture@example.invalid')
        self.path=Path('.github/workflows/release.yml')
        self.path.parent.mkdir(parents=True)
        self.old='uses: yrmuq/.github/.github/workflows/release.yml@main\n'
        self.path.write_text(self.old)
        git('add',str(self.path))
        git('commit','-qm','Initial')
        git('switch','--quiet','-c','dev')
        Path('app').write_text('verified')
        git('add','app')
        git('commit','-qm','App')
        git('switch','--quiet','main')
        git('merge','--quiet','--no-ff','dev','-m',"Merge branch 'dev'")
        self.merge=git('rev-parse','HEAD')
        self.run=dict(head_sha=self.merge, head_branch='main', event='workflow_dispatch',
                      conclusion='startup_failure', path=str(self.path))
        self.path.write_text(self.old.replace('/release.yml','/android-release.yml'))

    def verify(self,expected):
        git('commit','-qam','Fix caller','-m',f'Android-Recovery: {self.merge} 123')
        launch=git('rev-parse','HEAD')
        recovery=git('log','-1','--format=%(trailers:key=Android-Recovery,valueonly)',launch)
        with patch.object(release,'api',side_effect={'actions/runs/123':self.run,'pulls':[]}.__getitem__):
            if expected:
                self.assertEqual(release.android_recovery(launch,*recovery.split()),self.merge)
            else:
                with self.assertRaisesRegex(ValueError,'CI-PUBLISH-040'):
                    release.android_recovery(launch,*recovery.split())
        self.assertEqual(git('write-tree'),git('rev-parse','HEAD^{tree}'))

    def test_only_caller_switch(self):
        self.verify(True)

    def test_reject_program_change(self):
        Path('app').write_text('changed')
        self.verify(False)

    def test_reject_other_caller_change(self):
        self.path.write_text(self.path.read_text()+'another: change\n')
        self.verify(False)

    def test_reject_another_dispatch(self):
        self.run['head_sha']='0'*40
        self.verify(False)
