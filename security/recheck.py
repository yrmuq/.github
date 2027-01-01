"""Read published Trivy fallback records and retain proof of fresh, exact rescans."""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
from assets import api, releases
from evidence import premerge_records, read_file, timestamp
from project import output, require


MARKER = 'CI-SCAN-050: Invalid Trivy release fallback marker'
RELEASE = 'CI-SCAN-051: Published fallback target changed'
IMAGES = 'CI-SCAN-052: Fallback images do not match the published image set'
MISSING = 'CI-SCAN-053: Incomplete fallback rescan evidence'
STALE = 'CI-SCAN-054: Fallback rescan needs fresh databases'
TRIGGER = 'CI-SCAN-055: Only main report runs can confirm a fallback rescan'


def record(release, repo):
    body = release.get('body') or ''
    if release['draft'] or release['prerelease'] or '<!-- trivy-fallback:' not in body:
        return None
    matches = re.findall(r'<!-- trivy-fallback:([A-Za-z0-9+/=]+) -->', body)
    require(len(matches) == body.count('<!-- trivy-fallback:') == 1, MARKER)
    try:
        data = json.loads(base64.b64decode(matches[0], validate=True))
    except ValueError as error:
        raise ValueError(MARKER) from error
    require(isinstance(data, dict) and set(data) == {'source', 'images', 'databases'}
            and premerge_records(data['databases']), MARKER)
    source, images = data['source'], data['images']
    require(isinstance(source, str) and re.fullmatch('[a-f0-9]{40}', source)
            and source == release['target_commitish']
            and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*', release['tag_name'])
            and type(release['id']) is int and release['id'] > 0, RELEASE)
    image = re.escape('ghcr.io/' + repo.lower()) + r'(?:-[a-z0-9._-]+)?@sha256:[0-9a-f]{64}'
    require(isinstance(images, list) and all(isinstance(ref, str) and re.fullmatch(image, ref) for ref in images)
            and len(set(images)) == len(images), IMAGES)
    assets = [asset for asset in release['assets'] if asset['name'] == 'images.json']
    require(len(assets) == int(bool(images)), IMAGES)
    identity = dict(release=release['id'], source=source, repository=repo, tag=release['tag_name'],
                    published=release['published_at'], images=sorted(images), databases=data['databases'],
                    asset=assets[0]['digest'] if assets else None)
    fingerprint = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    return dict(identity, fingerprint=fingerprint)


def verify_images(target, blob):
    require('sha256:' + hashlib.sha256(blob).hexdigest() == target['asset'], IMAGES)
    groups = json.loads(blob)
    require(isinstance(groups, dict) and all(isinstance(refs, list) and refs and
            all(isinstance(ref, str) and ref.startswith(image + '@') for ref in refs)
            for image, refs in groups.items()), IMAGES)
    require(sorted(ref for refs in groups.values() for ref in refs) == target['images'], IMAGES)


def live_target():
    release = api('releases/' + str(int(os.environ['RELEASE_ID'])))
    target = record(release, os.environ['GITHUB_REPOSITORY'])
    require(target and target['fingerprint'] == os.environ['FINGERPRINT']
            and target['source'] == os.environ['SOURCE_SHA'], RELEASE)
    tag = api('git/ref/tags/' + target['tag'])['object']
    require(tag['type'] == 'commit' and tag['sha'] == target['source'], RELEASE)
    if target['images']:
        asset = next(a for a in release['assets'] if a['name'] == 'images.json')
        require(asset['state'] == 'uploaded' and 0 < asset['size'] < 1024 * 1024, IMAGES)
        endpoint = f"repos/{target['repository']}/releases/assets/{int(asset['id'])}"
        blob = subprocess.check_output(['gh', 'api', endpoint, '-H', 'Accept: application/octet-stream'])
        verify_images(target, blob)
    return target


