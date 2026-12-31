"""WorkGate가 비교하는 서비스 버전을 빌드 설정 및 잠금 파일과 맞춘다."""

import json
import tomllib
import unittest
from pathlib import Path

from dave_face import __version__

ROOT = Path(__file__).resolve().parents[3]


class VersionSyncTest(unittest.TestCase):
    def test_all_versions_match(self):
        packages = tomllib.loads((ROOT / "apps/api/uv.lock").read_text())["package"]
        versions = {
            "apps/api/uv.lock": next(p["version"] for p in packages if p["name"] == "dave-face"),
            "package.json": json.loads((ROOT / "package.json").read_text())["version"],
            "apps/web/package.json": json.loads((ROOT / "apps/web/package.json").read_text())["version"],
            "apps/api/pyproject.toml": tomllib.loads((ROOT / "apps/api/pyproject.toml").read_text())["project"]["version"],
            "dave_face.__version__": __version__,
        }
        self.assertEqual(len(set(versions.values())), 1, versions)


if __name__ == "__main__":
    unittest.main()
