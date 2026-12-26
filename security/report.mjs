import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const versionPattern = /^\d+\.\d+\.\d+$/;
const order = (left, right) => {
    const a = left.split('.').map(Number);
    const b = right.split('.').map(Number);
    return a[0] - b[0] || a[1] - b[1] || a[2] - b[2];
};

export async function scanFindings(
    directory,
    expected,
    now = Date.now(),
    cargo = process.env.CARGO !== 'false',
    allowEmpty = process.env.ALLOW_EMPTY === 'true',
) {
    const source = (await readFile(join(directory, 'source-sha'), 'utf8')).trim();
    const scanned = Date.parse((await readFile(join(directory, 'scanned-at'), 'utf8')).trim());
    if (!/^[a-f0-9]{40}$/.test(expected) || source !== expected ||
        !Number.isFinite(scanned) || scanned > now ||
        now - scanned > 24 * 3600000) {
        throw new Error('CI-SCAN-003: The vulnerability report is stale or covers another commit');
    }
    const database = JSON.parse(await readFile(join(directory, 'database.json'), 'utf8'));
    const updated = Date.parse(database.UpdatedAt);
    const expires = Date.parse(database.NextUpdate);
    if (!Number.isFinite(updated) || !Number.isFinite(expires) ||
        updated > scanned || scanned - updated > 48 * 3600000 || expires < scanned) {
        throw new Error('CI-SCAN-004: The vulnerability report used stale or unverified data');
    }
    const raw = JSON.parse(await readFile(join(directory, 'trivy.json'), 'utf8'));
    if (allowEmpty && raw.SchemaVersion === 2 && raw.Results === undefined) {
        raw.Results = [];
    }
    if (raw.SchemaVersion !== 2 || !Array.isArray(raw.Results) ||
        (!cargo && !raw.Results.some(r => r.Packages?.length) && !allowEmpty) ||
        cargo && !raw.Results.some(result => result.Type === 'cargo' &&
            /(?:^|\/)Cargo\.lock$/.test(result.Target) && result.Packages?.length)) {
        throw new Error('CI-SCAN-005: Trivy did not cover the requested project packages');
    }
    return raw.Results.flatMap(result => (result.Vulnerabilities ?? []).map(item => {
        if (![item.VulnerabilityID, item.PkgName, item.InstalledVersion, item.Severity]
            .every(value => typeof value === 'string' && value.length)) {
            throw new Error('CI-SCAN-006: Incomplete Trivy finding');
        }
        return { id: item.VulnerabilityID, package: item.PkgName,
            installed: item.InstalledVersion, severity: item.Severity,
            target: result.Target, platform: result.Type,
            path: item.PkgPath, purl: item.PkgIdentifier?.PURL,
            registry: item.PkgIdentifier?.PURL?.startsWith('pkg:cargo/'),
            fixed: item.FixedVersion ?? '' };
    }));
}

export function matchedWaivers(findings, policy, gate) {
    if (gate.SchemaVersion !== 2 || !Array.isArray(gate.Results) ||
        !gate.Results.some(result => result.Packages?.length)) {
        throw new Error('CI-SCAN-007: Waiver evaluation did not cover any package');
    }
    const key = item => JSON.stringify([item.id, item.package, item.installed, item.target,
        item.platform, item.path, item.purl]);
    const original = new Map(findings.map(item => [key(item), item]));
    const waived = new Map();
    for (const result of gate.Results) {
        for (const item of result.ExperimentalModifiedFindings ?? []) {
            const finding = item.Finding;
            const entries = policy.filter(entry => entry.statement === item.Statement &&
                entry.id === finding?.VulnerabilityID);
            if (item.Status !== 'ignored' || item.Type !== 'vulnerability' || entries.length !== 1) {
                throw new Error('CI-SCAN-008: Unexpected Trivy waiver result; each advisory statement must be unique');
            }
            const matched = original.get(key({ id: finding.VulnerabilityID, package: finding.PkgName,
                installed: finding.InstalledVersion, target: result.Target, platform: result.Type,
                path: finding.PkgPath, purl: finding.PkgIdentifier?.PURL }));
            if (!matched) throw new Error('CI-SCAN-009: Waived finding was absent from the complete scan');
            waived.set(matched, entries[0]);
        }
    }
    return waived;
}

export async function activeWaivers(directory, findings) {
    const policy = JSON.parse(await readFile(join(directory, 'policy.json'), 'utf8'));
    if (!Array.isArray(policy)) throw new Error('CI-SCAN-010: Invalid waiver metadata');
    if (!policy.length) return new Map();
    for (const entry of policy) {
        const duration = Date.parse(entry.expired_at) - Date.now();
        if (!entry.id || !entry.statement?.trim() || !(entry.paths?.length || entry.purls?.length)
            || !(duration > 0 && duration <= 30 * 86400000)) throw new Error('CI-SCAN-011: Invalid or expired waiver');
    }
    const gate = JSON.parse(await readFile(join(directory, 'gate.json'), 'utf8'));
    return matchedWaivers(findings, policy, gate);
}

