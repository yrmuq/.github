"""Plan one universal Android package and preserve the last verified download."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

from assets import api, digest, digests, releases, repo, upload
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
    name = p['name']+'-'+ver+'.apk'
    previous = api(f"actions/runs/{int(info['run'])}") if draft and info['source']==sha else {}
    if (draft and info['source']==sha and info.get('shared')==revision
            and info['assets']==digests(draft) and list(info['assets'])==[name]
            and previous.get('head_sha')==sha and previous.get('conclusion')=='success'):
        return print('Already verified',name)
    if draft:
        old = next(a for a in draft['assets'] if a['name']==p['name']+'-'+info['version']+'.apk')
        require(old['digest']==info['assets'][old['name']], 'CI-ANDROID-005: Previous APK mismatch')
        with open('previous.apk','wb') as f:
            sp.run(['gh','api',f"repos/{repo}/releases/assets/{old['id']}",'-H','Accept: application/octet-stream'],stdout=f,check=True)
        require(digest(Path('previous.apk'))==old['digest'], 'CI-ANDROID-006: Download mismatch')
    output(version=ver, revision=revision, previous=bool(draft))


def publish(p):
    sha=os.environ['GITHUB_SHA']
    ver=os.environ['VERSION_NAME']
    draft,info=draft_state()
    if api('git/ref/heads/dev')['object']['sha']!=sha:
        return print('Superseded build')
    require(ver==version(development_base(),info.get('version',''),
                         not draft or changed(info['source'],sha)), 'CI-ANDROID-007: Draft moved')
    name=p['name']+'-'+ver+'.apk'
    expected={name:digest(Path('dist',name))}
    require(expected[name]==os.environ['TESTED'], 'CI-ANDROID-008: APK differs from tested file')
    body=json.dumps(dict(source=sha,shared=git('-C',str(ROOT),'rev-parse','HEAD'),assets=expected,
                         version=ver,run=os.environ['GITHUB_RUN_ID']))
    data=dict(tag_name='dev',draft=True,prerelease=False,name=p['name']+' '+ver,target_commitish=sha,body=body)
    if not draft:
        draft=api('releases','POST',data)
    upload(draft,expected)
    result=api(f"releases/{draft['id']}",'PATCH',data)
    require(result['draft'] and digests(result)==expected and result['target_commitish']==sha, 'CI-ANDROID-009: Unverified draft')


if __name__=='__main__':
    {'plan':plan,'publish':publish}[sys.argv[1]](read())
