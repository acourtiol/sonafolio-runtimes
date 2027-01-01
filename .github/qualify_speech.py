"""Run the resolved CPU candidate on the public pilot before signing."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
import zipfile

WHISPER = "https://github.com/ggml-org/whisper.cpp/releases/download/"
PACKS = "https://github.com/acourtiol/sonafolio-runtimes/releases/download/runtime-macos-v1-"
TARGETS = {
    "linux-x64": ("LinuxX86_64", "whisper-bin-ubuntu-x64/whisper-cli", WHISPER),
    "windows-x64": ("WindowsX86_64", "Release/whisper-cli.exe", WHISPER),
    "macos-arm64": ("MacosAarch64", "bin/whisper-cli", PACKS),
}


def verified_file(record, destination, origin):
    url = record["url"]
    if not url.startswith(origin) or not 0 < record["bytes"] <= 1_000_000_000:
        raise ValueError("Unexpected publisher or file size")
    if not destination.exists():
        subprocess.run(["curl", "--fail", "--location", "--proto", "=https",
                        "--max-filesize", str(record["bytes"]), "--retry", "2",
                        "-o", destination, url], check=True, timeout=600)
    with destination.open("rb") as stream:
        if (destination.stat().st_size != record["bytes"]
                or hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]):
            raise ValueError("Publisher size or digest mismatch")


def preserves_cues(text, language):
    words = set(re.findall(r"[^\W\d_]+", text.casefold()))
    english = len(words & {"pilot", "agreed", "test", "design", "friday"}) >= 2
    french = "prototype" in words and len(words & {"je", "le", "prépare", "jeudi", "examen", "lundi"}) >= 2
    return {"en": english, "fr": french, "auto": english and french}[language]


def prepare(source, output):
    output.mkdir(exist_ok=True)
    for language, timing in [("fr", ["-ss", "4.3"]), ("en", ["-t", "4.3"]), ("auto", [])]:
        audio = output / f"{language}.wav"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-i",
                        source / "assets/sample/pilot.flac", *timing, "-ar", "16000",
                        "-ac", "1", audio], check=True, timeout=30)


def qualify(catalog, source, work, pilot, platform):
    target, entry, origin = TARGETS[platform]
    candidate = json.loads(catalog.read_bytes())[target + "/speech-cpu"]
    asset, = candidate["assets"]
    if candidate["entry"] != entry:
        raise ValueError("Unexpected candidate executable")
    components = json.loads((source / "build/ModelCatalog.json").read_bytes())["components"]
    weights, = (m for m in components if m["id"] == "whisper-large-v3-turbo-q8")
    archive, model = work / "cpu.tar.gz", work / "turbo.bin"
    verified_file(asset, archive, origin)
    verified_file(weights, model, "https://huggingface.co/ggerganov/whisper.cpp/resolve/")
    runtime = work / "runtime"
    runtime.mkdir()
    if platform == "windows-x64":
        with zipfile.ZipFile(archive) as pack:
            if sum(item.file_size for item in pack.infolist()) > 512 * 1024 * 1024:
                raise ValueError("Oversized runtime archive")
            pack.extractall(runtime)
    else:
        with tarfile.open(archive, "r:gz") as pack:
            if sum(item.size for item in pack) > 512 * 1024 * 1024:
                raise ValueError("Oversized runtime archive")
            pack.extractall(runtime, filter="data")
    binary = runtime / entry
    if not binary.is_file() or binary.is_symlink():
        raise ValueError("Missing runtime executable")
    env = {"PATH": "/usr/bin:/bin", "LD_LIBRARY_PATH": str(binary.parent)}
    if os.name == "nt":
        env = {"SystemRoot": os.environ["SystemRoot"], "PATH": os.environ["SystemRoot"] + r"\System32"}
    for language in ("fr", "en", "auto"):
        audio = pilot / f"{language}.wav"
        subprocess.run([binary, "-m", model, "-f", audio, "-l", language, "-t", "4",
                        "-otxt", "-of", work / language], cwd=work, check=True, timeout=240,
                       env=env,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        result = work / f"{language}.txt"
        if result.stat().st_size > 8192 or not preserves_cues(result.read_text(encoding="utf-8"), language):
            raise ValueError(f"{language} pilot failed on the {platform} CPU candidate")
        print(f"{language} pilot passed", flush=True)


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        platform = sys.argv[1]
        with tempfile.TemporaryDirectory() as work:
            qualify(Path("resolved", platform + ".json"), Path("app").resolve(),
                    Path(work).resolve(), Path("pilot").resolve(), platform)
