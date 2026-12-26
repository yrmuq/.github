import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import companion
import docker_dev
import project


class DockerDevelopment(unittest.TestCase):
    def setUp(self):
        self.p = project.yaml('tests/container/project.yml')
        del self.p['docker']['companion']
        self.sha = 'a'*40
        self.version = '0.5.1-dev.1'
        self.image = 'ghcr.io/test/demo'
        self.refs = [self.image+'@sha256:'+'1'*64]
        self.images = {self.image:self.refs}
        self.enterContext(patch.multiple(docker_dev, repo='Test/Demo', sha=self.sha))
        self.enterContext(patch.dict(os.environ, DEV_VERSION=self.version, GITHUB_RUN_ID='1'))
        self.enterContext(patch.object(docker_dev,'development_version',return_value=self.version))
        self.inspect = self.enterContext(patch.object(docker_dev,'manifests',return_value=self.refs))

    def test_idle(self):
        with patch.object(companion,'plan',return_value=[]), patch.object(docker_dev,'prepare_image') as prepare:
            companion.prepare(self.p,'revision')
            prepare.assert_not_called()

    def test_draft_and_retry(self):
        with patch.object(companion,'plan',return_value=['docker']), patch.object(docker_dev,'draft_state',return_value=None) as draft, \
                patch.object(docker_dev,'api') as api, patch.object(docker_dev,'upload') as upload, \
                patch.object(docker_dev,'output') as output, \
                patch.object(Path,'read_text',return_value=json.dumps(self.images)):
            companion.prepare(self.p,'revision')
            output.assert_called_once_with(image='true', client='false', version=self.version)
            api.side_effect = lambda path,*args: dict(object=dict(sha=self.sha)) if not args else args[-1]
            companion.publish(self.p, 'revision')
            saved = upload.call_args.args[0]
            self.assertTrue(saved['draft'])
            self.assertEqual(saved['tag_name'],'dev')
            self.assertIn(self.version,saved['name'])
            draft.return_value = dict(saved,assets=[],id=3)
            api.side_effect = None
            api.return_value = dict(head_sha=self.sha, conclusion='success')
            companion.prepare(self.p,'revision')
            output.assert_called_with(reused='true')
            for revision in ('new','revision'):
                self.inspect.return_value = []
                companion.prepare(self.p,revision)
                output.assert_called_with(image='true', client='false', version=self.version)
            self.inspect.return_value = self.refs
            api.return_value = dict(object=dict(sha='b'*40))
            with self.assertRaisesRegex(ValueError,'Superseded'):
                companion.publish(self.p,'revision')
            self.assertEqual(upload.call_count,1)

    def report(self, artifact='trivy-${{ matrix.variant }}-${{ matrix.arch }}', **matrix):
        job = {'uses': 'yrmuq/.github/.github/workflows/sarif.yml@main',
               'needs': 'images', 'with': {'artifact': artifact}}
        if matrix:
            job['strategy'] = {'matrix': matrix}
        return job

    def test_variant_reports(self):
        self.p['docker']['variants']['tpm'] = 'tpm/Dockerfile'
        jobs = dict(source=self.report('trivy-report'),
                    reports=self.report(variant=['default', 'tpm'], arch=['amd64', 'arm64']))
        project.check_image_reports(self.p, jobs)
        dev = project.docker_targets(self.p, development=True)
        self.assertEqual([(t['variant'], t['arch']) for t in dev],
                         [('default', 'amd64'), ('tpm', 'amd64')])
        for variants, arches in [(['default'], ['amd64', 'arm64']),
                                 (['default', 'tpm'], ['amd64']),
                                 (['default', 'tpm', 'other'], ['amd64', 'arm64']),
                                 (['default', 'default', 'tpm'], ['amd64', 'arm64'])]:
            with self.subTest(variants=variants, arches=arches), self.assertRaisesRegex(ValueError, 'CI-DOCKER-003'):
                project.check_image_reports(self.p, dict(reports=self.report(variant=variants, arch=arches)))

    def test_report_axes_and_explicit_pairs(self):
        rows = [dict(variant='default', arch=arch) for arch in ['amd64', 'arm64']]
        project.check_image_reports(self.p, dict(reports=self.report(include=rows)))
        with self.assertRaisesRegex(ValueError, 'CI-DOCKER-002'):
            project.check_image_reports(self.p, dict(reports=self.report(arch=['amd64', 'arm64'])))

    def test_separate_reports(self):
        jobs = {arch: self.report('trivy-default-' + arch) for arch in ['amd64', 'arm64']}
        project.check_image_reports(self.p, jobs)
        with self.assertRaisesRegex(ValueError, 'CI-DOCKER-003'):
            project.check_image_reports(self.p, dict(jobs, duplicate=jobs['arm64']))

    def test_generated_reports(self):
        reports = self.report(include='${{ fromJSON(needs.images.outputs.matrix) }}')
        jobs = dict(images={'uses': 'yrmuq/.github/.github/workflows/oci.yml@main'}, reports=reports)
        project.check_image_reports(self.p, jobs)
        reports['needs'] = 'other'
        with self.assertRaisesRegex(ValueError, 'CI-DOCKER-001'):
            project.check_image_reports(self.p, jobs)

    def test_schedule(self):
        dev = {'on':{'push':{'paths-ignore':project.IGNORED, 'branches':['dev']}}}
        release = {'on':{'schedule':[{'cron':'0 17 * * 5'}]}}
        for cron in ('0 9 * * 5','0 8 * * 5'):
            scan = {'on': {'schedule': [{'cron':cron}]},
                    'jobs': {'reports': self.report(variant=['default'], arch=['amd64', 'arm64'])}}
            with patch.object(project,'yaml',side_effect=[dev,release,scan]), \
                    patch.object(project,'output'):
                if cron.startswith('0 9'):
                    self.assertEqual(project.plan(self.p),['docker'])
                else:
                    with self.assertRaisesRegex(ValueError,'Scan schedule'):
                        project.plan(self.p)
