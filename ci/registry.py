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


def can_retire(item, tag, sha, digest):
    tags=set(item['metadata']['container']['tags'])
    return item['name']==digest and {tag,sha}==tags


def restore(bad, good, current, previous):
    require(current and set(current)==set(previous), 'Unknown fallback')
    owner,slug=repo.lower().split('/')
    for image, refs in current.items():
        package=image.removeprefix('ghcr.io/'+owner+'/')
        require(image=='ghcr.io/'+owner+'/'+package and
                re.fullmatch(re.escape(slug)+r'(?:-[a-z0-9-]+)?',package),'Wrong registry target')
        require(manifests(image,bad['tag'])==sorted(refs)==manifests(image,bad['sha']), 'Changed version')
        require(manifests(image,good['tag'])==sorted(previous[image]), 'Unverified fallback')
        for ref in previous[image]:
            check_pull(ref)
        raw=sp.check_output(['skopeo','inspect','--no-creds','--raw','docker://'+image+':'+bad['tag']])
        digest='sha256:'+hashlib.sha256(raw).hexdigest()
        if manifests(image,'latest')==sorted(refs):
            run('docker','buildx','imagetools','create','-t',image+':latest',image+':'+good['tag'])
        require(manifests(image,'latest')==sorted(previous[image]), 'Preserve newer channels')
        path=f'/user/packages/container/{package}/versions'
        items=sum(json.loads(run('gh','api','--paginate','--slurp',path+'?per_page=100')),[])
        matching=[i for i in items if can_retire(i,bad['tag'],bad['sha'],digest)]
        require(len(matching)==1,'Shared or unverifiable index. Do not remove it.')
        run('gh','api','--method','DELETE',path+'/'+str(matching[0]['id']))
        for tag in (bad['tag'],bad['sha']):
            result=sp.run(['skopeo','inspect','--no-creds','--raw',f'docker://{image}:{tag}'],capture_output=True,text=True)
            require(result.returncode and 'manifest unknown' in result.stderr.lower(),'Unknown residual availability')
