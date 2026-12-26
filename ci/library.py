"""Number npm development bundles without changing the source branch."""
import os
from pathlib import Path
import sys

from assets import dev_names
from project import output, read, require
from release import development_version, write_versions


def prepare(p, mode):
    require(p['profile'] == 'library' and p['ecosystem'] == 'npm', 'Expected npm library')
    if mode == 'plan':
        output(version=development_version())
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
