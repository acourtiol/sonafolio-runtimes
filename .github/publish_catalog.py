"""Validate all five resolver outputs against the last signed catalog."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from runtime_catalog import FILE, REPOSITORY, check, mirror
from stage_release import latest, publish, releases

PREFIX = "runtime-catalog-v1-"
# The previously deployed workflow may publish again before the migration lands.
LEGACY_PUBLISHER = "3542fb7918d848508c85a72a78069e375dc23991"
PLATFORMS = {
    "linux-x64": "LinuxX86_64", "linux-arm64": "LinuxAarch64",
    "windows-x64": "WindowsX86_64", "windows-arm64": "WindowsAarch64",
    "macos-arm64": "MacosAarch64",
}
EXPIRY_FILE = "runtime-catalog-v1.expiry.json"
CATALOG_LIFETIME = 30 * 24 * 60 * 60
RENEWAL_WINDOW = 7 * 24 * 60 * 60
CLOCK_SKEW = 5 * 60
RETIRED_COMPONENTS = frozenset({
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
})


def signature(data, private=None, signature=None, filename=FILE):
    """Match the desktop's domain-separated Ed25519 verifier."""
    public = bytes.fromhex(os.environ["SONAFOLIO_RUNTIME_PUBLIC_KEY"])
    if len(public) != 32:
        raise ValueError("Invalid catalog public key")
    with tempfile.TemporaryDirectory() as work:
        payload = Path(work, "payload")
        payload.write_bytes(b"Sonafolio updates v1\n" + filename.encode() + b"\n" + data)
        sig = Path(work, "signature")
        if private:
            signature = subprocess.check_output(
                ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", "/dev/stdin", "-in", payload],
                input=private.encode())
        sig.write_bytes(signature)
        subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                        "-inkey", "/dev/stdin", "-in", payload, "-sigfile", sig], check=True,
                       input=bytes.fromhex("302a300506032b6570032100") + public)
        return signature


def expiration(data, revision, now=None):
    issued = int(time.time()) if now is None else int(now)
    return (json.dumps({
        "revision": int(revision),
        "catalog_sha256": hashlib.sha256(data).hexdigest(),
        "issued_at_unix": issued,
        "expires_at_unix": issued + CATALOG_LIFETIME,
    }, sort_keys=True, indent=2) + "\n").encode()


def validate_expiration(metadata, data, revision, now=None, allow_expired=False):
    now = int(time.time()) if now is None else int(now)
    value = json.loads(metadata)
    issued = value.get("issued_at_unix")
    expires = value.get("expires_at_unix")
    if (type(value.get("revision")) is not int or value["revision"] != revision or
            value.get("catalog_sha256") != hashlib.sha256(data).hexdigest() or
            type(issued) is not int or type(expires) is not int or
            issued > now + CLOCK_SKEW or expires <= issued or
            expires - issued > CATALOG_LIFETIME or
            (not allow_expired and expires <= now)):
        raise ValueError("Invalid, expired, or mismatched runtime catalog expiration")
    return expires


def expiration_assets_present(names):
    found = {EXPIRY_FILE, EXPIRY_FILE + ".sig"} & set(names)
    if found and len(found) != 2:
        raise ValueError("Incomplete runtime catalog expiration assets")
    return bool(found)


def publication_needed(records, old, expires_at, now=None):
    now = int(time.time()) if now is None else int(now)
    return records != old or expires_at is None or expires_at <= now + RENEWAL_WINDOW


def previous():
    rows = releases()
    rev = latest(rows, PREFIX)
    if not rev:
        raise ValueError("Missing previous catalog, refusing automatic bootstrap")
    tag = PREFIX + str(rev)
    release = next(row for row in rows if row["tag_name"] == tag and not row["draft"])
    def read(name):
        return subprocess.check_output(["gh", "release", "download", tag,
                                        "-p", name, "-O", "-"])
    data = read(FILE)
    signature(data, signature=read(FILE + ".sig"))
    has_expiration = expiration_assets_present(asset["name"] for asset in release["assets"])
    if not has_expiration and release["target_commitish"] != LEGACY_PUBLISHER:
        raise ValueError("Missing signed expiry on a post-migration release")
    expires_at = None
    if has_expiration:
        metadata = read(EXPIRY_FILE)
        signature(metadata, signature=read(EXPIRY_FILE + ".sig"), filename=EXPIRY_FILE)
        expires_at = validate_expiration(metadata, data, rev, allow_expired=True)
    records = json.loads(data)
    check(records)
    return rev, records, expires_at


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON key")
    return result


