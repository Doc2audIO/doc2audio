# Doc2AudIO – turn books into audiobooks

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**English** · [Deutsch](README.de.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

A small, self-hosted web app that turns **PDF, EPUB, DOCX, TXT and more into audiobooks** (MP3/M4A/…): upload a book, pick a voice, download the finished files. By default everything runs **offline on your own machine** (text-to-speech with [Piper](https://github.com/OHF-Voice/piper1-gpl)); online voices (Microsoft Edge, Azure, Google) are optional. It is designed for **small, always-on devices such as the Raspberry Pi** and also runs on ordinary Linux PCs.

> **Note on language:** the web interface and the messages are currently in **German**. The voices cover many languages (see [Voices](#voices-and-languages)). Translations of the interface are a welcome contribution.

**Origin:** Doc2AudIO is an independent continuation (fork) of [pdf2mp3](https://github.com/Vielfaltwald/pdf2mp3) by Vielfaltwald (MIT licence). The original copyright and licence notice is kept, see `LICENSE` and `THIRD_PARTY.md`. Up to version 0.0.16 this branch was called "PDF2MP3 Pocket".

## Features

- **Many formats:** PDF, EPUB, DOCX, ODT, TXT, HTML, FB2, Markdown (MOBI/AZW3/RTF via Calibre).
- **Scanned books:** OCR with Tesseract (including Fraktur), automatic detection of scans.
- **Offline voices in many languages** (official Piper collection), loadable on demand from the web page; optional online voices (Edge, Azure, Google) and local Coqui/Hugging Face engines.
- **Chapters and parts:** split by detected chapters or every 15/30/60/120 minutes; MP3 tags, playlists (m3u). **Finished parts are available while the book is still being read.**
- **Robust on slow hardware:** a job survives aborts, crashes, power loss and reboots – **resume** where it stopped (optionally with changed voice/speed/format), **automatic resume** after transient failures, **pause / emergency brake**, memory watchdog, disk-space guards.
- **Re-read** an already processed book with another voice or settings without uploading it again.
- **Background sound** (single file or playlist) mixed under the voice, running continuously across the parts.
- **Several books at once** in one upload (same settings for all); optional **parallel processing** (off by default, meant for fast machines).
- **Encrypted archives:** select finished audiobooks and download a `.7z` (AES-256, encrypted file names).
- **Classic view** (`/alt`) without JavaScript for very old devices (old iPods/iPads, old Android, Internet Explorer): browse, play, download, resume.
- **Installer, updater and uninstaller** scripts, parallel installations side by side (own port, service and data), systemd service.

## Requirements

- A **Debian-based Linux** (Raspberry Pi OS, Debian, Ubuntu, Linux Mint …) with `sudo` and internet access for the installation. The installer uses `apt` and `systemd`.
- Python 3.9 or newer (installed with the system), ~1–2 GB free disk space for the basics (more for voices); a Raspberry Pi 3 or better. Texts of long books take a long time on small devices – that is what the resume/partial-results features are for.
- Tested on Raspberry Pi OS (Pi 3) and on Linux Mint/Ubuntu PCs; other distributions may need adjustments.

## Quick start

```bash
# 1. get the release (ZIP from the "Releases" page) or clone the repository
unzip doc2audio-*.zip && cd doc2audio        # (or: git clone <repository-url> && cd doc2audio)

# 2. install (asks for a web password; installs Piper, one German voice, OCR, ffmpeg, ...)
bash install-doc2audio.sh

# 3. open the web interface
#    http://<address-of-the-machine>:8080
```

Common install options (environment variables or flags, see the header of `install-doc2audio.sh`):

| Option | Effect |
|---|---|
| `LANGS="de en fr" bash install-doc2audio.sh` | install voices for these languages (default: `de`); `LANGS=all` = every language of the official collection (large) |
| `--international` | voices of all languages in quality "medium" plus matching OCR language packs |
| `--instance NAME` | **second installation side by side** with its own folder, service, data folder and port (next free port from 8081) |
| `--update` | update an existing installation in place (keeps password, jobs and audiobooks) |
| `--uninstall` | remove everything again (see below); `--dry-run` first |
| `PORT=8090`, `OCR_JOBS=2`, `PARALLEL=1`, `ONLINE_JOBS=3`, `CPU_PROTECT=1`, `CPU_LIMIT=200`, `MEM_LIMIT=600M`, `SWAP_MB=…`, `--no-swap` | tuning for small or busy machines |

**Update:** unpack the new release and run `bash install-doc2audio.sh --update` in that folder. **Always use the files of one release together** – the program refuses to run if `doc2audio.py`, `webui.py` and the installer have different versions.

**Uninstall:**

```bash
bash uninstall-doc2audio.sh --dry-run     # show what would be removed, change nothing
bash uninstall-doc2audio.sh               # remove (asks before deleting audiobooks)
```

Options: `--instance NAME`, `--all`, `--keep-data`, `--export DIR` (copy finished audiobooks first), `--yes`, `--purge-packages` (offers to remove system packages, always with an explicit question). Programme and data folders are recognised by their content; your home directory and system folders are never deleted.

## Using it

1. Open `http://<machine>:8080`, log in with the password you chose (any user name).
2. Choose a book, voice, speed, format and splitting; optionally background sound, OCR, page range. Press the green button. You can select **several files** at once.
3. Watch the progress; play or download finished parts right away. Buttons per job: *Pause*, *Continue*, *Change settings and continue*, *Re-read*, *Delete*; at the top: *Pause all (emergency brake)*, *Parallel working* switch, voice manager, encrypted archive.

## Voices and languages

- **Official Piper collection** (`rhasspy/piper-voices` on Hugging Face), about 35 languages. Voices can be installed at install time (`LANGS=…`) or later on demand in the web page ("Stimmen und Sprachen"). Downloads are verified with the checksums of the collection.
- **Licences differ per voice** (CC0, CC BY, CC BY-SA, some non-commercial only – see the voice's model card). The project **does not ship any voices**; they are downloaded from their source. If you distribute audiobooks or use them commercially, respect the licence of the voice you used.
- Community catalogues such as PiperHub list many more models (including fan/character voices). These are **not installed automatically**; you can copy your own `.onnx` + `.onnx.json` files into the voice folder.
- **Online voices** (Edge, Azure, Google) send the book text to the internet and have their own limits: Azure's free tier is 500,000 characters per month; Edge/Google are unofficial interfaces that may throttle. The program explains typical errors (429, 403, network) and retries.

## Weak devices (Raspberry Pi, old laptops)

Text-to-speech, OCR and encoding need CPU and **RAM**. The defaults are conservative: jobs run one after another, OCR uses few processes (1 below 6 GB RAM), a **memory watchdog** pauses new steps while the machine swaps heavily, and **automatic resume** restarts jobs that the system killed (up to 3 times). Optional `CPU_PROTECT=1` adds low priority, a free core and systemd limits. The helper `tools/doc2audio-monitor.sh` logs CPU, memory, swap and the biggest processes over time – attach its log when reporting performance problems. See the German README for details ("Überlastung vermeiden").

Background music used to need RAM in the length of the background track (fixed in 1.13.1).

## Security

The web interface uses **plain HTTP with a password** and is meant for a **trusted home network** or a VPN. Do **not** expose it to the internet. Passwords you type (including archive passwords) travel unencrypted over HTTP. See [SECURITY.md](SECURITY.md).

## Troubleshooting (short)

| Symptom | Cause / fix |
|---|---|
| `apt-get update` fails with 404 / "no Release file" during installation | a third-party apt source on your system is broken (e.g. WineHQ with the Mint codename); the installer continues anyway, fix or disable that source afterwards |
| "Internal Server Error" or `no attribute …` | files of different releases mixed – unpack one release and run `bash install-doc2audio.sh --update` |
| Computer very slow while reading | see *Weak devices*; check `free -m` / the monitor log; use fewer OCR processes, leave *parallel working* off |
| Online voice error 429 / 403 | quota or throttling; wait and use *Continue* |
| Cannot upload from an old iPod/iPhone | those browsers cannot choose files (iOS < 6); upload from another device, everything else works in the classic view |

Logs: `sudo journalctl -u doc2audio -n 60 --no-pager` (parallel instance: `-u doc2audio-NAME`).

## Repository layout

```
doc2audio.py             core: text extraction, chunking, speech engines, audio encoding
webui.py               Flask web interface, job queue, classic view
install-doc2audio.sh     installer / updater (apt, systemd, voices, OCR)
uninstall-doc2audio.sh   uninstaller
tools/                 monitor script, version bump, release packaging
tests/                 automated tests (run: bash tests/run_all.sh)
```

## Development

```bash
pip install -r requirements-dev.txt     # Flask for the tests
sudo apt install ffmpeg poppler-utils   # used by the tests
bash tests/run_all.sh
```

Please read [CONTRIBUTING.md](CONTRIBUTING.md) first. Releases are built with `tools/make-release.sh` after `tools/bump-version.sh`.

## Licence and credits

[MIT](LICENSE). Third-party software and voices have their own licences – see [THIRD_PARTY.md](THIRD_PARTY.md). The project was developed **with AI assistance** (Claude, by Anthropic) from the requirements, tests and feedback of the maintainer and users. No warranty.
