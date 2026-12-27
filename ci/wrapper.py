"""Plan vendor-versioned Flatpaks and verify public release identity."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

from project import git, local, output, read, require, run

TAG = r'v[0-9]+(?:[.][0-9]+){3}'
SHA = r'[0-9a-f]{64}'


def plan():
    p = read()
    d = p['desktop']
    repo = os.environ['GITHUB_REPOSITORY']
    owner, name = repo.split('/')
    require(p['profile'] == 'flatpak-wrapper' and d['url'] == f'https://{owner}.github.io/{name}/',
            'CI-WRAP-003: Unexpected Pages origin')
    inputs = sp.check_output(['git', 'ls-files', '-s', '--', *p['inputs']])
    output(app=p['id'], title=p['name'], remote=d['remote'], url=d['url'],
           key=d['key'], key_sha=d['key_sha256'], manifest=d['manifest'],
           revision=git('-C', str(Path(__file__).resolve().parents[1]), 'rev-parse', 'HEAD'),
           wrapper=hashlib.sha256(inputs).hexdigest(),
           libraries=hashlib.sha256(local(d['libraries']).read_bytes()).hexdigest())


def asset(release, name):
    return next((a['digest'][7:] for a in release['assets'] if a['name'] == name and
                 a['state'] == 'uploaded' and a['size'] and
                 re.fullmatch('sha256:' + SHA, a.get('digest') or '')), None)


def marker(rpm, wrapper):
    require(all(re.fullmatch(SHA, value) for value in (rpm, wrapper)),
            'CI-WRAP-004: Invalid package or wrapper fingerprint')
    return f'<!-- max {rpm} {wrapper} -->'


def complete(release, files, note):
    if not release or note not in (release['body'] or ''):
        return False
    digests = [asset(release, name) for name in files]
    if not all(digests):
        return False
    sums = ''.join(f'{digest}  {name}\n' for name, digest in zip(files, digests))
    return asset(release, 'SHA256SUMS') == hashlib.sha256(sums.encode()).hexdigest()


def held(public, tag, release):
    for item in public:
        ids = re.findall(r'<!-- withdrawn ' + re.escape(tag) + r' (\d+) -->', item['body'] or '')
        if ids and (not release or release['id'] <= max(map(int, ids))):
            return True
    return False


def pages():
    data = run('gh', 'api', '--paginate', 'repos/{owner}/{repo}/releases?per_page=100',
               '--jq', 'tojson')
    return [json.loads(row) for row in data.splitlines()]


def latest():
    return json.loads(run('gh', 'api', 'repos/{owner}/{repo}/releases/latest'))


def select():
    env = os.environ
    files = [env['TITLE'] + '.flatpak', env['APP'] + '.flatpakref']
    releases = pages()
    public = [r for page in releases for r in page if not r['draft'] and not r['prerelease']]
    bad = env.get('WITHDRAW', '')
    tag = env['FALLBACK'] if bad else 'v' + env['VERSION']
    require(re.fullmatch(TAG, tag), 'CI-WRAP-005: Invalid vendor version')
    release = next((r for r in public if r['tag_name'] == tag), None)
    if bad:
        current = latest()
        require(re.fullmatch(SHA, bad) and asset(current, files[0]) == bad
                and release and current['id'] != release['id']
                and re.fullmatch(TAG, current['tag_name'])
                and asset(release, files[0]) and asset(release, files[0]) != bad
                and complete(release, files, ''),
                'CI-WRAP-006: Latest or fallback does not match the confirmed withdrawal')
        output(bad_id=current['id'], bad_tag=current['tag_name'], good_id=release['id'],
               good_digest=asset(release, files[0]), exists='false')
    else:
        note = marker(env['RPM_SHA'], env['WRAPPER'])
        if held(public, tag, release) and env['EVENT'] != 'workflow_dispatch':
            raise ValueError('CI-WRAP-007: Withdrawn version requires manual review')
        output(exists=str(env['EVENT'] == 'schedule' and complete(release, files, note)).lower())
    output(has_release=str(bool(public)).lower())


def withdraw():
    env = os.environ
    current = latest()
    name = env['TITLE'] + '.flatpak'
    good = json.loads(run('gh', 'api', 'repos/{owner}/{repo}/releases/' + env['GOOD_ID']))
    require(asset(good, name) == env['GOOD_DIGEST'] and good['tag_name'] == env['FALLBACK']
            and not good['draft'] and not good['prerelease']
            and complete(good, [name, env['APP'] + '.flatpakref'], ''),
            'CI-WRAP-008: Fallback changed during verification')
    hold = f"<!-- withdrawn {env['BAD_TAG']} {env['BAD_ID']} -->"
    if str(current['id']) == env['BAD_ID']:
        require(asset(current, name) == env['WITHDRAW'], 'CI-WRAP-009: Latest changed before withdrawal')
        run('gh', 'api', '-X', 'PATCH', 'repos/{owner}/{repo}/releases/' + env['GOOD_ID'],
            '-f', 'make_latest=true', '-f', 'body=' + (good['body'] or '') + '\n' + hold)
    restored = latest()
    require(str(restored['id']) == env['GOOD_ID'] and hold in restored['body']
            and asset(restored, name) == env['GOOD_DIGEST'], 'CI-WRAP-010: Latest was not restored')
    published = pages()
    for page in published:
        for r in page:
            if str(r['id']) == env['BAD_ID']:
                require(asset(r, name) == env['WITHDRAW'] and r['tag_name'] == env['BAD_TAG'],
                        'CI-WRAP-011: Refusing to remove a changed release')
                run('gh', 'api', '-X', 'DELETE', 'repos/{owner}/{repo}/releases/' + env['BAD_ID'])
    require(str(latest()['id']) == env['GOOD_ID'], 'CI-WRAP-010: Latest was not restored')


if __name__ == '__main__':
    {'plan': plan, 'select': select, 'withdraw': withdraw}[sys.argv[1]]()
