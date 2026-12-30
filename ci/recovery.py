"""Reconcile a draft or an independently reproduced crash. Never remove a stable tag."""
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
from assets import api, digest, digests, releases, repo
from project import changed, git, output, read, require, run
from release import VERSION, draft_state, npm_versions, reservation_at


def cancel(rid, commit):
    require(re.fullmatch('[a-f0-9]{40}',commit), 'CI-RECOVERY-002: Invalid commit')
    if rid == 0:
        s = reservation_at(commit)
        require(s and not any(item['tag_name']==s['tag'] or item.get('target_commitish')==commit
                              for item in releases()), 'CI-RECOVERY-001: Expected a tag without a draft')
        r = None
    else:
        r=api(f'releases/{rid}')
        s=draft_state(r)
        require(r['draft'] and s and s['commit']==commit==r['target_commitish']
                and r['tag_name']==s['tag'] and VERSION.fullmatch(s['tag']), 'CI-RECOVERY-001: Not the requested draft')
        if 'id' not in s:
            require(reservation_at(commit) == s and not r['assets'] and r['author']['login']=='github-actions[bot]',
                    'CI-RECOVERY-002: Unverified incomplete draft')
        else:
            require(s['id']==rid,'CI-RECOVERY-001: Draft ID changed')
    ref=f"reserved/{s['mode']}/{s['source']}/{s['tag']}"
    require(s['ref']==ref and git('rev-parse',ref+'^{commit}')==commit,'CI-RECOVERY-002: Reservation mismatch')
    main = api('git/ref/heads/main')['object']['sha']
    incomplete = 'id' not in s
    unchanged = main == s['source'] or (incomplete and git('merge-base', commit, main) == s['source']
                                        and not changed(s['source'], main))
    require(unchanged and not git('tag','-l',s['tag']) and not s.get('deployed') and not s.get('deploying'),
            'CI-RECOVERY-003: Reconcile deployment first')
    original=api(f"actions/runs/{int(s['run'])}")
    require(original['status']=='completed' and original['head_sha']==s['source'] and
            original['head_branch']=='main' and original['path']=='.github/workflows/release.yml',
            'CI-RELEASE-001: Run still active or changed')
    if incomplete:
        # Only a run that stopped before preparation finished can leave a pristine tag.
        jobs = api(f"actions/runs/{int(s['run'])}/jobs?filter=all&per_page=100")
        preparations = [j for j in jobs['jobs'] if j['name'].split(' / ')[-1] == 'prepare']
        require(len(jobs['jobs']) == jobs['total_count'] and preparations and
                all(job['conclusion'] in ('failure','cancelled','timed_out') for job in preparations),
                'CI-RECOVERY-025: Confirm the original run stopped before publication')
    p=read()
    require(s['tag'] not in npm_versions(p), 'CI-RELEASE-002: Version already published on npm')
    if p['profile']=='docker':
        from registry import require_absent
        for variant in p['docker']['variants']:
            image='ghcr.io/'+repo.lower()+('' if variant=='default' else '-'+variant)
            for tag in (s['tag'],commit):
                require_absent(image,tag)
    require(not r or digests(r)==s.get('assets',{}),'CI-RECOVERY-004: Check partial uploads')
    unchanged = api(f'releases/{rid}')==r if r else not any(
        item['tag_name']==s['tag'] or item.get('target_commitish')==commit for item in releases())
    require(unchanged and api('git/ref/heads/main')['object']['sha'] == main
            and not git('ls-remote','--tags','origin','refs/tags/'+s['tag'])
            and api('git/ref/tags/'+ref)['object']['sha']==commit, 'CI-RELEASE-003: Reservation changed during cancellation')
    if r:
        api(f'releases/{rid}','DELETE')
    api('git/refs/tags/'+ref,'DELETE')


def identity(release):
    require(not release['draft'] and not release['prerelease'] and VERSION.fullmatch(release['tag_name']),
            'CI-RECOVERY-005: Expected a published stable release')
    sha=git('rev-parse',release['tag_name']+'^{commit}')
    return dict(rid=release['id'],tag=release['tag_name'],sha=sha,assets=digests(release))


def select(tag):
    require(VERSION.fullmatch(tag),'CI-RECOVERY-006: Invalid tag')
    current=api('releases/latest')
    require(current['tag_name']==tag,'CI-RECOVERY-007: Preserve newer releases')
    prior=max((r for r in releases() if not r['draft'] and not r['prerelease'] and
               VERSION.fullmatch(r['tag_name']) and r['published_at']<current['published_at']),
              key=lambda r: r['published_at'], default=None)
    return dict(bad=identity(current),prior=identity(prior) if prior else None)


