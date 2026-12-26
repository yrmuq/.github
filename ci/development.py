"""Plan and inject opt-in desktop and npm versions in disposable build checkouts."""
import os
import sys
from pathlib import Path

import library
from assets import desktop_asset
from project import output, read, require
from release import development_version, write_versions


def prepare(p, mode):
    if p['profile'] == 'library':
        library.prepare(p, mode)
        return
    require(p['profile'] == 'desktop' and p['desktop'].get('numbered_dev'), 'CI-BUILD-001: Unexpected dev version')
    if mode == 'plan':
        output(version=development_version())
        return
    version = os.environ['DEV_VERSION']
    fmt = os.environ['FORMAT']
    target = desktop_asset(p, fmt, version)
    require(os.environ['ARCH'] == 'x86_64' and os.environ['CHANNEL'] == 'test', 'CI-BUILD-002: Expected a dev build')
    if mode == 'inject':
        write_versions(p, version)
    elif mode == 'rename':
        Path('dist', desktop_asset(p, fmt)).rename(Path('dist', target))
    else:
        raise ValueError('CI-BUILD-003: Unknown development step')


if __name__ == '__main__':
    prepare(read(), sys.argv[1])
