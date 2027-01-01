"""Version transactions. A reservation pins the source even if the default branch moves."""
from datetime import datetime, timezone, date
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import tomllib
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from assets import api, cleanup, digests, digest, dist, files, releases, repo, upload
from evidence import Evidence, premerge_records, read_file
from project import PROGRAM_PATHS, ROOT, changed, git, output, read, require, run

VERSION = re.compile(r'v(\d+)\.(\d+)\.(\d+)')
source = os.getenv('GITHUB_SHA')
mode = os.getenv('BUMP')
event = os.getenv('GITHUB_EVENT_NAME')


def development_base():
    published = any(not r['draft'] and not r['prerelease'] for r in releases())
    tag = api('releases/latest')['tag_name'] if published else 'v0.0.0'
    require(VERSION.fullmatch(tag), 'CI-PUBLISH-001: Invalid stable version')
    return tag[1:]


def development_version():
    base = development_base()
    # Only count program commits on dev. Sync merges and maintenance reuse the number.
    count = int(git('rev-list', '--count', '--first-parent', '--no-merges',
                    'origin/main..HEAD', '--', *PROGRAM_PATHS))
    require(count > 0, 'CI-PUBLISH-002: No development commits')
    return f'{base}-dev.{count}'


def npm_versions(p):
    if p.get('profile') != 'library' or p.get('ecosystem') != 'npm':
        return []
    manifest = Path('package.json')
    if not manifest.is_file():
        return []
    name = json.loads(manifest.read_text())['name']
    url = 'https://registry.npmjs.org/' + urllib.parse.quote(name, safe='')
    req = urllib.request.Request(url, headers={'User-Agent': 'yrmuq CI release allocation'})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return []
        raise
    return ['v' + ver for ver in data.get('versions', {})]


def allocate(last, mode, occupied):
    valid = [tuple(map(int,m.groups())) for t in occupied if (m:=VERSION.fullmatch(t.split('/')[-1]))]
    if not last:
        require(not valid,'CI-PUBLISH-003: Ambiguous prior version history')
        return 'v1.0.0' if mode=='major' else 'v0.1.0'
    major, minor, patch = map(int, VERSION.fullmatch(last).groups())
    if mode in ('patch','weekly'):
        v = (major,minor,1+max([patch]+[z for x,y,z in valid if (x,y)==(major,minor)]))
    elif mode=='major':
        v = (major+1,0,0)
    else:
        require(mode=='minor','CI-PUBLISH-004: Unknown release mode')
        v = (major,minor+1,0)
    require(v not in valid, 'CI-PUBLISH-005: Version occupied')
    return 'v%d.%d.%d' % v


def update_metainfo(text, app_id, value, release_date=None):
    root = ET.fromstring(text)
    require(root.tag == 'component' and root.findtext('id') == app_id, 'CI-PUBLISH-006: Wrong Flatpak identity')
    require(len(root.findall('releases')) == 1 and text.count('<releases>') == 1,
            'CI-PUBLISH-007: Missing or ambiguous Flatpak release history')
    prior = [item.get('version') for item in root.findall('releases/release')]
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:-dev\.[1-9]\d*)?', value), 'CI-PUBLISH-008: Invalid application version')
    if prior and value == prior[0]:
        return text
    require(value not in prior, 'CI-PUBLISH-009: Duplicate Flatpak version')
    stamp = f' date="{date.fromisoformat(release_date).isoformat()}"' if release_date else ''
    return text.replace('<releases>', f'<releases>\n    <release version="{value}"{stamp}/>', 1)


