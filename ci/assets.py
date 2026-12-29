import hashlib
import tempfile
import zipfile
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import re
from project import git, read, require, run, output

repo = os.getenv('GITHUB_REPOSITORY')
sha = os.getenv('GITHUB_SHA')
dist = Path('dist')


def api(path, method='GET', data=None):
    args = ['gh','api',f'repos/{repo}/{path}','--method',method]
    if data is not None:
        args += ['--input','-']
    return json.loads(run(*args, input=json.dumps(data)) or 'null')


def releases():
    return sum(json.loads(run('gh','api','--paginate','--slurp',f'repos/{repo}/releases?per_page=100')), [])


def draft_state():
    drafts = [r for r in releases() if r['tag_name'] == 'dev']
    require(len(drafts) <= 1 and all(r['draft'] for r in drafts), 'CI-ASSETS-001: Ambiguous dev release')
    return drafts[0] if drafts else None


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size, f'CI-ASSETS-002: Invalid asset {path}')
    with path.open('rb') as f:
        return 'sha256:' + hashlib.file_digest(f, 'sha256').hexdigest()


def digests(release):
    return {a['name']:a['digest'] for a in release['assets'] if a['state'] == 'uploaded'}


def dev_names(p, version):
    require(re.fullmatch(r'\d+\.\d+\.\d+-dev\.[1-9]\d*', version), 'CI-ASSETS-003: Invalid development version')
    result = []
    for name in p['assets']:
        suffix = '.tar.gz' if name.endswith('.tar.gz') else Path(name).suffix
        result.append(f'{name.removesuffix(suffix)}-{version}{suffix}')
    return result


def desktop_asset(p, fmt, version=''):
    require(fmt in ('appimage', 'flatpak'), 'CI-ASSETS-004: Unknown desktop format')
    if version:
        require(re.fullmatch(r'\d+\.\d+\.\d+-dev\.[1-9]\d*', version), 'CI-ASSETS-005: Invalid desktop version')
    base = p['name'] + ('-' + version if version else '')
    return base + '-x86_64.' + ('AppImage' if fmt == 'appimage' else 'flatpak')


def files(p, stable=False):
    if p['profile']=='android':
        require(stable, 'CI-ASSETS-006: Use Android draft publishing')
        names=[p['name']+'-'+Path('VERSION').read_text().strip()+'.apk']
    elif p['profile'] != 'desktop':
        names = p['assets']
    elif not stable:
        version = os.getenv('DEV_VERSION', '')
        names = [desktop_asset(p, 'appimage', version)]
        if os.getenv('FLATPAK') == 'true':
            names.append(desktop_asset(p, 'flatpak', version))
    else:
        names = []
        for arch in p['architectures']:
            base = f"{p['name']}-{arch}."
            names.extend([base + 'AppImage', base + 'flatpak', base + 'AppImage.zsync'])
        names.append(p['name']+'.flatpakref')
    require(names and all(Path(n).name == n and not n.startswith('-') for n in names), 'CI-ASSETS-007: Asset names')
    return {n:digest(dist/n) for n in names}


def upload(release, expected):
    rid = release['id']
    tag = release['tag_name']
    current = api(f'releases/{rid}')
    require(current['draft'] and current['tag_name'] == tag, 'CI-ASSETS-008: Release changed')
    old = digests(current)
    for name, value in expected.items():
        if old.get(name) != value:
            sp.run(['gh','release','upload',tag,str(dist/name),'--repo',repo,'--clobber'],check=True)
    for a in current['assets']:
        if a['name'] not in expected:
            api(f"releases/assets/{a['id']}", 'DELETE')
    actual = api(f'releases/{rid}')
    require(digests(actual) == expected and actual['draft'], 'CI-ASSETS-009: GitHub asset digest mismatch')
    require(actual['tag_name'] == tag and len(actual['assets']) == len(expected),
            'CI-ASSETS-009: GitHub asset digest mismatch')
    print(actual['html_url'])
    return actual


def verified_run(previous, revision):
    workflows = {item['path'].split('@')[0]: item['sha']
                 for item in previous.get('referenced_workflows', [])}
    return (previous['head_sha'] == sha and previous['head_branch'] == 'dev'
            and previous['head_repository']['full_name'] == repo
            and previous['event'] in ('push', 'workflow_dispatch')
            and previous['conclusion'] == 'success'
            and all(workflows.get('yrmuq/.github/.github/workflows/' + name + '.yml') == revision
                    for name in ('dev-draft', 'packages', 'appimage-smoke')))


def restore(item, name):
    if item['expired'] or not item.get('digest'):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp, 'package.zip')
        with path.open('wb') as f:
            sp.run(['gh', 'api', f"repos/{repo}/actions/artifacts/{int(item['id'])}/zip"],
                   stdout=f, check=True)
        if digest(path) != item['digest']:
            return False
        with zipfile.ZipFile(path) as archive:
            if archive.namelist() != [name]:
                return False
            data = archive.read(name)
            if not data:
                return False
            dist.mkdir(exist_ok=True)
            (dist / name).write_bytes(data)
            return True


def reuse(p, revision, version):
    # Read-only jobs can inspect successful Actions runs but cannot see private drafts.
    wanted = {f'package-x86_64-{fmt}': fmt for fmt in json.loads(os.environ['TARGETS'])}
    reused = []
    try:
        runs = api(f'actions/workflows/dev.yml/runs?branch=dev&status=success&head_sha={sha}')
        for previous in runs['workflow_runs']:
            if not verified_run(previous, revision):
                continue
            items = api(f"actions/runs/{int(previous['id'])}/artifacts")['artifacts']
            for item in items:
                fmt = wanted.get(item['name'])
                if fmt and restore(item, desktop_asset(p, fmt, version)):
                    print(f"Reusing {fmt} from verified run {previous['id']}")
                    reused.append(fmt)
                    del wanted[item['name']]
            if not wanted:
                break
    except (sp.CalledProcessError, ValueError, KeyError, TypeError, zipfile.BadZipFile):
        print('::notice::Previous artifacts unavailable. Building missing formats.')
    output(reused=json.dumps(reused))