export async function releasedFix(finding) {
    if (!finding.fixed) return null;
    if (finding.platform === 'npm') {
        if (!/^(?:@[a-z0-9._-]+\/)?[a-z0-9._-]+$/i.test(finding.package) ||
            !versionPattern.test(finding.installed)) {
            throw new Error(`CI-SCAN-012: The released fix for ${finding.id} needs verification against its upstream`);
        }
        const versions = finding.fixed.split(',').map(version => version.trim());
        if (!versions.every(version => versionPattern.test(version))) {
            throw new Error(`CI-SCAN-013: Unsupported fix version for ${finding.id}`);
        }
        const url = `https://registry.npmjs.org/${encodeURIComponent(finding.package)}`;
        const response = await fetch(url, {
            headers: { 'User-Agent': 'yrmuq CI vulnerability reporting' },
            signal: AbortSignal.timeout(15000),
        });
        if (!response.ok) throw new Error(`CI-SCAN-014: registry.npmjs.org returned ${response.status} for ${finding.package}`);
        const published = (await response.json()).versions ?? {};
        for (const version of versions.sort(order)) {
            if (order(version, finding.installed) > 0 && Object.hasOwn(published, version)) {
                return version;
            }
        }
        return null;
    }
    if (finding.platform !== 'cargo') return finding.fixed;
    if (
        !/^[a-zA-Z0-9_-]+$/.test(finding.package) ||
        !versionPattern.test(finding.installed)) {
        throw new Error(`CI-SCAN-012: The released fix for ${finding.id} needs verification against its upstream`);
    }
    const versions = finding.fixed.split(',').map(version => version.trim());
    if (!versions.every(version => versionPattern.test(version))) {
        throw new Error(`CI-SCAN-013: Unsupported fix version for ${finding.id}`);
    }
    for (const version of versions.sort(order)) {
        if (order(version, finding.installed) <= 0) continue;
        const url = `https://crates.io/api/v1/crates/${finding.package}/${version}`;
        const response = await fetch(url, {
            headers: { 'User-Agent': 'yrmuq CI vulnerability reporting' },
            signal: AbortSignal.timeout(15000),
        });
        if (response.status === 404) continue;
        if (!response.ok) throw new Error(`CI-SCAN-015: crates.io returned ${response.status} for ${finding.package}`);
        const crate = (await response.json()).version;
        if (crate?.num === version && crate.crate === finding.package && crate.yanked === false) {
            return version;
        }
    }
    return null;
}

export function breakingOnly(item) {
    if (!['cargo','npm','gomod','gobinary'].includes(item.platform)) return false;
    const current = item.installed.replace(/^v/, '');
    if (!versionPattern.test(current)) return false;
    const [major, minor] = current.split('.').map(Number);
    const fixes = item.fixed.split(',').map(v => v.trim().replace(/^v/, ''));
    return fixes.every(v => {
        if (!versionPattern.test(v) || order(current, v) >= 0) return false;
        const [x,y] = v.split('.').map(Number);
        return x > major || (major === 0 && (y > minor || minor === 0));
    });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    const [mode, directory, expected, output] = process.argv.slice(2);
    const findings = await scanFindings(directory, expected);
    const waivers = await activeWaivers(directory, findings);
    const checked = [];
    for (const item of findings) {
        let fix;
        try {
            fix = await releasedFix(item);
        } catch (error) {
            checked.push({ ...item, fix: null, error: error.message });
            continue;
        }
        checked.push({ ...item, fix, waiver: waivers.get(item) });
    }
    const lines = checked.map(item =>
        `${item.severity} ${item.id} ${item.package} ${item.installed} (${item.platform}, ${item.target}) → ${item.fix ?? item.error ?? 'no applicable released fix'}`);
    const blocking = checked.filter(item => item.fix && ['HIGH', 'CRITICAL'].includes(item.severity));
    const exceptions = [...new Set(blocking.filter(item => item.waiver).map(item => item.waiver))];
    const summary = [lines.join('\n') || 'No vulnerabilities found.', ...exceptions.map(entry =>
        `Waiver for ${entry.id} (expires ${entry.expired_at}): ${entry.statement.replace(/\s+/g, ' ')}`)].join('\n');
    console.log(summary);
    if (process.env.GITHUB_STEP_SUMMARY) {
        await writeFile(process.env.GITHUB_STEP_SUMMARY, `${summary}\n`, { flag: 'a' });
    }
    if (output) await writeFile(output, JSON.stringify(checked));
    if (checked.some(item => item.error && ['HIGH', 'CRITICAL'].includes(item.severity))) throw new Error('CI-SCAN-016: The fix verification is incomplete');
    const blocked = blocking.filter(item => !item.waiver).filter(item => {
        if (mode !== 'weekly' || !breakingOnly(item)) return true;
        const message = 'Manual Renovate PR required for ' + item.id + ' (' + item.package + ')';
        console.log('::warning::' + message);
        return false;
    });
    if (mode !== 'report' && blocked.length) {
        throw new Error('CI-SCAN-017: The release has HIGH/CRITICAL vulnerabilities with released fixes');
    }
}
