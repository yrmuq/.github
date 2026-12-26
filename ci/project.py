"""Shared project contract. Commands are executable only in read-only build jobs."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

IGNORED = ['README.md', 'VERSION', '.trivyignore.yaml', 'renovate.json',
           '.github/**', 'docs/**', 'chit/**', 'assets/**']
PROGRAM_PATHS = ('.', *(':(exclude)' + item for item in IGNORED))
PROFILES = {'android', 'desktop', 'cli', 'web', 'docker', 'library', 'infrastructure', 'documentation'}
ROOT = Path(__file__).resolve().parents[1]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def run(*args, **kw):
    return sp.check_output(args, text=True, **kw).strip()


def git(*args):
    return run('git', *args)


def output(**values):
    with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
        for key, value in values.items():
            require('\n' not in str(value), 'Invalid output')
            print(f'{key}={value}', file=f)


def yaml(path):
    return json.loads(run('yq', '-o=json', '.', str(path)))


def local(path):
    p = Path(path)
    require(not p.is_absolute() and '..' not in p.parts and p.is_file()
            and p.resolve().is_relative_to(Path.cwd()) and not p.is_symlink(), f'Invalid input {p}')
    return p


def changed(before, after):
    return bool(git('diff', '--name-only', '--no-renames', before, after, '--', *PROGRAM_PATHS))


def validate(p):
    require(set(p) <= {'profile','name','id','ecosystem','architectures','formats','versions',
                       'inputs','commands','android','desktop','docker','assets','cache'}, 'Unknown project option')
    require(p['profile'] in PROFILES, 'Unknown profile')
    for key in ('name', 'id', 'ecosystem'):
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', p[key]), key)
    for key in ('architectures','formats','versions','inputs'):
        require(isinstance(p[key], list) and len(set(p[key])) == len(p[key]), key)
    if p['profile']=='android':
        require(p['architectures']==['universal'] and p['formats']==['apk'] and
                p['versions']==['VERSION'] and p['ecosystem']=='gradle', 'Android distribution')
    else:
        require(set(p['architectures']) <= {'x86_64', 'aarch64'}, 'Unsupported architecture')
    for item in p['inputs'] + p['versions']:
        local(item)
    commands = p['commands']
    require(isinstance(commands, dict) and commands.get('check') and
            all(isinstance(v, str) and v.strip() for v in commands.values()), 'Invalid commands')
    if p['profile'] in ('infrastructure', 'documentation'):
        require(not p['formats'] and not p['architectures'], 'Unexpected distribution')
        return
    if p['profile']=='android':
        a=p['android']
        require(re.fullmatch(r'[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+',p['id'])
                and re.fullmatch(r'\.[a-zA-Z0-9_.]+',a['activity'])
                and {'apk','test'} <= commands.keys(), 'Android entry point')
        for channel in ('dev','release'):
            require(re.fullmatch('[a-f0-9]{64}',a[channel]['certificate']) and
                    re.fullmatch('[a-zA-Z0-9_-]+',a[channel]['alias']), 'Android signing identity')
        require(a['dev']['certificate']!=a['release']['certificate'], 'Separate signing identities')
        return
    require('x86_64' in p['architectures'] and p['formats'] and p['versions'], 'Missing distribution')
    if p['profile'] == 'desktop':
        require(set(p['formats']) == {'appimage','flatpak'}, 'Missing desktop format')
        d = p['desktop']
        require(type(d.get('numbered_dev', False)) is bool, 'Invalid desktop dev option')
        if d.get('numbered_dev'):
            require(p['ecosystem'] == 'cargo' and {'Cargo.toml', 'Cargo.lock'} <= set(p['versions']),
                    'Numbered desktop builds require Cargo version files')
        m = yaml(local(d['manifest']))
        require(m['app-id'] == p['id'], 'Flatpak identity')
        require(m['runtime'] != 'org.freedesktop.Platform' or
                f"FREEDESKTOP_RUNTIME={m['runtime-version']}" in
                (ROOT/'desktop/platform.env').read_text().splitlines(), 'Flatpak runtime mismatch')
        for k in ('title','remote','key'):
            require(re.fullmatch('[a-zA-Z0-9._-]+', d[k]) and d[k] not in ('.','..'), k)
        require(re.fullmatch(r'https://[\w.-]+/[\w./-]*/', d['url'])
                and re.fullmatch('[a-f0-9]{64}', d['key_sha256']), 'Invalid Pages settings')
        if 'key_transition' in d:
            change = d['key_transition']
            require(all(re.fullmatch(r'v\d+\.\d+\.\d+', change[k]) for k in ('from','to'))
                    and change['from'] != change['to'] and 'VERSION' in p['versions']
                    and re.fullmatch('[a-f0-9]{64}', change['ref_sha256'])
                    and type(change.get('owner_patch',False)) is bool, 'Invalid Flatpak key transition')
        require(not Path(d['config']).is_absolute() and '..' not in Path(d['config']).parts, 'Config path')
        require({'test','upgrade'} <= commands.keys(), 'Missing package tests')
    if p['profile'] not in ('desktop','docker'):
        require(p.get('assets') and all(re.fullmatch(r'[A-Za-z0-9._+-]+',name) for name in p['assets']), 'Missing output files')
    if p['profile'] == 'docker':
        require(p['formats'] == ['docker'], 'Docker profile')
        d = p['docker']
        require(re.fullmatch('[A-Za-z0-9.+-]+', d['license']), 'OCI license')
        if 'node' in d:
            require(re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+',d['node']), 'Pin Node.js runtime')
        if 'companion' in d:
            c = d['companion']
            require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', c['name']) and
                    re.fullmatch('[A-Za-z0-9_-]+', c['directory']) and
                    re.fullmatch('[a-z0-9]+', c['format']) and 'companion' in commands, 'Invalid companion')
            if c['format'] == 'apk':
                require(re.fullmatch('[a-f0-9]{64}', c['certificate']), 'Missing signing certificate')
        for variant, path in d['variants'].items():
            require(re.fullmatch('[a-z0-9-]+', variant), 'Invalid variant')
            stages = re.findall(r'(?im)^\s*FROM\s+([^\n]+)',local(path).read_text())
            require(stages and all(re.fullmatch(r'(?:--platform=\S+ )?ubuntu:26\.04@sha256:[0-9a-f]{64}(?: [aA][sS] [\w-]+)?', s) for s in stages), 'Pin every Docker stage')
            if 'refresh_stage' in d:
                stage = d['refresh_stage']
                require(isinstance(stage, str) and re.fullmatch('[a-z][a-z0-9_-]*', stage) and
                        any(s.lower().endswith(' as ' + stage) for s in stages), 'Unknown Docker refresh stage')
        require(d['variants'] and 'test' in commands, 'Missing Docker tests')
    else:
        require(all(re.fullmatch('[a-z0-9-]+', f) and f in commands for f in p['formats']), 'Missing builder')


def read():
    p = yaml(local('.github/project.yml'))
    validate(p)
    return p


def plan(p):
    ref = git('-C', str(ROOT), 'rev-parse', 'HEAD')
    profile = p['profile']
    if profile in ('desktop','android','library') or (profile == 'docker' and os.getenv('MODE') != 'fixture'):
        dev = yaml('.github/workflows/dev.yml')['on']['push']
        require(set(dev['paths-ignore']) == set(IGNORED), 'Wrong development filters')
        require(yaml('.github/workflows/release.yml')['on']['schedule'] == [{'cron':'0 17 * * 5'}], 'Release schedule')
        if profile == 'docker':
            require(dev['branches'] == ['dev'], 'Wrong development branch')
            scan = yaml('.github/workflows/trivy.yml')['on']
            require(scan['schedule'] == [{'cron':'0 9 * * 5'}], 'Scan schedule')
    targets = p['formats']
    if os.getenv('MODE') == 'dev':
        if (profile == 'desktop' and os.getenv('GITHUB_REF') == 'refs/heads/dev'
                and git('rev-parse', 'origin/dev') != git('rev-parse', 'HEAD')):
            targets = []
        elif not changed('origin/main', 'HEAD') or not changed(git('merge-base','origin/main','HEAD'),'HEAD'):
            targets = []
        elif profile == 'desktop' and os.getenv('FLATPAK') != 'true':
            targets = ['appimage']
    fingerprint = hashlib.sha256()
    for item in ['.github/project.yml'] + p['inputs']:
        fingerprint.update(item.encode() + b'\0')
        fingerprint.update(hashlib.sha256(local(item).read_bytes()).digest())
    numbered = (profile == 'desktop' and p['desktop'].get('numbered_dev', False)
                or profile == 'library' and p['ecosystem'] == 'npm')
    output(numbered=json.dumps(numbered), inputs=fingerprint.hexdigest(), profile=profile,
           revision=ref, targets=json.dumps(targets), name=p['name'],
           architectures=json.dumps(p['architectures']), ecosystem=p['ecosystem'])
    return targets


def run_commands(project, keys):
    env = os.environ.copy()
    if project['profile'] == 'desktop':
        env['X11_TITLE'] = project['desktop']['title']
    for key in keys:
        sp.run(['bash','-euo','pipefail','-c', project['commands'][key]],check=True,env=env)


if __name__ == '__main__':
    project = read()
    if sys.argv[1] == 'plan':
        plan(project)
    elif sys.argv[1] == 'run':
        run_commands(project, sys.argv[2:])
