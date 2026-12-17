# Sonafolio runtimes

[Sonafolio](https://github.com/acourtiol/sonafolio) downloads verified native tools on demand. For desktop installers, use the [app releases](https://github.com/acourtiol/sonafolio/releases/latest). The files here are for automatic provisioning.

Each workflow checks out a reviewed Sonafolio source commit with read-only access. The publish jobs write only to this repository. Helper releases include SHA256SUMS and a Sigstore verification bundle. The desktop verifies the catalog's Ed25519 signature and each archive's digest before installing it.

## Publishing

Update the pinned source SHA in the relevant workflows through a reviewed commit. Run the MCP workflow after helper changes. Speaker and macOS workflows also check upstream inputs on a schedule. Manual runs require the publish option for changed speaker or macOS packs. Revisions start above 1000 to preserve upgrade ordering from the legacy channel.

Only a complete catalog should become Latest. Keep every release whose files are referenced by a supported catalog, including older revisions with unchanged archives.
