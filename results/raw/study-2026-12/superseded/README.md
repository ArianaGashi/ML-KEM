# Superseded data (kept unmodified, not analysed)

`e2e-v1/`: first sequential k6 E2E campaign (2026-12-02, commit 5e9a10e). In 16 of 45 blocks the server ran
unoptimized (tier-0) code for the whole block because tiered JIT never got a quiet period during one continuous
sequential request stream. Replaced by the rerun with multi-round pre-warm (decision 14 in docs/research-progress.md).