def write_versions(p, value, release_date=None):
    for path in p['versions']:
        f=Path(path)
        text=f.read_text()
        if f.name=='VERSION':
            text=value+'\n'
        elif f.name.endswith('.metainfo.xml') and p.get('profile') == 'desktop':
            text = update_metainfo(text, p['id'], value, release_date)
        elif f.name in ['Cargo.toml','Cargo.lock']:
            manifest=tomllib.loads(f.with_name('Cargo.toml').read_text())
            if 'package' in manifest:
                key=re.escape(manifest['package']['name'])
                prefix=r'\[package\]\n(?:[^\[]*?\n)?' if f.suffix=='.toml' else r'\[\[package\]\]\nname = "'+key+r'"\n'
                text,count=re.subn('('+prefix+r'version = ")[^"]+(")',r'\g<1>'+value+r'\2',text)
                require(count==1,'CI-PUBLISH-010: Version field missing or ambiguous: '+path)
            else:
                members=manifest.get('workspace',{}).get('members',[])
                require(members,'CI-PUBLISH-010: Version field missing or ambiguous: '+path)
                if f.suffix=='.toml':
                    text,count=re.subn(r'(\[workspace\.package\]\n(?:[^\[]*?\n)?version = ")[^"]+(")',r'\g<1>'+value+r'\2',text)
                    require(count==1,'CI-PUBLISH-010: Version field missing or ambiguous: '+path)
                else:
                    names=[tomllib.loads((f.parent/member/'Cargo.toml').read_text())['package']['name'] for member in members]
                    for name in names:
                        text,count=re.subn(r'(\[\[package\]\]\nname = "'+re.escape(name)+r'"\nversion = ")[^"]+(")',r'\g<1>'+value+r'\2',text)
                        require(count==1,'CI-PUBLISH-010: Version field missing or ambiguous: '+path)
        elif f.name in ('package.json','package-lock.json'):
            metadata=json.loads(text)
            metadata['version']=value
            if 'packages' in metadata:
                metadata['packages']['']['version']=value
            text=json.dumps(metadata,indent=2,ensure_ascii=False)+'\n'
        else:
            raise ValueError('CI-PUBLISH-011: Unsupported version field '+path)
        f.write_text(text)


def update(p, value, reservation=None):
    write_versions(p, value, (reservation or {}).get('date'))
    git('add','--',*p['versions'])
    message = ['-m', 'Reservation: '+json.dumps(reservation, sort_keys=True)] if reservation else []
    git('commit','-m','Version '+value, *message)


def reservation_at(commit):
    # A tag push can succeed even when no draft has been created yet.
    body = git('show', '-s', '--format=%b', commit)
    if not body.startswith('Reservation: '):
        return None
    state = json.loads(body.removeprefix('Reservation: '))
    require(state.get('schema') == 1 and VERSION.fullmatch(state['tag'])
            and state['mode'] in ('minor', 'major', 'patch', 'weekly')
            and re.fullmatch('[a-f0-9]{40}', state['source'])
            and re.fullmatch('[a-f0-9]{40}', state['revision'])
            and state['run'].isdigit() and 'id' not in state and 'commit' not in state
            and state['ref'] == f"reserved/{state['mode']}/{state['source']}/{state['tag']}"
            and git('show', '-s', '--format=%P', commit) == state['source']
            and git('show', '-s', '--format=%s', commit) == 'Version '+state['tag'][1:],
            'CI-PUBLISH-038: Invalid reservation record')
    return dict(state, commit=commit)


def open_draft(state):
    tag = state['tag']
    r = api('releases', 'POST', dict(draft=True, tag_name=tag, target_commitish=state['commit'],
                                     name=tag, body=json.dumps(state)))
    save(state, id=r['id'])
    return state


def resume_partial(tags, pending, records):
    if int(os.getenv('GITHUB_RUN_ATTEMPT','1')) <= 1 or len(pending) > 1:
        return None
    draft = pending[0] if pending else None
    if draft and (not (saved := draft_state(draft)) or 'id' in saved):
        return None
    candidates = [ref for ref in tags if ref.startswith(f'reserved/{mode}/{source}/') and
                  ref.split('/')[-1] not in tags]
    if not candidates:
        return None
    require(len(candidates) == 1, 'CI-PUBLISH-016: Ambiguous reservations')
    ref = candidates[0]
    commit = git('rev-parse', ref+'^{commit}')
    state = reservation_at(commit)
    require(state and state['ref'] == ref and state['run'] == os.environ['GITHUB_RUN_ID']
            and state['source'] == source == git('rev-parse','origin/main')
            and not any(r['tag_name'] == state['tag'] and r is not draft for r in records)
            and not git('ls-remote','--tags','origin','refs/tags/'+state['tag'])
            and git('ls-remote','--tags','origin','refs/tags/'+ref).split() == [commit, 'refs/tags/'+ref],
            'CI-PUBLISH-017: Retry the original run')
    if not draft:
        return open_draft(state)
    require(state == saved and not draft['assets'] and not draft['prerelease']
            and draft['author']['login'] == 'github-actions[bot]' and draft['name'] == state['tag']
            and draft['target_commitish'] == commit and api(f"releases/{draft['id']}") == draft,
            'CI-PUBLISH-039: Unverified incomplete draft')
    save(state, id=draft['id'])
    return state


