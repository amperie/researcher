from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from core.utils import profile_loader as loader


class ProfileCatalogTest(TestCase):
    def test_discovery_and_override_order(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            sibling, local, override = (root / name for name in ("plugins", "local", "override"))
            with patch.object(loader, "_SIBLING_PROFILES", sibling), patch.object(loader, "_PROFILES_DIR", local), patch.dict(
                "os.environ", {"RESEARCHER_PROFILES": str(override), "RESEARCHER_PROVIDER": ""}
            ):
                self.assertEqual(loader.list_profiles(), [])
                for directory in (sibling, local, override):
                    directory.mkdir()
                    (directory / "demo.yaml").write_text(
                        f"name: demo\npipeline: {{}}\nllm: {{}}\nprompts: {{}}\nsource: {directory.name}\n"
                        "experiment_adapter: {manifest: provider.json}\n"
                    )
                    self.assertEqual(loader.list_profiles(), ["demo"])
                    profile = loader.load_profile("demo")
                    self.assertEqual(profile["source"], directory.name)
                    self.assertEqual(profile["experiment_adapter"]["manifest"], str(directory / "provider.json"))
