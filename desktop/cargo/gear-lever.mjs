import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const repo = process.env.GITHUB_REPOSITORY;
const assetName = run('yq', '-er', '.name', '.github/project.yml') + '-x86_64.AppImage';
if (process.env.GITHUB_ACTIONS !== 'true') throw new Error('Use an isolated Actions runner');
const directory = mkdtempSync(join(tmpdir(), 'gear-lever-'));

function profile(mode, image) {
    const { GH_TOKEN, GITHUB_TOKEN, ...env } = process.env;
    Object.assign(env, {
        XDG_CONFIG_HOME: join(directory, 'configuration'), XDG_STATE_HOME: join(directory, 'state'),
        XDG_DATA_HOME: join(directory, 'data'), XDG_CACHE_HOME: join(directory, 'cache'),
    });
    execFileSync('bash', ['shared-ci/desktop/cargo/upgrade.sh', mode, image], { env, stdio: 'inherit' });
}

function run(program, ...args) {
    return execFileSync(program, args, { encoding: 'utf8' }).trim();
}

function gear(...args) {
    return run('env', '-u', 'GH_TOKEN', '-u', 'GITHUB_TOKEN', 'flatpak', 'run', `--filesystem=${directory}`, 'it.mijorus.gearlever', ...args);
}

const listing = run('gh', 'api', '--paginate', `repos/${repo}/releases?per_page=100`,
    '--jq', '.[] | {tag_name,draft,prerelease,assets}');
const releases = listing.split('\n').map(line => JSON.parse(line));
const latest = process.env.RELEASE_TAG;
if (latest !== run('gh', 'api', `repos/${repo}/releases/latest`, '--jq', '.tag_name')) {
    throw new Error('The requested version is not GitHub Latest');
}
const download = new Map();

function assetFor(tag) {
    const asset = releases.find(release => release.tag_name === tag)?.assets
        .find(item => item.name === assetName);
    if (!asset?.digest) throw new Error(`The AppImage for ${tag} has no GitHub checksum`);
    return asset;
}

function acquire(tag) {
    if (download.has(tag)) return download.get(tag);
    const asset = assetFor(tag);
    const expected = `https://github.com/${repo}/releases/download/${tag}/${assetName}`;
    if (asset.browser_download_url !== expected) throw new Error('Unexpected published asset URL');
    const folder = join(directory, tag);
    mkdirSync(folder, { recursive: true });
    const path = join(folder, assetName);
    run('curl', '-fLSs', '--retry', '3', expected, '-o', path);
    if (digest(path) !== asset.digest) throw new Error(`Checksum mismatch for ${tag}`);
    run('chmod', '+x', path);
    download.set(tag, path);
    return path;
}

function digest(path) {
    return `sha256:${createHash('sha256').update(readFileSync(path)).digest('hex')}`;
}

function installed() {
    const packages = JSON.parse(gear('--list-installed', '--json')).installed;
    if (packages.length !== 1) throw new Error('Expected only one AppImage in the test profile');
    return packages[0].path;
}

function integrate(tag) {
    const path = join(directory, assetName);
    copyFileSync(acquire(tag), path);
    gear('--integrate', path, '--yes');
}

function verify(source, target) {
    integrate(source);
    try {
        if (digest(installed()) !== assetFor(source).digest) throw new Error('Wrong source AppImage');
        profile('previous', installed());
        gear('--update', installed(), '--yes');
        const result = installed();
        if (digest(result) !== assetFor(target).digest) {
            throw new Error(`Gear Lever did not install ${target} from ${source}`);
        }
        profile('current', result);
        console.log(`Gear Lever ${source} → ${target} verified`);
    } finally {
        gear('--remove', installed(), '--yes');
    }
}

try {
    const previousStable = releases.find(item => !item.draft && !item.prerelease &&
        item.tag_name !== latest && /^v\d+\.\d+\.\d+$/.test(item.tag_name));
    if (previousStable?.assets.some(asset => asset.name === assetName)) {
        verify(previousStable.tag_name, latest);
    } else {
        console.log('::notice::No compatible earlier AppImage. Checking the current installation.');
    }
    integrate(latest);
    try {
        if (digest(installed()) !== assetFor(latest).digest) throw new Error('Wrong latest AppImage');
        const updates = JSON.parse(gear('--list-updates', '--json')).updates;
        if (updates.length) throw new Error('The latest stable AppImage was offered an update');
        console.log(`Stable ${latest} has no pending update`);
    } finally {
        gear('--remove', installed(), '--yes');
    }
} finally {
    rmSync(directory, { recursive: true, force: true });
}
