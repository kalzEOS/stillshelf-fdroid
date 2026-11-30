import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from release_channels import select_releases, extract_assets, verified_versions, validate_indexes


def release(tag, beta=False, draft=False):
    return {"tag_name": tag, "prerelease": beta, "draft": draft,
            "assets": [{"name": f"StillShelf-{tag}-fdroid.zip", "id": tag, "size": None}]}


class ReleaseChannelsTest(unittest.TestCase):
    def setUp(self):
        self.stable = release("v0.9.3")
        self.beta = release("v0.9.4-beta.1", True)

    def test_stable_and_beta_are_selected_independently(self):
        plan = select_releases([[self.beta], [self.stable]])
        self.assertEqual("v0.9.3", plan["stableTag"])
        self.assertEqual([False, True], [r["prerelease"] for r in plan["releases"]])

    def test_future_betas_use_numeric_not_lexical_order(self):
        plan = select_releases([self.stable, release("v0.9.4-beta.9", True), release("v0.9.4-beta.10", True)])
        self.assertEqual("v0.9.4-beta.10", plan["releases"][1]["tag"])

    def test_promoting_stable_retires_its_beta(self):
        plan = select_releases([self.stable, self.beta, release("v0.9.4")])
        self.assertEqual(["v0.9.4"], [r["tag"] for r in plan["releases"]])
        plan = select_releases([release("v0.9.4"), self.beta, release("v0.9.5-beta.1", True)])
        self.assertEqual("v0.9.5-beta.1", plan["releases"][1]["tag"])

    def test_drafts_and_mislabelled_releases_are_not_published(self):
        plan = select_releases([self.stable, release("v0.9.5-beta.1", True, True), release("v0.9.5-beta.2")])
        self.assertEqual(1, len(plan["releases"]))

    def test_missing_stable_or_selected_asset_fails_closed(self):
        with self.assertRaises(ValueError):
            select_releases([self.beta])
        missing = release("v0.9.5-beta.1", True)
        missing["assets"] = []
        with self.assertRaises(ValueError):
            select_releases([self.stable, missing])

    def test_manual_beta_dispatch_keeps_stable_and_rejects_old_tags(self):
        self.assertEqual(2, len(select_releases([self.stable, self.beta], self.beta["tag_name"])["releases"]))
        with self.assertRaises(ValueError):
            select_releases([self.stable, self.beta], "v0.9.2")

    def test_asset_changes_and_new_betas_change_the_publication_state(self):
        old = select_releases([self.stable, self.beta])
        changed = copy.deepcopy(self.beta)
        changed["assets"][0]["id"] = "replacement"
        self.assertNotEqual(old, select_releases([self.stable, changed]))
        self.assertNotEqual(old, select_releases([self.stable, release("v0.9.4-beta.2", True)]))
        self.assertEqual(old, select_releases([self.beta, self.stable]))

    def test_original_legacy_apk_is_supported_only_for_v092(self):
        old = release("v0.9.2")
        old["assets"][0]["name"] = "StillShelf-v0.9.2-fdroid.apk"
        self.assertTrue(select_releases([old])["releases"][0]["asset"].endswith(".apk"))

    def test_zip_extraction_rejects_wrong_apk_or_digest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = select_releases([self.stable])
            asset = root / plan["releases"][0]["asset"]
            with zipfile.ZipFile(asset, "w") as archive:
                archive.writestr("StillShelf-v0.9.3-fdroid.apk", b"fixture")
            extract_assets(plan, root, root / "repo")
            self.assertEqual(b"fixture", (root / "repo/StillShelf-v0.9.3-fdroid.apk").read_bytes())
            plan["releases"][0]["digest"] = "sha256:wrong"
            with self.assertRaises(ValueError):
                extract_assets(plan, root, root / "repo")
            plan["releases"][0]["digest"] = None
            with zipfile.ZipFile(asset, "w") as archive:
                archive.writestr("../wrong.apk", b"fixture")
            with self.assertRaises(ValueError):
                extract_assets(plan, root, root / "repo")

    def test_manifest_ordering_and_version_names_are_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            plan = select_releases([self.stable, self.beta])
            for r, code in zip(plan["releases"], [143, 144]):
                (root / f"{r['tag']}.txt").write_text(
                    f"package: name='com.stillshelf.app' versionCode='{code}' versionName='{r['tag'][1:]}'\n")
            self.assertEqual([143, 144], [v["code"] for v in verified_versions(plan, root)])
            (root / "v0.9.4-beta.1.txt").write_text(
                "package: name='com.stillshelf.app' versionCode='143' versionName='0.9.4-beta.1'\n")
            with self.assertRaises(ValueError):
                verified_versions(plan, root)

    def test_generated_index_cannot_recommend_beta_or_drop_stable(self):
        versions = [{"name": "0.9.3", "code": 143, "beta": False},
                    {"name": "0.9.4-beta.1", "code": 144, "beta": True}]
        v2 = {"repo": {"releaseChannels": {"Beta": {}}}, "packages": {"com.stillshelf.app": {"versions": {
            str(v["code"]): {"manifest": {"versionCode": v["code"], "versionName": v["name"]},
                              "releaseChannels": ["Beta"] if v["beta"] else []} for v in versions}}}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "index-v2.json").write_text(json.dumps(v2))
            v1 = {"apps": [{"packageName": "com.stillshelf.app", "suggestedVersionCode": "143"}]}
            (root / "index-v1.json").write_text(json.dumps(v1))
            validate_indexes(versions, root)
            v1["apps"][0]["suggestedVersionCode"] = "144"
            (root / "index-v1.json").write_text(json.dumps(v1))
            with self.assertRaises(ValueError):
                validate_indexes(versions, root)
            v2["packages"]["com.stillshelf.app"]["versions"].pop("143")
            (root / "index-v2.json").write_text(json.dumps(v2))
            with self.assertRaises(ValueError):
                validate_indexes(versions, root)


if __name__ == "__main__":
    unittest.main()
