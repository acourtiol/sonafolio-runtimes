import hashlib
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from qualify_speech import preserves_cues, qualify


class PilotTests(unittest.TestCase):
    def test_bad_candidates_block_publication(self):
        for text in ["", "Merci. " * 25, "prototype", "pilot design", "Je prépare le prototype"]:
            self.assertFalse(preserves_cues(text, "auto"))
        self.assertFalse(preserves_cues("Friday pilot test", "fr"))
        self.assertFalse(preserves_cues("Je prépare le prototype jeudi.", "en"))

    def test_both_turns_survive(self):
        self.assertTrue(preserves_cues("Test design Friday. Je prépare le prototype.", "auto"))

    def test_digest_valid_but_broken_executable_fails_gate(self):
        def artifact(path, url):
            data = path.read_bytes()
            return {"url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binary = root / "bad-engine"
            binary.write_text('#!/bin/sh\nwhile [ "$1" != "-of" ]; do shift; done\necho Merci > "$2.txt"\n')
            binary.chmod(0o700)
            entry = "whisper-bin-ubuntu-x64/whisper-cli"
            archive = root / "cpu.tar.gz"
            with tarfile.open(archive, "w:gz") as pack:
                pack.add(binary, arcname=entry)
            model = root / "turbo.bin"
            model.write_bytes(b"fixture")
            weights = artifact(model, "https://huggingface.co/ggerganov/whisper.cpp/resolve/test")
            weights["id"] = "whisper-large-v3-turbo-q8"
            (root / "build").mkdir()
            (root / "build/ModelCatalog.json").write_text(json.dumps({"components": [weights]}))
            asset = artifact(archive, "https://github.com/ggml-org/whisper.cpp/releases/download/test")
            catalog = root / "test.json"
            catalog.write_text(json.dumps({"LinuxX86_64/speech-cpu": {"entry": entry, "assets": [asset]}}))
            with self.assertRaisesRegex(ValueError, "fr pilot failed"):
                qualify(catalog, root, root, root, "linux-x64")
