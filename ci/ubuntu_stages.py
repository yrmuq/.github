"""Intermediate Ubuntu inventories travel with the exact scanned OCI image."""
import hashlib
import json
from pathlib import Path
import re
import subprocess as sp
import tempfile

from project import local, require, ubuntu_stages

PREFIX = 'io.github.yrmuq.apt-stages.'
CHUNK = 2800
LIMIT = 28
KEY = re.compile('[0-9a-f]{64}|')
PACKAGE = re.compile('[a-z0-9][a-z0-9+.-]{0,199}')
VERSION = re.compile('[0-9][a-zA-Z0-9+:~.-]{0,199}')
FROM = re.compile(r'^[ \t]*FROM[ \t]+.+$', re.M | re.I)


def stages(spec, name):
    """Only opt in when every stage explicitly consumes the same refresh input."""
    if spec.get('record_packages'):
        text = local(spec['variants'][name]).read_text()
        require(len(ubuntu_stages(text)) == 1 and len(FROM.findall(text)) == 1,
                'CI-APT-027: Expected one Ubuntu stage')
        return [text[FROM.search(text).start():]]
    if 'refresh_input' not in spec:
        return []
    text = local(spec['variants'][name]).read_text()
    headers = list(FROM.finditer(text))
    ubuntu = ubuntu_stages(text)
    if len(ubuntu) < 2:
        return []
    if len(ubuntu) != len(headers):
        # The compact runtime must import the final Ubuntu stage intact.
        name = ubuntu[-1].split()[-1]
        if not re.search(r'(?im)^COPY\s+--from='+re.escape(name)+r'\s+/\s+/\s*$', text[headers[-1].end():]):
            return []
    parts = [text[h.start():headers[i+1].start() if i+1 < len(ubuntu) else None]
             for i, h in enumerate(headers[:len(ubuntu)])]
    marker = '--mount=type=bind,source=' + spec['refresh_input'] + ','
    return parts if all(marker in part for part in parts) else []


def valid(packages):
    return isinstance(packages, dict) and all(PACKAGE.fullmatch(n) and isinstance(v, str)
                                              and VERSION.fullmatch(v) for n,v in packages.items())


