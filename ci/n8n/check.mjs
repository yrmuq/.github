import assert from 'node:assert/strict';
import { cpSync, existsSync, lstatSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { createRequire, isBuiltin, registerHooks } from 'node:module';
import { dirname, join, resolve, sep } from 'node:path';
import { fileURLToPath } from 'node:url';

const [action, target] = process.argv.slice(2);
const staging = action === 'stage';
const root = resolve(staging ? '.' : target);
const file = join(root, 'package.json');
const manifest = JSON.parse(readFileSync(file, 'utf8'));
const { name, version, n8n, files } = manifest;
assert(/^@yrmuq\/n8n-nodes-[a-z0-9-]+$/.test(name) && version === readFileSync('VERSION', 'utf8').trim()
    && n8n?.nodes?.length && n8n.credentials?.length && n8n.nodes.includes(manifest.main)
    && files?.includes('dist') && files.includes('assets')
    && files.every(dir => ['dist', 'assets', 'examples'].includes(dir)), 'CI-NODE-001: Invalid n8n manifest');

function requireFile(path) {
    assert(path.startsWith(root + sep) && existsSync(path) && lstatSync(path).isFile()
        && lstatSync(path).size, 'CI-NODE-002: Missing package file ' + path);
}

function checkTree(dir) {
    assert(lstatSync(dir).isDirectory(), 'CI-NODE-003: Expected a directory');
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const path = join(dir, entry.name);
        assert(!/\.env/i.test(entry.name) && !entry.isSymbolicLink()
            && !/\.(?:node|tgz|tar\.gz)$/i.test(entry.name)
            && entry.name !== 'n8n-workflow', 'CI-NODE-003: Unexpected file in ' + dir);
        if (entry.isDirectory()) checkTree(path);
        else assert(entry.isFile() && lstatSync(path).nlink === 1, 'CI-NODE-003: Expected regular file');
    }
}

if (staging) {
    if (existsSync('npm-dist')) {
        assert(lstatSync('npm-dist').isDirectory() && readdirSync('npm-dist', { withFileTypes: true })
            .every(item => item.isFile() && /^yrmuq-n8n-nodes-[a-z0-9.-]+\.tgz$/.test(item.name)
                && !/\.env/i.test(item.name)), 'CI-NODE-003: Unexpected npm output');
    }
    for (const dir of files) checkTree(dir);
    for (const path of ['package.json', 'README.md', 'LICENSE', ...files]) {
        cpSync(path, join(target, path), { recursive: true });
    }
    if (version.includes('-dev.')) {
        manifest.name += '-dev';
        writeFileSync(join(target, 'package.json'), JSON.stringify(manifest, null, 2) + '\n');
        for (const entry of n8n.nodes) {
            requireFile(resolve(root, entry));
            const path = join(target, entry.replace(/\.js$/, '.json'));
            const codex = JSON.parse(readFileSync(path, 'utf8'));
            assert(codex.node.startsWith(name + '.'), 'CI-NODE-006: Unexpected node ID');
            codex.node = manifest.name + codex.node.slice(name.length) + 'Dev';
            writeFileSync(path, JSON.stringify(codex, null, 2) + '\n');
        }
    }
    console.log(manifest.name);
} else {
    checkTree(root);
    for (const path of ['README.md', 'LICENSE', 'assets/logo.webp', 'assets/screenshot.webp']) {
        requireFile(join(root, path));
    }
    if (files.includes('examples')) {
        requireFile(join(root, 'examples/7z-setup.md'));
        requireFile(join(root, 'examples/7z-archive-workflow.example.json'));
    }
    const load = createRequire(file);
    const host = createRequire(resolve('package.json')).resolve('n8n-workflow');
    assert.equal(load.resolve('n8n-workflow'), host, 'CI-NODE-005: Expected host n8n-workflow');
    // Reject accidental fallback to any build dependencies, including transitive ones.
    registerHooks({
        resolve(specifier, context, next) {
            const result = next(specifier, context);
            if (!isBuiltin(specifier) && context.parentURL?.startsWith('file:')
                && fileURLToPath(context.parentURL).startsWith(root + sep)) {
                const resolved = fileURLToPath(result.url);
                assert(resolved.startsWith(root + sep) || (specifier === 'n8n-workflow' && resolved === host),
                    'CI-NODE-004: External package dependency ' + specifier);
            }
            return result;
        },
    });
    for (const dep of Object.keys(manifest.dependencies ?? {})) {
        assert(load.resolve(dep).startsWith(join(root, 'node_modules') + sep), 'CI-NODE-004: Missing ' + dep);
        load(dep);
    }
    for (const entry of [...n8n.nodes, ...n8n.credentials]) {
        const path = resolve(root, entry);
        requireFile(path);
        const Type = Object.values(load(path))[0];
        assert.equal(typeof Type, 'function', 'CI-NODE-006: Missing constructor');
        const instance = new Type();
        const icon = (instance.description ?? instance).icon;
        assert(icon?.startsWith('file:'), 'CI-NODE-006: Missing icon');
        requireFile(resolve(dirname(path), icon.slice(5)));
        if (entry.endsWith('.node.js')) {
            const codex = path.replace(/\.js$/, '.json');
            requireFile(codex);
            assert.equal(JSON.parse(readFileSync(codex, 'utf8')).node, name + '.' + instance.description.name,
                'CI-NODE-006: Mismatched node ID');
        }
        if (version.includes('-dev.')) {
            const identity = instance.description ?? instance;
            assert(name.endsWith('-dev') && identity.name.endsWith('Dev') && identity.displayName.endsWith(' dev'),
                'CI-NODE-006: Expected separate development identity');
        }
    }
}
