# Contributing / Mitmachen

Thank you for your interest! This is a small hobby project; help of every size is welcome.

## Reporting problems
Use the **issue templates**. Please include: version (footer of the web page or `grep __version__ doc2audio.py`),
operating system and device (Pi model / PC), how you installed, what you did, the **exact error text**, and if
it is about speed or freezing the log of `tools/doc2audio-monitor.sh` plus the time of the problem.
Logs: `sudo journalctl -u doc2audio -n 60 --no-pager`.

## Ideas for contributions
- **Translations of the web interface** (currently German only). The texts live in `webui.py`; a translation
  mechanism would be a nice first step – please open an issue to discuss before starting.
- Support for other package managers/distributions in the installer.
- Tests, documentation, screenshots, bug fixes.

## Development setup
```bash
git clone <repository-url> && cd doc2audio
pip install -r requirements-dev.txt
sudo apt install ffmpeg poppler-utils          # needed by the tests
bash tests/run_all.sh                          # all tests (a few minutes)
python3 tests/scenarios/s_core.py              # a single scenario
```
The tests use fake speech engines, so no voices or internet are needed. Shell tests use stubs for `systemctl`,
`ufw` and `sudo` and never touch the real system.

## Guidelines
- Keep changes **small and tested**. Add or extend a test in `tests/` for behaviour you change.
- The three files `doc2audio.py`, `webui.py` and `install-doc2audio.sh` must always have **the same version**
  (checked at start-up). Use `tools/bump-version.sh X.Y.Z` to change it, and add a changelog entry.
- Code and user-facing texts are in German; comments/docs may be German or English.
- Be careful with anything that deletes files; the uninstaller and the storage cleanup have tests – keep them green.
- Default behaviour must stay **gentle on small devices** (Raspberry Pi 3): no new background work by default.
- AI-assisted contributions are fine, but you are responsible for testing them.

## Releases (maintainer)
```bash
tools/bump-version.sh 1.15.0        # edit the changelog entries it adds
bash tests/run_all.sh
tools/make-release.sh               # builds dist/doc2audio-1.15.0.zip
git tag v1.15.0 && git push --tags  # then create a GitHub release and attach the ZIP
```
