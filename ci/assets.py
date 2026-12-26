import hashlib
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
    require(len(drafts) <= 1 and all(r['draft'] for r in drafts), 'Ambiguous dev release')
    return drafts[0] if drafts else None


def digest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size, f'Invalid asset {path}')
    with path.open('rb') as f:
        return 'sha256:' + hashlib.file_digest(f, 'sha256').hexdigest()


def digests(release):
    return {a['name']:a['digest'] for a in release['assets'] if a['state'] == 'uploaded'}


def dev_names(p, version):
    require(re.fullmatch(r'\d+\.\d+\.\d+-dev\.[1-9]\d*', version), 'Invalid development version')
    result = []
    for name in p['assets']:
        suffix = '.tar.gz' if name.endswith('.tar.gz') else Path(name).suffix
        result.append(f'{name.removesuffix(suffix)}-{version}{suffix}')
    return result


def desktop_asset(p, fmt, version=''):
    require(fmt in ('appimage', 'flatpak'), 'Unknown desktop format')
    if version:
        require(re.fullmatch(r'\d+\.\d+\.\d+-dev\.[1-9]\d*', version), 'Invalid desktop version')
    base = p['name'] + ('-' + version if version else '')
    return base + '-x86_64.' + ('AppImage' if fmt == 'appimage' else 'flatpak')


def files(p, stable=False):
    if p['profile']=='android':
        require(stable, 'Use Android draft publishing')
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
    require(names and all(Path(n).name == n and not n.startswith('-') for n in names), 'Asset names')
    return {n:digest(dist/n) for n in names}


def upload(release, expected):
    rid = release['id']
    tag = release['tag_name']
    current = api(f'releases/{rid}')
    require(current['draft'] and current['tag_name'] == tag, 'Release changed')
    old = digests(current)
    for name, value in expected.items():
        if old.get(name) != value:
            sp.run(['gh','release','upload',tag,str(dist/name),'--repo',repo,'--clobber'],check=True)
    for a in current['assets']:
        if a['name'] not in expected:
            api(f"releases/assets/{a['id']}", 'DELETE')
    actual = api(f'releases/{rid}')
    require(digests(actual) == expected and actual['draft'], 'GitHub asset digest mismatch')
    print(actual['html_url'])


def reusable(p, release, revision, fmt='appimage', version=''):
    if not release or not release['draft'] or release['target_commitish'] != sha:
        return False
    try:
        info = json.loads(release['body'])
        name = desktop_asset(p, fmt, version)
        if (info['source'] != sha or info['shared'] != revision or info.get('version', '') != version
                or info['assets'][name] != digests(release)[name]):
            return False
        previous = api(f"actions/runs/{int(info['run'])}")
        return previous['head_sha'] == sha and previous['conclusion'] == 'success'
    except (ValueError, KeyError, TypeError):
        return False


def dev(p, mode):
    draft = draft_state()
    revision = git('-C', str(Path(__file__).resolve().parents[1]),'rev-parse','HEAD')
    version = os.getenv('DEV_VERSION', '')
    if mode == 'reuse':
        fmt = os.environ.get('FORMAT', 'appimage')
        if reusable(p, draft, revision, fmt, version):
            name = desktop_asset(p, fmt, version)
            item = next(a for a in draft['assets'] if a['name']==name)
            dist.mkdir(exist_ok=True)
            with (dist/name).open('wb') as f:
                sp.run(['gh','api',f"repos/{repo}/releases/assets/{item['id']}",'-H','Accept: application/octet-stream'],stdout=f,check=True)
            require(digest(dist/name)==item['digest'], 'Downloaded draft mismatch')
            output(reuse='true')
        return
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
    new = api(f"releases/{draft['id']}",'PATCH',data) if draft else api('releases','POST',data)
    upload(new,expected)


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
