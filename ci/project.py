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
PROGRAM_PATHS = ('.', ':(exclude,icase,glob)**/*.env*', *(':(exclude)' + item for item in IGNORED))
PROFILES = {'flatpak-wrapper', 'android', 'desktop', 'cli', 'web', 'docker', 'library', 'infrastructure', 'documentation'}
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
            require('\n' not in str(value), 'CI-PROFILE-001: Invalid output')
            print(f'{key}={value}', file=f)


def yaml(path):
    return json.loads(run('yq', '-o=json', '.', str(path)))


def local(path):
    p = Path(path)
    require(not p.is_absolute() and '..' not in p.parts and p.is_file()
            and p.resolve().is_relative_to(Path.cwd()) and not p.is_symlink(), f'CI-PROFILE-002: Invalid input {p}')
    return p


def ubuntu_stages(dockerfile):
    headers = list(re.finditer(r'(?im)^[ \t]*FROM[ \t]+(.+)$', dockerfile))
    stages = [header[1].rstrip() for header in headers]
    if stages and re.fullmatch(r'scratch(?: AS [\w-]+)?', stages[-1], re.I):
        # A final empty stage must first import an entire, locally built Ubuntu filesystem.
        stages.pop()
        lines = dockerfile[headers[-1].end():].splitlines()
        first = next((s.strip() for s in lines if s.strip() and not s.lstrip().startswith('#')), '')
        copy = re.fullmatch(r'COPY\s+--from=([a-z][\w-]*)\s+/\s+/', first, re.I)
        require(copy and any(s.lower().endswith(' as ' + copy[1].lower()) for s in stages),
                'CI-PROFILE-048: Copy the complete filesystem of a named Ubuntu stage first')
    require(stages and all(re.fullmatch(r'(?:--platform=\S+ )?ubuntu:26\.04@sha256:[0-9a-f]{64}(?: [aA][sS] [\w-]+)?', s)
                           for s in stages), 'CI-PROFILE-032: Pin every Docker base stage')
    return stages


def changed(before, after):
    return bool(git('diff', '--name-only', '--no-renames', before, after, '--', *PROGRAM_PATHS))


def validate_settings(desktop):
    settings = desktop['settings']
    require(isinstance(settings, dict) and 'dev_id' in desktop
            and settings.get('area') in ('data', 'config'), 'CI-PROFILE-043: Invalid desktop settings area')
    dev = settings.get('dev_config')
    require(isinstance(dev, str) and Path(dev).parts and not Path(dev).is_absolute()
            and '..' not in Path(dev).parts and Path(dev) != Path(desktop['config']),
            'CI-PROFILE-044: Expected distinct settings paths')
    stable, test = settings.get('stable'), settings.get('dev')
    require(all(isinstance(values, dict) and values and
                all(isinstance(k, str) and k and isinstance(v, str) and v for k,v in values.items())
                for values in (stable, test)) and stable.keys() == test.keys() and stable != test,
            'CI-PROFILE-045: Expected distinct settings values')


def cargo_layout(p):
    return p['profile'] == 'desktop' and p['desktop'].get('package_layout') == 'cargo'


def validate_cargo_layout(p):
    d = p['desktop']
    settings = d.get('settings', {})
    config = Path(d['config'])
    other = Path(settings.get('dev_config', ''))
    require(p['ecosystem'] == 'cargo' and d.get('dev_id') and d.get('numbered_dev')
            and re.fullmatch('[a-z][a-z0-9-]*', d.get('display_name', ''))
            and settings.get('area') == 'config' and settings.get('resize') is True
            and config.suffix == other.suffix and config.suffix in ('.json', '.toml')
            and config.parent != other.parent and not other.is_absolute() and '..' not in other.parts
            and all(settings.get(k, {}).get('language') for k in ('dev', 'stable'))
            and settings['dev']['language'] != settings['stable']['language']
            and p['commands'].get('flatpak') == 'bash shared-ci/desktop/cargo/flatpak.sh'
            and p['commands'].get('gear') == 'node shared-ci/desktop/cargo/gear-lever.mjs'
            and local('packaging/tests/profile.json'), 'CI-PROFILE-049: Invalid Cargo desktop layout')


