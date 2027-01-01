import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { matchedWaivers, scanFindings } from '../security/report.mjs';

test('a report must cover the selected commit and include the Cargo package target', async () => {
    const directory = await mkdtemp(join(tmpdir(), 'ci-trivy-report-'));
    const sha = 'a'.repeat(40);
    try {
        await writeFile(join(directory, 'source-sha'), `${sha}\n`);
        await writeFile(join(directory, 'scanned-at'), `${new Date().toISOString()}\n`);
        await writeFile(join(directory, 'database.json'), JSON.stringify({
            UpdatedAt: new Date(Date.now() - 60000).toISOString(),
            NextUpdate: new Date(Date.now() + 3600000).toISOString(),
        }));
        const path = join(directory, 'trivy.json');
        await writeFile(path, JSON.stringify({
            SchemaVersion: 2, Results: [{ Type: 'cargo', Target: 'Cargo.lock', Packages: [{ Name: 'test' }] }],
        }));
        assert.deepEqual(await scanFindings(directory, sha), []);
        // The timestamp file written by CI ends in a newline. Collect both reports using
        // the same parsed timestamp that was used to check the report age.
        const fallback = [];
        const UpdatedAt = new Date(Date.now() - 3600000).toISOString();
        const NextUpdate = new Date(Date.now() - 1200000).toISOString();
        await writeFile(join(directory, 'database.json'), JSON.stringify({
            UpdatedAt, NextUpdate, Fallback:true, Digest:'b'.repeat(64), Source:'mirror.gcr.io/aquasec',
        }));
        await scanFindings(directory, sha, Date.now(), true, false, fallback);
        await scanFindings(directory, sha, Date.now(), false, false, fallback);
        assert.deepEqual(fallback, Array(2).fill({name:'trivy', UpdatedAt, NextUpdate}));
        await assert.rejects(() => scanFindings(directory, 'b'.repeat(40)), /another commit/);
        await writeFile(path, '{"SchemaVersion":2,"Results":[]}');
        await assert.rejects(() => scanFindings(directory, sha), /did not cover/);
        assert.deepEqual(await scanFindings(directory, sha, Date.now(), false, true), []);
        await writeFile(path, '{"SchemaVersion":2}');
        assert.deepEqual(await scanFindings(directory, sha, Date.now(), false, true), []);
    } finally {
        await rm(directory, { recursive: true, force: true });
    }
});

test('only exact native Trivy matches waive a finding', () => {
    const active = { id: 'TEST-1', expired_at: '2026-12-05', statement: 'Scoped test waiver' };
    const finding = { id: active.id, package: 'crate', installed: '1.0.0',
        target: 'Cargo.lock', platform: 'cargo' };
    const otherScope = { ...finding, target: 'tools/Cargo.lock' };
    const modified = { Type: 'vulnerability', Status: 'ignored', Statement: active.statement,
        Finding: { VulnerabilityID: active.id, PkgName: 'crate', InstalledVersion: '1.0.0' } };
    const gate = { SchemaVersion: 2, Results: [{ Type: 'cargo', Target: 'Cargo.lock',
        Packages: [{}], ExperimentalModifiedFindings: [modified] }] };

    assert.deepEqual([...matchedWaivers([finding, otherScope], [active], gate)], [[finding, active]]);
    assert.throws(() => matchedWaivers([otherScope], [active], gate), /absent from the complete scan/);
});

