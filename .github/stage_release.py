"""Publish an immutable runtime release only after GitHub confirms every digest."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess


def api(path, *args):
    return json.loads(subprocess.check_output(
        ["gh", "api", "repos/{owner}/{repo}/releases" + path, *args]))


def releases():
    return [release for page in api("?per_page=100", "--paginate", "--slurp")
            for release in page]


def latest(rows, prefix):
    return max((int(row["tag_name"][len(prefix):]) for row in rows
                if not row["draft"] and not row["prerelease"]
                and re.fullmatch(re.escape(prefix) + r"[0-9]+", row["tag_name"])), default=0)


def fingerprint(path):
    if not path.is_file() or path.is_symlink() or not path.stat().st_size:
        raise ValueError(f"Invalid release asset: {path}")
    with path.open("rb") as stream:
        return path.stat().st_size, "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def validate_assets(assets, expected, partial=False):
    found = {item["name"]: (item["size"], item.get("digest")) for item in assets
             if item["state"] == "uploaded"}
    if (len(found) != len(assets) or not found.items() <= expected.items()
            or (not partial and found != expected)):
        raise ValueError("Incomplete or unexpected release assets, leaving release unpublished")
    return found


def publish(tag, title, notes, files):
    match = re.fullmatch(r"(runtime-(?:macos|speakers|catalog)-v1-)([1-9][0-9]*)", tag)
    if not match:
        raise ValueError("Invalid runtime tag")
    prefix, revision = match.groups()
    expected = {path.name: fingerprint(path) for path in files}
    if not expected or len(expected) != len(files):
        raise ValueError("Missing or duplicate release asset")
    rows = releases()
    if int(revision) <= latest(rows, prefix):
        raise ValueError("Refusing to overwrite or roll back a published release")
    sha = os.environ["GITHUB_SHA"]
    drafts = [row for row in rows if row["tag_name"] == tag]
    if not drafts:
        draft = api("", "-f", "tag_name=" + tag, "-f", "target_commitish=" + sha,
                    "-f", "name=" + title, "-f", "body=" + notes, "-F", "draft=true")
    elif len(drafts) == 1 and drafts[0]["draft"] and drafts[0]["target_commitish"] == sha:
        draft = drafts[0]
    else:
        raise ValueError("Conflicting release, refusing to modify it")
    path = "/" + str(draft["id"])
    # A retry regenerates the signed expiry and Sigstore bundles. Only replace
    # these files or interrupted uploads on the same unpublished draft.
    renewable = {"runtime-catalog-v1.expiry.json", "runtime-catalog-v1.expiry.json.sig",
                 "SHA256SUMS.sigstore.json"}
    keep, retry = [], []
    for asset in draft["assets"]:
        name = asset["name"]
        if name in expected and (asset["state"] == "starter" or (
                name in renewable and (asset["size"], asset.get("digest")) != expected[name])):
            retry.append(name)
        else:
            keep.append(asset)
    found = validate_assets(keep, expected, partial=True)
    missing = [file for file in files if file.name not in found]
    if missing:
        flags = ["--clobber"] if retry else []
        subprocess.run(["gh", "release", "upload", tag, *flags, *missing], check=True)
    current = api(path)
    if not current["draft"] or current["tag_name"] != tag or current["target_commitish"] != sha:
        raise ValueError("Release changed during staging")
    validate_assets(current["assets"], expected)
    make_latest = "true" if prefix == "runtime-catalog-v1-" else "false"
    api(path, "--method", "PATCH", "-F", "draft=false", "-f", "make_latest=" + make_latest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tag")
    parser.add_argument("title")
    parser.add_argument("notes")
    parser.add_argument("files", nargs="+", type=Path)
    publish(**vars(parser.parse_args()))
