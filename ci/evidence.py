"""Recheck the exact Trivy reports and image identities immediately before publication."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re

from project import docker_targets, require


MISSING = 'CI-SCAN-040: Missing or invalid Trivy evidence'
STALE = 'CI-SCAN-041: Trivy report is stale or covers another source'
INVALID = 'CI-SCAN-042: Invalid Trivy database timestamps'
EXPIRED = 'CI-SCAN-043: Trivy database older than 168 hours. Rescan before publishing.'
MISMATCH = 'CI-SCAN-044: Scanned image evidence differs from the release'
PREMERGE = 'CI-SCAN-045: Invalid pre-merge fallback record'


def read_file(path, structured=True):
    require(path.is_file() and path.stat().st_nlink == 1 and path.resolve() == path.absolute(), MISSING)
    try:
        text = path.read_text(encoding='utf-8')
        return json.loads(text) if structured else text.strip()
    except (OSError, ValueError) as error:
        raise ValueError(MISSING) from error


def timestamp(value, reason):
    require(isinstance(value, str) and re.fullmatch(
        r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|\+00:00)', value), reason)
    try:
        return datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as error:
        raise ValueError(reason) from error


def premerge_records(rows):
    require(isinstance(rows, list), PREMERGE)
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'name', 'UpdatedAt', 'NextUpdate'}
                and row['name'] in ('trivy', 'java')
                and timestamp(row['UpdatedAt'], PREMERGE) < timestamp(row['NextUpdate'], PREMERGE), PREMERGE)
    return rows


class Evidence:
    def __init__(self, project, commit, repo, premerge=None):
        self.enabled = 'TRIVY_EVIDENCE_DIR' in os.environ
        self.commit = commit
        self.reports = []
        self.archives = {}
        self.images = {}
        self.warned = set()
        self.premerge = premerge_records([] if premerge is None else premerge)
        if not self.enabled:
            require(premerge is None, MISSING)
            return
        require(os.environ['TRIVY_EVIDENCE_DIR'], MISSING)
        root = Path(os.environ['TRIVY_EVIDENCE_DIR'])
        docker = project['profile'] == 'docker'
        # A single artifact can be flattened by download-artifact.
        source = root / 'trivy-report'
        self.read(source if docker or source.exists() else root)
        if not docker:
            return
        for row in docker_targets(project):
            variant, arch = row['variant'], row['arch']
            folder = root / f'trivy-{variant}-{arch}'
            self.read(folder, arch)
            meta = read_file(folder / 'metadata.json')
            require(isinstance(meta, dict) and meta.get('commit') == commit
                    and meta.get('variant') == variant and meta.get('arch') == arch
                    and all(re.fullmatch('sha256:[0-9a-f]{64}', str(meta.get(key)))
                            for key in ('digest', 'archive')), MISMATCH)
            self.archives[variant, arch] = meta
            image = 'ghcr.io/' + repo.lower() + ('' if variant == 'default' else '-' + variant)
            refs = self.images.setdefault(image, [])
            ref = image + '@' + meta['digest']
            require(ref not in refs, MISMATCH)
            refs.append(ref)

    def read(self, folder, arch=None):
        require(re.fullmatch('[a-f0-9]{40}', self.commit)
                and read_file(folder / 'source-sha', False) == self.commit, STALE)
        scanned = timestamp(read_file(folder / 'scanned-at', False), STALE)
        raw = read_file(folder / 'trivy.json')
        require(isinstance(raw, dict) and raw.get('SchemaVersion') == 2
                and isinstance(raw.get('Results', []), list), MISSING)
        if arch:
            metadata = raw.get('Metadata')
            config = metadata.get('ImageConfig') if isinstance(metadata, dict) else None
            require(isinstance(config, dict) and config.get('architecture') == arch
                    and any(isinstance(result, dict) and result.get('Packages')
                            for result in raw.get('Results', [])), MISMATCH)
        manifest = folder / 'databases.json'
        required = None
        if manifest.exists() or manifest.is_symlink():
            required = read_file(manifest)
            require(required in (['trivy'], ['trivy', 'java']), MISSING)
        for name, filename in [('trivy', 'database.json'), ('java', 'java-database.json')]:
            path = folder / filename
            if name == 'java' and name not in (required or []) and not path.exists() and not path.is_symlink():
                continue
            meta = read_file(path)
            require(isinstance(meta, dict) and isinstance(meta.get('Fallback', False), bool), MISSING)
            if required is not None:
                require(name in required and meta.get('Version') == (2 if name == 'trivy' else 1)
                        and meta.get('Source') in ('mirror.gcr.io/aquasec', 'ghcr.io/aquasecurity', 'public.ecr.aws/aquasecurity')
                        and re.fullmatch('[a-f0-9]{64}', str(meta.get('Digest'))), MISSING)
            updated = timestamp(meta.get('UpdatedAt'), INVALID)
            expires = timestamp(meta.get('NextUpdate'), INVALID)
            require(updated <= scanned and updated < expires, INVALID)
            if required is not None:
                require(expires > scanned or meta.get('Fallback') is True, MISSING)
            info = dict(name=name, UpdatedAt=meta['UpdatedAt'], NextUpdate=meta['NextUpdate'])
            self.reports.append((scanned, updated, expires, meta.get('Fallback'), info))

    def archive(self, variant, arch, metadata):
        if self.enabled:
            require(self.archives.get((variant, arch)) == metadata, MISMATCH)

    def targets(self, images):
        if self.enabled:
            require(isinstance(images, dict) and images.keys() == self.images.keys() and
                    all(isinstance(images[key], list) and sorted(images[key]) == sorted(refs)
                        for key, refs in self.images.items()), MISMATCH)

    def check(self, now=None):
        now = now or datetime.now(timezone.utc)
        affected = list(self.premerge)
        for scanned, updated, expires, fallback, info in self.reports:
            require(scanned <= now <= scanned + timedelta(hours=24), STALE)
            require(now - updated <= timedelta(hours=168), EXPIRED)
            if fallback or expires <= now:
                affected.append(info)
        if not affected:
            return ''
        databases = []
        for info in affected:
            if info in databases:
                continue
            databases.append(info)
            updated = timestamp(info['UpdatedAt'], PREMERGE)
            require(updated <= now, PREMERGE)
            key = tuple(sorted(info.items()))
            if key not in self.warned:
                self.warned.add(key)
                hours = (now - updated).total_seconds() / 3600
                message = (f"Trivy fallback for {info['name']} updated {info['UpdatedAt']} "
                           f"({hours:.2f} hours old). Newer advisories may be missing. A fresh scan is pending.")
                print('::warning::' + message)
                if os.getenv('GITHUB_STEP_SUMMARY'):
                    with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
                        print('- ' + message, file=stream)
        images = sorted(ref for refs in self.images.values() for ref in refs)
        record = dict(source=self.commit, images=images, databases=databases)
        payload = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
        return '<!-- trivy-fallback:' + base64.b64encode(payload).decode('ascii') + ' -->'
