"""Small non-secret settings fixtures for disposable desktop test sessions."""
import json
from pathlib import Path
import sys
import tomllib


def contains(actual, expected):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and contains(actual[k], v)
                                                for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            contains(a, b) for a, b in zip(actual, expected))
    return type(actual) is type(expected) and actual == expected


def profile(mode, file, state_root, language, width):
    sample = json.loads(Path('packaging/tests/profile.json').read_text())
    values = dict(sample['config'], language=language, settings_width=int(width))
    state = sample.get('state')
    extra = state_root / file.parent.name / sample.get('filename', 'unused')
    if extra.parent != state_root / file.parent.name or extra.is_symlink() or file.is_symlink():
        raise ValueError('CI-DESKTOP-012: Unsafe test profile')
    toml = file.suffix == '.toml'
    if mode == 'seed':
        file.parent.mkdir(parents=True, exist_ok=True)
        text = ''.join(f'{k} = {json.dumps(v)}\n' for k,v in values.items()) if toml else json.dumps(values)
        file.write_text(text)
        if state is not None:
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_text(json.dumps(state))
        return
    if mode != 'check':
        raise ValueError('CI-DESKTOP-012: Unsupported test operation')
    saved = (tomllib.loads if toml else json.loads)(file.read_text())
    if not contains(saved, values) or (state is not None and not contains(
            json.loads(extra.read_text()), sample.get('preserve', state))):
        raise ValueError('CI-DESKTOP-012: Stored settings or history changed')


if __name__ == '__main__':
    mode, file, state, language, width = sys.argv[1:]
    profile(mode, Path(file), Path(state), language, width)
