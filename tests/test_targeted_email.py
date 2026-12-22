"""Prototype: the weekly email by neighborhood and kind (targeted-email/). Runs its node tests."""
import os
import shutil
import subprocess
import unittest

FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "targeted-email")


class TargetedEmail(unittest.TestCase):
    def test_node_suite(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("needs node")
        proc = subprocess.run([node, "--test"], cwd=FOLDER, capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)


if __name__ == "__main__":
    unittest.main()
