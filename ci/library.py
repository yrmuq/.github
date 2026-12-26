"""Number npm development bundles without changing the source branch."""
import os
from pathlib import Path
import sys

from assets import api, dev_names, releases
from project import PROGRAM_PATHS, git, output, read, require
from release import VERSION, write_versions


def number():
    published = any(not r['draft'] and not r['prerelease'] for r in releases())
    tag = api('releases/latest')['tag_name'] if published else 'v0.0.0'
    require(VERSION.fullmatch(tag), 'Invalid stable version')
    # Only count program commits on dev. Sync merges and maintenance reuse the number.
    count = int(git('rev-list', '--count', '--first-parent', '--no-merges',
                    'origin/main..HEAD', '--', *PROGRAM_PATHS))
    require(count > 0, 'No development commits')
    return f'{tag[1:]}-dev.{count}'


def prepare(p, mode):
    require(p['profile'] == 'library' and p['ecosystem'] == 'npm', 'Expected npm library')
    if mode == 'plan':
        output(version=number())
        return
    version = os.environ['DEV_VERSION']
    targets = dev_names(p, version)
    if mode == 'inject':
        write_versions(p, version)
    elif mode == 'rename':
        for name, target in zip(p['assets'], targets, strict=True):
            Path('dist', name).rename(Path('dist', target))
    else:
        raise ValueError('Unknown development step')


if __name__ == '__main__':
    prepare(read(), sys.argv[1])
