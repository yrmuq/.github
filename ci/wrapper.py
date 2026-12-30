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
           key=d.get('key', ''), history_key=d.get('history_key', ''), key_sha=d['key_sha256'], manifest=d['manifest'],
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


def withdrawn(tag, release):
    prefix = 'refs/tags/withdrawn/' + tag + '/'
    records = run('gh', 'api', '--paginate', 'repos/{owner}/{repo}/git/matching-refs/' + prefix[5:],
                  '--jq', '.[].ref').splitlines()
    for ref in records:
        require(ref.startswith(prefix) and ref[len(prefix):].isdigit(), 'CI-WRAP-013: Invalid withdrawal record')
        if not release or release['id'] <= int(ref[len(prefix):]):
            return True
    return False


def record_withdrawal(tag, release_id):
    ref = f'refs/tags/withdrawn/{tag}/{release_id}'
    if not withdrawn(tag, {'id': int(release_id)}):
        run('gh', 'api', 'repos/{owner}/{repo}/git/refs', '-f', 'ref=' + ref,
            '-f', 'sha=' + os.environ['GITHUB_SHA'])


def check_version(tag, current):
    def parts(value):
        require(re.fullmatch(TAG, value), 'CI-WRAP-005: Invalid vendor version')
        return tuple(map(int, value[1:].split('.')))
    require(parts(tag) >= parts(current['tag_name']), 'CI-WRAP-014: Refusing an automatic downgrade')


def deployed(release):
    match = re.search(r'<!-- flatpak (' + SHA + r') -->', release.get('body') or '')
    if not match:
        return False
    url = os.environ['URL'] + 'refs/heads/app/' + os.environ['APP'] + '/x86_64/master'
    return run('curl', '--max-time', '30', '--retry', '2', '-fsSL', url) == match[1]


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
        matches = [r for r in public if asset(r, files[0]) == bad]
        require(re.fullmatch(SHA, bad) and len(matches) == 1 and release
                and matches[0]['id'] != release['id'] and re.fullmatch(TAG, matches[0]['tag_name'])
                and complete(release, files, ''),
                'CI-WRAP-006: Latest or fallback does not match the confirmed withdrawal')
        broken = matches[0]
        hold = f"<!-- withdrawn {broken['tag_name']} {broken['id']} -->"
        require(current['id'] == broken['id'] or
                (current['id'] == release['id'] and hold in (current['body'] or '')),
                'CI-WRAP-009: Latest changed before withdrawal')
        output(bad_id=broken['id'], bad_tag=broken['tag_name'], good_id=release['id'],
               good_digest=asset(release, files[0]), exists='false')
    else:
        note = marker(env['RPM_SHA'], env['WRAPPER'])
        if env['EVENT'] != 'workflow_dispatch' and (held(public, tag, release) or withdrawn(tag, release)):
            raise ValueError('CI-WRAP-007: Withdrawn version requires manual review')
        current = latest() if public else None
        if current:
            check_version(tag, current)
        skip = (env['EVENT'] == 'schedule' and complete(release, files, note)
                and current['id'] == release['id'] and deployed(release))
        output(exists=str(skip).lower())
    output(has_release=str(bool(public)).lower())


def before_deploy():
    env = os.environ
    current = latest() if any(not r['draft'] and not r['prerelease'] for page in pages() for r in page) else None
    if env.get('WITHDRAW'):
        hold = f"<!-- withdrawn {env['BAD_TAG']} {env['BAD_ID']} -->"
        require(current and ((str(current['id']) == env['BAD_ID']
                and asset(current, env['TITLE'] + '.flatpak') == env['WITHDRAW'])
                or (str(current['id']) == env['GOOD_ID'] and hold in (current['body'] or '')
                    and asset(current, env['TITLE'] + '.flatpak') == env['GOOD_DIGEST'])),
                'CI-WRAP-009: Latest changed before withdrawal')
    elif current:
        check_version(env['TAG'], current)
        if env.get('REPLACE') and env['TAG'] == current['tag_name']:
            require(env['GITHUB_EVENT_NAME'] == 'workflow_dispatch' and
                    str(current['id']) == env['REPLACE'], 'CI-WRAP-015: Replacement identity changed')


def replace():
    env = os.environ
    found = [r for page in pages() for r in page if r['tag_name'] == env['TAG']]
    if not found:
        return
    require(len(found) == 1 and env['GITHUB_EVENT_NAME'] == 'workflow_dispatch'
            and str(found[0]['id']) == env['REPLACE'] and latest()['id'] == found[0]['id']
            and not found[0]['draft'] and not found[0]['prerelease'],
            'CI-WRAP-015: Replacement identity changed')
    run('gh', 'api', '-X', 'DELETE', 'repos/{owner}/{repo}/releases/' + env['REPLACE'])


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
    record_withdrawal(env['BAD_TAG'], env['BAD_ID'])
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
    {'plan': plan, 'select': select, 'withdraw': withdraw, 'before-deploy': before_deploy, 'replace': replace}[sys.argv[1]]()
