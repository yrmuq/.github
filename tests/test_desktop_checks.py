import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ci'))
import assets
import recovery


class DesktopChecks(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)

    def shell(self, source, **env):
        return sp.run(['bash','-euo','pipefail','-c',source], cwd=self.work, text=True,
                      env=dict(os.environ, HOME=str(self.work), SCRIPTS=str(ROOT / 'desktop'),
                               PATH=str(self.work)+':'+os.environ['PATH'], **env),
                      capture_output=True, timeout=30)

    def command(self, name, body):
        path = self.work / name
        path.write_text('#!/bin/sh\nset -eu\n'+body+'\n')
        path.chmod(0o755)
        return path

    def test_settings_follow_channel_and_survive_serialization(self):
        (self.work / '.github').mkdir()
        (self.work / '.github/project.yml').write_text('''desktop:
  config: demo/app.ron
  settings:
    area: data
    dev_config: demo.dev/app.ron
    stable: {language: ru, theme: dark}
    dev: {language: en, theme: light}
''')
        result = self.shell('''
source "$SCRIPTS/settings.sh"
settings_enabled
export XDG_DATA_HOME="$HOME/data"
test "$(settings_path appimage dev org.demo.Dev)" = "$HOME/data/demo.dev/app.ron"
test "$(settings_path flatpak stable org.demo)" = "$HOME/.var/app/org.demo/data/demo/app.ron"
if settings_seed missing stable; then exit 1; fi
echo '{}' > state
settings_seed state stable
settings_check state stable
echo '{"theme":"dark","other":"ignored","language":"ru",}' > state
settings_check state stable
if settings_check state dev; then exit 1; fi
echo '{"theme":"dark","language":"english"}' > state
if settings_check state stable; then exit 1; fi
''')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_launch_rejects_late_failure_and_runtime_errors(self):
        self.command('xwininfo', 'echo \'  0x123 "Demo"\'')
        self.command('sleep', '/bin/sleep 0.1')
        for script, code in [('exit 139', 139),
                             ('echo "Fontconfig error: missing" >&2; exec /bin/sleep 5', 1),
                             ('exec /bin/sleep 5', 0)]:
            self.command('app', script)
            result = self.shell('sh "$SCRIPTS/gui.sh" appimage x11 ./app', X11_TITLE='Demo',
                                CLEAN_CLOSE='false', EXACT_TITLE='true')
            self.assertEqual(result.returncode, code, result.stderr)
            if code == 1:
                self.assertIn('CI-DESKTOP-010', result.stderr)

    def test_signed_bundle_is_independent_of_the_live_channel(self):
        self.command('ostree', 'echo bundle')
        self.command('flatpak', '''case "$1" in
    info) echo "$INSTALLED" ;;
    remote-info) echo current ;;
esac''')
        ref = self.work / 'Demo.flatpakref'
        ref.write_text('Name=org.example.Demo\nBranch=stable\n# Commit-x86_64=bundle\n')
        self.command('uname', 'echo x86_64')
        def check(mode, installed):
            return self.shell('bash "$SCRIPTS/tagged-flatpak.sh" '+mode, APP_ID='org.example.Demo',
                              APP_NAME='Demo', INSTALLED=installed)
        self.assertEqual(check('install','bundle').returncode, 0)
        self.assertIn('CI-DESKTOP-013',check('channel','bundle').stderr)
        self.assertIn('CI-DESKTOP-013',check('install','current').stderr)
        ref.write_text(ref.read_text().replace('=bundle','=other'))
        self.assertIn('CI-DESKTOP-013',check('install','bundle').stderr)

    def test_upgrade_uses_an_older_verified_dev_archive(self):
        p = dict(name='Demo',desktop=dict(settings={'area':'data'}))
        archive = self.work / 'prior.zip'
        with zipfile.ZipFile(archive,'w') as package:
            package.writestr('Demo-1.0.0-dev.1-x86_64.AppImage', b'previous')
        item = dict(name='package-x86_64-appimage', id=8, expired=False, digest=assets.digest(archive))
        run = dict(path='.github/workflows/dev.yml', head_sha='a'*40, id=1, head_branch='dev',
                   event='push', head_repository={'full_name':'owner/demo'}, conclusion='success')
        runs = dict(workflow_runs=[dict(run,head_sha='b'*40), dict(run,event='pull_request'),run])
        def download(*args, stdout, **kwargs):
            stdout.write(archive.read_bytes())
        with patch.object(assets, 'repo','owner/demo'), patch.object(assets, 'sha','b'*40), \
             patch.object(assets.sp,'call',return_value=0), patch.object(assets.sp,'run',side_effect=download), \
             patch.dict(os.environ,TARGETS='["appimage"]', REUSED='[]', RUNNER_TEMP=str(self.work)), \
             patch.object(assets, 'output') as report, \
             patch.object(assets, 'api',side_effect=[runs,dict(artifacts=[item])]):
            assets.baseline(p)
            report.assert_called_once_with(baseline='["appimage"]')
            self.assertEqual((self.work/'desktop-baseline/appimage').read_bytes(), b'previous')

    def test_independent_probes_repeat_only_failed_native_launches(self):
        run = dict(path='.github/workflows/verify-packages.yml', head_branch='main', event='workflow_dispatch',
                   head_repository={'full_name':'owner/demo'}, display_title='v1.0.0', run_attempt=2, conclusion='failure')
        step = dict(name='Launch without the other display server', conclusion='failure')
        failed = dict(name='desktop / native (flatpak, wayland)', conclusion='failure', steps=[step])
        unrelated = dict(name='desktop / native (appimage, x11)', conclusion='failure',
                         steps=[dict(step, name='Install the test host')])
        evidence = dict(bad={'tag':'v1.0.0'}, prior={'tag':'v0.9.9'})
        with patch.dict(os.environ,VERIFY_RUN='3',VERIFY_ATTEMPT='2'), \
             patch.object(recovery,'repo','owner/demo'), patch.object(recovery,'select',return_value=evidence), \
             patch.object(recovery,'api',side_effect=[run,dict(jobs=[failed,unrelated]),run,dict(jobs=[unrelated])]), \
             patch.object(recovery,'output') as report, patch.object(recovery,'probe',side_effect=[139,0]) as check:
            recovery.confirm({'profile':'desktop'}, 'v1.0.0')
            self.assertEqual([call.args[2:] for call in check.call_args_list],[('flatpak','wayland')]*2)
            result = json.loads(report.call_args.kwargs['evidence'])
            self.assertEqual(result['session'],'wayland')
            with self.assertRaisesRegex(ValueError,'CI-RECOVERY-023'):
                recovery.failed_launches('v1.0.0')
