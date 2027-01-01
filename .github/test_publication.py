import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import publish_catalog as catalog
import stage_release as stage


class CatalogTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        record = {"revision": 2, "entry": "cli", "assets": [
            {"bytes": 1, "url": "https://example.org/a", "sha256": "a" * 64}]}
        for name, platform in catalog.PLATFORMS.items():
            folder = self.root / ("catalog-" + name)
            folder.mkdir()
            keys = ["media-ffmpeg", "speakers-pack", "speech-cpu"]
            keys += ["assistant-metal", "speech-metal"] if name == "macos-arm64" else ["assistant-cpu"]
            (folder / (name + ".json")).write_text(json.dumps({platform + "/" + k: record for k in keys}))
        self.records = catalog.candidates(self.root)
        self.path = self.root / "catalog-linux-x64/linux-x64.json"

    def test_incomplete_or_swapped_input(self):
        for text in ['{}', '{"x":1,"x":2}', '{"WindowsX86_64/test":{}}']:
            self.path.write_text(text)
            with self.assertRaises(ValueError):
                catalog.candidates(self.root)
        self.path.unlink()
        self.path.parent.rmdir()
        with self.assertRaises(ValueError):
            catalog.candidates(self.root)

    def test_immutable_revision_and_mirror(self):
        old = copy.deepcopy(self.records)
        key = "LinuxX86_64/speech-cpu"
        asset = old[key]["assets"][0]
        asset["upstream_url"], asset["url"] = asset["url"], "https://example.org/mirror"
        old["LinuxX86_64/speech-vulkan"] = old[key]
        self.assertEqual(catalog.merge(old, self.records), old)
        self.records[key]["assets"][0]["bytes"] += 1
        for revision in [1, 2]:
            self.records[key]["revision"] = revision
            with self.assertRaises(ValueError):
                catalog.merge(old, self.records)
        self.records[key]["revision"] = 3
        self.assertEqual(catalog.merge(old, self.records)[key]["revision"], 3)

    def test_merge_retires_only_managed_rocm_records(self):
        old = copy.deepcopy(self.records)
        retired_ids = [
            "speech-rocm-gfx1103",
            "speech-rocm-gfx1150",
            "speech-rocm-gfx1151",
            "speech-rocm-gfx1200",
            "speech-rocm-gfx1201",
            "assistant-rocm",
            "assistant-rocm-gfx1103",
            "assistant-rocm-gfx1150",
            "assistant-rocm-gfx1151",
            "assistant-rocm-gfx1200",
            "assistant-rocm-gfx1201",
        ]
        for platform in catalog.PLATFORMS.values():
            for component in retired_ids:
                old[f"{platform}/{component}"] = copy.deepcopy(self.records[f"{platform}/speech-cpu"])
            old[f"{platform}/assistant-vulkan"] = copy.deepcopy(self.records[f"{platform}/speech-cpu"])
        old["LinuxX86_64/other-stale-component"] = copy.deepcopy(self.records["LinuxX86_64/speech-cpu"])

        merged = catalog.merge(old, self.records)

        for platform in catalog.PLATFORMS.values():
            self.assertIn(f"{platform}/assistant-vulkan", merged)
            for component in retired_ids:
                self.assertNotIn(f"{platform}/{component}", merged)
        self.assertIn("LinuxX86_64/other-stale-component", merged)

    def test_changed_resolver_artifact_cannot_be_signed(self):
        digest = catalog.candidate_digest(self.records)
        changed = copy.deepcopy(self.records)
        changed["LinuxX86_64/speech-cpu"]["revision"] += 1
        with patch.object(catalog, "previous", return_value=(52, self.records, None)), patch.object(
                catalog, "candidates", return_value=changed), patch.dict(
                os.environ, CHECKED_CATALOG_DIGEST=digest, CATALOG_SIGNING_KEY="unused"), patch.object(
                catalog, "signature") as sign, self.assertRaisesRegex(ValueError, "changed after validation"):
            catalog.main("publish")
        sign.assert_not_called()

    def test_expiry_bound_to_bytes_and_revision(self):
        metadata = catalog.expiration(b"abc", 55, 10)
        expires = catalog.validate_expiration(metadata, b"abc", 55, 10)
        for data, rev, now in [(b"ab", 55, 10), (b"abc", 54, 10), (b"abc", 55, expires)]:
            with self.assertRaises(ValueError):
                catalog.validate_expiration(metadata, data, rev, now)
        self.assertFalse(catalog.publication_needed({}, {}, expires, 10))
        self.assertTrue(catalog.publication_needed({}, {}, expires, expires - 1))
        with self.assertRaises(ValueError):
            catalog.expiration_assets_present([catalog.EXPIRY_FILE])

    def test_only_legacy_publisher_can_omit_expiry(self):
        row = dict(tag_name="runtime-catalog-v1-52", draft=False, prerelease=False,
                   assets=[], target_commitish=catalog.LEGACY_PUBLISHER)
        with patch.object(catalog, "releases", return_value=[row]), patch.object(
                catalog, "signature"), patch("subprocess.check_output", return_value=json.dumps(self.records)):
            self.assertEqual(catalog.previous(), (52, self.records, None))
            row["target_commitish"] = "new"
            with self.assertRaises(ValueError):
                catalog.previous()

    def test_migration_then_no_op_then_renewal(self):
        key = subprocess.check_output(["openssl", "genpkey", "-algorithm", "Ed25519"])
        pub = subprocess.check_output(["openssl", "pkey", "-pubout", "-outform", "DER"], input=key)
        env = dict(SONAFOLIO_RUNTIME_PUBLIC_KEY=pub[-32:].hex(), CATALOG_SIGNING_KEY=key.decode(),
                   GITHUB_RUN_NUMBER="53", CHECKED_CATALOG_DIGEST=catalog.candidate_digest(self.records))
        published = []

        def capture(tag, title, notes, files):
            self.assertEqual(tag, "runtime-catalog-v1-53")
            assets = {file.name: file.read_bytes() for file in files}
            self.assertEqual(len(assets), 4)
            for name in (catalog.FILE, catalog.EXPIRY_FILE):
                catalog.signature(assets[name], signature=assets[name + ".sig"], filename=name)
            self.assertEqual(json.loads(assets[catalog.FILE]), self.records)
            published.append(catalog.validate_expiration(assets[catalog.EXPIRY_FILE],
                                                         assets[catalog.FILE], 53, now=100))

        for previous_expiry, count in [(None, 1), (100 + catalog.CATALOG_LIFETIME, 1),
                                       (100 + catalog.RENEWAL_WINDOW, 2)]:
            with patch.dict(os.environ, env), patch.object(catalog.time, "time", return_value=100), patch.object(
                    catalog, "previous", return_value=(52, self.records, previous_expiry)), patch.object(
                    catalog, "candidates", return_value=self.records), patch.object(
                    catalog, "publish", side_effect=capture):
                catalog.main("publish")
            self.assertEqual(len(published), count)

    def test_real_signatures_are_domain_separated(self):
        key = subprocess.check_output(["openssl", "genpkey", "-algorithm", "Ed25519"])
        pub = subprocess.check_output(["openssl", "pkey", "-pubout", "-outform", "DER"], input=key)
        with patch.dict(os.environ, SONAFOLIO_RUNTIME_PUBLIC_KEY=pub[-32:].hex()):
            sig = catalog.signature(b"abc", private=key.decode())
            with self.assertRaises(subprocess.CalledProcessError):
                catalog.signature(b"abc", signature=sig, filename=catalog.EXPIRY_FILE)


