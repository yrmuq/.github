"""Check the package selection without updating the test host."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class DesktopSession(unittest.TestCase):
    def test_headless_wayland_includes_input_seat(self):
        script = Path(__file__).resolve().parents[1] / "desktop/install.sh"
        with tempfile.TemporaryDirectory() as work:
            for name, body in (("sed", "exit 0"), ("sudo", 'printf "%s\\n" "$@"')):
                stub = Path(work) / name
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o700)
            env = dict(os.environ, PATH=work + ":" + os.environ["PATH"], RUNNER_TEMP=work)
            for args, count in ((["weston", "flatpak"], 1), (["labwc", "weston"], 1),
                                (["xvfb", "xauth"], 0)):
                with self.subTest(args=args):
                    installed = subprocess.check_output(["sh", script, *args], env=env, text=True).splitlines()
                    self.assertEqual(installed.count("labwc"), count)
                    self.assertTrue(set(args) <= set(installed))