def validate(p):
    require(set(p) <= {'profile','name','id','ecosystem','architectures','formats','versions',
                       'inputs','commands','android','desktop','docker','assets','cache','version_status'}, 'CI-PROFILE-003: Unknown project option')
    require(p['profile'] in PROFILES, 'CI-PROFILE-004: Unknown profile')
    require(type(p.get('version_status', False)) is bool, 'CI-PROFILE-040: Invalid version status option')
    if p.get('version_status'):
        caller = yaml(local('.github/workflows/version.yml'))
        job = caller['jobs'].get('version', {})
        require(set(caller['jobs']) == {'version'} and
                job.get('uses') == 'yrmuq/.github/.github/workflows/version-status.yml@main' and
                job.get('permissions') == {'contents': 'read', 'statuses': 'write'} and
                job.get('with') == {key: '${{ inputs.' + key + ' }}' for key in ('reservation', 'revision')} and
                set(caller['on']['workflow_dispatch']['inputs']) == {'reservation', 'revision'},
                'CI-PROFILE-041: Invalid version status workflow')
    for key in ('name', 'id', 'ecosystem'):
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', p[key]), f'CI-PROFILE-005: Invalid project identifier {key}')
    for key in ('architectures','formats','versions','inputs'):
        require(isinstance(p[key], list) and len(set(p[key])) == len(p[key]), f'CI-PROFILE-006: Invalid or duplicate list entries {key}')
    if p['profile']=='android':
        require(p['architectures']==['universal'] and p['formats']==['apk'] and
                p['versions']==['VERSION'] and p['ecosystem']=='gradle', 'CI-PROFILE-007: Android distribution')
    else:
        require(set(p['architectures']) <= {'x86_64', 'aarch64'}, 'CI-PROFILE-008: Unsupported architecture')
    for item in p['inputs'] + p['versions']:
        local(item)
    commands = p['commands']
    require(isinstance(commands, dict) and commands.get('check') and
            all(isinstance(v, str) and v.strip() for v in commands.values()), 'CI-PROFILE-009: Invalid commands')
    if p['profile'] in ('infrastructure', 'documentation'):
        require(not p['formats'] and not p['architectures'], 'CI-PROFILE-010: Unexpected distribution')
        return
    if p['profile']=='android':
        a=p['android']
        require(re.fullmatch(r'[a-zA-Z]\w*(?:\.[a-zA-Z]\w*)+',p['id'])
                and re.fullmatch(r'\.[a-zA-Z0-9_.]+',a['activity'])
                and {'apk','test'} <= commands.keys(), 'CI-PROFILE-011: Android entry point')
        if 'flavors' in a:
            require(a['flavors'] == ['full', 'foss'], 'CI-ANDROID-011: Invalid Android flavors')
        for channel in ('dev','release'):
            require(re.fullmatch('[a-f0-9]{64}',a[channel]['certificate']) and
                    re.fullmatch('[a-zA-Z0-9_-]+',a[channel]['alias']), 'CI-PROFILE-012: Android signing identity')
        require(a['dev']['certificate']!=a['release']['certificate'], 'CI-PROFILE-013: Separate signing identities')
        return
    if p['profile'] == 'flatpak-wrapper':
        d = p['desktop']
        require(p['architectures'] == ['x86_64'] and p['formats'] == ['flatpak']
                and not p['versions'] and p['ecosystem'] == 'rpm'
                and {'resolve', 'prepare', 'test'} <= commands.keys()
                and d['manifest'] in p['inputs'] and d['libraries'] not in p['inputs'],
                'CI-WRAP-001: Expected a single externally versioned Flatpak')
        m = yaml(local(d['manifest']))
        require(m['app-id'] == p['id'] and m['runtime'] == 'org.freedesktop.Platform'
                and m['runtime-version'] == json.loads((ROOT/'desktop/runtime.json').read_text())['freedesktop']
                and d['libraries'] in m['modules'] and local(d['libraries'])
                and all(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', value)
                        for value in (d['remote'], d['manifest'], d['libraries']))
                and re.fullmatch(r'https://[a-zA-Z0-9.-]+[.]github[.]io/[a-zA-Z0-9_-]+/', d['url'])
                and re.fullmatch('[a-f0-9]{64}', d['key_sha256'])
                and ('key' not in d or hashlib.sha256(local(d['key']).read_bytes()).hexdigest() == d['key_sha256'])
                and ('history_key' not in d or re.fullmatch('[a-f0-9]{40}:[a-f0-9]{64}:[a-f0-9]{64}', d['history_key'])),
                'CI-WRAP-002: Invalid manifest, platform, update URL or key')
        return
    require('x86_64' in p['architectures'] and p['formats'] and p['versions'], 'CI-PROFILE-014: Missing distribution')
    if p['profile'] == 'desktop':
        require(set(p['formats']) == {'appimage','flatpak'}, 'CI-PROFILE-015: Missing desktop format')
        d = p['desktop']
        require(type(d.get('numbered_dev', False)) is bool, 'CI-PROFILE-016: Invalid desktop dev option')
        if 'dev_id' in d:
            require(d.get('numbered_dev') and isinstance(d['dev_id'], str)
                    and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:[.][A-Za-z][A-Za-z0-9_]*){2,}', d['dev_id'])
                    and d['dev_id'] != p['id'] and not d['title'].endswith(' dev'),
                    'CI-PROFILE-042: Expected a distinct desktop development ID and stable title')
        if 'settings' in d:
            validate_settings(d)
        if cargo_layout(p):
            validate_cargo_layout(p)
        if d.get('numbered_dev'):
            require(p['ecosystem'] == 'cargo' and {'Cargo.toml', 'Cargo.lock'} <= set(p['versions']),
                    'CI-PROFILE-017: Numbered desktop builds require Cargo version files')
        m = yaml(local(d['manifest']))
        require(m['app-id'] == p['id'], 'CI-PROFILE-018: Flatpak identity')
        require(m['runtime'] != 'org.freedesktop.Platform' or
                m['runtime-version'] == json.loads((ROOT/'desktop/runtime.json').read_text())['freedesktop'], 'CI-PROFILE-019: Flatpak runtime mismatch')
        for k in ('title','remote','key'):
            require(re.fullmatch('[a-zA-Z0-9._-]+', d[k]) and d[k] not in ('.','..'), f'CI-PROFILE-020: Invalid desktop identifier {k}')
        require(re.fullmatch(r'https://[\w.-]+/[\w./-]*/', d['url'])
                and re.fullmatch('[a-f0-9]{64}', d['key_sha256']), 'CI-PROFILE-021: Invalid Pages settings')
        if 'key_transition' in d:
            change = d['key_transition']
            require(all(re.fullmatch(r'v\d+\.\d+\.\d+', change[k]) for k in ('from','to'))
                    and change['from'] != change['to'] and 'VERSION' in p['versions']
                    and re.fullmatch('[a-f0-9]{64}', change['ref_sha256'])
                    and type(change.get('owner_patch',False)) is bool, 'CI-PROFILE-022: Invalid Flatpak key transition')
        require(not Path(d['config']).is_absolute() and '..' not in Path(d['config']).parts, 'CI-PROFILE-023: Config path')
        require({'test','upgrade'} <= commands.keys(), 'CI-PROFILE-024: Missing package tests')
    if p['profile'] not in ('desktop','docker'):
        require(p.get('assets') and all(re.fullmatch(r'[A-Za-z0-9._+-]+',name) for name in p['assets']), 'CI-PROFILE-025: Missing output files')
    if p['profile'] == 'docker':
        require(p['formats'] == ['docker'], 'CI-PROFILE-026: Docker profile')
        d = p['docker']
        require(re.fullmatch('[A-Za-z0-9.+-]+', d['license']), 'CI-PROFILE-027: OCI license')
        require(all(type(d.get(k, False)) is bool for k in ('record_packages','channel_title','image_evidence'))
                and (not d.get('record_packages') or 'refresh_stage' in d),
                'CI-DOCKER-005: Invalid image verification settings')
        if 'probe' in d:
            local(d['probe'])
            require(d['probe'] in p['inputs'] and d['probe'].endswith('.sh'),
                    'CI-DOCKER-006: Missing container recovery script')
        if 'node' in d:
            require(re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+',d['node']), 'CI-PROFILE-028: Pin Node.js runtime')
        if 'companion' in d:
            c = d['companion']
            require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_-]*', c['name']) and
                    re.fullmatch('[A-Za-z0-9_-]+', c['directory']) and
                    re.fullmatch('[a-z0-9]+', c['format']) and 'companion' in commands, 'CI-PROFILE-029: Invalid companion')
            if c['format'] == 'apk':
                require(re.fullmatch('[a-f0-9]{64}', c['certificate']), 'CI-PROFILE-030: Missing signing certificate')
        for variant, path in d['variants'].items():
            require(re.fullmatch('[a-z0-9-]+', variant), 'CI-PROFILE-031: Invalid variant')
            stages = ubuntu_stages(local(path).read_text())
            if 'refresh_input' in d:
                key = d['refresh_input']
                require('refresh_stage' not in d and isinstance(key,str) and key in p['inputs']
                        and key not in p['versions'] and re.fullmatch(r'[a-zA-Z0-9_./-]+[.]txt',key)
                        and ('type=bind,source='+key+',') in local(path).read_text(),
                        'CI-APT-011: Invalid Ubuntu package cache input')
            if 'refresh_stage' in d:
                stage = d['refresh_stage']
                require(isinstance(stage, str) and re.fullmatch('[a-z][a-z0-9_-]*', stage) and
                        any(s.lower().endswith(' as ' + stage) for s in stages), 'CI-PROFILE-033: Unknown Docker refresh stage')
        require(d['variants'] and 'test' in commands, 'CI-PROFILE-034: Missing Docker tests')
    else:
        require(all(re.fullmatch('[a-z0-9-]+', f) and f in commands for f in p['formats']), 'CI-PROFILE-035: Missing builder')