@patch.dict(os.environ, GITHUB_SHA="commit")
class StageTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.file = Path(work.name) / "pack"
        self.file.write_bytes(b"pack")
        self.tag = "runtime-catalog-v1-52"
        self.draft = dict(id=42, tag_name=self.tag, target_commitish="commit", draft=True, assets=[])
        size, digest = stage.fingerprint(self.file)
        self.asset = dict(name="pack", size=size, digest=digest, state="uploaded")

    def publish(self):
        stage.publish(self.tag, "title", "notes", [self.file])

    def test_corrupt_missing_or_extra_assets_never_published(self):
        for assets in [[], [dict(self.asset, digest="bad")], [self.asset, self.asset],
                       [dict(self.asset, state="starter")], [dict(self.asset, size=1)]]:
            with patch.object(stage, "releases", return_value=[]), patch.object(
                    stage, "api", side_effect=[self.draft, dict(self.draft, assets=assets)]) as api, patch(
                    "subprocess.run"), self.assertRaises(ValueError):
                self.publish()
            self.assertEqual(api.call_count, 2)

    def test_interrupted_upload_does_not_promote(self):
        with patch.object(stage, "releases", return_value=[]), patch.object(
                stage, "api", return_value=self.draft) as api, patch(
                "subprocess.run", side_effect=TimeoutError), self.assertRaises(TimeoutError):
            self.publish()
        self.assertEqual(api.call_count, 1)

    def test_verified_draft_can_resume_without_reupload(self):
        for kind in ["catalog", "macos", "speakers"]:
            self.tag = f"runtime-{kind}-v1-52"
            draft = dict(self.draft, tag_name=self.tag, assets=[self.asset])
            with patch.object(stage, "releases", return_value=[draft]), patch.object(
                    stage, "api", return_value=draft) as api, patch("subprocess.run") as upload:
                self.publish()
            upload.assert_not_called()
            self.assertIn("make_latest=" + ("true" if kind == "catalog" else "false"),
                          api.call_args.args)

    def test_retry_replaces_regenerated_expiry_only_on_draft(self):
        self.file = self.file.rename(self.file.with_name(catalog.EXPIRY_FILE))
        asset = dict(self.asset, name=self.file.name)
        draft = dict(self.draft, assets=[dict(asset, digest="previous")])
        with patch.object(stage, "releases", return_value=[draft]), patch.object(
                stage, "api", return_value=dict(draft, assets=[asset])), patch("subprocess.run") as upload:
            self.publish()
        self.assertIn("--clobber", upload.call_args.args[0])

    def test_stale_release_and_wrong_commit_blocked(self):
        for row in [dict(self.draft, target_commitish="other"),
                    dict(self.draft, draft=False, prerelease=False, tag_name="runtime-catalog-v1-53")]:
            with patch.object(stage, "releases", return_value=[row]), self.assertRaises(ValueError):
                self.publish()
