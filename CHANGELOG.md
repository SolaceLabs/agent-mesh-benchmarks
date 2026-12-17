# Changelog

All notable changes to this repository are listed here. Published result sets are described in
[RESULTS.md](RESULTS.md).

## Unreleased

### Added
- Third-party licence inventory (`THIRD-PARTY-LICENSES.md`), FOSSA configuration, Code of Conduct, security policy,
  contributing guide with DCO sign-off, pull request template, CI, and Dependabot configuration.
- Licences of the runtime study's packages in `THIRD-PARTY-LICENSES.md`, and `scripts/third_party_licenses.py` to
  regenerate it.
- CC BY 4.0 licence, source and change notices in the DABstep files.
- `scripts/portal-archives.sha256`, which `scripts/portal_setup.sh` checks before it loads a release archive.
- `scripts/source_setup.sh`, which builds Agent Mesh from its public source without a Solace Product Portal login, and
  `scripts/setup_smoke.py`, which checks the result of either setup script without an API key.

### Changed
- Direct dependencies in `pyproject.toml` are pinned to the versions `uv.lock` already resolved.
- `uv.lock` resolves for macOS and Linux only, and takes security fixes for filelock, httpx2, opentelemetry-api, PyYAML
  and wcmatch. The published runs used the versions in the `reproduction-2.588.1` tag's `uv.lock`.
- The runtime study's lock files are renamed to `overhead/prod/locks/requirements-*.txt` and carry hashes, which the
  image builds check. Their versions are unchanged: they are what the measured runs installed.
- The Debian base images are pinned by digest.

### Fixed
- `overhead/prod/gorstate.py` and `gorflusher.py`, which read goroutine dumps, count the first stack of each dump and
  recognise idle workers, for release binaries and source builds. No published figure comes from these scripts.

### Removed
- `provenance/`, the build and server scripts of the original runs. They built commits that are not public.

## reproduction-2.588.1

Raw results of the November 2026 reproduction against Agent Mesh release 2.588.1. See [RESULTS.md](RESULTS.md).

`reproduction-results.tar.zst` was replaced once, to remove the Bitext ticket text from the ticket-routing records. No
measured value changed.
