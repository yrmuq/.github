from pathlib import Path
import contextlib
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ci'))
import ubuntu

class Ubuntu(unittest.TestCase):
    def test_simulation(self):
        clean = '0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.'
        report = 'Inst libc6 [2.4] (2.5 Ubuntu:26.04 [amd64])\n'+clean.replace('0 upgraded','1 upgraded')
        self.assertEqual(ubuntu.upgrades(clean),[])
        self.assertEqual(ubuntu.upgrades(report),[('libc6','2.5')])
        for bad in ('',report.splitlines()[-1],clean.replace('0 to remove','1 to remove')):
            with self.assertRaisesRegex(ValueError,'CI-APT-001'):
                ubuntu.upgrades(bad)
        with patch.object(ubuntu,'run',side_effect=subprocess.CalledProcessError(100,'apt-get')), self.assertRaisesRegex(RuntimeError,'CI-APT-002'):
            ubuntu.probe('example')

    def test_exact_images(self):
        ref = 'ghcr.io/a/b@sha256:'+'1'*64
        image = ref.split('@')[0]
        row = dict(platform=dict(os='linux',architecture='amd64'),digest=ref.split('@')[1])
        config = dict(architecture='amd64',config=dict(Labels={
            'org.opencontainers.image.revision':'sha','org.opencontainers.image.version':'v1.0.0'}))
        with patch.object(ubuntu,'run',side_effect=[json.dumps(dict(manifests=[row])),json.dumps(config)]):
            self.assertEqual(ubuntu.target(image,[ref],'amd64','v1.0.0','sha'),(ref,''))
        for rows, refs in (([],[ref]),([row,row],[ref]),([row],[])):
            with patch.object(ubuntu,'run',return_value=json.dumps(dict(manifests=rows))), self.assertRaisesRegex(ValueError,'CI-APT-003'):
                ubuntu.target(image,refs,'amd64','v1.0.0','sha')

    def test_cache_selection_and_reuse(self):
        stage=dict(refresh_stage='packages')
        clean=dict(key='',refresh=False)
        update=dict(key='a'*64,refresh=True)
        for option in (None,update):
            self.assertEqual(ubuntu.build_options(stage,option),['--no-cache-filter','packages'])
        self.assertEqual(ubuntu.build_options(stage,clean),[])
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d):
            f=Path('key.txt')
            spec=dict(refresh_input=str(f))
            f.write_text('original')
            self.assertEqual(ubuntu.build_options(spec,clean),[])
            self.assertEqual(f.read_text(),'original')
            for decision in (update,dict(update,refresh=False)):
                f.write_text('original')
                self.assertEqual(ubuntu.build_options(spec,decision),['--label',ubuntu.LABEL+'='+update['key']])
                self.assertEqual(f.read_text(),update['key']+'\n')

    def test_coverage_and_manual_mode(self):
        p=dict(architectures=['x86_64','aarch64'],docker=dict(variants={'default':'Dockerfile','tpm':'tpm/Dockerfile'}))
        clean=dict(refresh=False,key='')
        update=dict(refresh=True,key='a'*64)
        def report(item):
            return dict(tag='v1.0.0',commit='sha',targets=dict(default=clean,tpm=item))
        reports=dict(amd64=report(clean),arm64=report(update))
        result=ubuntu.verified_plan(p,reports,'v1.0.0','sha',True)
        self.assertEqual([k for k,v in result.items() if v['refresh']],['tpm/arm64'])
        for data,sha,weekly in ((reports,'other',True),(reports,'sha',False),({'amd64':report(clean)},'sha',True)):
            with self.assertRaisesRegex(ValueError,'CI-APT-00[789]'):
                ubuntu.verified_plan(p,data,'v1.0.0',sha,weekly)
