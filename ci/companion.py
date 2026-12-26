"""A Docker distribution may carry one independently built client."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from assets import api, digest, digests, dist, draft_state, sha, upload
from project import ROOT, git, output, plan, read, require
from registry import manifests
from release import development_version


def filename(spec, version):
    return f"{spec['name']}-{version}.{spec['format']}"


def reusable(draft, spec, revision, version):
    if not draft or not draft['draft']:
        return {}
    try:
        info = json.loads(draft['body'])
        source = info['source']
        run = api(f"actions/runs/{int(info['run'])}")
        if (info.get('version') != version or run['head_sha'] != source or source != sha
                or source != draft['target_commitish'] or info['shared'] != revision or
                not re.fullmatch('[a-f0-9]{40}', source) or
                run['conclusion'] != 'success'):
            return {}
        result = {}
        name = filename(spec, version)
        if info['client'] == sha and digests(draft) == info['assets'] and set(info['assets']) == {name}:
            result['client'] = info['client']
            result['assets'] = info['assets']
        if info['image'] == sha and info['images'] and all(
                manifests(image,'dev') == sorted(refs) for image,refs in info['images'].items()):
            result['image'] = info['image']
            result['images'] = info['images']
        return result
    except (ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return {}


def prepare(p, revision):
    if not plan(p):
        return
    if 'companion' not in p['docker']:
        from docker_dev import prepare_image
        return prepare_image(p, revision)
    version = development_version()
    output(version=version)
    spec = p['docker']['companion']
    prev = reusable(draft_state(), spec, revision, version)
    if 'image' in prev and 'client' in prev:
        return output(reused='true')
    output(image=str('image' not in prev).lower(), client=str('client' not in prev).lower())


def publish(p, revision):
    if 'companion' not in p['docker']:
        from docker_dev import publish_image
        return publish_image(p, revision)
    spec = p['docker']['companion']
    draft = draft_state()
    version = os.environ['DEV_VERSION']
    require(version == development_version(), 'CI-COMPANION-001: Development base changed')
    name = filename(spec,version)
    fresh_image = os.environ['IMAGE_BUILT'] == 'true'
    fresh_client = os.environ['CLIENT_BUILT'] == 'true'
    meta = {} if fresh_image and fresh_client else reusable(draft, spec, revision, version)
    if fresh_image:
        meta.update(image=sha, images=json.loads((dist/'images.json').read_text()))
    if fresh_client:
        meta.update(client=sha, assets={name:digest(dist/name)})
    require(set(meta) == {'image','images','client','assets'}, 'CI-COMPANION-002: Missing verified component')
    require(set(meta['assets']) == {name}, 'CI-COMPANION-003: Unexpected companion')
    for key in ('image','client'):
        require(re.fullmatch('[a-f0-9]{40}',meta[key]), 'CI-COMPANION-004: Invalid component revision')
        git('merge-base','--is-ancestor',meta[key],sha)
    for image, refs in meta['images'].items():
        require(manifests(image,'dev') == sorted(refs), 'CI-COMPANION-005: Dev image changed')
    require(api('git/ref/heads/dev')['object']['sha'] == sha,'CI-COMPANION-006: Superseded build')
    meta.update(source=sha,shared=revision,version=version,run=os.environ['GITHUB_RUN_ID'])
    data = dict(tag_name='dev',draft=True,prerelease=False,name=p['name']+' '+version,
                target_commitish=sha,body=json.dumps(meta,sort_keys=True))
    current = api(f"releases/{draft['id']}",'PATCH',data) if draft else api('releases','POST',data)
    upload(current,meta['assets'])


if __name__ == '__main__':
    revision = git('-C',str(ROOT),'rev-parse','HEAD')
    {'prepare':prepare,'publish':publish}[sys.argv[1]](read(),revision)
