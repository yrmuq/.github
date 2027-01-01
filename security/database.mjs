import { spawnSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { appendFile, copyFile, lstat, mkdir, mkdtemp, readFile, rename, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const hour = 3600_000;
const sources = ['mirror.gcr.io/aquasec', 'ghcr.io/aquasecurity', 'public.ecr.aws/aquasecurity'];
const definitions = {
    trivy: ['db', 'trivy.db', 'trivy-db:2', 'database.json'],
    java: ['java-db', 'trivy-java.db', 'trivy-java-db:1', 'java-database.json'],
};

function utc(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|\+00:00)$/.test(value)) return NaN;
    const time = Date.parse(value);
    return Number.isFinite(time) && new Date(time).toISOString().slice(0,19) === value.slice(0,19) ? time : NaN;
}

export function assess(meta, scanned, now = Date.now()) {
    const updated = utc(meta?.UpdatedAt);
    const next = utc(meta?.NextUpdate);
    if (![updated, next, scanned, now].every(Number.isFinite) || next <= updated ||
        updated > scanned || scanned > now || now - updated > 168 * hour) {
        throw new Error('CI-SCAN-004: Invalid database dates or database older than 168 hours');
    }
    return { updated, fallback: meta.Fallback === true || next <= scanned, hours: (now - updated) / hour };
}

export function newest(copies) {
    return copies.filter(Boolean).sort((a,b) => b.updated - a.updated)[0];
}

async function digest(file) {
    const stat = await lstat(file);
    if (!stat.isFile() || !stat.size || stat.nlink !== 1) throw Error('CI-SCAN-020: Invalid database file');
    const hash = createHash('sha256');
    for await (const chunk of createReadStream(file)) hash.update(chunk);
    return hash.digest('hex');
}

async function inspect(name, directory, source, cached = false) {
    const [kind, filename, tag] = definitions[name];
    if (!(await lstat(directory)).isDirectory()) throw Error('CI-SCAN-020: Unexpected database path');
    const file = join(directory, filename);
    const metadata = join(directory, 'metadata.json');
    const signature = { data:await digest(file), metadata:await digest(metadata) };
    const meta = JSON.parse(await readFile(metadata, 'utf8'));
    if (meta.Version !== Number(tag.slice(-1))) throw Error('CI-SCAN-020: Unexpected database version');
    if (cached) {
        const proof = JSON.parse(await readFile(join(directory,'receipt.json'),'utf8'));
        if (!sources.includes(proof.source) || proof.data !== signature.data || proof.metadata !== signature.metadata) {
            throw Error('CI-SCAN-020: Unverified database cache');
        }
        source = proof.source;
    }
    const status = assess(meta, Date.now());
    return { name, kind, directory, meta, source, signature, cached, ...status };
}

async function prepare(name, root) {
    const [kind, filename, tag] = definitions[name];
    const trusted = join(root, 'verified-trivy', kind);
    const candidates = [];
    for (const registry of sources) {
        const temp = await mkdtemp(join(root,'official-'));
        const flags = name === 'java' ? ['--download-java-db-only','--java-db-repository'] :
            ['--download-db-only','--db-repository'];
        const child = spawnSync('trivy', ['image', '--cache-dir', temp, '--quiet', ...flags, registry+'/'+tag],
            { cwd:temp, stdio:'inherit', timeout:150_000 });
        if (child.status !== 0) continue;
        try {
            const candidate = await inspect(name, join(temp,kind),registry);
            candidates.push(candidate);
            if (!candidate.fallback) break;
        } catch (error) { console.warn('Rejected database from', registry, error.code || 'invalid metadata'); }
    }
    const fresh = newest(candidates.filter(item => !item.fallback));
    if (!fresh) {
        try {
            candidates.push(await inspect(name, trusted, null, true));
        } catch (error) {
            if (error.code !== 'ENOENT') console.warn('Rejected cached database for', name);
        }
    }
    const best = fresh ?? newest(candidates);
    if (!best) throw Error('CI-SCAN-019: No verified database within 168 hours for '+name);
    const dest = join(root,'trivy-cache',kind);
    await mkdir(dest, { recursive:true });
    for (const file of [filename,'metadata.json']) await copyFile(join(best.directory,file), join(dest,file));
    const receipt = { ...best.signature, source:best.source };
    await writeFile(join(dest,'receipt.json'), JSON.stringify(receipt));
    if (!best.cached) {
        await rm(trusted, {recursive:true,force:true});
        await mkdir(trusted,{recursive:true});
        for (const file of [filename,'metadata.json']) await rename(join(best.directory,file), join(trusted,file));
        await writeFile(join(trusted,'receipt.json'), JSON.stringify(receipt));
    }
    return { name, registry:best.source, cached:best.cached, fallback:!fresh, updated:best.updated };
}

