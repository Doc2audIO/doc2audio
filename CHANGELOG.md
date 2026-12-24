# Changelog

Overview of the notable changes, newest first. The detailed (German) history with every small fix is in
[CHANGELOG.de.md](CHANGELOG.de.md). Versions follow `MAJOR.MINOR.PATCH`.

This list shows the path from pdf2mp3 to PDF2MP3 Pocket. It was **reconstructed retrospectively on 2026-12-18**: every delivered build counts as one version; some intermediate builds still showed other numbers inside the program (1.14.0, 1.15.0, 0.0.4). Base: pdf2mp3 1.14.0 by Vielfaltwald (MIT licence), whose original changelog follows unchanged below. Thanks to everyone who reported bugs.

## 0.0.17
- New name: **Doc2AudIO** (formerly pdf2mp3 / "PDF2MP3 Pocket"), an independent continuation (fork) of pdf2mp3 by Vielfaltwald; the original copyright and MIT licence notice are kept. Renamed program files, service (`doc2audio`), folders (`~/doc2audio`, `~/doc2audio-data`) and environment variables (`DOC2AUDIO_*`; the old `PDF2MP3_*` and an existing `~/pdf2mp3-data` keep working for one version). Pocket TTS is now installed by default (`--ohne-pocket` skips it; `--with-pocket` is kept as a no-op alias; skipped with a notice on 32-bit systems or Python < 3.10). The installer detects an old pdf2mp3 / PDF2MP3 Pocket installation and offers to take over data, password and settings (`--uebernehmen`, `--keine-uebernahme`); the old service is removed and the old program folder is kept as `~/pdf2mp3.alt`. The fork patch and guide remain as an archive for version 0.0.16.
- New look, step 1 (logo and UI): Doc2AudIO logo (stacked and horizontal, light and dark; wordmark outlined from Liberation Sans Bold), symbol, icons for browser, iPhone and Android home screens, web app manifest, social preview image. The logo appears on the start page, voice studio, pronunciation dictionary, do-not-read list and the classic view. Logo, icons and manifest are reachable without the password; everything else stays protected. New `assets/` folder (copied by installer and release script), generator `tools/make-assets.py`, origin and licence draft in `assets/README.md`. Renaming of program files and texts follows in step 2.

## 0.0.16
- Pocket TTS performance: `PDF2MP3_POCKET_THREADS` limits the compute threads; after each Pocket job the job note shows measurements (words, compute time, audio length, real-time factor, minutes per 1000 words, threads); new tool `tools/pocket-benchmark.py` and guide `docs/PERFORMANCE.md` (cores, ARM, INT8, voices, overclocking: what is read, assumed or unknown; not measured on a Raspberry Pi). `tools/bump-version.sh` inserts new changelog entries reliably.

## 0.0.15
- "Do not read" list: recurring text (library stamps, running headers, "page 5 of 120") is removed when the document is read; a general list for all books (`/nicht-vorlesen`) plus a field per book in the upload form; `#` = number, `*` = any text on the line; `--skip FILE` on the command line. Voice studio: the ▶ button can now be stopped (⏹), also while the sample is still being generated. `start-portable.sh` runs the program without the installer (no apt, no systemd, no admin rights) for macOS, BSD and Linux without apt (`docs/MACOS-BSD.md`; not tested on macOS/BSD).

## 0.0.14
- Local German voices (Piper, Coqui, Hugging Face) get numbers, years, dates, times, euros and percentages written out; 4-digit numbers 1100–1999 are read as years unless they clearly mean a quantity. Pocket TTS loads from the local cache first (offline, no write access needed), downloads only if something is missing and the cache is writable; permission errors name the repair command. Guide and patch for taking these changes over into your own fork of pdf2mp3 1.14.0: `docs/UEBERNAHME.md`. Changelog completed retrospectively (0.0.1 to 0.0.14).

## 0.0.13
- Voice studio: green marker for existing samples, 1–5 heart rating with sorting, download samples (MP3 64 kbit/s) or all as ZIP. Pronunciation dictionary per language, shipped German default library (`lexika/de.txt`).

