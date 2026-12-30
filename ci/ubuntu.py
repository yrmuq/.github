"""Plan Ubuntu package refreshes from the published images, before reservation."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

import ubuntu_stages as stages
from assets import api, releases, repo
from project import docker_targets, local, output, read, require, run
from registry import verified_targets

LABEL = 'io.github.yrmuq.apt-key'
KEY = re.compile(r'[a-f0-9]{64}|')
INDEX = """
set -eu
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
apt-get -o Acquire::Retries=3 --error-on=any update >&2
"""
PROBE = INDEX + "apt-get -s --no-install-recommends upgrade"


def upgrades(report):
    count = re.search(r'^(\d+) upgraded, \d+ newly installed, (\d+) to remove', report, re.M)
    items = sorted(re.findall(r'^Inst (\S+) \[[^\]]+\] \((\S+)', report, re.M))
    require(count and int(count[1]) == len(items) and count[2] == '0',
            'CI-APT-001: Incomplete or unsafe APT simulation')
    return items


def probe(ref, packages=None):
    try:
        command = PROBE if packages is None else INDEX + 'apt-cache policy "$@"'
        text = run('docker', 'run', '--rm', '--user', '0', '--security-opt=no-new-privileges',
                   '--entrypoint', '/bin/sh', ref, '-ec', command, 'sh', *(packages or []), timeout=600)
    except (sp.SubprocessError, OSError) as exc:
        raise RuntimeError('CI-APT-002: Unable to check Ubuntu package indexes') from exc
    return upgrades(text) if packages is None else text


def target(image, refs, arch, version, commit, stage_count=0):
    index = json.loads(run('skopeo','inspect','--no-creds','--raw',f'docker://{image}:{version}'))
    matches = [image+'@'+m['digest'] for m in index['manifests']
               if m['platform']['os']=='linux' and m['platform']['architecture']==arch]
    require(len(matches)==1 and matches[0] in refs and
            re.fullmatch(re.escape(image)+r'@sha256:[a-f0-9]{64}',matches[0]),
            'CI-APT-003: Cannot identify a published architecture')
    ref = matches[0]
    config = json.loads(run('skopeo','inspect','--no-creds','--config','docker://'+ref))
    labels = config['config']['Labels']
    key = labels.get(LABEL,'')
    require(config['architecture']==arch and labels['org.opencontainers.image.revision']==commit
            and labels['org.opencontainers.image.version']==version and KEY.fullmatch(key),
            'CI-APT-004: Published image metadata changed')
    if stage_count:
        require(labels.get('org.opencontainers.image.source') == 'https://github.com/'+repo,
                'CI-APT-004: Published image metadata changed')
        records = stages.inventory(labels)
        if stage_count == 1 and not records:
            status = run('docker','run','--rm','--network=none','--entrypoint','/bin/cat',
                         ref,'/var/lib/dpkg/status',timeout=300)
            records = [dict(key=key, packages=stages.installed(status,arch))]
        return ref, key, records
    return ref, key


def plan(p, arch, check):
    spec = p['docker']
    require('refresh_stage' in spec or 'refresh_input' in spec, 'CI-APT-005: Missing package refresh configuration')
    # A manual build must not reuse older packages than its fresh pre-merge build.
    check = check or spec.get('record_packages', False)
    rows = [r for r in docker_targets(p) if r['arch']==arch]
    if not rows or not any(not r['draft'] and not r['prerelease'] for r in releases()):
        return {}
    latest = api('releases/latest')
    version, commit = latest['tag_name'], latest['target_commitish']
    require(re.fullmatch(r'v\d+\.\d+\.\d+',version) and re.fullmatch('[a-f0-9]{40}',commit),
            'CI-APT-006: Invalid stable release identity')
    registry = 'ghcr.io/'+repo.lower()
    with tempfile.TemporaryDirectory() as folder:
        file = Path(folder)/'images.json'
        run('gh','release','download',version,'--repo',repo,'-p','images.json','-D',folder)
        images = verified_targets(latest,file,version,commit,registry,spec['variants'])
    result = {}
    for row in rows:
        name = row['variant']
        image = registry+('' if name=='default' else '-'+name)
        count = len(stages.stages(spec, name))
        ref, key, *records = target(image, images[image], arch, version, commit, count)
        updates = probe(ref) if check else []
        if count:
            decisions = stages.plan(ref, records[0], count, updates, check, lambda names: probe(ref, names))
            result[name] = dict(key=key, refresh=any(d['expected'] for d in decisions), stages=decisions)
            for i, decision in enumerate(decisions[:-1]):
                for package, candidate in decision['expected'].items():
                    print(f'{name} linux/{arch} stage {i}: {package} -> {candidate}')
        else:
            if updates:
                key = hashlib.sha256(json.dumps([ref,updates]).encode()).hexdigest()
            result[name] = dict(key=key, refresh=bool(updates))
        if check:
            print(f'{name} linux/{arch} at {version}: {len(updates)} Ubuntu upgrades')
            for package, candidate in updates:
                print(f'  {package} -> {candidate}')
    return dict(tag=version,commit=commit,targets=result)


def verified_plan(p, reports, last, commit, weekly):
    expected = {(r['arch'],r['variant']) for r in docker_targets(p)}
    result = {}
    single = p['docker'].get('record_packages', False)
    allow_refresh = weekly or single
    for arch, report in reports.items():
        if not report:
            continue
        require(report['tag']==last and report['commit']==commit,
                'CI-APT-007: Package report belongs to another release')
        for variant, item in report['targets'].items():
            require((arch,variant) in expected and type(item['refresh']) is bool
                    and KEY.fullmatch(item['key']) and (not item['refresh'] or allow_refresh and (item['key'] or 'stages' in item)),
                    'CI-APT-008: Invalid package refresh decision')
            decision = dict(key=item['key'],refresh=item['refresh'])
            require(not single or 'stages' in item, 'CI-APT-019: Missing runtime plan')
            if 'stages' in item:
                stages.verify_plan(item['stages'], allow_refresh, item['refresh'], single)
                decision['stages'] = item['stages']
            result[variant+'/'+arch] = decision
    require(len(result)==len(expected)>0, 'CI-APT-009: Missing image package report')
    return result


def build_options(spec, decision):
    stage = spec.get('refresh_stage')
    if decision is None:
        return ['--no-cache-filter',stage] if stage else []
    if stage:
        return ['--no-cache-filter',stage] if decision['refresh'] else []
    key = decision['key']
    if not key:
        return []
    require(KEY.fullmatch(key), 'CI-APT-010: Invalid package cache key')
    # Only the disposable build checkout changes. The next release inherits the same key.
    path = local(spec['refresh_input'])
    path.write_text(key+'\n')
    return ['--label', LABEL+'='+key]


if __name__=='__main__':
    data = plan(read(),os.environ['ARCH'], os.environ['CHECK_UPDATES']=='true')
    output(report=json.dumps(data,separators=(',',':')))