export async function evidence(directory, scanned, now, required = ['trivy']) {
    const records = [];
    try {
        const names = JSON.parse(await readFile(join(directory,'databases.json'),'utf8'));
        if (!Array.isArray(names) || !names.includes('trivy') || names.some(n => !Object.hasOwn(definitions,n)))
            throw Error('CI-SCAN-020: Unexpected database inventory');
        required = names;
    } catch (error) { if (error.code !== 'ENOENT') throw error; }
    for (const [name,[,,,file]] of Object.entries(definitions)) {
        let meta;
        try { meta = JSON.parse(await readFile(join(directory,file),'utf8')); }
        catch (error) {
            if (error.code === 'ENOENT' && !required.includes(name)) continue;
            throw error;
        }
        const status = assess(meta, scanned, now);
        if (status.fallback) {
            if (!sources.includes(meta.Source) || !/^[a-f0-9]{64}$/.test(meta.Digest) || meta.Fallback !== true)
                throw Error('CI-SCAN-020: Missing database fallback evidence');
            records.push({ name, UpdatedAt:meta.UpdatedAt, NextUpdate:meta.NextUpdate });
        }
    }
    return records;
}

async function record(root, output) {
    const plan = JSON.parse(await readFile(join(root,'selected-databases.json'),'utf8'));
    const now = Date.now();
    for (const {name,fallback,cached} of plan) {
        const [kind,,,file] = definitions[name];
        const verified = await inspect(name,join(root,'trivy-cache',kind),null,true);
        const meta = { ...verified.meta, Source:verified.source, Digest:verified.signature.data,
            Fallback:fallback || verified.fallback, Cached:cached };
        await writeFile(join(output,file), JSON.stringify(meta));
        if (meta.Fallback) {
            const message = 'Trivy '+name+' fallback · '+meta.UpdatedAt+' · '+verified.hours.toFixed(2)+
                ' hours old. Newer advisories may be missing.';
            console.warn('::warning::'+message);
            if (process.env.GITHUB_STEP_SUMMARY) await appendFile(process.env.GITHUB_STEP_SUMMARY, message+'\n');
            if (process.env.TRIVY_REQUIRE_FRESH === 'true') throw Error('CI-SCAN-021: Fresh databases still required');
        }
    }
    await writeFile(join(output,'scanned-at'), new Date(now).toISOString()+'\n');
    await writeFile(join(output,'databases.json'),JSON.stringify(plan.map(row=>row.name)));
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    const root = process.env.RUNNER_TEMP;
    const [operation, target] = process.argv.slice(2);
    if (operation === 'prepare') {
        const names = target === 'java' ? ['trivy','java'] : ['trivy'];
        const plan = await Promise.all(names.map(name=>prepare(name,root)));
        await writeFile(join(root,'selected-databases.json'),JSON.stringify(plan));
        await appendFile(process.env.GITHUB_OUTPUT, 'key='+plan.map(v=>v.updated).join('-')+'\n');
    } else if (operation === 'record') await record(root,target);
    else throw Error('CI-SCAN-019: Unknown database operation');
}