def read():
    p = yaml(local('.github/project.yml'))
    validate(p)
    return p


def docker_targets(p, development=False):
    arches = ['x86_64'] if development else p['architectures']
    return [dict(variant=name, file=path, arch='amd64' if arch == 'x86_64' else 'arm64')
            for name, path in p['docker']['variants'].items() for arch in arches]


def check_image_reports(p, jobs):
    targets = docker_targets(p)
    expected = [f"trivy-{row['variant']}-{row['arch']}" for row in targets]
    reports = []
    for job in jobs.values():
        if job.get('uses') != 'yrmuq/.github/.github/workflows/sarif.yml@main':
            continue
        artifact = job.get('with', {}).get('artifact', 'trivy-report')
        if artifact == 'trivy-report':
            continue
        matrix = job.get('strategy', {}).get('matrix')
        if matrix is None:
            reports.append(artifact)
            continue
        if set(matrix) == {'include'}:
            rows = matrix['include']
            if isinstance(rows, str):
                link = re.fullmatch(r'\$\{\{\s*fromJSON\(needs\.([\w-]+)\.outputs\.matrix\)\s*\}\}', rows)
                needs = job.get('needs', [])
                require(link and link[1] in ([needs] if isinstance(needs, str) else needs)
                        and jobs.get(link[1], {}).get('uses') == 'yrmuq/.github/.github/workflows/oci.yml@main',
                        'CI-DOCKER-001: Use the OCI scan job output for image reports')
                rows = targets
        else:
            require(set(matrix) == {'variant', 'arch'}, 'CI-DOCKER-002: Expected variant and arch axes')
            rows = [dict(variant=v, arch=a) for v in matrix['variant'] for a in matrix['arch']]
        for row in rows:
            reports.append(re.sub(r'\$\{\{\s*matrix\.(variant|arch)\s*\}\}',
                                  lambda match: row[match[1]], artifact))
    require(sorted(reports) == sorted(expected),
            f'CI-DOCKER-003: Expected one report per image: {sorted(expected)}, got {sorted(reports)}')


