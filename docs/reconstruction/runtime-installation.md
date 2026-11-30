# Public solver installation

The native **OpenCourant solver installation** action and the solver-run dialog
open the same installer. Choose an existing solver folder, download the pinned
public release, or select its ZIP obtained on another computer. Successful local
selection updates the same Starter, Engine and runtime settings used by the run
dialog. Selection and installation do not execute solver binaries.

The catalog pins OpenCourant `latest-20261011` for Windows x86-64, Linux x86-64
and Linux ARM64. SHA-256 digests come from the official
[download page](https://opencourant.org/downloads/), checked 2026-11-30.
Each package's complete directory tree and licenses are retained. Runtime folders
are outside the application installation; application replacement/removal does
not delete them. An existing version directory is never replaced by this workflow.

The offline archive is copied to owned staging before hash verification. Network
downloads and extraction stream their contents, check available disk capacity,
and react to cancellation between blocks. A hash mismatch, incomplete response,
invalid ZIP, unsafe path, link, capacity failure or cancellation leaves no new
installation. All files are extracted and validated before the version folder is
published. The receipt records every installed file's size and SHA-256. Unknown
platforms and incomplete/ambiguous serial executable pairs produce explicit
errors. Cross-platform packages may be installed for transfer, but are not
selected for local execution.

Actual HTTPS download and complete Linux installation preserved 2,547 files,
229,098,638 expanded bytes and the official archive SHA-256. This observation and
25 backend/native-Qt tests are recorded in `runtime-installation-evidence.json`.
Windows and ARM installation layout tests use independently authored binary
headers; they do not establish execution on those operating systems. Full
original installation workflow and Windows parity remain open.
