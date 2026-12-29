"""Generate channel-specific desktop resources from a stable Cargo package."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def render_launcher(source, slug, dev):
    if not dev:
        return source
    result = re.sub(r'^(Name(?:\[[^]]+\])?)=(.+)$', r'\1=\2 dev', source, flags=re.M)
    return re.sub(r'^(Exec|Icon|StartupWMClass)=' + re.escape(slug) + r'(?= |$)',
                  r'\1=' + slug + '-dev', result, flags=re.M)


def appimage(directory, profile, dev):
    slug = profile['display_name']
    stem = slug + ('-dev' if dev else '')
    app_id = profile['dev_id'] if dev else profile['stable_id']
    source = Path('packaging', profile['stable_id'] + '.desktop').read_text()
    desktop = directory / ((app_id if dev else slug) + '.desktop')
    desktop.write_text(render_launcher(source, slug, dev))
    shutil.copyfile(desktop, directory / 'usr/share/applications' / (app_id + '.desktop'))
    if dev:
        (directory / 'usr/bin' / stem).symlink_to(slug)
        for ext in ('.svg', '.png'):
            (directory / (slug + ext)).rename(directory / (stem + ext))
    shutil.copyfile(directory / (stem + '.svg'),
                    directory / 'usr/share/icons/hicolor/scalable/apps' / (stem + '.svg'))


def manifest(profile, dev):
    data = json.loads(Path(profile['manifest']).read_text())
    stable, new, slug = profile['stable_id'], profile['dev_id'], profile['display_name']
    if data['app-id'] != stable or data['command'] != slug:
        raise ValueError('CI-PROFILE-018: Flatpak identity')
    if not dev:
        return data
    data['app-id'] = new
    module, = data['modules']
    commands = module['build-commands']
    build = 'cargo build --offline --locked --release --features stable'
    commands[commands.index(build)] = build.removesuffix(' --features stable')
    # Preserve the source filenames and private executables inside the sandbox.
    commands[:] = [line.replace('/apps/' + stable, '/apps/' + new)
                   .replace('/applications/' + stable, '/applications/' + new)
                   .replace('/metainfo/' + stable, '/metainfo/' + new)
                   .replace('Icon=' + stable, 'Icon=' + new) for line in commands]
    commands.append(f"""sed -Ei '/^Name(\\[[^]]+\\])?=/s/$/ dev/;s/^StartupWMClass={slug}$/StartupWMClass={slug}-dev/' /app/share/applications/{new}.desktop""")
    if any('/metainfo/' in line for line in commands):
        commands.append(f"""sed -i 's/{re.escape(stable)}/{new}/g;s@<name>{slug}</name>@<name>{slug} dev</name>@' /app/share/metainfo/{new}.metainfo.xml""")
    return data


if __name__ == '__main__':
    mode, channel, output = sys.argv[1:]
    if channel not in ('stable', 'test'):
        raise SystemExit('Unknown channel')
    project = json.loads(subprocess.check_output(['yq', '-o=json', '.', '.github/project.yml']))
    profile = dict(project['desktop'], stable_id=project['id'])
    if mode == 'appimage':
        appimage(Path(output), profile, channel == 'test')
    elif mode == 'flatpak':
        Path(output).write_text(json.dumps(manifest(profile, channel == 'test'), indent=2))
    else:
        raise SystemExit('Unknown format')
