"""Local fixtures for published fallback rescans, without any GitHub calls."""
import base64
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'security'))
import recheck


SHA = 'a' * 40
REPO = 'owner/tool'
IMAGE = 'ghcr.io/' + REPO


class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(redirect_stdout(io.StringIO()))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.enterContext(patch.dict(os.environ, GITHUB_REPOSITORY=REPO, GITHUB_REF='refs/heads/main',
            GITHUB_EVENT_NAME='schedule', GITHUB_RUN_ID='88', GITHUB_RUN_ATTEMPT='1',
            GITHUB_STEP_SUMMARY=str(self.root/'summary'), GITHUB_OUTPUT=str(self.root/'output'),
            RUNNER_TEMP=str(self.root), RELEASE_ID='42', SOURCE_SHA=SHA, SCANNED_SHA=SHA, CACHE_HIT='true'))
        self.api = self.enterContext(patch.object(recheck, 'api'))
        self.download = self.enterContext(patch.object(recheck.subprocess, 'check_output'))
        self.output = self.enterContext(patch.object(recheck, 'output'))
        self.proof = self.root / 'proof'
        self.path = self.root / 'trivy-recheck.json'
        self.release = dict(id=42, tag_name='1.0.1', draft=False, prerelease=False,
                            target_commitish=SHA, published_at=self.iso(-6))
        self.tag = dict(type='commit', sha=SHA)
        self.api.side_effect = lambda endpoint: self.release if endpoint == 'releases/42' else dict(object=self.tag)
        self.publish([])
        self.report(self.proof / 'source')

    def iso(self, hours):
        return (self.now + timedelta(hours=hours)).isoformat()

    def publish(self, images):
        self.payload = dict(source=SHA, images=images, databases=[
            dict(name='trivy', UpdatedAt=self.iso(-18), NextUpdate=self.iso(-12))])
        self.release['body'] = self.marker()
        blob = json.dumps({IMAGE:images}).encode()
        self.download.return_value = blob
        self.release['assets'] = [dict(name='images.json', id=1, size=len(blob), state='uploaded',
                                        digest='sha256:' + hashlib.sha256(blob).hexdigest())] if images else []
        self.target = recheck.record(self.release, REPO)
        os.environ['FINGERPRINT'] = self.target['fingerprint']

    def marker(self):
        return '<!-- trivy-fallback:' + base64.b64encode(json.dumps(self.payload).encode()).decode() + ' -->'

    def report(self, folder, image=None, java=False):
        folder.mkdir(parents=True)
        (folder / 'source-sha').write_text(SHA)
        (folder / 'findings.json').write_text('[]')
        (folder / 'scanned-at').write_text(self.iso(-1))
        (folder / 'databases.json').write_text(json.dumps(['trivy', 'java'] if java else ['trivy']))
        meta = dict(Version=2, Digest='c'*64, Fallback=False, UpdatedAt=self.iso(-2), NextUpdate=self.iso(4))
        (folder / 'database.json').write_text(json.dumps(meta))
        if image:
            (folder / 'image-ref').write_text(image)
        if java:
            (folder / 'java-database.json').write_text(json.dumps(dict(meta, Version=1)))

    def test_plan_only_stable_markers_and_isolate_invalid(self):
        rows = [self.release, dict(self.release, draft=True), dict(self.release, prerelease=True),
                dict(self.release, body=None), dict(self.release, body=self.marker()*2)]
        with patch.object(recheck, 'releases', return_value=rows):
            recheck.main('plan')
        self.assertEqual(self.output.call_args.kwargs['invalid'], 1)
        self.assertEqual(json.loads(self.output.call_args.kwargs['releases']),
                         [dict(release=42, source=SHA, fingerprint=self.target['fingerprint'])])

    def test_source_only_and_cache(self):
        recheck.main('check')
        self.output.assert_called_with(pending='true', images='[]')
        recheck.main('confirm')
        self.assertFalse(recheck.pending(self.target, self.path, self.now + timedelta(days=30)))
        recheck.main('check')
        self.output.assert_called_with(pending='false', images='[]')
        self.download.assert_not_called()
        with patch.dict(os.environ, CACHE_HIT='false'):
            recheck.main('check')
            self.output.assert_called_with(pending='true', images='[]')

    def test_corrupt_or_untrusted_receipts_never_skip(self):
        recheck.main('confirm')
        receipt = json.loads(self.path.read_text())
        for changed in (dict(event='pull_request'), dict(ref='refs/heads/dev'), dict(reports=[]),
                        dict(target=dict(self.target, source='c'*40)), dict(attempt=0)):
            self.path.write_text(json.dumps(dict(receipt, **changed)))
            self.assertTrue(recheck.pending(self.target, self.path, self.now))
        self.path.write_text('{')
        self.assertTrue(recheck.pending(self.target, self.path, self.now))

    def test_all_platforms_required_and_asset_pinned(self):
        refs = [IMAGE+'@sha256:'+c*64 for c in 'bc']
        self.publish(refs)
        folder = self.proof / 'images'
        self.report(folder / 'one', refs[0])
        with self.assertRaisesRegex(ValueError, '053'):
            recheck.main('confirm')
        self.assertFalse(self.path.exists())
        self.report(folder / 'two', refs[1], java=True)
        with patch.object(recheck.subprocess, 'check_output', return_value=b'{}'):
            with self.assertRaisesRegex(ValueError, '052'):
                recheck.main('confirm')
        recheck.main('confirm')
        self.assertFalse(recheck.pending(self.target, self.path, self.now))

    def test_single_flattened_image_and_java_expiry(self):
        ref = IMAGE+'@sha256:'+'d'*64
        self.publish([ref])
        folder = self.proof / 'images'
        self.report(folder, ref, java=True)
        java = folder / 'java-database.json'
        original = json.loads(java.read_text())
        for changes in (dict(Fallback=True), dict(UpdatedAt=self.iso(-170)), dict(NextUpdate=self.iso(-1))):
            java.write_text(json.dumps(dict(original, **changes)))
            with self.assertRaisesRegex(ValueError, '054'):
                recheck.main('confirm')
            self.assertFalse(self.path.exists())
        java.write_text(json.dumps(original))
        recheck.main('confirm')
        self.assertTrue(self.path.is_file())

    def test_reject_wrong_source_tag_and_trigger(self):
        with patch.dict(os.environ, GITHUB_EVENT_NAME='pull_request'):
            with self.assertRaisesRegex(ValueError, '055'):
                recheck.main('confirm')
        self.tag['sha'] = 'b'*40
        with self.assertRaisesRegex(ValueError, '051'):
            recheck.main('check')
        self.tag['sha'] = SHA
        (self.proof / 'source' / 'source-sha').write_text('b'*40)
        with self.assertRaisesRegex(ValueError, '053'):
            recheck.main('confirm')
        self.assertFalse(self.path.exists())

    def test_reject_tags_or_foreign_image_refs(self):
        for ref in [IMAGE+':latest', 'ghcr.io/other/tool@sha256:'+'d'*64, IMAGE+'@sha256:abc']:
            self.payload['images'] = [ref]
            with self.assertRaisesRegex(ValueError, '052'):
                recheck.record(dict(self.release, body=self.marker()), REPO)
