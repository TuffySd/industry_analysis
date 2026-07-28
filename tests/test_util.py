import tempfile
import unittest
from pathlib import Path

from industry_skill_distiller.util import scan_secrets


class SecretScanTests(unittest.TestCase):
    def test_blank_env_placeholder_is_not_a_secret(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env.example"
            path.write_text(
                "SERVICE_API_KEY=\nSERVICE_MODEL=test-model\n",
                encoding="utf-8",
            )
            self.assertEqual(scan_secrets([path]), [])

    def test_variable_lookup_is_not_a_plaintext_secret(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "client.py"
            path.write_text(
                'api_key = resolved["api_key"]\n',
                encoding="utf-8",
            )
            self.assertEqual(scan_secrets([path]), [])

    def test_literal_token_is_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unsafe.txt"
            path.write_text(
                "token=" + "sk-" + "unsafecredential123\n",
                encoding="utf-8",
            )
            self.assertEqual(scan_secrets([path]), [str(path)])


if __name__ == "__main__":
    unittest.main()