def settled(tags, published, last):
    stable = [r for r in published if r['tag_name'] == last]
    if len(stable) != 1 or last not in tags:
        return False
    target = stable[0].get('target_commitish', '')
    if re.fullmatch('[a-f0-9]{40}', target) and git('rev-parse', last+'^{commit}') != target:
        return False
    for ref in tags:
        if ref.startswith('reserved/'):
            tag = ref.split('/')[-1]
            if (not VERSION.fullmatch(tag) or tag not in tags or
                    git('rev-parse', ref+'^{commit}') != git('rev-parse', tag+'^{commit}')):
                return False
    return True


def security_approval(commit):
    # The approval is attached to the exact final commit, after its contents are known.
    if not re.fullmatch('[a-f0-9]{40}', commit):
        return False
    comments = api(f'commits/{commit}/comments?per_page=100')
    owner = repo.split('/')[0]
    pattern = rf'Approve security patch {commit} (?:CVE-[0-9]{{4}}-[0-9]{{4,}}|GHSA-[a-z0-9]{{4}}-[a-z0-9]{{4}}-[a-z0-9]{{4}})'
    return any(c.get('commit_id') == commit and c.get('author_association') == 'OWNER'
               and (c.get('user') or {}).get('login') == owner and re.fullmatch(pattern, c.get('body', '').strip())
               for c in comments)


def weekly(base, head):
    history=git('rev-list','--first-parent',base+'..'+head).splitlines()
    for commit in history:
        if not changed(commit+'^',commit):
            continue
        prs=api('commits/'+commit+'/pulls')
        matches=[pr for pr in prs if pr['merged_at'] and pr['merge_commit_sha']==commit
                 and pr['base']['ref']=='main' and pr['base']['repo']['full_name']==repo]
        if (not prs and re.fullmatch('[a-f0-9]{40}', commit)
                and len(git('show','-s','--format=%P',commit).split()) == 1 and security_approval(commit)):
            continue
        if (len(matches) != 1 or
                (matches[0]['head']['repo'] or {}).get('full_name') != repo or
                (matches[0]['user']['login'] != 'renovate[bot]' and not security_approval(commit)) or
                not re.fullmatch('[a-f0-9]{40}', matches[0]['head']['sha']) or
                api('git/commits/'+matches[0]['head']['sha'])['tree']['sha'] != git('rev-parse',commit+'^{tree}')):
            print('::notice::Unconfirmed dependency or security change '+commit)
            return False
    return True


def draft_state(r):
    try:
        state=json.loads(r['body'])
        return state if state['schema']==1 and r['tag_name']==state['tag'] else None
    except (ValueError,TypeError,KeyError):
        return None


def write_draft(state):
    # GitHub can reset a draft to untagged-* on a body-only PATCH.
    saved=api(f"releases/{state['id']}",'PATCH',dict(tag_name=state['tag'],
              target_commitish=state['commit'],draft=True,body=json.dumps(state,sort_keys=True)))
    require(saved['draft'] and saved['id']==state['id'] and saved['target_commitish']==state['commit']
            and draft_state(saved)==state,'CI-PUBLISH-012: GitHub did not preserve the reservation')
    return saved


def save(state, **changes):
    state.update(changes)
    rid=state['id']
    current=api(f'releases/{rid}')
    require(current['draft'] and current['tag_name']==state['tag'] and
            current['target_commitish']==state['commit'],'CI-PUBLISH-013: Reservation changed')
    write_draft(state)


