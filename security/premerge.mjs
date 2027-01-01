import { execFileSync } from 'node:child_process';
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { evidence } from './database.mjs';
import { scanFindings } from './report.mjs';

const repository = process.env.GITHUB_REPOSITORY;
const merge = process.argv[2];
if (!/^[0-9a-f]{40}$/.test(merge)) throw new Error('CI-SCAN-001: Expected the merge source SHA');
const run = (program, ...args) => execFileSync(program, args, { encoding: 'utf8' }).trim();
const dev = process.argv[3] === 'first' ? merge : run('git', 'rev-parse', `${merge}^2`);
const lockfiles = /(?:^|\/)(?:Cargo\.lock|go\.sum|package-lock\.json|yarn\.lock|poetry\.lock|requirements\.txt)$/;
const hasLockfiles = run('git', 'ls-tree', '-r', '--name-only', dev).split('\n').some(file => lockfiles.test(file));
const listing = run('gh', 'api',
    `repos/${repository}/actions/workflows/trivy.yml/runs?event=workflow_dispatch&branch=dev&head_sha=${dev}&status=success`);
const mergedAt = Date.parse(run('git', 'show', '-s', '--format=%cI', merge));
const scan = JSON.parse(listing).workflow_runs.find(item => item.head_sha === dev &&
    item.conclusion === 'success' && Date.parse(item.updated_at) <= mergedAt &&
    item.display_title === `Trivy pre-merge ${dev}`);
if (!scan) throw new Error(`CI-SCAN-002: Missing a successful pre-merge Trivy run on ${dev}`);
const report = mkdtempSync(join(tmpdir(), 'ci-premerge-'));
try {
    run('gh', 'run', 'download', String(scan.id), '--name', 'trivy-report', '--dir', report);
    const cargo = process.env.CARGO !== 'false';
    await scanFindings(report, dev, mergedAt, cargo, !cargo && !hasLockfiles);
    const collect = directory => evidence(directory,
        Date.parse(readFileSync(join(directory,'scanned-at'),'utf8')), mergedAt);
    const fallback = await collect(report);
    const images = process.argv.indexOf('--images');
    if (images !== -1) {
        for (const { variant, arch } of JSON.parse(process.argv[images + 1])) {
            const name = `trivy-${variant}-${arch}`;
            const dir = join(report, name);
            run('gh', 'run', 'download', String(scan.id), '--name', name, '--dir', dir);
            const meta = JSON.parse(readFileSync(join(dir, 'metadata.json'), 'utf8'));
            const raw = JSON.parse(readFileSync(join(dir, 'trivy.json'), 'utf8'));
            if (meta.variant !== variant || meta.arch !== arch || meta.commit !== dev ||
                !/^sha256:[a-f0-9]{64}$/.test(meta.digest) ||
                raw.Metadata?.ImageConfig?.architecture !== arch) {
                throw new Error('CI-SCAN-018: Unexpected image evidence for ' + name);
            }
            await scanFindings(dir, dev, mergedAt, false, false);
            fallback.push(...await collect(dir));
        }
    }
    if (process.env.TRIVY_PREMERGE_RECORD) writeFileSync(process.env.TRIVY_PREMERGE_RECORD, JSON.stringify(fallback));
} finally {
    rmSync(report, { recursive: true, force: true });
}
