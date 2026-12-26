"""Verify and restore GHCR indexes. Never delete an index with unrelated tags."""
import hashlib
import json
import re
import subprocess as sp
from assets import digest, digests, repo
from project import require, run


def archive_folder(root, variant, arch, count):
    # download-artifact flattens a single match even with merge-multiple disabled.
    folder = root / f'oci-{variant}-{arch}'
    if count == 1 and not folder.exists():
        folder = root
    require(all((folder / f).is_file() and not (folder / f).is_symlink()
                for f in ('metadata.json', 'image.tar')), 'Missing OCI files')
    return folder


def manifests(image, tag):
    raw=run('skopeo','inspect','--no-creds','--raw',f'docker://{image}:{tag}')
    return sorted(image+'@'+m['digest'] for m in json.loads(raw)['manifests'])


def check_pull(ref):
    require(re.fullmatch(r'ghcr.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}',ref), 'Invalid OCI reference')
    run('skopeo','copy','--src-no-creds','--preserve-digests','docker://'+ref,'dir:anonymous')
    import shutil
    shutil.rmtree('anonymous')


def verified_targets(release, file, version, commit, registry, variants):
    require(not release['draft'] and not release['prerelease'] and release['tag_name']==version
            and release['target_commitish']==commit and digests(release)['images.json']==digest(file),
            'Published transaction changed')
    targets=json.loads(file.read_text())
    require(set(targets)=={registry+('' if k=='default' else '-'+k) for k in variants}, 'Wrong image set')
    for image,refs in targets.items():
        require(refs and manifests(image,version)==sorted(refs)==manifests(image,commit),'Version mismatch')
    return targets


def require_absent(image, tag):
    result=sp.run(['skopeo','inspect','--no-creds','--raw',f'docker://{image}:{tag}'],
                  capture_output=True,text=True)
    require(result.returncode and 'manifest unknown' in result.stderr.lower(),
            'CI-DOCKER-004: Cannot confirm absence of '+image+':'+tag)


def can_retire(item, tag, sha, digest, suspend=False):
    tags=set(item['metadata']['container']['tags'])
    expected={tag,sha,'latest'} if suspend else {tag,sha}
    return item['name']==digest and expected==tags


def restore(bad, good, current, previous):
    require(current and (set(current)==set(previous) if good else not previous), 'Unknown fallback')
    planned=[]
    owner,slug=repo.lower().split('/')
    for image, refs in current.items():
        package=image.removeprefix('ghcr.io/'+owner+'/')
        require(image=='ghcr.io/'+owner+'/'+package and
                re.fullmatch(re.escape(slug)+r'(?:-[a-z0-9-]+)?',package),'Wrong registry target')
        require(manifests(image,bad['tag'])==sorted(refs)==manifests(image,bad['sha']), 'Changed version')
        live=manifests(image,'latest')
        if good:
            require(manifests(image,good['tag'])==sorted(previous[image]), 'Unverified fallback')
            require(live in (sorted(refs),sorted(previous[image])), 'Preserve newer channels')
            for ref in previous[image]:
                check_pull(ref)
        else:
            require(live==sorted(refs), 'Preserve newer channels')
        raw=sp.check_output(['skopeo','inspect','--no-creds','--raw','docker://'+image+':'+bad['tag']])
        digest='sha256:'+hashlib.sha256(raw).hexdigest()
        planned.append((image,package,digest,sorted(refs)))
    for image,package,digest,refs in planned:
        if good:
            if manifests(image,'latest')==refs:
                run('docker','buildx','imagetools','create','-t',image+':latest',image+':'+good['tag'])
            require(manifests(image,'latest')==sorted(previous[image]), 'Preserve newer channels')
        path=f'/user/packages/container/{package}/versions'
        items=sum(json.loads(run('gh','api','--paginate','--slurp',path+'?per_page=100')),[])
        matching=[i for i in items if can_retire(i,bad['tag'],bad['sha'],digest,suspend=not good)]
        require(len(matching)==1,'Shared or unverifiable index. Do not remove it.')
        target=path+'/'+str(matching[0]['id'])
        require(can_retire(json.loads(run('gh','api',target)),bad['tag'],bad['sha'],digest,suspend=not good),
                'Image tags changed during withdrawal')
        run('gh','api','--method','DELETE',target)
        for tag in [bad['tag'],bad['sha']] + ([] if good else ['latest']):
            require_absent(image,tag)