def restore_untagged(r):
    # Recover only a pristine reservation on a retry of the original run.
    s=json.loads(r['body'])
    tag=s['tag']
    ref=f'reserved/{mode}/{source}/{tag}'
    require(s['schema']==1 and s['id']==r['id'] and s['run']==os.environ['GITHUB_RUN_ID']
            and r['draft'] and not r['prerelease'] and not r['assets']
            and r['author']['login']=='github-actions[bot]' and r['name']==tag
            and VERSION.fullmatch(tag) and not git('tag','-l',tag)
            and not any(k in s for k in ('assets','deploying','deployed'))
            and s['mode']==mode and s['source']==source==git('rev-parse','origin/main')
            and s['ref']==ref and s['commit']==r['target_commitish']==git('rev-parse',ref+'^{commit}')
            and git('show','-s','--format=%P',s['commit'])==source
            and api(f"releases/{r['id']}")==r,'CI-PUBLISH-014: Unverified untagged reservation')
    s['revision']=git('-C',str(ROOT),'rev-parse','HEAD')
    return write_draft(s)


def android_recovery(launch, merge, run_id):
    """Allow only the Android caller switch after a failed first dispatch."""
    reason = 'CI-PUBLISH-040: Unverified Android release recovery'
    require(re.fullmatch('[a-f0-9]{40}', merge) and run_id.isdecimal()
            and git('show','-s','--format=%P', launch) == merge, reason)
    run = api('actions/runs/' + run_id)
    require(run['head_sha'] == merge and run['head_branch'] == 'main' and
            run['event'] == 'workflow_dispatch' and run['conclusion'] == 'startup_failure' and
            run['path'] == '.github/workflows/release.yml' and not api('pulls'), reason)
    caller = '.github/workflows/release.yml'
    old = sp.check_output(['git','show',merge+':'+caller])
    generic = b'yrmuq/.github/.github/workflows/release.yml@main'
    android = b'yrmuq/.github/.github/workflows/android-release.yml@main'
    require(old.count(generic) == 1 and old.replace(generic, android) == sp.check_output(['git','show',launch+':'+caller])
            and git('ls-tree',launch,'--',caller).startswith('100644 blob '), reason)
    git('restore','--staged','--source='+merge,'--',caller)
    try:
        require(git('write-tree') == git('rev-parse',merge+'^{tree}'), reason)
    finally:
        git('restore','--staged','--source='+launch,'--',caller)
    return merge


def check_premerge(p, first=False, merge=None):
    args = ['node', str(ROOT/'security/premerge.mjs'), merge or source]
    if first:
        args.append('first')
    if p.get('docker', {}).get('image_evidence'):
        from project import docker_targets
        args.extend(['--images', json.dumps(docker_targets(p))])
    env = dict(os.environ, CARGO=str(p['ecosystem']=='cargo').lower())
    if 'TRIVY_EVIDENCE_DIR' not in env:
        run(*args, env=env)
        return []
    with tempfile.TemporaryDirectory(dir=os.getenv('RUNNER_TEMP')) as temporary:
        path = Path(temporary) / 'premerge.json'
        run(*args, env=dict(env, TRIVY_PREMERGE_RECORD=str(path)))
        return premerge_records(read_file(path))


def owner_patch(p, last, tag):
    change = p.get('desktop', {}).get('key_transition', {})
    return (event == 'workflow_dispatch' and change.get('owner_patch') is True
            and change.get('from') == last and change.get('to') == tag
            and os.getenv('GITHUB_ACTOR') == repo.split('/')[0])