test('native Trivy matches the policy scope and keeps the original finding visible',
    { skip: process.env.TEST_NATIVE_TRIVY !== 'true' }, async () => {
        const directory = await mkdtemp(join(tmpdir(), 'ci-native-waiver-'));
        try {
            const vulnerability = { VulnerabilityID: 'TEST-1', PkgName: 'crate',
                InstalledVersion: '1.0.0', Severity: 'HIGH' };
            const raw = {
                SchemaVersion: 2, ArtifactName: 'scan-target', ArtifactType: 'filesystem',
                Results: ['Cargo.lock', 'tools/Cargo.lock'].map(Target => ({
                    Target, Class: 'lang-pkgs', Type: 'cargo', Packages: [{ Name: 'crate', Version: '1.0.0' }],
                    Vulnerabilities: [vulnerability],
                })),
            };
            const until = new Date(Date.now() + 2 * 86400000).toISOString();
            const policy = { vulnerabilities: [{ id: 'TEST-1', paths: ['Cargo.lock'],
                expired_at: until, statement: 'Scoped test waiver' }] };
            const policyFile = join(directory, '.trivyignore.yaml');
            const source = join(directory, 'trivy.json');
            const output = join(directory, 'gate.json');
            await writeFile(policyFile, JSON.stringify(policy));
            await writeFile(source, JSON.stringify(raw));
            execFileSync('trivy', ['convert', '--format', 'json', '--show-suppressed',
                '--ignorefile', policyFile, '--output', output, source]);
            const findings = raw.Results.map(result => ({ id: 'TEST-1', package: 'crate',
                installed: '1.0.0', target: result.Target, platform: 'cargo' }));
            const gate = JSON.parse(await readFile(output, 'utf8'));
            assert.deepEqual([...matchedWaivers(findings, policy.vulnerabilities, gate).keys()], [findings[0]]);
            assert.deepEqual(JSON.parse(await readFile(source, 'utf8')), raw);
        } finally {
            await rm(directory, { recursive: true, force: true });
        }
    });

import { breakingOnly, releasedFix } from '../security/report.mjs';
test('weekly deferrals require every fix to be known and breaking', () => {
    const item = {platform:'cargo', installed:'0.3.1', fixed:'0.4.0, 1.0.0'};
    assert.ok(breakingOnly(item));
    assert.ok(!breakingOnly({...item, fixed:'0.3.2, 1.0.0'}));
    assert.ok(!breakingOnly({...item, fixed:'unknown'}));
    assert.ok(!breakingOnly({...item, platform:'ubuntu'}));
    assert.ok(breakingOnly({...item, installed:'0.0.2', fixed:'0.0.3'}));
});

test('npm fixes must exist in the npm registry', async () => {
    const original = globalThis.fetch;
    globalThis.fetch = async () => new Response(JSON.stringify({ versions: { '1.2.4': {} } }), { status: 200 });
    try {
        const finding = { id: 'CVE-1', platform: 'npm', package: '@scope/pkg', installed: '1.2.0', fixed: '1.2.3, 1.2.4' };
        assert.equal(await releasedFix(finding), '1.2.4');
        assert.equal(await releasedFix({ ...finding, fixed: '1.2.3' }), null);
    } finally {
        globalThis.fetch = original;
    }
});

test('a fixable HIGH in an OCI image blocks pre-merge and release but stays visible in reports', async () => {
    const directory = await mkdtemp(join(tmpdir(), 'ci-image-'));
    const sha = 'a'.repeat(40);
    try {
        await writeFile(join(directory, 'source-sha'), sha);
        await writeFile(join(directory, 'scanned-at'), new Date().toISOString());
        await writeFile(join(directory, 'database.json'), JSON.stringify({
            UpdatedAt: new Date(Date.now() - 60000).toISOString(),
            NextUpdate: new Date(Date.now() + 3600000).toISOString(),
        }));
        await writeFile(join(directory, 'policy.json'), '[]');
        await writeFile(join(directory, 'trivy.json'), JSON.stringify({
            SchemaVersion: 2, Results: [{ Type: 'gobinary', Target: 'usr/bin/example', Packages: [{}],
                Vulnerabilities: [{ VulnerabilityID: 'TEST-1', PkgName: 'stdlib', Severity: 'HIGH',
                    InstalledVersion: 'v1.27.3', FixedVersion: '1.27.5' }] }],
        }));
        const run = mode => execFileSync(process.execPath, ['security/report.mjs', mode, directory, sha],
            { encoding: 'utf8', env: { ...process.env, CARGO: 'false', GITHUB_STEP_SUMMARY: '' }, stdio: 'pipe' });
        assert.match(run('report'), /HIGH TEST-1/);
        assert.throws(() => run('release'), /HIGH\/CRITICAL vulnerabilities with released fixes/);
    } finally {
        await rm(directory, { recursive: true, force: true });
    }
});

