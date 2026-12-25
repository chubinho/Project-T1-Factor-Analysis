"""Render both overlays in a disposable tree, without contacting Kubernetes."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import metabase_release as release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tree = tempfile.TemporaryDirectory()
        self.addCleanup(tree.cleanup)
        root = Path(tree.name) / "metabase"
        shutil.copytree("kustomization/metabase", root)
        setting = patch.object(release, "OVERLAYS", root / "overlays")
        setting.start()
        self.addCleanup(setting.stop)

    def test_promote(self):
        prod = release.manifest("prod")
        before = prod.read_bytes()
        for sha in ("1" * 40, "2" * 40):
            release.activate("dev", sha)
            self.assertEqual(before, prod.read_bytes())
            release.activate("prod", sha)
            before = prod.read_bytes()
            release.activate("prod", sha)
            self.assertEqual(before, prod.read_bytes())
            for env in ["dev", "prod"]:
                rendered = subprocess.check_output(
                    ["kubectl", "kustomize", release.manifest(env).parent], text=True
                )
                deployment, = [obj for obj in yaml.safe_load_all(rendered) if obj["kind"] == "Deployment"]
                containers = {c["name"]: c for c in deployment["spec"]["template"]["spec"]["containers"]}
                for container, image in [("app", "metabase"), ("factor-analysis", "factor-analysis")]:
                    self.assertEqual(containers[container]["image"], f"{release.REGISTRY}/{image}:sha-{sha}")
                gateway = {entry["name"]: entry for entry in containers["app"]["env"]}
                calculator = {entry["name"]: entry for entry in containers["factor-analysis"]["env"]}
                self.assertEqual(gateway["MB_PORTFOLIO_PROXY_ENABLED"]["value"], "true")
                self.assertEqual(gateway["MB_PORTFOLIO_GATEWAY_URL"]["valueFrom"]["configMapKeyRef"]["optional"],
                                 env == "dev")
                self.assertEqual(calculator["DATABASE_DSN"]["valueFrom"]["secretKeyRef"]["optional"], env == "dev")
                if env == "prod":
                    self.assertEqual(gateway["MB_PORTFOLIO_PROXY_RESTRICTED"]["value"], "true")

    def test_reject_stale_or_mixed_images(self):
        tested = "a" * 40
        release.activate("dev", tested)
        original = release.manifest("prod").read_bytes()
        for sha in ["latest", "a" * 7, "b" * 40]:
            with self.assertRaises(ValueError):
                release.activate("prod", sha)
        path = release.manifest("dev")
        path.write_text(path.read_text().replace(tested, "f" * 40, 1))
        with self.assertRaises(ValueError):
            release.activate("prod", tested)
        self.assertEqual(original, release.manifest("prod").read_bytes())


if __name__ == "__main__":
    unittest.main()