def labels(records):
    text = json.dumps(records, separators=(',', ':'), sort_keys=True)
    require(len(text) <= LIMIT * CHUNK, 'CI-APT-013: Package inventory is too large')
    return {PREFIX + str(i//CHUNK): text[i:i+CHUNK] for i in range(0, len(text), CHUNK)}


def inventory(meta):
    count = sum(k.startswith(PREFIX) for k in meta)
    if not count:
        return []
    require(count <= LIMIT and all(0 < len(meta.get(PREFIX+str(i), '')) <= CHUNK for i in range(count)),
            'CI-APT-014: Incomplete package inventory')
    try:
        records = json.loads(''.join(meta[PREFIX + str(i)] for i in range(count)))
    except ValueError as exc:
        raise ValueError('CI-APT-014: Incomplete package inventory') from exc
    require(isinstance(records, list) and len(records) >= 1 and
            all(isinstance(r,dict) and r.get('packages') and valid(r['packages'])
                and isinstance(r.get('key'),str) and KEY.fullmatch(r['key']) for r in records),
            'CI-APT-015: Invalid package inventory')
    return records


def newer(candidate, previous):
    comparison = sp.run(['dpkg','--compare-versions',candidate,'gt',previous])
    require(comparison.returncode in (0,1), 'CI-APT-016: Invalid package version comparison')
    return comparison.returncode == 0


def candidates(report, packages):
    found = dict(re.findall(r'^(\S+):\n  Installed: [^\n]+\n  Candidate: (\S+)', report, re.M))
    require(found.keys() == packages and valid(found), 'CI-APT-017: Missing package candidate')
    return found


def plan(ref, records, count, runtime, check, policy):
    if not records:
        print('::notice::No verified builder inventory. Establish it at the next eligible release.')
    require(not records or len(records)==count or not check, 'CI-APT-018: Ubuntu stage count changed')
    if len(records) != count:
        records = [dict(key='',packages={}) for _ in range(count)]
    names = {name for stage in records[:-1] for name in stage['packages']}
    available = candidates(policy(sorted(names)), names) if check and names else {}
    result = []
    for i, record in enumerate(records):
        expected = {}
        if i == count - 1:
            expected = dict(runtime)
            require(valid(expected) and (not record['packages'] or
                    all(p in record['packages'] and newer(v,record['packages'][p])
                        for p,v in expected.items())), 'CI-APT-025: Invalid runtime upgrade')
        elif check:
            expected = {p: available[p] for p,v in record['packages'].items()
                        if available[p] != v and newer(available[p], v)}
        key = record['key']
        if expected:
            key = hashlib.sha256(json.dumps([ref,i,expected], sort_keys=True).encode()).hexdigest()
        result.append(dict(key=key, expected=expected))
    return result


def verify_plan(items, weekly, refresh, single=False):
    require(isinstance(items, list) and (len(items)==1 if single else len(items)>=2) and
            all(KEY.fullmatch(item['key']) and valid(item['expected']) and
                (not item['expected'] or weekly and item['key']) for item in items)
            and any(item['expected'] for item in items)==refresh, 'CI-APT-019: Invalid stage plan')


def packages(status, arch):
    require(status.is_file() and not status.is_symlink() and status.stat().st_size <= 16*1024*1024,
            'CI-APT-020: Missing stage package database')
    return installed(status.read_text(), arch)


def installed(text, arch):
    result = {}
    for entry in text.strip().split('\n\n'):
        fields = dict(re.findall(r'^(Package|Version|Status|Architecture): (.+)$', entry, re.M))
        require('Package' in fields and 'Status' in fields, 'CI-APT-015: Invalid package inventory')
        if not fields['Status'].endswith(' ok installed'):
            continue
        require('Version' in fields and 'Architecture' in fields, 'CI-APT-015: Invalid package inventory')
        require(fields['Architecture'] in (arch,'all') and fields['Package'] not in result,
                'CI-APT-021: Unexpected package architecture or duplicate package')
        result[fields['Package']] = fields['Version']
    require(result and valid(result), 'CI-APT-015: Invalid package inventory')
    return result


def build(args, parts, planned, arch):
    """Use one BuildKit builder and identical stage inputs for the report and final image."""
    require(not planned or len(planned)==len(parts), 'CI-APT-018: Ubuntu stage count changed')
    items = planned or [dict(key='', expected={}) for _ in parts]
    source = local(args[args.index('--file')+1]).read_text()
    instructions = source[:FROM.search(source).start()]
    require(instructions + ''.join(parts)==source, 'CI-APT-024: Dockerfile changed before capture')
    export = '\nFROM scratch\n'
    for i,(part,item) in enumerate(zip(parts, items)):
        if item['key']:
            require(KEY.fullmatch(item['key']), 'CI-APT-010: Invalid package cache key')
            part = FROM.sub(lambda m: m[0] + f"\nARG YRMUQ_APT_{i}={item['key']}",part,count=1)
        instructions += part
        export += f'COPY --from={i} /var/lib/dpkg/status /{i}\n'
    args[args.index('--file')+1] = '-'
    records = []
    with tempfile.TemporaryDirectory() as folder:
        # Keep the stage files and the cache export out of the published image.
        audit = args[:args.index('--cache-to')] + ['--output','type=local,dest='+folder,'.']
        sp.run(audit, input=instructions+export, text=True, check=True)
        for i,item in enumerate(items):
            actual = packages(Path(folder)/str(i), arch)
            require(all(p in actual and not newer(v,actual[p]) for p,v in item['expected'].items()),
                    'CI-APT-022: Planned package upgrade missing in rebuilt stage')
            records.append(dict(key=item['key'], packages=actual))
    for label, value in labels(records).items():
        args.extend(['--label',label+'='+value])
    sp.run(args+['.'], input=instructions, text=True, check=True)
    return records