def fetch(record,name,folder):
    require(name in record['assets'],'CI-RECOVERY-008: Missing verified asset '+name)
    path=Path(folder)/name
    path.parent.mkdir(exist_ok=True)
    run('gh','release','download',record['tag'],'--repo',repo,'-p',name,'--dir',folder)
    require(digest(path)==record['assets'][name],'CI-RECOVERY-009: Wrong published bytes')
    return path


def container_probe(record,variant,script=None):
    images=json.loads(fetch(record,'images.json',record['tag']).read_text())
    require(variant in images and variant.startswith('ghcr.io/'+repo.lower()),'CI-RECOVERY-010: Unknown image')
    from registry import manifests
    require(manifests(variant,record['tag'])==sorted(images[variant]),'CI-RECOVERY-011: Changed index')
    image=variant+':'+record['tag']
    if script:
        arch = os.environ['PROBE_ARCH']
        index = json.loads(run('skopeo','inspect','--no-creds','--raw','docker://'+image))
        matches = [variant+'@'+m['digest'] for m in index['manifests']
                   if m['platform']['os']=='linux' and m['platform']['architecture']==arch]
        require(arch in ('amd64','arm64') and len(matches)==1 and matches[0] in images[variant]
                and re.fullmatch(re.escape(variant)+r'@sha256:[0-9a-f]{64}',matches[0]),
                'CI-RECOVERY-026: Missing verified native image')
        run('docker','pull',matches[0])
        env = {k:os.environ[k] for k in ('PATH','HOME','RUNNER_TEMP') if k in os.environ}
        return sp.run(['bash',script,matches[0]],env=env,timeout=240).returncode
    run('docker','pull',image)
    result=sp.run(['docker','run','--rm','--network=none','--read-only',image],timeout=45)
    return result.returncode


def probe(p,record,kind,session=None):
    if kind in ('apk','foss-apk'):
        suffix = '-foss' if kind == 'foss-apk' else ''
        name=p['name']+suffix+'-'+record['tag'][1:]+'.apk'
        path=fetch(record,name,record['tag'])
        app=p['id'] + ('.foss' if suffix else '')
        run('adb','install',str(path))
        run('adb','logcat','-c')
        run('adb','shell','am','start','-W','-n',app+'/'+p['id']+p['android']['activity'])
        run('sleep','6')
        logs=run('adb','logcat','-b','crash','-d')
        alive=sp.run(['adb','shell','pidof',app]).returncode==0
        run('adb','uninstall',app)
        if 'FATAL EXCEPTION:' in logs and ('Process: '+app+', PID:') in logs and not alive:
            return 134
        require(alive and not logs.strip(), 'CI-RECOVERY-012: Inconclusive startup')
        return 0
    if kind=='docker':
        return container_probe(record,os.environ['IMAGE'],p.get('docker',{}).get('probe'))
    name=p['name']+'-x86_64.'+kind
    require(session in ('wayland','x11'),'CI-RECOVERY-024: Unknown display session')
    path=fetch(record,name,record['tag']+'-'+session)
    env={k:v for k,v in os.environ.items() if not k.startswith(('GH_','GITHUB_','ACTIONS_'))}
    if kind=='flatpak':
        env['FLATPAK_USER_DIR']=str(path.parent.resolve()/'flatpak')
        run('flatpak','remote-add','--user','--if-not-exists','flathub',
            'https://dl.flathub.org/repo/flathub.flatpakrepo',env=env)
        run('flatpak','install','--user','--noninteractive','--bundle',str(path),env=env)
    else:
        path.chmod(0o755)
        env['APPIMAGE_EXTRACT_AND_RUN']='1'
    env['X11_TITLE']=p['desktop']['title']
    script=Path(__file__).resolve().parents[1]/'desktop/gui.sh'
    target=p['id']+'//stable' if kind=='flatpak' else str(path.resolve())
    command=['dbus-run-session','--']
    if session=='x11':
        command+=['xvfb-run','-a']
    return sp.run([*command,'sh',str(script),kind.lower(),session,target],env=env,timeout=75).returncode


