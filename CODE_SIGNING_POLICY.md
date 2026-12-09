# Code Signing Policy

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).

This document describes how Windows releases for **Rich Presence for YouTube Music (YTM-RPC)** are built, reviewed, and signed.

## Signed Artifacts

Code signing applies only to first-party Windows executables built from this repository:

- `ytm-rpc-setup.exe` (Windows Setup GUI installer)
- `ytm_bridge.exe` (Windows Native Messaging companion bridge)

Upstream third-party binaries bundled for optional functionality (specifically `cloudflared.exe` by Cloudflare, Inc., downloaded verbatim from Cloudflare's official GitHub release and verified by SHA-256 during CI builds) retain their original upstream signatures and are never re-signed.

## Team Roles and Responsibilities

- **Committers and Reviewers:** [@Rikaremu](https://github.com/Rikaremu) (project maintainer). Only the maintainer has direct write access to `main`. External contributions are submitted via pull requests and reviewed before merging.
- **Approvers:** [@Rikaremu](https://github.com/Rikaremu). Signing requests require maintainer approval.
- **Account Security:** Multi-Factor Authentication (MFA) is enforced on both GitHub and SignPath.io for all accounts with repository write or signing approval access.

## Build and Provenance

Signed release binaries are built exclusively from this public GitHub repository (`Rikaremu/ytm-rpc`) on GitHub-hosted Windows Actions runners (`windows-latest`) using [`.github/workflows/build-release.yml`](.github/workflows/build-release.yml) and [`packaging/build_release.py`](packaging/build_release.py). Binaries compiled locally on developer machines are not submitted for signing.

## Privacy Policy

This program will not transfer any information to other networked systems unless specifically requested by the user.

- Companion communication runs locally between the browser (via Native Messaging), `ytm_bridge.exe`, and the local Discord Desktop client.
- Optional features that open outbound connections (**Listen Along** via Cloudflare Quick Tunnel and regular `youtube.com` tracking) are disabled by default and require explicit user opt-in in the extension settings.
- During active playback, the companion bridge may perform an unauthenticated public HTTPS GET request to YouTube strictly to read livestream broadcast metadata (`isLiveNow`).
- Full details are published in [PRIVACY_POLICY.md](PRIVACY_POLICY.md).
