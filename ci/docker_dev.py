"""Publish one numbered development draft for a standalone Docker project."""
import json
import os
import re
import subprocess

from assets import api, draft_state, dist, repo, sha, upload
from project import output, require
from registry import manifests
from release import development_version


def verify_images(p, images):
    expected = {'ghcr.io/' + repo.lower() + ('' if key == 'default' else '-' + key)
                for key in p['docker']['variants']}
    require(isinstance(images, dict) and set(images) == expected, 'CI-IMAGE-001: Unexpected dev images')
    for image, refs in images.items():
        require(isinstance(refs, list) and len(refs) == 1 and
                re.fullmatch(re.escape(image) + '@sha256:[a-f0-9]{64}', refs[0]) and
                manifests(image, 'dev') == refs, 'CI-IMAGE-002: Development image changed')


def current(p, draft, revision, version):
    if not draft or draft['target_commitish'] != sha or draft['assets']:
        return False
    try:
        info = json.loads(draft['body'])
        if (info['source'], info['shared'], info['version']) != (sha, revision, version):
            return False
        run = api(f"actions/runs/{int(info['run'])}")
        if run['head_sha'] != sha or run['conclusion'] != 'success':
            return False
        verify_images(p, info['images'])
        return True
    except (ValueError, KeyError, TypeError, subprocess.CalledProcessError):
        return False


def prepare_image(p, revision):
    version = development_version()
    if current(p, draft_state(), revision, version):
        print('Verified development image and draft already exist')
        output(reused='true')
        return
    output(image='true', client='false', version=version)


def publish_image(p, revision):
    version = os.environ['DEV_VERSION']
    require(version == development_version(), 'CI-IMAGE-003: Development base changed')
    images = json.loads((dist/'images.json').read_text())
    verify_images(p, images)
    draft = draft_state()
    meta = dict(source=sha, shared=revision, version=version, images=images,
                assets={}, run=os.environ['GITHUB_RUN_ID'])
    data = dict(tag_name='dev', draft=True, prerelease=False, name=p['name']+' '+version,
                target_commitish=sha, body=json.dumps(meta, sort_keys=True))
    require(api('git/ref/heads/dev')['object']['sha'] == sha, 'CI-IMAGE-004: Superseded build')
    saved = api(f"releases/{draft['id']}", 'PATCH', data) if draft else api('releases', 'POST', data)
    require(all(saved[key] == value for key, value in data.items()), 'CI-IMAGE-005: Unexpected draft state')
    upload(saved, {})
