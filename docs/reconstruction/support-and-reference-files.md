# Help and reference files

Replica includes its own offline guide, product notice, searchable issue references and a local problem-report draft. These are independent UI workflows. The original BeidPrep PDF, tutorial models and workbook are not included in the wheel or standalone bundle.

Help → Manual, Help and information, and F1 open the same generated local PDF in the system viewer. If no PDF viewer answers, the support window shows the same guide. A missing guide produces a repair message rather than starting a download. The support window also provides tutorials, known issues, report drafts and the product notice. Notes records help failures without a nested modal loop.

Tutorial files and references are downloaded only after **Download / install reference**. The default parent is Documents/BeidPrep Replica Tutorials. A user can instead select a previously obtained ZIP/PDF for offline import. Transfer and extraction run on an owned worker, show byte progress and support cancellation. A completed installation uses a new version-and-checksum directory; an existing directory, including an empty one created during publication, is not overwritten. The Open action resolves the actual inner tutorial directory rather than merely testing that the parent folder exists. User edits to tutorial models remain usable.

Downloads accept only the published HTTPS hosts and validate redirects, declared lengths, ZIP CRC and per-file hashes, or PDF header/end markers. Traversal, special files, encrypted archives, conflicting case-insensitive paths and incomplete HTTP ranges are rejected. Available disk space is checked during streaming and before expansion; there is no arbitrary archive-size/file-count cap. A cancelled, corrupt or incomplete installation is not published. The receipt distinguishes a compared expected checksum from a checksum merely recorded for an HTTPS transfer or offline copy. No publisher checksum is claimed when none is supplied.

The standalone first-start notice is the independent product's own acknowledgement. It is window-modal and uses `open()` without a nested event loop. Acceptance stores the exact text hash, notice version, product ID and UTC time. A changed notice or version asks again. Reject, Escape and the window close button close the application without recording acceptance. Missing notice data disables acceptance and asks for installation repair. Development/source runs do not automatically display it; tests explicitly exercise the same dialog. Vendor licences, subscriptions and expiration checks are not reproduced.

The 55 offline known-issue entries preserve the reference IDs and manual page mapping, with independently written summaries and review advice. They are explicitly marked as documented upstream observations: listing one does not assert that Replica reproduces or fixes it. Search covers ID, area, summary and advice, and the area filter works without a network connection.

Report a problem creates a previewable draft containing user-entered steps, expected/observed behavior and product/Python/platform versions. It does not automatically collect a model, filesystem paths, credentials or logs. The recipient starts blank. Copy, Save draft and Open draft in email application are explicit operations; the latter uses the OS `mailto:` handler and never sends mail. If no mail handler answers, the draft remains available to copy or save.

## Public references checked on 2026-11-30

| Reference | Public route | Observed target |
| --- | --- | --- |
| Tutorial ZIP | https://beidersim.com/download/tutorials | https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_tutorial_files_2.0b.zip |
| Original manual | https://beidersim.com/manual | https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_2.0.1_User_Manual.pdf |
| Original workbook | Publisher product page | https://pub-3d346e5fed0845b883a9ed3f431dd593.r2.dev/BeidPrep_tutorial_workbook_2.0.1b.pdf |

Normal GET of the tutorial ZIP succeeded: 96,773,470 bytes, SHA-256 `ab675218286f77b2a7de10581b26bc08baeadb4cb3e0cb48f272d2206d10a055`. All 59 files passed CRC/extraction, totaling 236,562,988 uncompressed bytes. This is an observed transfer checksum, not a checksum published by the vendor. The installation was kept outside the product repository. HTTP failure/offline behavior uses independent generated fixtures, not bundled vendor assets. The endpoint can change or become unavailable; the local-guide/offline-import workflows remain available.

## Validation boundaries

Core tests cover resource integrity, no-overwrite publication, offline source identity changes, cancellation, malformed records, acknowledgement atomicity, report privacy and URI encoding. Native Qt tests exercise all eight presentation profiles, real QAction/F1 delivery, PDF generation, actual ZIP import, worker completion/cancellation, system-handler failure, clipboard/save/draft actions and first-start decisions. OS viewers and email sending are intentionally not required by the tests: their requested URLs are captured, and false handler returns are exercised. Actual Windows first launch, PDF/file-manager association and mail-client behavior still need a Windows runtime check.