def prepare(p):
    global mode
    if event=='schedule':
        mode='weekly'
    require(mode in ('major','minor','patch','weekly') and (event=='schedule')==(mode=='weekly'),'CI-PUBLISH-015: Invalid mode')
    android_only = os.getenv('ANDROID_ONLY') == 'true'
    if android_only:
        require(p['profile'] == 'android', 'CI-PUBLISH-041: Expected Android release profile')
    records=releases()
    pending=[r for r in records if r['draft'] and r['tag_name']!='dev']
    tags=git('tag','--list').splitlines()
    state = resume_partial(tags, pending, records)
    if state:
        print("::notice::Resumed interrupted reservation "+state['tag'])
    elif pending:
        if len(pending)==1 and pending[0]['tag_name'].startswith('untagged-') and int(os.getenv('GITHUB_RUN_ATTEMPT','1'))>1:
            pending[0]=restore_untagged(pending[0])
        if event=='schedule' and not any((draft_state(r) or {}).get('run')==os.getenv('GITHUB_RUN_ID') for r in pending):
            return print('::notice::Unfinished reservation')
        require(len(pending)==1,'CI-PUBLISH-016: Ambiguous reservations')
        state=draft_state(pending[0])
        require(state and state.get('id') and state['run']==os.environ['GITHUB_RUN_ID'] and
                state['mode']==mode and state['source']==source and
                state['ref']==f"reserved/{mode}/{source}/{state['tag']}" and
                VERSION.fullmatch(state['tag']) and
                git('show','-s','--format=%P',state['commit'])==source and
                state['id']==pending[0]['id'] and state['commit']==pending[0]['target_commitish']
                and git('rev-parse',state['ref']+'^{commit}')==state['commit'],'CI-PUBLISH-017: Retry the original run')
    else:
        require(git('rev-parse','origin/main')==source,'CI-PUBLISH-018: Source changed')
        published=[r for r in records if not r['draft'] and not r['prerelease']]
        last=api('releases/latest')['tag_name'] if published else None
        ubuntu_plan = {}
        if last:
            git('merge-base','--is-ancestor',last,source)
            reports = os.getenv('UBUNTU_REPORTS')
            if reports and p['profile']=='docker':
                from ubuntu import verified_plan
                amd64, arm64 = json.loads(reports)
                ubuntu_plan = verified_plan(p, dict(amd64=amd64,arm64=arm64), last,
                                            git('rev-parse',last+'^{commit}'), mode=='weekly')
            if not changed(last,source) and not (mode=='weekly' and any(item['refresh'] for item in ubuntu_plan.values())):
                return print('::notice::No program changes')
        merge = source
        premerge = []
        recovery = git('log','-1','--format=%(trailers:key=Android-Recovery,valueonly)',source) if android_only else ''
        if recovery:
            require(not last and event == 'workflow_dispatch' and mode == 'major' and
                    len(recovery.split()) == 2, 'CI-PUBLISH-040: Unverified Android release recovery')
            merge = android_recovery(source, *recovery.split())
        if mode=='weekly':
            if not last or not settled(tags, published, last):
                return print('::notice::Missing stable release or unresolved version reservation')
            if not weekly(last,source):
                return print('::notice::Weekly patch ineligible')
        else:
            parents=git('show','-s','--format=%P',merge).split()
            if last or recovery or len(parents)==2:
                require(len(parents)==2 and git('rev-parse',merge+'^{tree}')==git('rev-parse',parents[1]+'^{tree}'),'CI-PUBLISH-019: Unexpected merge')
                if recovery:
                    premerge = check_premerge(p, merge=merge)
                else:
                    premerge = check_premerge(p)
            else:
                require(git('rev-parse','origin/dev')==source,'CI-PUBLISH-020: Unexpected first release')
                premerge = check_premerge(p, first=True)
        tag=allocate(last,mode,tags+[r['tag_name'] for r in records]+npm_versions(p))
        if mode=='patch' and last and os.environ.get('FIXES_ONLY')!='true':
            require(owner_patch(p,last,tag),'CI-PUBLISH-021: Explicit fixes-only confirmation required')
            print(f'::notice::Owner-approved signing key transition {last} to {tag}')
        ref=f'reserved/{mode}/{source}/{tag}'
        state=dict(schema=1,source=source,mode=mode,tag=tag,ref=ref,prior=last,
                   date=datetime.now(timezone.utc).date().isoformat(),
                   revision=git('-C',str(ROOT),'rev-parse','HEAD'),run=os.environ['GITHUB_RUN_ID'])
        if 'TRIVY_EVIDENCE_DIR' in os.environ:
            state['premerge_fallback'] = premerge
        if recovery:
            state.update(program_source=merge, failed_dispatch=recovery.split()[1])
        if ubuntu_plan:
            state['ubuntu_plan'] = ubuntu_plan
        update(p, tag[1:], state)
        state['commit'] = git('rev-parse','HEAD')
        git('push','origin',f"{state['commit']}:refs/tags/{ref}")
        open_draft(state)
    output(ready='true',first=str(not state['prior']).lower(),revision=state['revision'],commit=state['commit'],mode=mode,tag=state['tag'],
           ubuntu_plan=json.dumps(state.get('ubuntu_plan',{}),separators=(',',':')),
           rid=state['id'],profile=p['profile'],ecosystem=p['ecosystem'],cargo=str(p['ecosystem']=='cargo').lower(),
           targets=json.dumps(p['formats']),architectures=json.dumps(p['architectures']))


