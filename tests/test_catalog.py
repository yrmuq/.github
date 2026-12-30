from pathlib import Path
import re
import unittest


class ErrorCatalog(unittest.TestCase):
    def test_documented_codes(self):
        pattern = r'\bCI-[A-Z]+-\d{3}\b'
        catalog = Path('docs/errors.md').read_text()
        entries = re.findall(r'^\| `(' + pattern + r')` \| .+ \|$', catalog, re.M)
        self.assertEqual(len(entries), len(set(entries)))
        active = set()
        for folder in ('ci', 'ci/n8n', 'desktop', 'desktop/cargo', 'security', 'tests/container', '.github/workflows'):
            for path in Path(folder).iterdir():
                if '.env' not in path.name.lower() and not path.is_symlink() and path.suffix in ('.py', '.sh', '.mjs', '.yml', '.gradle'):
                    active.update(re.findall(pattern, path.read_text()))
        self.assertEqual(active, set(entries))
