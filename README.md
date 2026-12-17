# Sonafolio runtimes

Looking for the desktop app? [Download Sonafolio](https://github.com/acourtiol/sonafolio/releases/latest). The app downloads the speech and assistant tools it needs from this repository. You can follow their progress in **Settings → Downloads**. The MCP server is built into the app.

## How Sonafolio verifies downloads

The desktop app checks the Ed25519 signature on the [runtime catalog](https://github.com/acourtiol/sonafolio-runtimes/releases/latest). Before installing an archive, it checks the file size and SHA-256 digest against the catalog. Each helper release also includes SHA256SUMS and a Sigstore verification bundle.

## Publishing a runtime

Each workflow reads a specific commit from [Sonafolio](https://github.com/acourtiol/sonafolio) and can publish only to this repository. To build a new version, update the source SHA in the relevant workflows through a reviewed commit.

The speaker and macOS workflows check for changes on a schedule. For a manual run, select **Publish** to release changed packs. Pack revisions start above 1000 so older installations recognize the upgrade.

Mark only a complete catalog as Latest. A new catalog can still point to files from earlier releases. Keep those files available for every supported catalog.
