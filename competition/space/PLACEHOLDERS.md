# Open items in WRITEUP.md

Search WRITEUP.md for `[VERIFY` before the page goes public; build.py publishes it as written.

- The realism probe's KS distances after the v5 render, about 0.2. realism-probe.md has only the 0.6 before.
- The SigLIP revision the probe loaded; the page names the Hub head of Dec 13.
- "Uploading the models and datasets ran on Modal CPU containers, about 2.4 USD" (Platforms used) comes from
  the orchestrator; neither budget.json nor the ledger holds it.

Every result number is in `competition/experiments/reports/final-results.md`. The data composition was counted
from the training parquet (sha256 ff205f03…), the base-model revisions match the snapshots on the halo-runs
volume, and the metered Modal total (201.61 USD) is from `modal billing summary` on Dec 13 at 21:30 UTC.