def failed_launches(tag):
    run_id = int(os.environ.get('VERIFY_RUN') or 0)
    attempt = int(os.environ.get('VERIFY_ATTEMPT') or 0)
    reason = 'CI-RECOVERY-023: No failed native launch in the original verification run'
    require(run_id > 0 and attempt > 0, reason)
    run_path = f'actions/runs/{run_id}'
    original = api(run_path)
    require(original['path'] == '.github/workflows/verify-packages.yml'
            and original['event'] == 'workflow_dispatch' and original['head_branch'] == 'main'
            and original['head_repository']['full_name'] == repo
            and original['display_title'] == tag and original['run_attempt'] == attempt
            and original['conclusion'] == 'failure', reason)
    jobs = api(f'{run_path}/attempts/{attempt}/jobs?per_page=100')['jobs']
    targets = set()
    for job in jobs:
        match = re.fullmatch(r'native \((appimage|flatpak), (wayland|x11)\)', job['name'].split(' / ')[-1])
        if match and job['conclusion'] == 'failure' and any(
                step['name'] == 'Launch without the other display server' and step['conclusion'] == 'failure'
                for step in job['steps']):
            targets.add(('AppImage' if match[1] == 'appimage' else 'flatpak', match[2]))
    require(targets, reason)
    return sorted(targets)


def confirm(p,tag):
    evidence=select(tag)
    if p['profile']=='desktop':
        targets=failed_launches(tag)
    elif p.get('android', {}).get('flavors'):
        targets=[('apk', None), ('foss-apk', None)]
    else:
        targets=[({'docker':'docker','android':'apk'}[p['profile']], None)]
    for kind,session in targets:
        code=probe(p,evidence['bad'],kind,session)
        if kind == 'docker' and p['docker'].get('probe'):
            require(evidence['prior'] and code == 42, 'CI-RECOVERY-027: No confirmed service failure')
            evidence['arch'] = os.environ['PROBE_ARCH']
        elif code not in (-6,-11,134,139):
            continue
        if evidence['prior']:
            require(probe(p,evidence['prior'],kind,session)==0,'CI-RECOVERY-013: No working baseline')
        evidence.update(signal=code,kind=kind)
        if session:
            evidence['session']=session
        output(evidence=json.dumps(evidence,sort_keys=True))
        return
    raise ValueError('CI-RECOVERY-014: Crash not independently reproduced')


def verified():
    a,b=os.environ['FIRST'],os.environ['SECOND']
    require(a and a==b,'CI-RECOVERY-015: Inconsistent evidence')
    data=json.loads(a)
    kind=data.pop('kind')
    require(kind in ('AppImage','flatpak','docker','apk','foss-apk'),'CI-RECOVERY-016: Invalid format')
    if kind in ('AppImage','flatpak'):
        require(data.pop('session',None) in ('wayland','x11'),'CI-RECOVERY-024: Unknown display session')
    if kind=='docker' and 'arch' in data:
        require(data.pop('arch')==os.environ['PROBE_ARCH'] in ('amd64','arm64') and data['prior']
                and data.pop('signal')==42, 'CI-RECOVERY-027: No confirmed service failure')
    else:
        require(data.pop('signal') in (-6,-11,134,139),'CI-RECOVERY-017: Unconfirmed failure')
    require(data==select(data['bad']['tag']),'CI-RECOVERY-018: Live release changed')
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
        run('docker','login','ghcr.io','-u',os.environ['GITHUB_ACTOR'],'--password-stdin',input=os.environ['GH_TOKEN'])
        restore_images(bad,previous,json.loads(fetch(bad,'images.json','failed').read_text()),
                       json.loads(fetch(previous,'images.json','good').read_text()) if previous else {})
    elif previous and p['profile']=='desktop':
        key=p['desktop']['key']
        for name in ('summary','summary.sig',key):
            run('curl','-fsSL','--retry','5',p['desktop']['url']+name,'-o',name)
        run('sha256sum','-c','pages.sha256')
    if previous:
        api(f"releases/{previous['rid']}",'PATCH',dict(make_latest='true'))
        require(identity(api('releases/latest'))==previous,'CI-RECOVERY-019: Failed to restore Latest')
        if p['profile']=='desktop':
            for arch in p['architectures']:
                fetch(previous,p['name']+'-'+arch+'.AppImage.zsync','restored')
    require(identity(api(f"releases/{bad['rid']}"))==bad,'CI-RECOVERY-020: Changed release')
    api(f"releases/{bad['rid']}",'DELETE')
    require(not any(r['id']==bad['rid'] for r in releases()),'CI-RECOVERY-021: Withdrawal incomplete')
    require(api('git/ref/tags/'+bad['tag'])['object']['sha']==bad['sha'],'CI-RECOVERY-022: Stable tag changed')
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