def baseline(p):
    # A previous package is only a disposable upgrade fixture, never a build output.
    wanted = {f'package-x86_64-{fmt}': fmt for fmt in json.loads(os.environ['TARGETS'])
              if fmt not in json.loads(os.environ['REUSED'])}
    found = []
    if not p['desktop'].get('settings') or not wanted:
        return output(baseline='[]')
    runs = api('actions/workflows/dev.yml/runs?branch=dev&status=success')['workflow_runs']
    folder = Path(os.environ['RUNNER_TEMP'], 'desktop-baseline')
    folder.mkdir(exist_ok=True)
    for previous in runs:
        old = previous['head_sha']
        if (old == sha or previous['head_branch'] != 'dev' or previous['conclusion'] != 'success'
                or previous['event'] not in ('push', 'workflow_dispatch')
                or previous['head_repository']['full_name'] != repo
                or previous['path'] != '.github/workflows/dev.yml'
                or not re.fullmatch('[a-f0-9]{40}', old)
                or sp.call(['git','merge-base','--is-ancestor',old,sha]) != 0):
            continue
        if p['desktop'].get('dev_id'):
            # Never run a pre-isolation build against a profile shared with stable.
            previous_profile = git('show', old + ':.github/project.yml')
            dev_id = run('yq', '-r', '.desktop.dev_id // ""', '-', input=previous_profile)
            if dev_id != p['desktop']['dev_id']:
                continue
        items = api(f"actions/runs/{int(previous['id'])}/artifacts")['artifacts']
        for item in items:
            fmt = wanted.get(item['name'])
            if not fmt or item['expired'] or not item.get('digest'):
                continue
            with tempfile.TemporaryDirectory() as tmp:
                archive = Path(tmp, 'old.zip')
                with archive.open('wb') as f:
                    sp.run(['gh','api',f"repos/{repo}/actions/artifacts/{int(item['id'])}/zip"],
                           stdout=f, check=True)
                require(digest(archive) == item['digest'], 'CI-ASSETS-010: Wrong baseline archive digest')
                with zipfile.ZipFile(archive) as package:
                    names = package.namelist()
                    ext = 'AppImage' if fmt == 'appimage' else 'flatpak'
                    if len(names) != 1 or not re.fullmatch(
                            re.escape(p['name']) + r'-\d+\.\d+\.\d+-dev\.[1-9]\d*-x86_64\.' + ext, names[0]):
                        continue
                    data = package.read(names[0])
                    if not data:
                        continue
                    (folder / fmt).write_bytes(data)
                    print(f"Testing {fmt} replacement from {old} in run {previous['id']}")
                    found.append(fmt)
                    del wanted[item['name']]
        if not wanted:
            break
    output(baseline=json.dumps(found))


def dev(p, mode):
    revision = git('-C', str(Path(__file__).resolve().parents[1]),'rev-parse','HEAD')
    version = os.getenv('DEV_VERSION', '')
    if mode == 'baseline':
        return baseline(p)
    if mode == 'reuse':
        return reuse(p, revision, version)
    draft = draft_state()
    if version and p['profile'] != 'desktop':
        p = dict(p, assets=dev_names(p, version))
    expected = files(p)
    if api('git/ref/heads/dev')['object']['sha'] != sha:
        print('Superseded development build')
        return
    info = dict(source=sha,shared=revision,assets=expected,run=os.environ['GITHUB_RUN_ID'])
    if version:
        info['version'] = version
    body = json.dumps(info)
    data = dict(tag_name='dev',draft=True,prerelease=False,name=repo.split('/')[-1]+' '+(version or 'dev'),target_commitish=sha,body=body)
    pending = dict(data, name=data['name']+' (upload incomplete)',
                   body=json.dumps(dict(status='uploading', run=info['run'])))
    new = api(f"releases/{draft['id']}",'PATCH',pending) if draft else api('releases','POST',pending)
    require(new['draft'] and new['tag_name']=='dev' and new['body']==pending['body']
            and (not draft or draft['id']==new['id']), 'CI-ASSETS-011: Draft state changed during transfer')
    actual = upload(new, expected)
    require(actual['body']==pending['body'] and actual['target_commitish']==sha
            and api('git/ref/heads/dev')['object']['sha']==sha,
            'CI-ASSETS-011: Draft state changed during transfer')
    ready = api(f"releases/{new['id']}",'PATCH',data)
    require(all(ready.get(k)==v for k,v in data.items()) and digests(ready)==expected
            and len(ready['assets'])==len(expected), 'CI-ASSETS-011: Draft state changed during transfer')


def cleanup(published):
    for draft in releases():
        if draft['draft'] and draft['tag_name']=='dev':
            current = api(f"releases/{draft['id']}")
            try:
                info = json.loads(current['body'])
                source = info['source']
                if (current['id']==draft['id'] and current['draft'] and current['tag_name']=='dev'
                        and current['target_commitish']==source and digests(current)==info['assets']
                        and len(source)==40 and all(c in '0123456789abcdef' for c in source)
                        and sp.call(['git','merge-base','--is-ancestor',source,published])==0):
                    api(f"releases/{current['id']}",'DELETE')
                    continue
            except (TypeError, ValueError, KeyError):
                pass
            print('::warning::Keeping newer or unverifiable draft')


if __name__ == '__main__':
    dev(read(),sys.argv[1])
