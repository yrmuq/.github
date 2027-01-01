"""BuildKit OCI outputs remain immutable between checking and registry copy."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
from registry import archive_folder, check_pull, manifests
from assets import api, digest, repo
from evidence import Evidence
from project import docker_targets, output, read, require, run

project=read()
spec=project['docker']
registry='ghcr.io/'+repo.lower()
commit=os.environ['COMMIT']
version=os.environ['VERSION']
mode=os.environ['MODE']


def matrix():
    return docker_targets(project, development=mode == 'dev')


def build():
    if mode == 'dev' and version != 'dev':
        from release import write_versions
        require(re.fullmatch(r'\d+\.\d+\.\d+-dev\.[1-9]\d*',version), 'CI-DEV-001: Invalid development version')
        write_versions(project, version)
    arch=os.environ['ARCH']
    name=os.environ['VARIANT']
    scope=f'{name}-{arch}-{mode}-{digest(Path(spec["variants"][name]))[7:23]}'
    if mode=='fixture':
        scope += '-'+commit
    created=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    labels={'created':created,'version':version,'revision':commit,'source':'https://github.com/'+repo,'licenses':spec['license']}
    if spec.get('channel_title'):
        labels['title'] = project['name'] + (' dev' if mode == 'dev' else '')
    args=['docker','buildx','build','--platform','linux/'+arch,'--file',spec['variants'][name],
          '--cache-from','type=gha,scope='+scope,'--cache-to','type=gha,mode=max,scope='+scope,
          '--provenance=false','--output','type=oci,dest=image.tar']
    from ubuntu import build_options, probe
    plan = json.loads(os.getenv('UBUNTU_PLAN') or '{}')
    decision = plan[name+'/'+arch] if plan and mode=='stable' else None
    args += build_options(spec,decision)
    for k,v in labels.items():
        args+=['--label','org.opencontainers.image.'+k+'='+v]
    import ubuntu_stages as stages
    parts = stages.stages(spec,name) if mode in ('stable','fixture') else []
    planned = (decision or {}).get('stages', [])
    require(not planned or parts, 'CI-APT-018: Ubuntu stage count changed')
    if parts:
        records = stages.build(args,parts,planned,arch)
    else:
        sp.run(args+['.'],check=True)
    ref='oci-archive:image.tar'
    info=json.loads(run('skopeo','inspect',ref))
    require(info['Architecture']==arch and all(info['Labels'].get('org.opencontainers.image.'+k)==v
            for k,v in labels.items()),'CI-OCI-001: Invalid architecture or OCI labels')
    run('skopeo','copy',ref,'docker-daemon:local/test:ci')
    if parts:
        actual = run('docker','run','--rm','--network=none','--entrypoint','/bin/cat',
                     'local/test:ci','/var/lib/dpkg/status')
        require(stages.inventory(info['Labels']) == records and
                stages.installed(actual,arch) == records[-1]['packages'],
                'CI-APT-023: Final image differs from the package inventory')
    if (decision and decision['refresh']) or mode == 'fixture':
        require(not probe('local/test:ci'), 'CI-APT-012: Pending upgrades in rebuilt image')
    sp.run(['bash','-euo','pipefail','-c',project['commands']['test']],env=dict(os.environ,IMAGE='local/test:ci'),check=True)
    Path('metadata.json').write_text(json.dumps(dict(digest=info['Digest'],archive=digest(Path('image.tar')),
        commit=commit,variant=name,arch=arch)))


def publish():
    gate = None
    if mode=='dev':
        require(api('git/ref/heads/dev')['object']['sha']==commit,'CI-OCI-002: Stale dev image')
    else:
        require(re.fullmatch(r'v\d+\.\d+\.\d+',version) and mode=='stable','CI-OCI-003: Wrong release mode')
        gate = Evidence(project, commit, repo)
        gate.check()
    run('docker','login','ghcr.io','-u',os.environ['GITHUB_ACTOR'],'--password-stdin',input=os.environ['GH_TOKEN'])
    results={}
    for variant in spec['variants']:
        image=registry+('' if variant=='default' else '-'+variant)
        refs=[]
        for target in matrix():
            if target['variant']!=variant:
                continue
            arch=target['arch']
            folder=archive_folder(Path('images'), variant, arch, len(matrix()))
            item=json.loads((folder/'metadata.json').read_text())
            tar=folder/'image.tar'
            require((variant,arch,commit,digest(tar))==(item['variant'],item['arch'],item['commit'],item['archive']),'CI-OCI-004: Image mismatch')
            if gate:
                gate.archive(variant, arch, item)
                gate.check()
            ref=image+'@'+item['digest']
            run('skopeo','copy','--preserve-digests','oci-archive:'+str(tar),'docker://'+ref)
            refs.append(ref)
        tags=['dev'] if mode=='dev' else [version,commit]
        if gate:
            gate.check()
        run('docker','buildx','imagetools','create',*[v for tag in tags for v in ['-t',image+':'+tag]],*refs)
        def verify(tag):
            require(manifests(image,tag)==sorted(refs),'CI-OCI-005: Wrong manifest')
        for ref in refs:
            check_pull(ref)
        for tag in tags:
            verify(tag)
        if mode=='stable' and os.getenv('DEFER_LATEST')!='true':
            gate.check()
            run('docker','buildx','imagetools','create','-t',image+':latest',image+':'+version)
            verify('latest')
        results[image]=refs
    Path('images.json').write_text(json.dumps(results))


def promote():
    from registry import verified_targets
    records = Path('images.json')
    latest = api('releases/latest')
    targets = verified_targets(latest, records, version, commit, registry, spec['variants'])
    gate = Evidence(project, commit, repo)
    gate.targets(targets)
    run('docker','login','ghcr.io','-u',os.environ['GITHUB_ACTOR'],'--password-stdin',input=os.environ['GH_TOKEN'])
    for image, refs in targets.items():
        require(api('releases/latest')['id']==latest['id'], 'CI-OCI-006: A newer release exists')
        gate.check()
        run('docker','buildx','imagetools','create','-t',image+':latest',image+':'+version)
        require(manifests(image,'latest')==sorted(refs),'CI-OCI-007: Wrong promoted manifest')


if __name__=='__main__':
    if sys.argv[1]=='plan':
        output(matrix=json.dumps(matrix()))
    elif sys.argv[1]=='build':
        build()
    elif sys.argv[1]=='promote':
        promote()
    elif sys.argv[1]=='publish':
        publish()
