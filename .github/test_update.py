import hashlib
import unittest
from unittest.mock import patch

from update import APP, REPO, update, verify_package


def release(version):
    assets = []
    for arch in ("amd64", "arm64"):
        name = f"SoulFire-{version}-{arch}.deb"
        assets.append({
            "name": name,
            "browser_download_url": f"https://github.com/{REPO}/releases/download/{version}/{name}",
            "size": 1,
            "digest": "sha256:" + hashlib.sha256(arch.encode()).hexdigest(),
        })
    return {"tag_name": version, "draft": False, "prerelease": False, "assets": assets}


class UpdateTest(unittest.TestCase):
    def setUp(self):
        self.manifest = "".join(
            f"        url: https://example.org/{source}\n        sha256: {'0' * 64}\n"
            for source in ("old-amd64.deb", "old-arm64.deb", f"{APP}.metainfo.xml")
        )
        self.metadata = (
            f'<component><id>{APP}</id><releases><release version="1.2.3"/></releases></component>'
        )
        download = patch("update.download", side_effect=lambda url, path: path.write_text(self.metadata))
        self.addCleanup(download.stop)
        self.download = download.start()

    @patch("update.verify_package")
    def test_only_changed_packages_are_downloaded(self, verify):
        current = update(self.manifest, release("1.2.3"))
        self.assertEqual([call.args[2] for call in verify.call_args_list], ["amd64", "arm64"])
        verify.reset_mock()
        self.assertEqual(update(current, release("1.2.3")), current)
        verify.assert_not_called()
        changed = release("1.2.3")
        changed["assets"][1]["digest"] = "sha256:" + "f" * 64
        update(current, changed)
        verify.assert_called_once()
        self.assertEqual(verify.call_args.args[2], "arm64")

    def test_refuses_partial_release_and_duplicate_sources(self):
        partial = release("1.2.3")
        partial["assets"].pop()
        with self.assertRaises(ValueError):
            update(self.manifest, partial)
        with self.assertRaises(ValueError):
            update(self.manifest * 2, release("1.2.3"))
        self.download.assert_not_called()

    def test_refuses_stale_metadata(self):
        with self.assertRaisesRegex(ValueError, "AppStream"):
            update(self.manifest, release("1.2.4"))

    def test_checks_digest_and_package_identity(self):
        with self.assertRaisesRegex(ValueError, "Checksum"):
            verify_package("url", "0" * 64, "amd64", "1.2.3")
        digest = hashlib.sha256(self.metadata.encode()).hexdigest()
        with patch("subprocess.check_output", return_value="soulfire 1.2.3 arm64"):
            with self.assertRaisesRegex(ValueError, "amd64"):
                verify_package("url", digest, "amd64", "1.2.3")
