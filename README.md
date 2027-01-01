# Sonafolio runtimes

Looking for the desktop app? [Download Sonafolio](https://github.com/acourtiol/sonafolio/releases/latest). Sonafolio downloads helpers from this repository and some engines directly from their publishers. Open **Settings** and choose **Downloads** to check progress. The MCP server is built into the app.

## How Sonafolio verifies downloads

The desktop app checks the Ed25519 signature on the [runtime catalog](https://github.com/acourtiol/sonafolio-runtimes/releases/latest). Before installing an archive, it checks the file size and SHA-256 digest against the catalog. The app also checks a signed expiry date. Each helper release includes `SHA256SUMS` and a Sigstore verification bundle.

## Publishing a runtime

Each workflow reads a specific commit from [Sonafolio](https://github.com/acourtiol/sonafolio) and can publish only to this repository. To build a new version, update the source SHA in the relevant workflows through a reviewed commit.

The speaker and macOS workflows check for changes on a schedule. For a manual run, select **Publish** to release changed packs. Pack revisions start above 1000 so older installations recognize the upgrade.

Mark only a complete catalog as Latest. A new catalog can still point to files from earlier releases. Keep those files available for every supported catalog.

### Windows on Snapdragon

The Gemma assistant uses LiteRT and downloads its files directly from the publishers. The separate Hexagon packages below require signed HTP libraries before publication. The catalog can accept a speech or assistant runtime independently once we have redistributable ARM64 binaries and a trusted Windows catalog for the HTP libraries. [Windows on Snapdragon requirements](https://github.com/ggml-org/llama.cpp/blob/master/docs/backend/snapdragon/windows.md)

Use a stable release named `runtime-hexagon-v1-N` with an increasing positive revision. Keep the signed runtime catalog marked Latest. Include the licenses, dependencies and `hexagon.cat` in each ZIP. The catalog must cover every DSP library. Place the executable at the root.

| Archive | Executable |
| --- | --- |
| `sonafolio-speech-hexagon-windows-arm64.zip` | `whisper-cli.exe` |
| `sonafolio-assistant-hexagon-windows-arm64.zip` | `llama-server.exe` |

Run **Runtime catalog** to verify the packages. Select **Publish changed runtime records** to update the signed catalog after verification. The Windows job checks the architecture, archive digest and HTP signatures before the catalog can be signed. Sonafolio tests each engine with a local model and requires evidence that the NPU ran the workload. Keep Windows signature enforcement enabled.

### Candidate speech check

The catalog workflow resolves candidate records before signing. Separate read-only jobs verify the Linux x64, Windows x64 and macOS arm64 Whisper CPU archives and Turbo weights against the candidate and app pins. Each job decodes the public pilot in French, English and automatic mode and checks that expected words survive. Any failure blocks publication. The signing job receives only the resolver's original artifacts. The CPU checks leave GPU, NPU and other architectures to separate qualification.

Run the fixture tests with `python3 -m unittest discover -s .github -p test_qualify_speech.py`. With the pinned application in `app/` and FFmpeg on the path, run `python3 .github/qualify_speech.py prepare app pilot`. Place the resolver output in `resolved/linux-x64.json` and run `python3 .github/qualify_speech.py linux-x64` on Linux x64. Substitute `macos-arm64` or `windows-x64` on those hosts. Use a disposable runner without credentials.

### Publication and recovery

**Runtime catalog** checks the five platform artifacts separately on every run, including manual checks with publication disabled. Every platform must supply its required components. A lower revision or changed bytes under an existing revision stop publication. Optional accelerators absent from the current resolution retain their last signed record. Review the counts in the check job.

The publisher verifies the previous catalog, signs a 30-day expiry bound to the exact catalog bytes and revision, and renews it within seven days of expiry. Only the previous publisher commit can supply a legacy catalog without expiry. Before distributing a desktop that requires expiry, verify both JSON files and their signatures on the latest release with the new desktop verifier.

All three publishers upload to drafts. GitHub must report the expected size and SHA-256 for every file before promotion. Only the catalog becomes Latest. Retry failed jobs to resume a draft for the same commit and tag. Interrupted uploads, renewed expiry files and regenerated Sigstore bundles can be replaced in that draft. A conflicting archive or unexpected file blocks promotion. Investigate it before starting a fresh run. Retain all published assets referenced by older catalogs.

Run the suite against the pinned application checkout with
`PYTHONPATH=/path/to/sonafolio/packaging/release python3 -B -m unittest discover -s .github -p 'test_*.py'`.
Use Python 3.12 or later and OpenSSL 3 or later. The tests use temporary signing keys.
