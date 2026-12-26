"""Reconcile a draft or an independently reproduced crash. Never remove a stable tag."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
from assets import api, digest, digests, releases, repo
from project import git, output, read, require, run
from release import VERSION, draft_state


def cancel(rid, commit):
    r=api(f'releases/{rid}')
    s=draft_state(r)
    require(r['draft'] and s and s['id']==rid and s['commit']==commit==r['target_commitish']
            and r['tag_name']==s['tag'] and VERSION.fullmatch(s['tag']), 'Not the requested draft')
    ref=f"reserved/{s['mode']}/{s['source']}/{s['tag']}"
    require(s['ref']==ref and git('rev-parse',ref+'^{commit}')==commit,'Reservation mismatch')
    require(not git('tag','-l',s['tag']) and not s.get('deployed') and not s.get('deploying')
            and api('git/ref/heads/main')['object']['sha']==s['source'],'Reconcile deployment first')
    require(api(f"actions/runs/{int(s['run'])}")['status']=='completed','Run still active')
    require(digests(r)==s.get('assets',{}),'Check partial uploads')
    api(f'releases/{rid}','DELETE')
    api('git/refs/tags/'+ref,'DELETE')


def identity(release):
    require(not release['draft'] and not release['prerelease'] and VERSION.fullmatch(release['tag_name']),
            'Expected a published stable release')
    sha=git('rev-parse',release['tag_name']+'^{commit}')
    return dict(rid=release['id'],tag=release['tag_name'],sha=sha,assets=digests(release))


def select(tag):
    require(VERSION.fullmatch(tag),'Invalid tag')
    current=api('releases/latest')
    require(current['tag_name']==tag,'Preserve newer releases')
    prior=next((r for r in releases() if not r['draft'] and not r['prerelease'] and
                r['published_at']<current['published_at']),None)
    return dict(bad=identity(current),prior=identity(prior) if prior else None)


def fetch(record,name,folder):
    require(name in record['assets'],'Missing verified asset '+name)
    path=Path(folder)/name
    path.parent.mkdir(exist_ok=True)
    run('gh','release','download',record['tag'],'--repo',repo,'-p',name,'--dir',folder)
    require(digest(path)==record['assets'][name],'Wrong published bytes')
    return path


def container_probe(record,variant):
    images=json.loads(fetch(record,'images.json',record['tag']).read_text())
    require(variant in images and variant.startswith('ghcr.io/'+repo.lower()),'Unknown image')
    from registry import manifests
    require(manifests(variant,record['tag'])==sorted(images[variant]),'Changed index')
    image=variant+':'+record['tag']
    run('docker','pull',image)
    result=sp.run(['docker','run','--rm','--network=none','--read-only',image],timeout=45)
    return result.returncode


def probe(p,record,kind):
    if kind=='apk':
        name=p['name']+'-'+record['tag'][1:]+'.apk'
        path=fetch(record,name,record['tag'])
        app=p['id']
        run('adb','install',str(path))
        run('adb','logcat','-c')
        run('adb','shell','am','start','-W','-n',app+'/'+app+p['android']['activity'])
        run('sleep','6')
        logs=run('adb','logcat','-b','crash','-d')
        alive=sp.run(['adb','shell','pidof',app]).returncode==0
        run('adb','uninstall',app)
        if 'FATAL EXCEPTION:' in logs and ('Process: '+app+', PID:') in logs and not alive:
            return 134
        require(alive and not logs.strip(), 'Inconclusive startup')
        return 0
    if kind=='docker':
        return container_probe(record,os.environ['IMAGE'])
    name=p['name']+'-x86_64.'+kind
    path=fetch(record,name,record['tag'])
    env={k:v for k,v in os.environ.items() if not k.startswith(('GH_','GITHUB_','ACTIONS_'))}
    if kind=='flatpak':
        env['FLATPAK_USER_DIR']=str(path.parent.resolve()/'flatpak')
        run('flatpak','remote-add','--user','--if-not-exists','flathub',
            'https://dl.flathub.org/repo/flathub.flatpakrepo',env=env)
        run('flatpak','install','--user','--noninteractive','--bundle',str(path),env=env)
        args=['flatpak','run',p['id']]
    else:
        path.chmod(0o755)
        env['APPIMAGE_EXTRACT_AND_RUN']='1'
        args=[str(path)]
    return sp.run(args+['--once'],env=env,capture_output=True,timeout=45).returncode


def confirm(p,tag):
    evidence=select(tag)
    for kind in {'docker':['docker'],'android':['apk']}.get(p['profile'],['AppImage','flatpak']):
        code=probe(p,evidence['bad'],kind)
        if code not in (-6,-11,134,139):
            continue
        if evidence['prior']:
            require(probe(p,evidence['prior'],kind)==0,'No working baseline')
        evidence.update(signal=code,kind=kind)
        output(evidence=json.dumps(evidence,sort_keys=True))
        return
    raise ValueError('Crash not independently reproduced')


def verified():
    a,b=os.environ['FIRST'],os.environ['SECOND']
    require(a and a==b,'Inconsistent evidence')
    data=json.loads(a)
    require(data.pop('kind') in ('AppImage','flatpak','docker','apk'),'Invalid format')
    require(data.pop('signal') in (-6,-11,134,139),'Unconfirmed failure')
    require(data==select(data['bad']['tag']),'Live release changed')
    return data


def restore(p):
    data=verified()
    previous=data['prior']
    if not previous:
        Path('flatpak-repo').mkdir()
        Path('flatpak-repo/index.html').write_text('Downloads suspended.')
        output(sign='false')
        return
    for arch in p['architectures']:
        fetch(previous,p['name']+'-'+arch+'.flatpak','dist')
    output(sign='true')


def withdraw(p):
    data=verified()
    bad=data['bad']
    previous=data['prior']
    if p['profile']=='docker':
        from registry import restore as restore_images
        require(previous,'No safe image fallback')
        run('docker','login','ghcr.io','-u',os.environ['GITHUB_ACTOR'],'--password-stdin',input=os.environ['GH_TOKEN'])
        restore_images(bad,previous,json.loads(fetch(bad,'images.json','failed').read_text()),
                       json.loads(fetch(previous,'images.json','good').read_text()))
    elif previous and p['profile']=='desktop':
        key=p['desktop']['key']
        for name in ('summary','summary.sig',key):
            run('curl','-fsSL','--retry','5',p['desktop']['url']+name,'-o',name)
        run('sha256sum','-c','pages.sha256')
    if previous:
        api(f"releases/{previous['rid']}",'PATCH',dict(make_latest='true'))
        require(identity(api('releases/latest'))==previous,'Failed to restore Latest')
        if p['profile']=='desktop':
            fetch(previous,p['name']+'-x86_64.AppImage.zsync','restored')
    require(identity(api(f"releases/{bad['rid']}"))==bad,'Changed release')
    api(f"releases/{bad['rid']}",'DELETE')
    require(not any(r['id']==bad['rid'] for r in releases()),'Withdrawal incomplete')
    require(api('git/ref/tags/'+bad['tag'])['object']['sha']==bad['sha'],'Stable tag changed')
    print('::warning::Retired '+bad['tag']+'. Copies already downloaded may remain in use.')


if __name__=='__main__':
    p=read()
    task=sys.argv[1]
    if task=='cancel':
        cancel(int(os.environ['RID']),os.environ['COMMIT'])
    elif task=='probe':
        confirm(p,os.environ['TAG'])
    elif task=='restore':
        restore(p)
    elif task=='withdraw':
        withdraw(p)