def candidates(root):
    if {p.name for p in root.iterdir()} != {"catalog-" + name for name in PLATFORMS}:
        raise ValueError("Unexpected or missing resolver artifacts")
    records = {}
    for name, platform in PLATFORMS.items():
        folder = root / ("catalog-" + name)
        path = folder / (name + ".json")
        if list(folder.iterdir()) != [path] or path.is_symlink() or not path.is_file():
            raise ValueError(f"Unexpected resolver files for {platform}")
        batch = json.loads(path.read_bytes(), object_pairs_hook=unique)
        for key, record in batch.items():
            if not key.startswith(platform + "/") or key.count("/") != 1:
                raise ValueError(f"Wrong platform for {key}")
            if type(record["revision"]) is not int:
                raise ValueError(f"Invalid revision for {key}")
            records[key] = record
    check(records)
    return records


def merge(old, incoming):
    # Keep historical releases immutable. The new signed catalog drops only managed ROCm
    # records; other stale records remain available.
    def is_retired(key):
        return key.partition("/")[2] in RETIRED_COMPONENTS

    records = {key: value for key, value in old.items() if not is_retired(key)}
    for key, candidate in incoming.items():
        if is_retired(key):
            continue
        current = old.get(key)
        if current is None or candidate["revision"] > current["revision"]:
            records[key] = candidate
            continue
        upstream = [{**asset, "url": asset.get("upstream_url", asset["url"])}
                    for asset in current["assets"]]
        for asset in upstream:
            asset.pop("upstream_url", None)
        if candidate != {**current, "assets": upstream}:
            raise ValueError(f"Regressed or mutated immutable revision for {key}")
    check(records)
    print(f"Resolved {len(incoming)} records, retained {len(old.keys() - incoming.keys())} previous records")
    return records


def candidate_digest(records):
    return hashlib.sha256(json.dumps(records, sort_keys=True, allow_nan=False).encode()).hexdigest()


def main(mode):
    os.environ["GH_REPO"] = REPOSITORY
    private = os.environ.pop("CATALOG_SIGNING_KEY", None)
    rev, old, expires_at = previous()
    incoming = candidates(Path("resolved"))
    records = merge(old, incoming)
    digest = candidate_digest(incoming)
    if mode == "check":
        if "GITHUB_OUTPUT" in os.environ:
            with open(os.environ["GITHUB_OUTPUT"], "a") as output:
                print(f"digest={digest}", file=output)
        return
    if digest != os.environ.get("CHECKED_CATALOG_DIGEST"):
        raise ValueError("Resolver records changed after validation")
    if mode != "publish" or not private:
        raise ValueError("Expected publish with a signing key")
    revision = int(os.environ["GITHUB_RUN_NUMBER"])
    if revision <= rev:
        raise ValueError("Stale catalog run")
    now = int(time.time())
    if not publication_needed(records, old, expires_at, now):
        print("No catalog changes and expiry is more than seven days away")
        return
    tag = PREFIX + str(revision)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        mirror(records, folder, tag)
        data = (json.dumps(records, sort_keys=True, indent=2) + "\n").encode()
        (folder / FILE).write_bytes(data)
        (folder / (FILE + ".sig")).write_bytes(signature(data, private=private))
        expiry = expiration(data, revision, now=now)
        (folder / EXPIRY_FILE).write_bytes(expiry)
        (folder / (EXPIRY_FILE + ".sig")).write_bytes(
            signature(expiry, private=private, filename=EXPIRY_FILE))
        publish(tag, tag, "Signed Sonafolio runtime catalog", sorted(folder.iterdir()))


if __name__ == "__main__":
    main(sys.argv[1])