def record():
    r=api('releases/'+os.environ['RID'])
    s=draft_state(r)
    require(s and s['run']==os.environ['GITHUB_RUN_ID'] and s['id']==r['id']==int(os.environ['RID'])
            and s['commit']==os.environ['COMMIT']
            and s['commit']==r['target_commitish'] and s['source']==source and r['draft'],'CI-PUBLISH-022: Wrong reservation')
    return s


def stage(p):
    live=api('releases/'+os.environ['RID'])
    if not live['draft']:
        require(p['profile']=='docker', 'CI-RELEASE-005: Retry only the unfinished publication step')
        require(live['id']==int(os.environ['RID']) and live['target_commitish']==os.environ['COMMIT']
                and VERSION.fullmatch(live['tag_name']), 'CI-PUBLISH-023: Published release changed')
        s=dict(id=live['id'],tag=live['tag_name'])
    else:
        s=record()
    expected={'images.json':digest(dist/'images.json')} if p['profile']=='docker' else files(p,True)
    if p['profile']=='android':
        require(list(expected.values())==os.environ['TESTED'].split(','), 'CI-PUBLISH-024: APK differs from tested file')
    if 'companion' in p.get('docker',{}):
        from companion import filename
        name=filename(p['docker']['companion'],s['tag'])
        expected[name]=digest(dist/name)
    manifest=dist/'SHA256SUMS'
    manifest.write_text(''.join(f"{h[7:]}  {name}\n" for name,h in sorted(expected.items())))
    expected[manifest.name]=digest(manifest)
    if not live['draft']:
        require(digests(live)==expected, 'CI-RELEASE-004: Published assets changed')
        Path(os.environ['RUNNER_TEMP'],'transaction.json').write_text(json.dumps(s,sort_keys=True))
        return
    if s.get('deployed') or s.get('deploying'):
        require(s['assets']==expected,'CI-PUBLISH-025: Previously deployed bytes differ')
    upload(api(f"releases/{s['id']}"),expected)
    save(s,assets=expected)
    Path(os.environ['RUNNER_TEMP'],'transaction.json').write_text(json.dumps(s,sort_keys=True))


def verified_status(s):
    # A previous dispatch for the same commit cannot approve a new attempt.
    inputs = dict(reservation=str(s['id']), revision=s['revision'])
    request = api('actions/workflows/version.yml/dispatches', 'POST',
                  dict(ref=s['ref'], inputs=inputs, return_run_details=True))
    run_id = request and request.get('workflow_run_id')
    require(type(run_id) is int and run_id > 0, 'CI-PUBLISH-034: Missing version run ID')
    path = f'actions/runs/{run_id}'
    for _ in range(60):
        check = api(path)
        require(check['id'] == run_id and check['path'] == '.github/workflows/version.yml' and
                check['event'] == 'workflow_dispatch' and check['actor']['login'] == 'github-actions[bot]' and
                check['head_sha'] == s['commit'] and check['head_branch'] == s['ref'],
                'CI-PUBLISH-035: Wrong version verification run')
        if check['status'] == 'completed':
            require(check['conclusion'] == 'success', 'CI-PUBLISH-036: Version verification failed')
            jobs = api(path + '/jobs')['jobs']
            require({j['name'] for j in jobs if j['conclusion'] == 'success'} ==
                    {'version / verify', 'version / report'}, 'CI-PUBLISH-037: Version status unconfirmed')
            print(f"Verified check status for {s['commit']} in run {run_id}")
            return
        time.sleep(5)
    raise RuntimeError('CI-PUBLISH-026: No successful version verification')


def verified_version(s):
    run('gh','workflow','run','version.yml','--ref',s['ref'],'-f',f"reservation={s['id']}")
    for _ in range(60):
        checks=api(f"actions/workflows/version.yml/runs?head_sha={s['commit']}")['workflow_runs']
        valid=[x for x in checks if x['event']=='workflow_dispatch' and x['head_sha']==s['commit']
               and x['head_branch']==s['ref'] and x['actor']['login']=='github-actions[bot]']
        if any(x['conclusion']=='success' for x in valid):
            return
        time.sleep(5)
    raise RuntimeError('CI-PUBLISH-026: No successful version verification')


