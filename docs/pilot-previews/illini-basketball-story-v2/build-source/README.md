# Illini basketball story study

This is an original, local editorial design proposal for the first portfolio pilot.
It does not publish a website, approve a machine draft, change the dashboard source
repository, or implement the production project-package contract.

Run from the application repository, with its pixel capabilities available:

```powershell
.\.venv\Scripts\python.exe scripts/illini_story/build.py .portfolio-agent/dashboard-live-pilot/NEW_STUDY
.\.venv\Scripts\python.exe scripts/illini_story/build.py .portfolio-agent/dashboard-live-pilot/NEW_STUDY --serve
.\.venv\Scripts\python.exe scripts/illini_story/check.py PRINTED_LOOPBACK_URL .portfolio-agent/dashboard-live-pilot/NEW_STUDY .portfolio-agent/dashboard-live-pilot/NEW_CHECKS
```

Use fresh output directories. The builder refuses to overwrite an existing study.
It preserves scoped feedback, original declarative artwork recipes and immutable
art-library records, exact previously approved wording, a bundled OFL-licensed
Pixelify Sans font, source snapshots and hashes. The title geometry is retained
from the earlier study and recolored. The first font download needs network access;
subsequent builds use the local cache. No network assets load in the page itself.

The preview exposes only the frozen HTML and assets on loopback, validates all
receipt hashes at startup, authorizes its local script with CSP/SRI, and expires
after two hours. Development requires the current repository's local pixel tooling;
the frozen HTML, CSS, JavaScript and assets are independently reviewable.

The source palette comes from the pinned dashboard `colors/theme.json`, commit
`57ac4bf8d470699b46ad964e75baedcd0519608c`. The map pins and athlete are illustrative,
not player statistics. New story copy and visual craft still need human review.
Checks cover four viewport sizes, keyboard/touch outcomes, actual animation and
scroll movement, pause/resume, reduced motion, overflow, assets, approved wording
and blocked external runtime requests. Browser checks may need Windows permission
to launch Chromium outside the filesystem sandbox.
