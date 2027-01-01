"""Select the Java database for archives, without extracting project or image files."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ARCHIVES = ('.jar', '.war', '.ear', '.par', '.jpi', '.hpi')

ARCHIVE_BYTES = tuple(ext.encode() for ext in ARCHIVES)

def blob(digest):
    if not re.fullmatch('sha256:[0-9a-f]{64}', digest):
        raise ValueError('invalid OCI digest')
    file = Path('oci/blobs/sha256', digest[7:])
    if file.resolve() != file.absolute() or not file.is_file():
        raise ValueError('invalid OCI blob')
    return file

def required():
    if Path('scan-target').is_dir() and not Path('oci/index.json').is_file():
        for _, dirs, files in os.walk('scan-target'):
            dirs[:] = [d for d in dirs if '.env' not in d.lower() and d != '.git']
            if any(f.lower().endswith(ARCHIVES) for f in files if '.env' not in f.lower()):
                return True
        return False
    index = json.loads(Path('oci/index.json').read_text())
    for manifest in index['manifests']:
        for layer in json.loads(blob(manifest['digest']).read_text())['layers']:
            with subprocess.Popen(['tar', '--ignore-case', '--exclude=*.env*', '-tf', str(blob(layer['digest']))],
                                  stdout=subprocess.PIPE) as process:
                found = any(row.rstrip().lower().endswith(ARCHIVE_BYTES) for row in process.stdout)
                if found:
                    process.terminate()
                    return True
                if process.wait():
                    raise RuntimeError('cannot inspect image layers')
    return False

if __name__ == '__main__':
    try:
        sys.exit(0 if required() else 1)
    except Exception as exc:
        print('CI-SCAN-022: Cannot determine whether Java database is needed', type(exc).__name__)
        sys.exit(2)
