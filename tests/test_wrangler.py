import tempfile
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import patch

from src.frontmatter import SourceError
from src.wrangler import check_wrangler_login, find_wrangler


class WranglerTests(unittest.TestCase):
    def test_finds_executable_in_nvm_when_path_lookup_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary) / ".nvm/versions/node/v22/bin/wrangler"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n")
            binary.chmod(0o755)
            with patch("src.wrangler.shutil.which", return_value=None), patch("src.wrangler.Path.home", return_value=Path(temporary)):
                self.assertEqual(find_wrangler(), str(binary))

    def test_reports_not_logged_in(self):
        result = CompletedProcess(["wrangler", "whoami"], 1, "", "Not logged in")
        with patch("src.wrangler.subprocess.run", return_value=result):
            with self.assertRaisesRegex(SourceError, "not logged in"):
                check_wrangler_login("/usr/bin/wrangler", Path("."))
