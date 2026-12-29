"""Plan, verify and publish Android packages without replacing an untested draft."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

from assets import android_packages, api, digest, digests, releases, repo, upload
from release import development_base
from project import ROOT, changed, git, output, read, require


def version(base, previous, different):
    require(re.fullmatch(r'\d+\.\d+\.\d+', base), 'CI-ANDROID-001: Invalid base')
    match = re.fullmatch(re.escape(base) + r'-dev\.(\d+)', previous)
    return base + '-dev.' + str(int(match[1]) + int(different) if match else 1)


def draft_state():
    drafts = [r for r in releases() if r['tag_name'] == 'dev']
    if not drafts:
        return None, {}
    require(len(drafts) == 1 and drafts[0]['draft'], 'CI-ANDROID-002: Unexpected dev release')
    draft = drafts[0]
    info = json.loads(draft['body'])
    require(info['source'] == draft['target_commitish'] and re.fullmatch('[a-f0-9]{40}', info['source'])
            and re.fullmatch(r'\d+\.\d+\.\d+-dev\.\d+', info['version']), 'CI-ANDROID-003: Invalid draft metadata')
    return draft, info


def names(p, ver):
    return android_packages(p, ver, os.getenv('INCLUDE_FOSS') == 'true')


def previous_assets(p, release, ver, optional=False):
    assets = {a['name']: a for a in release['assets'] if a['state'] == 'uploaded'}
    for idx, name in enumerate(android_packages(p, ver)):
        if idx and optional and name not in assets:
            continue
        if not idx and name not in assets and p['android'].get('flavors') and '-dev.' in ver:
            # First upgrade from the former ARM64-only draft.
            name = p['name'] + '-arm64-v8a-' + ver + '.apk'
        old = assets.get(name)
        require(old and re.fullmatch(r'sha256:[a-f0-9]{64}', old['digest'] or ''),
                'CI-ANDROID-013: Missing verified APK ' + name)
        yield ('-foss' if idx else ''), old


def download(p, release, ver, prefix, optional=False):
    for suffix, old in previous_assets(p, release, ver, optional):
        target = Path(prefix + suffix + '.apk')
        with target.open('xb') as f:
            sp.run(['gh','api',f"repos/{repo}/releases/assets/{int(old['id'])}",
                    '-H','Accept: application/octet-stream'], stdout=f, check=True)
        require(digest(target) == old['digest'], 'CI-ANDROID-006: Download mismatch')


def stable(p):
    prior = api('releases/latest')
    require(not prior['draft'] and not prior['prerelease'] and re.fullmatch(r'v\d+\.\d+\.\d+', prior['tag_name']),
            'CI-ANDROID-013: Invalid previous release')
    download(p, prior, prior['tag_name'][1:], 'previous' if os.environ['MODE']=='stable' else 'coexist')


def plan(p):
    require(p['profile'] == 'android' and os.environ['GITHUB_REF'] == 'refs/heads/dev', 'CI-ANDROID-004: Wrong target')
    sha = git('rev-parse', 'HEAD')
    if git('rev-parse','origin/dev') != sha:
        return
    if not changed('origin/main', sha) or not changed(git('merge-base','origin/main',sha),sha):
        return
    draft, info = draft_state()
    base = development_base()
    different = not draft or changed(info['source'],sha)
    ver = version(base, info.get('version',''), different)
    revision = git('-C',str(ROOT),'rev-parse','HEAD')
    previous = api(f"actions/runs/{int(info['run'])}") if draft and info['source']==sha else {}
    if (draft and info['source']==sha and info.get('shared')==revision
            and info['assets']==digests(draft) and set(info['assets'])==set(names(p, ver))
            and previous.get('head_sha')==sha and previous.get('conclusion')=='success'):
        return print('Already verified', ver)
    if draft:
        require(digests(draft)==info['assets'], 'CI-ANDROID-005: Previous APK mismatch')
        download(p, draft, info['version'], 'previous', optional=True)
    output(version=ver, revision=revision, previous=bool(draft), coexist=base!='0.0.0')


def publish(p):
    sha=os.environ['GITHUB_SHA']
    ver=os.environ['VERSION_NAME']
    draft,info=draft_state()
    if api('git/ref/heads/dev')['object']['sha']!=sha:
        return print('Superseded build')
    require(ver==version(development_base(),info.get('version',''),
                         not draft or changed(info['source'],sha)), 'CI-ANDROID-007: Draft moved')
    expected={name:digest(Path('dist',name)) for name in names(p,ver)}
    require(list(expected.values())==os.environ['TESTED'].split(','), 'CI-ANDROID-008: APK differs from tested file')
    body=json.dumps(dict(source=sha,shared=git('-C',str(ROOT),'rev-parse','HEAD'),assets=expected,
                         version=ver,run=os.environ['GITHUB_RUN_ID']))
    data=dict(tag_name='dev',draft=True,prerelease=False,name=p['name']+' '+ver,target_commitish=sha,body=body)
    if not draft:
        draft=api('releases','POST',data)
    upload(draft,expected)
    result=api(f"releases/{draft['id']}",'PATCH',data)
    require(result['draft'] and digests(result)==expected and result['target_commitish']==sha, 'CI-ANDROID-009: Unverified draft')


if __name__=='__main__':
    {'plan':plan,'publish':publish,'stable':stable}[sys.argv[1]](read())