def report(folder, source):
    require(read_file(folder / 'source-sha', False) == source, MISSING)
    require(isinstance(read_file(folder / 'findings.json'), list), MISSING)
    subject = 'source' if folder.name == 'source' else read_file(folder / 'image-ref', False)
    inventory = read_file(folder / 'databases.json')
    require(inventory in (['trivy'], ['trivy', 'java']), MISSING)
    databases = {'trivy': read_file(folder / 'database.json')}
    java = folder / 'java-database.json'
    if 'java' in inventory or java.exists() or java.is_symlink():
        databases['java'] = read_file(java)
    return dict(subject=subject, scanned=read_file(folder / 'scanned-at', False), databases=databases)


def verify(target, receipt, now, new=False):
    require(receipt['target'] == target and receipt['ref'] == 'refs/heads/main'
            and receipt['event'] in ('schedule', 'workflow_dispatch')
            and int(receipt['run']) > 0 and int(receipt['attempt']) > 0, MISSING)
    reports = receipt['reports']
    require(sorted(r['subject'] for r in reports) == sorted(['source', *target['images']]), MISSING)
    for entry in reports:
        scanned = timestamp(entry['scanned'], STALE)
        require(timestamp(target['published'], RELEASE) <= scanned <= now
                and (not new or now - scanned <= timedelta(hours=24)), STALE)
        databases = entry['databases']
        require(isinstance(databases, dict) and set(databases) in ({'trivy'}, {'trivy', 'java'}), MISSING)
        for name, meta in databases.items():
            require(isinstance(meta, dict) and meta.get('Version') == (2 if name == 'trivy' else 1)
                    and re.fullmatch('[a-f0-9]{64}', str(meta.get('Digest'))), MISSING)
            updated = timestamp(meta['UpdatedAt'], STALE)
            require(meta.get('Fallback') is False and updated <= scanned < timestamp(meta['NextUpdate'], STALE)
                    and scanned - updated <= timedelta(hours=168), STALE)


def pending(target, path, now):
    if not path.exists():
        return True
    try:
        verify(target, read_file(path), now)
        return False
    except (ValueError, KeyError, TypeError, OverflowError, OSError):
        print('::warning::Ignoring incomplete fallback rescan evidence')
        return True


def main(command):
    env = os.environ
    require(env['GITHUB_REF'] == 'refs/heads/main' and env['GITHUB_EVENT_NAME'] in ('schedule', 'workflow_dispatch'), TRIGGER)
    if command == 'plan':
        plans, invalid = [], 0
        for release in releases():
            try:
                target = record(release, env['GITHUB_REPOSITORY'])
            except (ValueError, KeyError, TypeError):
                print(f"::error::{MARKER} for release {release['id']}")
                invalid += 1
                continue
            if target:
                plans.append({k: target[k] for k in ('release', 'source', 'fingerprint')})
        output(releases=json.dumps(plans, separators=(',', ':')), invalid=invalid)
        return
    target = live_target()
    path = Path(env['RUNNER_TEMP']) / 'trivy-recheck.json'
    now = datetime.now(timezone.utc)
    if command == 'check':
        needed = env.get('CACHE_HIT') != 'true' or pending(target, path, now)
        output(pending=str(needed).lower(), images=json.dumps(target['images']))
        return
    require(command == 'confirm' and env['SCANNED_SHA'] == target['source'], MISSING)
    root = Path(env['RUNNER_TEMP']) / 'proof'
    reports = [report(root / 'source', target['source'])]
    if target['images']:
        images = root / 'images'
        # A single matching artifact may be extracted directly into the destination.
        folders = [images] if (images / 'image-ref').exists() else images.iterdir()
        reports.extend(report(folder, target['source']) for folder in folders)
    receipt = dict(target=target, ref=env['GITHUB_REF'], event=env['GITHUB_EVENT_NAME'],
                   run=env['GITHUB_RUN_ID'], attempt=env['GITHUB_RUN_ATTEMPT'], reports=reports)
    verify(target, receipt, now, new=True)
    with path.open('x') as file:
        json.dump(receipt, file)
    with open(env['GITHUB_STEP_SUMMARY'], 'a') as file:
        print(f"Fresh Trivy recheck completed for {target['tag']} at {target['source']}.", file=file)
        for ref in target['images']:
            print(f'- {ref}', file=file)


if __name__ == '__main__':
    main(sys.argv[1])
