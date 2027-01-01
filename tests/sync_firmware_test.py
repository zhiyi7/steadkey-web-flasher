import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from sync_firmware import TARGETS, build_manifest, selected_tags


class SyncFirmwareTest(unittest.TestCase):
    def test_current_and_previous_stable_release(self):
        releases = [
            {"tagName": "v1.3.0-rc.0"},
            {"tagName": "v1.1.0"},
            {"tagName": "v1.2.1", "isLatest": True},
            {"tagName": "v1.2.0"},
            {"tagName": "v1.0.0"},
        ]
        self.assertEqual(selected_tags(releases), ["v1.2.1", "v1.2.0"])
        self.assertEqual(selected_tags([{"tagName": "v1.0.0"}]), ["v1.0.0"])
        self.assertEqual(selected_tags([]), [])

    def populate(self, downloaded, tag, with_unsigned):
        dl = downloaded / tag
        dl.mkdir(parents=True)
        builds = []
        for board, mib in sorted(TARGETS):
            for signed in ([True, False] if with_unsigned else [True]):
                assets = []
                roles = {"bootloader": 0, "partition_table": 0xF000, "app": 0x10000} if board == "esp32-s3" else {"uf2": None}
                for role, addr in roles.items():
                    name = f"steadkey-{tag}-{board}-{mib}m-{'signed' if signed else 'unsigned'}-{role}"
                    data = name.encode()
                    # Unsigned artifacts deliberately need not be downloaded.
                    if signed:
                        (dl / name).write_bytes(data)
                    asset = {"role": role, "name": name, "sha256": hashlib.sha256(data).hexdigest()}
                    if addr is not None:
                        asset["address"] = addr
                    assets.append(asset)
                builds.append({"board": board, "flash_mib": mib, "identity": "steadkey", "signed": signed, "files": assets})
        (dl / "release-manifest.json").write_text(json.dumps({
            "schema_version": 1, "version": tag, "commit": "abc", "built_at_utc": "2026-12-31T00:00:00Z",
            "builds": builds,
        }))

    def test_mixed_old_manifest_and_signed_only_new_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.populate(root / "dl", "v1.2.1", False)
            self.populate(root / "dl", "v1.2.0", True)
            published = {"v1.2.1": "2027-01-01T05:49:40Z", "v1.2.0": "2026-12-31T22:48:41Z"}
            manifest = build_manifest(root / "out", root / "dl", ["v1.2.1", "v1.2.0"], published)
            self.assertEqual([r["version"] for r in manifest["releases"]], ["v1.2.1", "v1.2.0"])
            self.assertEqual([r["published_at_utc"] for r in manifest["releases"]], list(published.values()))
            for release in manifest["releases"]:
                self.assertEqual(len(release["builds"]), 4)
                self.assertTrue(all(b["signed"] is True for b in release["builds"]))
                self.assertEqual(sum(len(b["files"]) for b in release["builds"]), 8)
            self.assertEqual(len(list((root / "out" / "firmware").glob("*/*"))), 16)
            first = next((root / "dl" / "v1.2.0").glob("*-signed-*"))
            first.write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                build_manifest(root / "out", root / "dl", ["v1.2.1", "v1.2.0"], published)


if __name__ == "__main__":
    unittest.main()