import { assess, evidence, newest } from '../security/database.mjs';
test('Trivy never resets the age of downloaded or restored databases', async () => {
    const now = Date.parse('2027-01-01T12:00:00Z');
    const ago = hours => new Date(now - hours * 3600000).toISOString();
    const meta = {UpdatedAt:ago(168),NextUpdate:ago(144),DownloadedAt:ago(0)};
    assert.equal(assess(meta,now,now).fallback,true);
    assert.throws(()=>assess(meta,now,now+1), /CI-SCAN-004/);
    assert.throws(()=>assess(meta,now-1,now+1), /CI-SCAN-004/);
    for(const UpdatedAt of [null,'2026-12-31','',ago(-1),'2026-12-32T12:00:00Z',meta.NextUpdate]) {
        assert.throws(()=>assess({...meta,UpdatedAt},now,now), /CI-SCAN-004/);
    }
    const best = newest([null,assess(meta,now,now),assess({...meta,UpdatedAt:ago(32),NextUpdate:ago(8)},now,now)]);
    assert.equal(best.hours,32);
    assert.equal(assess({UpdatedAt:ago(2),NextUpdate:ago(-1)},now,now).fallback,false);
    const dir = await mkdtemp(join(tmpdir(),'trivy-check-'));
    try {
        await writeFile(join(dir,'database.json'), JSON.stringify(meta));
        await assert.rejects(evidence(dir,now,now),/CI-SCAN-020/);
        const copy = {...meta,Version:2,Source:'ghcr.io/aquasecurity',Digest:'a'.repeat(64),Fallback:true};
        await writeFile(join(dir,'database.json'),JSON.stringify(copy));
        assert.equal((await evidence(dir,now,now))[0].UpdatedAt,meta.UpdatedAt);
        await writeFile(join(dir,'databases.json'),JSON.stringify(['trivy','java']));
        await assert.rejects(evidence(dir,now,now),/ENOENT/);
        await writeFile(join(dir,'java-database.json'),JSON.stringify({...copy,Version:1}));
        assert.equal((await evidence(dir,now,now)).length,2);
    } finally { await rm(dir,{recursive:true,force:true}); }
});

test('an out-of-date mirror triggers alternate sources, then a verified cache, never a stale report', async () => {
    const directory = await mkdtemp(join(tmpdir(),'trivy-sources-'));
    try {
        const { mkdir } = await import('node:fs/promises');
        const cli = join(directory,'trivy');
        const output = join(directory,'report');
        await mkdir(output);
        await writeFile(cli, `#!/usr/bin/env node
const fs = require('node:fs')
if (process.env.TEST_OFFLINE) process.exit(1)
const src = process.argv.at(-1)
const java = src.endsWith(':1')
const dest = process.argv[process.argv.indexOf('--cache-dir')+1] + (java ? '/java-db' : '/db')
fs.mkdirSync(dest)
const age = src.startsWith('mirror.') ? 36 : src.startsWith('ghcr.') ? 29 : 32
const updated = Date.now() - age * 3600000
fs.writeFileSync(dest+'/metadata.json',JSON.stringify({Version:java?1:2,
    UpdatedAt:new Date(updated),NextUpdate:new Date(updated+24*3600000)}))
fs.writeFileSync(dest+(java?'/trivy-java.db':'/trivy.db'),src)
`,{mode:0o700});
        const env = { PATH:directory+':'+process.env.PATH, RUNNER_TEMP:directory,
            GITHUB_OUTPUT:join(directory,'outputs'), GITHUB_STEP_SUMMARY:join(directory,'summary') };
        const run = (...args) => execFileSync(process.execPath,['security/database.mjs',...args],{env,stdio:'pipe'});
        run('prepare','java');
        run('record',output);
        const db = async file => JSON.parse(await readFile(join(output,file),'utf8'));
        assert.equal((await db('database.json')).Source,'ghcr.io/aquasecurity');
        assert.equal((await db('java-database.json')).Fallback,true);
        env.TEST_OFFLINE='1';
        run('prepare','java');
        run('record',output);
        assert.equal((await db('database.json')).Cached,true);
        env.TRIVY_REQUIRE_FRESH='true';
        assert.throws(()=>run('record',output), /CI-SCAN-021/);
        await writeFile(join(directory,'verified-trivy','db','trivy.db'),'changed');
        assert.throws(()=>run('prepare','standard'), /CI-SCAN-019/);
    } finally {await rm(directory,{recursive:true,force:true});}
});
