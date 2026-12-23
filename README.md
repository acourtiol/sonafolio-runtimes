# Sonafolio runtimes

Looking for the desktop app? [Download Sonafolio](https://github.com/acourtiol/sonafolio/releases/latest). Sonafolio downloads helpers from this repository and some engines directly from their publishers. You can follow their progress in **Settings → Downloads**. The MCP server is built into the app.

## How Sonafolio verifies downloads

The desktop app checks the Ed25519 signature on the [runtime catalog](https://github.com/acourtiol/sonafolio-runtimes/releases/latest). Before installing an archive, it checks the file size and SHA-256 digest against the catalog. Each helper release also includes SHA256SUMS and a Sigstore verification bundle.

## Publishing a runtime

Each workflow reads a specific commit from [Sonafolio](https://github.com/acourtiol/sonafolio) and can publish only to this repository. To build a new version, update the source SHA in the relevant workflows through a reviewed commit.

The speaker and macOS workflows check for changes on a schedule. For a manual run, select **Publish** to release changed packs. Pack revisions start above 1000 so older installations recognize the upgrade.

Mark only a complete catalog as Latest. A new catalog can still point to files from earlier releases. Keep those files available for every supported catalog.

### Windows on Snapdragon

The experimental Gemma assistant uses LiteRT and downloads its files directly from the publishers. The separate Hexagon ZIP packages below are not available yet. The catalog can accept a speech or assistant runtime independently once we have redistributable ARM64 binaries and a trusted Windows catalog for the HTP libraries. [Windows on Snapdragon requirements](https://github.com/ggml-org/llama.cpp/blob/master/docs/backend/snapdragon/windows.md)

Use a stable release named `runtime-hexagon-v1-N` with an increasing positive revision. Keep the signed runtime catalog marked Latest. Include the licenses, dependencies and `hexagon.cat` in each ZIP. The catalog must cover every DSP library. Place the executable at the root.

| Archive | Executable |
| --- | --- |
| `sonafolio-speech-hexagon-windows-arm64.zip` | `whisper-cli.exe` |
| `sonafolio-assistant-hexagon-windows-arm64.zip` | `llama-server.exe` |

Run **Runtime catalog** to verify the packages. Select **Publish changed runtime records** to update the signed catalog after verification. The Windows job checks the architecture, archive digest and HTP signatures before the catalog can be signed. Sonafolio tests each engine with a local model and requires evidence that the NPU ran the workload. Keep Windows signature enforcement enabled.
