"""Synthetic Trivy reports and local release records. No registry calls."""
import base64
import contextlib
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
from evidence import Evidence
import release


COMMIT = 'c' * 40
REPO = 'owner/program'


def iso(moment):
    return moment.isoformat().replace('+00:00', 'Z')


def decode(marker):
    prefix = '<!-- trivy-fallback:'
    assert marker.startswith(prefix) and marker.endswith(' -->')
    return json.loads(base64.b64decode(marker[len(prefix):-4], validate=True))


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(contextlib.ExitStack())
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.folder = self.root / 'trivy-report'
        stack.enter_context(patch.dict(os.environ, TRIVY_EVIDENCE_DIR=str(self.root), RUNNER_TEMP=str(self.root),
                                       GITHUB_STEP_SUMMARY=str(self.root / 'summary'), RID='42'))
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.report(self.folder)

    def report(self, folder, arch=None):
        folder.mkdir()
        (folder / 'source-sha').write_text(COMMIT + '\n')
        (folder / 'scanned-at').write_text(iso(self.now - timedelta(minutes=5)))
        raw = dict(SchemaVersion=2, Results=[dict(Packages=[{'Name':'fixture'}])])
        if arch:
            raw['Metadata'] = dict(ImageConfig=dict(architecture=arch))
        (folder / 'trivy.json').write_text(json.dumps(raw))
        self.database(folder)

    def database(self, folder, hours=2, java=False, **kwargs):
        path = folder / ('java-database.json' if java else 'database.json')
        db = dict(UpdatedAt=iso(self.now - timedelta(hours=hours)), NextUpdate=iso(self.now + timedelta(hours=2)))
        db.update(kwargs)
        path.write_text(json.dumps(db))
        return db

    def app(self, previous=None):
        return Evidence({'profile':'android'}, COMMIT, REPO, previous)

    def test_single_download_layout_and_legacy_workflow(self):
        self.assertEqual(self.app().check(self.now), '')
        with patch.dict(os.environ, TRIVY_EVIDENCE_DIR=str(self.folder)):
            self.assertEqual(self.app().check(self.now), '')
        del os.environ['TRIVY_EVIDENCE_DIR']
        self.assertEqual(self.app().check(self.now), '')
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
            self.app([])

    def test_only_the_actual_scanned_database_age_counts_and_is_rechecked(self):
        db = self.database(self.folder, hours=168, NextUpdate=iso(self.now), DownloadedAt=iso(self.now))
        gate = self.app()
        marker = decode(gate.check(self.now))
        self.assertEqual(marker['databases'], [dict(name='trivy', UpdatedAt=db['UpdatedAt'], NextUpdate=db['NextUpdate'])])
        self.assertIn('168.00 hours', (self.root / 'summary').read_text())
        self.database(self.folder)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-043'):
            gate.check(self.now + timedelta(microseconds=1))
        self.database(self.folder, hours=169)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-043'):
            self.app().check(self.now)

    def test_source_scan_and_timestamp_validation(self):
        for value in ('', 'x', '2025-02-29T00:00:00Z', '2025-01-02T03:04:05',
                      iso(self.now), iso(self.now + timedelta(hours=12))):
            self.database(self.folder, UpdatedAt=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'CI-SCAN-042'):
                self.app().check(self.now)
        self.database(self.folder, NextUpdate=iso(self.now - timedelta(hours=2)))
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-042'):
            self.app()
        self.database(self.folder, hours=30)
        for delta in (timedelta(hours=-25), timedelta(minutes=1)):
            (self.folder / 'scanned-at').write_text(iso(self.now + delta))
            with self.assertRaisesRegex(ValueError, 'CI-SCAN-041'):
                self.app().check(self.now)
        (self.folder / 'source-sha').write_text('a' * 40)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-041'):
            self.app()

    def test_missing_linked_incomplete_and_corrupt_files_are_blocking(self):
        for name in ('trivy.json', 'database.json', 'source-sha', 'scanned-at'):
            path = self.folder / name
            backup = path.with_name('original')
            path.rename(backup)
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
                self.app()
            path.symlink_to(backup)
            with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
                self.app()
            path.unlink()
            backup.rename(path)
        for content in ('{', '{}'):
            (self.folder / 'trivy.json').write_text(content)
            with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
                self.app()

    def test_java_fallback_and_premerge_survive_the_final_gate(self):
        prior = dict(name='trivy', UpdatedAt=iso(self.now - timedelta(days=1)), NextUpdate=iso(self.now))
        self.database(self.folder, java=True, Fallback=True)
        marker = self.app([prior, prior]).check(self.now)
        data = decode(marker)
        self.assertEqual(data['source'], COMMIT)
        self.assertEqual(data['images'], [])
        self.assertEqual([row['name'] for row in data['databases']], ['trivy', 'java'])
        self.database(self.folder, hours=169, java=True)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-043'):
            self.app().check(self.now)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-045'):
            self.app([dict(prior, name='other')])

    def test_each_database_requested_by_the_scanner_must_have_trusted_evidence(self):
        (self.folder / 'databases.json').write_text(json.dumps(['trivy','java']))
        proof = dict(Source='ghcr.io/aquasecurity', Digest='b' * 64)
        self.database(self.folder, Version=2, **proof)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
            self.app()
        self.database(self.folder, java=True, Version=1, **proof)
        self.assertEqual(self.app().check(self.now), '')
        self.database(self.folder, java=True, Version=1, Source='unknown', Digest='a' * 64)
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
            self.app()

    def test_premerge_record_and_publication_note(self):
        db = dict(name='trivy', UpdatedAt=iso(self.now - timedelta(days=1)), NextUpdate=iso(self.now))
        def premerge(*args, env):
            Path(env['TRIVY_PREMERGE_RECORD']).write_text(json.dumps([db]))
        with patch.object(release, 'run', side_effect=premerge):
            records = release.check_premerge({'ecosystem':'npm'}, merge='a' * 40)
        self.assertEqual(records, [db])
        state = dict(id=42, mode='minor', tag='v1.2.0', assets={}, commit=COMMIT, premerge_fallback=records)
        live = {'id':42, 'assets':[], 'draft':True}
        def api(path, method='GET', data=None):
            if path.startswith('git/ref/'):
                return dict(object=dict(sha=COMMIT))
            if method == 'PATCH':
                live.update(data)
            return live
        with patch.object(release, 'record', return_value=state), patch.object(release, 'api', side_effect=api), \
                patch.object(release, 'complete') as complete:
            release.publish({'profile':'android'})
            complete.assert_called_once()
        self.assertEqual(decode(live['body'].splitlines()[-1])['databases'], [db])

    def test_all_scanned_variants_and_architectures_are_bound_to_the_published_digests(self):
        project = dict(profile='docker', architectures=['x86_64','aarch64'],
                       docker=dict(variants={'default':'Dockerfile', 'extra':'Dockerfile.extra'}))
        images = {}
        for variant in project['docker']['variants']:
            image = 'ghcr.io/' + REPO + ('' if variant == 'default' else '-extra')
            images[image] = []
            for arch in ('amd64','arm64'):
                folder = self.root / f'trivy-{variant}-{arch}'
                self.report(folder, arch)
                value = ('1' if variant == 'default' else '2') + ('a' if arch == 'amd64' else 'b') * 63
                digest = 'sha256:' + value
                images[image].append(image + '@' + digest)
                meta = dict(variant=variant, arch=arch, commit=COMMIT, digest=digest, archive='sha256:' + '5' * 64)
                (folder / 'metadata.json').write_text(json.dumps(meta))
        self.database(folder, NextUpdate=iso(self.now - timedelta(hours=1)))
        gate = Evidence(project, COMMIT, REPO)
        gate.archive(variant, arch, meta)
        gate.targets(images)
        data = decode(gate.check(self.now))
        self.assertEqual(data['images'], sorted(sum(images.values(), [])))
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-044'):
            gate.archive(variant, arch, dict(meta, archive='sha256:' + '6' * 64))
        images[image].pop()
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-044'):
            gate.targets(images)
        (folder / 'metadata.json').write_text(json.dumps(dict(meta, arch='amd64')))
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-044'):
            Evidence(project, COMMIT, REPO)
        (folder / 'metadata.json').unlink()
        with self.assertRaisesRegex(ValueError, 'CI-SCAN-040'):
            Evidence(project, COMMIT, REPO)