## 0.0.12
- Voice studio (`/stimmen`): audio sample for every installed voice (cached, blocked while a job runs), custom sample text, favourites.

## 0.0.11
- Pocket TTS quality check: a section whose speaking time does not fit its text is re-spoken up to twice with a calmer setting; conspicuous sections are reported in the job note (`PDF2MP3_POCKET_QC=0` switches it off).

## 0.0.10
- Pronunciation dictionary (`/aussprache`, `--lexicon FILE`): "spelling = how to speak it", applied to all voices before speaking; built-in German abbreviations.

## 0.0.9
- Tested package versions for Pocket TTS (`constraints-pocket.txt`); voice name/source/licence and a private-use notice in the audio comment tag; background music default 5 % (was 50 %); installer hint to remove old versions first; own version numbering from here.

## 0.0.8
- Keep `tokenizers` below 1.0 (Pocket TTS 4.0.1 is not compatible with it).

## 0.0.7
- Installer reports clearly when the Pocket model cannot be loaded during setup.

## 0.0.6
- German numbers/years/dates/times/currency written out for Pocket voices; PyTorch from the CPU index on ARM too (no CUDA download), also for the Coqui/Hugging Face environment.

## 0.0.5
- Retries for large downloads; Pocket voices only listed when the environment is complete.

## 0.0.4
- More robust installation: no `scipy` needed, import check after install, incomplete environments are rebuilt, error messages name the real cause instead of a generic out-of-memory hint.

## 0.0.3
- All 24 Pocket voices are preloaded at install time (offline afterwards); cache folder owned by the service user (fixes "Permission denied"); Hugging Face telemetry off.

## 0.0.2
- Fix: the installer aborted silently on a first-time install (bug already present in the original).

## 0.0.1
- First PDF2MP3 Pocket version (based on pdf2mp3 1.14.0): offline engine Kyutai Pocket TTS with the 24 voices of the Kyutai demo page (German model), installer option `--with-pocket`, voice licence notes.

## 1.14.0 – first public release
- Repository prepared for GitHub: English README, tests, CI, issue templates, `THIRD_PARTY.md`, `SECURITY.md`.
- Copyright line is now "pdf2mp3 contributors".

## 1.13.x – stability on small machines
- **1.13.2** uninstall script (`uninstall-pdf2mp3.sh`, also `install-pdf2mp3.sh --uninstall`) with dry run, export of audiobooks, per-instance removal.
- **1.13.1** fix: background sound needed RAM in the length of the background track (695 MB per hour) and could freeze small machines; now ~55 MB.
- **1.13.0** conservative defaults (behaviour of 1.9.x); CPU protection only on request (`CPU_PROTECT=1`); milder memory watchdog that cannot stall; **automatic resume** after failures caused by the system or network.

## 1.12.0 – parallel switch
- Parallel processing became a **switch, off by default** (all jobs run one after another unless enabled).

## 1.11.x – load protection
- Memory watchdog (pauses new steps while the machine swaps heavily), pause / emergency brake, optional low priority and systemd limits, monitor script.

## 1.10.x – more control
- **Resume with changed settings** (voice, speed, format, …), **classic view** without JavaScript for old devices, **several books in one upload**, installer tolerates a broken third-party apt source.

## 1.9.x – languages, parallel installs, robustness
- Voices of all languages of the official Piper collection, loadable on demand; OCR language packs; `--instance` for side-by-side installations; version consistency checks; swap handling that never shrinks an existing swap; parallel online jobs; wait reasons and player diagnostics; online-voice error explanations and retries; storage overview and orphan cleanup; clearer error pages.

## 1.5 – 1.8 – results you can keep
- **1.8** background sound runs continuously across parts; **1.7** re-read a book without uploading; **1.6** encrypted `.7z` archives; **1.5** resume after abort; **1.4** finished parts appear while the book is still being read and survive failures.

## 1.0 – 1.3 – foundation
- Web interface, Piper voices, OCR for scans (incl. Fraktur), chapter detection, background sound, playlists, online voices, installer and systemd service, Raspberry Pi support.