def complete(p, live):
    commit=os.environ['COMMIT']
    tag=live['tag_name']
    require(not live['draft'] and live['id']==int(os.environ['RID']) and
            live['target_commitish']==commit and api('git/ref/tags/'+tag)['object']['sha']==commit,
            'CI-PUBLISH-027: Published transaction changed')
    cleanup(commit)
    if p['profile']=='desktop':
        runs=api('actions/workflows/verify-packages.yml/runs?event=workflow_dispatch')['workflow_runs']
        if not any(r['display_title']==tag and r['head_sha']==commit and
                   (r['status']!='completed' or r['conclusion']=='success') for r in runs):
            run('gh','workflow','run','verify-packages.yml','--ref','main','-f','tag='+tag)


def publish(p, advance_only=False):
    prior=api('releases/'+os.environ['RID'])
    if not prior['draft']:
        require(not advance_only, 'CI-RELEASE-005: Retry only the unfinished publication step')
        return complete(p,prior)
    s=record()
    r=api(f"releases/{s['id']}")
    if p['profile']=='desktop':
        require(s.get('deployed'),'CI-PUBLISH-028: Verify Flatpak deployment first')
    require(digests(r)==s['assets'],'CI-PUBLISH-029: Release asset mismatch')
    gate = Evidence(p, s['commit'], repo, s.get('premerge_fallback'))
    if gate.enabled and p['profile'] == 'docker':
        manifest = dist / 'images.json'
        require(digest(manifest) == s['assets']['images.json'], 'CI-PUBLISH-029: Release asset mismatch')
        gate.targets(read_file(manifest))
    gate.check()
    tag=s['tag']
    head=api('git/ref/heads/main')['object']['sha']
    require(head in (source,s['commit']),'CI-PUBLISH-030: main moved; reconcile before publication')
    if head!=s['commit']:
        if p.get('version_status'):
            verified_status(s)
        else:
            verified_version(s)
        token=os.getenv('PUSH_TOKEN')
        require(token,'CI-PUBLISH-031: No verified version push identity')
        gate.check()
        sp.run(['git','-c','http.https://github.com/.extraheader=','-c','credential.helper=!gh auth git-credential',
                'push','origin',s['commit']+':refs/heads/main'],env=dict(os.environ,GH_TOKEN=token),check=True)
    require(api('git/ref/heads/main')['object']['sha']==s['commit'],'CI-PUBLISH-032: Version commit mismatch')
    marker = gate.check()
    if advance_only:
        return
    notes='### Changed\n\n- Updated dependencies and security fixes.' if s['mode']=='weekly' else '### Changed\n\n- Updated the stable distribution.'
    if marker:
        notes += '\n\n' + marker
    api(f"releases/{s['id']}",'PATCH',dict(tag_name=tag,target_commitish=s['commit'],
        draft=False,prerelease=False,make_latest='true',body=notes))
    live=api('releases/latest')
    require(not marker or marker in (live.get('body') or ''), 'CI-SCAN-046: Published release lost the Trivy fallback marker')
    require(live['id']==s['id'] and digests(live)==s['assets'] and
            api('git/ref/tags/'+tag)['object']['sha']==s['commit'],'CI-PUBLISH-033: Check published tag and assets')
    complete(p,live)


if __name__=='__main__':
    p=read()
    action=sys.argv[1]
    if action=='prepare':
        prepare(p)
    elif action=='stage':
        stage(p)
    elif action=='deploying':
        state = record()
        Evidence(p, state['commit'], repo, state.get('premerge_fallback')).check()
        save(state,deploying=True)
    elif action=='deployed':
        if api('releases/'+os.environ['RID'])['draft']:
            save(record(),deployed=True)
    elif action=='advance-npm':
        require(p['profile']=='library' and p['ecosystem']=='npm' and p.get('version_status'),
                'CI-NPM-010: Expected a library with protected version promotion')
        publish(p, advance_only=True)
    elif action=='publish':
        publish(p)