def plan(p):
    ref = git('-C', str(ROOT), 'rev-parse', 'HEAD')
    profile = p['profile']
    if profile in ('desktop','android','library') or (profile == 'docker' and os.getenv('MODE') != 'fixture'):
        dev = yaml('.github/workflows/dev.yml')['on']['push']
        require(set(dev['paths-ignore']) == set(IGNORED), 'CI-PROFILE-036: Wrong development filters')
        require(yaml('.github/workflows/release.yml')['on']['schedule'] == [{'cron':'0 17 * * 5'}], 'CI-PROFILE-037: Release schedule')
        if profile in ('docker', 'desktop', 'library'):
            require(dev['branches'] == ['dev'], 'CI-PROFILE-038: Wrong development branch')
            scan = yaml('.github/workflows/trivy.yml')
            require(scan['on']['schedule'] == [{'cron':'0 9 * * 5'}], 'CI-PROFILE-039: Scan schedule')
            if profile == 'docker':
                check_image_reports(p, scan['jobs'])
            elif profile == 'desktop':
                caller = Path('.github/workflows/verify-packages.yml')
                if caller.is_file():
                    jobs = yaml(local(caller))['jobs']
                    checks = [job.get('with', {}) for job in jobs.values()
                              if job.get('uses') == 'yrmuq/.github/.github/workflows/verify-packages.yml@main']
                    require(len(checks) == 1 and checks[0].get('app') == p['name']
                            and checks[0].get('app_id') == p['id'],
                            'CI-PROFILE-046: Package verification identity mismatch')
            elif p.get('version_status'):
                calls = yaml('.github/workflows/check.yml')['jobs']
                require(calls['trivy']['uses']=='yrmuq/.github/.github/workflows/trivy.yml@main'
                        and calls['trivy'].get('with',{}).get('gate')=='release'
                        and yaml('.github/workflows/release.yml')['jobs']['release']['uses']==
                        'yrmuq/.github/.github/workflows/npm-release.yml@main',
                        'CI-NPM-009: Expected protected npm release and pull request gates')
    targets = p['formats']
    if os.getenv('MODE') == 'check' and profile == 'desktop' and os.getenv('GITHUB_EVENT_NAME') == 'pull_request':
        base = os.environ['PR_BASE']
        require(re.fullmatch('[a-f0-9]{40}', base) and git('rev-parse', 'HEAD^1') == base,
                'CI-PROFILE-047: Unexpected pull request base')
        if not changed(base, 'HEAD'):
            targets = []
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
    output(cargo_layout=json.dumps(cargo_layout(p)),
           isolated=json.dumps(bool(p.get("desktop", {}).get("dev_id"))), numbered=json.dumps(numbered), inputs=fingerprint.hexdigest(), profile=profile,
           revision=ref, targets=json.dumps(targets), name=p['name'],
           architectures=json.dumps(p['architectures']), ecosystem=p['ecosystem'])
    return targets


def run_commands(project, keys):
    env = os.environ.copy()
    if project['profile'] == 'desktop':
        env['X11_TITLE'] = project['desktop']['title']
        if project['desktop'].get('dev_id') and env.get('CHANNEL') == 'test':
            env['X11_TITLE'] += ' dev'
    for key in keys:
        sp.run(['bash','-euo','pipefail','-c', project['commands'][key]],check=True,env=env)


if __name__ == '__main__':
    project = read()
    if sys.argv[1] == 'plan':
        plan(project)
    elif sys.argv[1] == 'run':
        run_commands(project, sys.argv[2:])
