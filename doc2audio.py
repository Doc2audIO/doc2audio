#!/usr/bin/env python3
"""
doc2audio.py - Buch rein (PDF, EPUB, Word, Text ...), Hoerbuch raus (deutsche Stimme, offline, Piper).

Einmalige Einrichtung unter Linux Mint / Raspberry Pi OS:

    sudo apt install poppler-utils ffmpeg qpdf python3-venv
    python3 -m venv ~/piper-env
    ~/piper-env/bin/pip install piper-tts
    mkdir -p ~/piper-voices
    ~/piper-env/bin/python -m piper.download_voices de_DE-thorsten-medium --download-dir ~/piper-voices

Benutzung:

    ~/piper-env/bin/python doc2audio.py buch.pdf                  -> buch.mp3
    ~/piper-env/bin/python doc2audio.py buch.pdf -o hoerbuch.mp3
    ~/piper-env/bin/python doc2audio.py buch.pdf --voice de_DE-kerstin-low
    ~/piper-env/bin/python doc2audio.py buch.pdf --pages 5-20
    ~/piper-env/bin/python doc2audio.py buch.pdf --speed 1.2      # schneller sprechen
    ~/piper-env/bin/python doc2audio.py buch.pdf --format m4a --bitrate 48
    ~/piper-env/bin/python doc2audio.py buch.pdf --split chapters # nach Kapiteln teilen
    ~/piper-env/bin/python doc2audio.py buch.pdf --split 30       # alle 30 Minuten teilen
    ~/piper-env/bin/python doc2audio.py buch.epub                 # auch EPUB, DOCX, ODT, TXT, HTML, FB2 ...
    ~/piper-env/bin/python doc2audio.py buch.pdf --background regen.mp3 --bg-volume 30
    ~/piper-env/bin/python doc2audio.py buch.pdf --background a.mp3 b.mp3 c.wav   # nacheinander, als Schleife
    ~/piper-env/bin/python doc2audio.py buch.pdf --password GEHEIM

Hinweis: Funktioniert nur bei PDFs mit echtem Text. Bei eingescannten PDFs
(nur Bilder) kommt kein Text heraus; dafuer vorher OCR machen (z. B. ocrmypdf).
"""
import argparse
import getpass
import json
import math
import os
import posixpath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import wave
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

# Alte Variablennamen (PDF2MP3_*) gelten fuer eine Uebergangszeit weiter; die neuen (DOC2AUDIO_*) haben Vorrang.
for _k in [k for k in os.environ if k.startswith("PDF2MP3_")]:
    os.environ.setdefault("DOC2AUDIO_" + _k[len("PDF2MP3_"):], os.environ[_k])

__version__ = "0.0.17"
__author__ = "Doc2AudIO contributors (based on pdf2mp3 by Vielfaltwald)"
__license__ = "MIT"
__license__ = "MIT"

VOICE_DIR = Path.home() / "piper-voices"
# Weitere Ordner mit Piper-Stimmen (z. B. von einem systemweiten TTS-Installer). Ueberschreibbar mit
# der Umgebungsvariable DOC2AUDIO_VOICE_DIRS (Ordner durch ":" getrennt).
EXTRA_VOICE_DIRS = [Path("/opt/tts/piper"), Path("/opt/tts/voices")]


def voice_dirs():
    env = os.environ.get("DOC2AUDIO_VOICE_DIRS")
    dirs = [Path(x) for x in env.split(os.pathsep) if x] if env else EXTRA_VOICE_DIRS
    return [VOICE_DIR, *dirs]


def find_voices(extra_dir=None) -> dict:
    """Alle installierten Piper-Stimmen: {Stimmen-ID: Pfad der .onnx-Datei}.
    Eine Stimme zaehlt nur, wenn die passende .onnx.json daneben liegt. Der erste Fund gewinnt."""
    found = {}
    for d in ([Path(extra_dir)] if extra_dir else voice_dirs()):
        try:
            if not d.is_dir():
                continue
            for p in sorted(d.rglob("*.onnx")):
                if p.with_name(p.name + ".json").is_file() and p.stem not in found:
                    found[p.stem] = p
        except OSError:
            continue
    return found


# ------------------------------------------------------- Stimmen-Katalog (offizielle Piper-Sammlung)
VOICES_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/"
VOICES_JSON_URL = VOICES_BASE_URL + "voices.json"


def load_voice_catalog(cache: Path, max_age: float = 7 * 86400, url: str = VOICES_JSON_URL) -> dict:
    """Liste aller Stimmen der offiziellen Sammlung (voices.json); wird zwischengespeichert.
    Ist das Netz weg, wird ein aelterer Zwischenspeicher benutzt."""
    import urllib.request
    cache = Path(cache)
    try:
        if cache.is_file() and time.time() - cache.stat().st_mtime < max_age:
            return json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "doc2audio"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8"))
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(cache.name + ".tmp")
        tmp.write_bytes(raw)
        os.replace(tmp, cache)
        return data
    except Exception as e:  # noqa: BLE001
        try:
            return json.loads(cache.read_text(encoding="utf-8"))   # veraltet, aber besser als nichts
        except (OSError, ValueError):
            raise RuntimeError(f"Die Stimmenliste konnte nicht abgerufen werden ({e}). Internetverbindung pruefen.") from e


def catalog_entries(catalog: dict) -> list:
    """voices.json -> flache Liste: id, Sprache, Qualitaet, Groesse in Bytes, Sprecherzahl."""
    out = []
    for vid, v in catalog.items():
        lang = v.get("language") or {}
        files = v.get("files") or {}
        size = sum(int(m.get("size_bytes", 0)) for f, m in files.items() if f.endswith((".onnx", ".onnx.json")))
        out.append({"id": vid, "code": lang.get("code") or voice_language(vid),
                    "family": lang.get("family") or voice_language(vid).split("_")[0],
                    "native": lang.get("name_native") or "", "english": lang.get("name_english") or "",
                    "country": lang.get("country_english") or "", "quality": v.get("quality") or "",
                    "speakers": int(v.get("num_speakers") or 1), "size": size})
    return out


def download_voice(vid: str, catalog: dict, dest: Path, base_url: str = VOICES_BASE_URL,
                   progress=None, should_cancel=None):
    """Eine Stimme (.onnx + .onnx.json) laden und pruefen (Groesse und MD5 laut voices.json).
    Erst als .part schreiben, dann umbenennen: nie halbe Stimmen. progress(bytes_fertig, bytes_gesamt)."""
    import hashlib
    import urllib.parse
    import urllib.request
    entry = catalog.get(vid)
    if not entry:
        raise RuntimeError(f"Unbekannte Stimme: {vid}")
    files = [(rel, m) for rel, m in (entry.get("files") or {}).items() if rel.endswith((".onnx", ".onnx.json"))]
    files.sort(key=lambda x: x[0].endswith(".json"))     # .onnx zuerst, .json zuletzt: erst dann zaehlt die Stimme
    total = sum(int(m.get("size_bytes", 0)) for _, m in files)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    done = 0
    for rel, meta in files:
        name = Path(rel).name
        if not name or name.startswith(".") or "/" in name or "\\" in name:
            raise RuntimeError(f"Ungueltiger Dateiname in der Stimmenliste: {rel}")
        part = dest / (name + ".part")
        md5 = hashlib.md5()
        size = 0
        try:
            req = urllib.request.Request(base_url + urllib.parse.quote(rel), headers={"User-Agent": "doc2audio"})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while True:
                    if should_cancel and should_cancel():
                        raise JobCancelled()
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    md5.update(chunk)
                    size += len(chunk)
                    if progress:
                        progress(done + size, total)
            want_size, want_md5 = int(meta.get("size_bytes") or 0), (meta.get("md5_digest") or "").lower()
            if want_size and size != want_size:
                raise RuntimeError(f"{name}: unvollstaendig geladen ({size} von {want_size} Bytes)")
            if want_md5 and md5.hexdigest() != want_md5:
                raise RuntimeError(f"{name}: Pruefsumme stimmt nicht, die Datei ist beschaedigt")
            os.replace(part, dest / name)
        finally:
            part.unlink(missing_ok=True)
        done += size


def remove_voice(vid: str, dirs=None) -> int:
    """Stimmendateien loeschen; Rueckgabe: freigegebene Bytes."""
    freed = 0
    for d in (dirs or voice_dirs()):
        for suffix in (".onnx", ".onnx.json"):
            for p in Path(d).rglob(vid + suffix):
                try:
                    freed += p.stat().st_size
                    p.unlink()
                except OSError:
                    pass
    return freed


def voice_language(voice_id: str) -> str:
    """"de_DE-thorsten-medium" -> "de_DE"."""
    return voice_id.split("-")[0] if "-" in voice_id else ""
MAX_CHUNK = 500  # Zeichen pro Sprachabschnitt (klein halten: wenig RAM, z. B. Raspberry Pi 3)

# Ausgabeformate: Dateiendung, ffmpeg-Encoder, MIME-Typ
FORMATS = {
    "mp3": {"ext": "mp3", "encoder": "libmp3lame", "mime": "audio/mpeg",
            "args": ["-codec:a", "libmp3lame"]},
    "m4a": {"ext": "m4a", "encoder": "aac", "mime": "audio/mp4",
            "args": ["-codec:a", "aac", "-movflags", "+faststart"]},
    "opus": {"ext": "opus", "encoder": "libopus", "mime": "audio/ogg",
             "args": ["-codec:a", "libopus"]},
    "wav": {"ext": "wav", "encoder": "pcm_s16le", "mime": "audio/wav",
            "args": ["-codec:a", "pcm_s16le"]},
}


# Marker fuer "diese Zeile ist eine Kapitelueberschrift" (aus EPUB, DOCX, ... bekannt)
HEAD_MARK = "\x01"
DOC_EXTS = (".pdf", ".epub", ".txt", ".md", ".markdown", ".html", ".htm", ".xhtml", ".docx",
            ".odt", ".fb2", ".rtf", ".mobi", ".azw", ".azw3", ".lit", ".pdb")
MAX_UNPACKED = 600 * 1024 * 1024  # Schutz vor "Zip-Bomben" (entpackte Groesse)

STOP_DE = set("""der die das und in den von zu mit sich des auf für ist im dem nicht ein eine als auch es an
werden aus er hat dass daß sie nach wird bei einer um am sind noch wie einem über einen so zum war haben nur
oder aber vor zur bis mehr durch man sein wurde sei ich du wir ihr ihm ihn ihre seine seiner dieser diese
dieses wenn dann da doch schon wo was wer kann können muss müssen soll sollte wollte hatte waren wurden unter
zwischen gegen ohne immer sehr wieder kein keine mir mich dir dich uns euch ihnen sagte hier dort jetzt nun
denn weil also""".split())
STOP_EN = set("""the of and to in a is that it was for on are as with his they at be this from have or by one had
not but what all were when we there can an your which their said if do will each about how up out them then she
many some so these would other into has more her two like him see time could no make than first been its who
now people my made over did down only way find use may water long little very after words called just where
most know""".split())


class JobCancelled(Exception):
    """Der Nutzer hat den Auftrag abgebrochen."""


class PdfProblem(Exception):
    """Problem mit dem PDF; der Text ist als Meldung fuer den Nutzer gedacht."""


# ---------------------------------------------------------------- Programme
def run_cancellable(cmd, should_cancel=None, what="Programm", env=None, cwd=None, secret="", should_pause=None):
    """Programm starten und auf Wunsch abbrechen (inkl. Unterprozesse). should_pause(): solange wahr, wird
    das Programm angehalten (SIGSTOP) und danach fortgesetzt (SIGCONT), z. B. damit die CPU frei wird."""
    with tempfile.TemporaryFile() as errf:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errf,
                                start_new_session=True, env=env, cwd=cwd)
        stopped = False
        while True:
            try:
                rc = proc.wait(timeout=2)
                break
            except subprocess.TimeoutExpired:
                if should_pause:
                    want = bool(should_pause())
                    if want != stopped:
                        try:
                            os.killpg(proc.pid, signal.SIGSTOP if want else signal.SIGCONT)
                            stopped = want
                        except ProcessLookupError:
                            pass
                if should_cancel and should_cancel():
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                    raise JobCancelled()
        if rc != 0:
            errf.seek(0)
            msg = errf.read().decode(errors="replace").strip()[-300:]
            if secret:
                msg = msg.replace(secret, "***")  # Passwoerter nie in Meldungen
            hint = " (zu wenig Arbeitsspeicher?)" if rc in (-9, 137) else ""
            raise RuntimeError(f"{what} fehlgeschlagen (Code {rc}){hint}: {msg}")


def find_7z():
    """7-Zip mit Verschluesselung (7zz, 7z oder 7za; 7zr kann nicht verschluesseln) oder None."""
    for name in ("7zz", "7z", "7za"):
        path = shutil.which(name)
        if path:
            return path
    return None


MIN_ARCHIVE_PASSWORD = 8


def make_encrypted_7z(archive: Path, books: dict, password: str, should_cancel=None, tmp_parent=None):
    """Hoerbuecher in ein 7z-Archiv packen: AES-256, Dateinamen verschluesselt (-mhe=on),
    ohne Kompression (MP3/M4A lassen sich nicht weiter verkleinern, das spart Rechenzeit).
    books: {Buchname: [Datei, ...]}; jedes Buch wird ein Ordner im Archiv.
    Das Passwort steht waehrend des Packens in der Befehlszeile (mit `ps` fuer andere
    Benutzer dieses Geraets sichtbar) und wird nie gespeichert oder in Meldungen ausgegeben."""
    exe = find_7z()
    if not exe:
        raise RuntimeError("7-Zip ist nicht installiert. Installieren: sudo apt install 7zip "
                           "(oder p7zip-full), dann den Dienst neu starten.")
    if len(password) < MIN_ARCHIVE_PASSWORD or len(password) > 256 or any(ord(c) < 32 for c in password):
        raise RuntimeError(f"Das Passwort muss {MIN_ARCHIVE_PASSWORD} bis 256 Zeichen lang sein "
                           "und darf keine Steuerzeichen enthalten.")
    if not books:
        raise RuntimeError("Keine Dateien zum Packen ausgewaehlt.")
    env = dict(os.environ, LC_ALL="C.UTF-8", LANG="C.UTF-8")  # Umlaute im Passwort/Namen sauber
    archive.parent.mkdir(parents=True, exist_ok=True)
    tmp_arc = archive.with_name(".tmp-" + archive.name)  # erst fertig schreiben, dann umbenennen
    with tempfile.TemporaryDirectory(dir=tmp_parent) as st:
        st = Path(st)
        folders, used = [], set()
        for title, files in books.items():
            base = safe_name(title, 80).lstrip("-@") or "Hoerbuch"  # kein Schalter/@Liste fuer 7-Zip
            folder, k = base, 2
            while folder.lower() in used:
                folder, k = f"{base} ({k})", k + 1
            used.add(folder.lower())
            (st / folder).mkdir()
            for f in files:
                dst = st / folder / Path(f).name
                try:
                    os.link(f, dst)       # kein Zusatzplatz, solange auf demselben Laufwerk
                except OSError:
                    shutil.copy2(f, dst)
            folders.append(folder)
        try:
            run_cancellable([exe, "a", "-t7z", "-mx=0", "-mhe=on", "-ms=off", "-y", "-bd",
                             f"-p{password}", str(tmp_arc), *folders],
                            should_cancel, "Erstellen des 7z-Archivs", env, cwd=st, secret=password)
            # Kontrolle 1: mit Passwort laesst sich das Archiv oeffnen
            run_cancellable([exe, "l", "-y", f"-p{password}", str(tmp_arc)],
                            should_cancel, "Pruefen des Archivs", env, secret=password)
            # Kontrolle 2: ohne Passwort darf sich nicht einmal die Dateiliste lesen lassen
            try:
                rc = subprocess.run([exe, "l", "-y", "-p-", str(tmp_arc)], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                                    timeout=300).returncode
            except subprocess.TimeoutExpired:
                rc = 1
            if rc == 0:
                raise RuntimeError("Das Archiv wurde ohne verschluesselte Dateinamen angelegt; "
                                   "es wird aus Sicherheitsgruenden nicht ausgeliefert.")
            os.replace(tmp_arc, archive)
        finally:
            tmp_arc.unlink(missing_ok=True)


_encoders = None


def available_formats() -> list:
    """Ausgabeformate, deren Encoder in der installierten ffmpeg-Version vorhanden sind."""
    global _encoders
    if _encoders is None:
        try:
            out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                                 capture_output=True, text=True, timeout=30).stdout
        except Exception:  # noqa: BLE001
            out = ""
        _encoders = {w for line in out.splitlines() for w in line.split()[1:2]}
    return [k for k, v in FORMATS.items() if v["encoder"] in _encoders]


def has_audio(path: Path) -> bool:
    """Enthaelt die Datei (mp3, wav, mp4 ...) eine Tonspur?"""
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, timeout=60)
        return r.stdout.strip() == "audio"
    except Exception:  # noqa: BLE001
        return False


# --------------------------------------------------------------------- PDF
def _pdfinfo(pdf: Path):
    r = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=180)
    return r.returncode, r.stdout, r.stderr


def decrypt_pdf(pdf: Path, password: str):
    """PDF mit bekanntem Passwort entschluesseln (ersetzt die Datei)."""
    if not shutil.which("qpdf"):
        raise PdfProblem("Zum Entschlüsseln fehlt das Programm qpdf (sudo apt install qpdf).")
    out = pdf.with_suffix(".dec.pdf")
    with tempfile.NamedTemporaryFile("w", suffix=".pw", delete=False) as pf:
        pf.write(password)
    try:
        r = subprocess.run(["qpdf", f"--password-file={pf.name}", "--decrypt", str(pdf), str(out)],
                           capture_output=True, timeout=600)
    finally:
        os.unlink(pf.name)
    if r.returncode not in (0, 3) or not out.exists():
        out.unlink(missing_ok=True)
        raise PdfProblem("Das angegebene Passwort ist falsch oder das PDF lässt sich nicht entschlüsseln.")
    out.replace(pdf)


def check_pdf(pdf: Path, password: str = ""):
    """Prueft das PDF. Entschluesselt es bei bekanntem Passwort, repariert leicht
    beschaedigte Dateien (ersetzt dann die Datei).
    Rueckgabe: (Seitenzahl, Hinweistext). Bei Problemen: PdfProblem."""
    with open(pdf, "rb") as fh:
        if b"%PDF-" not in fh.read(2048):
            raise PdfProblem("Das ist keine PDF-Datei (die PDF-Kennung fehlt).")
    note = ""
    rc, out, err = _pdfinfo(pdf)
    if rc != 0 and "password" in err.lower():
        if not password:
            raise PdfProblem("Das PDF ist passwortgeschützt. Bitte das Passwort angeben "
                             "(Weboberfläche: Feld „Passwort des PDFs“, Konsole: --password).")
        decrypt_pdf(pdf, password)
        rc, out, err = _pdfinfo(pdf)
        note = "Das PDF wurde mit dem angegebenen Passwort entschlüsselt."
    if rc != 0:
        fixed = pdf.with_suffix(".fixed.pdf")
        if shutil.which("qpdf"):
            r = subprocess.run(["qpdf", str(pdf), str(fixed)], capture_output=True, timeout=600)
            if r.returncode in (0, 3) and fixed.exists() and fixed.stat().st_size > 0:
                fixed.replace(pdf)
                rc, out, err = _pdfinfo(pdf)
                if rc == 0:
                    note = "Das PDF war beschädigt und wurde repariert."
        fixed.unlink(missing_ok=True)
        if rc != 0:
            raise PdfProblem("Das PDF ist beschädigt und lässt sich nicht lesen.")
    pages = 0
    for line in out.splitlines():
        if line.startswith("Pages:"):
            pages = int(line.split()[1])
    return pages, note


def check_pages(pages_spec: str, n_pages: int):
    """Liegt der gewuenschte Seitenbereich im Dokument?"""
    if not pages_spec or not n_pages:
        return
    first = int(pages_spec.partition("-")[0] or 1)
    if first > n_pages or first < 1:
        raise PdfProblem(f"Der Seitenbereich „{pages_spec}“ liegt außerhalb des Dokuments "
                         f"(das PDF hat {n_pages} Seiten).")


def extract_text(pdf: Path, pages: str | None) -> str:
    cmd = ["pdftotext", "-enc", "UTF-8"]
    if pages:
        first, _, last = pages.partition("-")
        cmd += ["-f", first, "-l", last or first]
    cmd += [str(pdf), "-"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        err = r.stderr.strip()
        if "password" in err.lower():
            raise PdfProblem("Das PDF ist passwortgeschützt.")
        raise PdfProblem(f"Der Text konnte nicht aus dem PDF gelesen werden: {err[:200]}")
    return r.stdout


# ------------------------------------------------------ andere Dokumentformate
_FONT_ALGS = {"http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"}


class _HtmlText(HTMLParser):
    """Zieht aus (X)HTML die Absaetze; h1/h2 werden als Kapitelueberschrift markiert."""
    BLOCKS = {"p", "div", "br", "li", "tr", "blockquote", "section", "article", "header", "footer",
              "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "pre", "dd", "dt",
              "figcaption", "caption", "hr", "body"}
    SKIP = {"script", "style", "head", "title", "nav"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paras, self.buf, self.in_head, self.skip = [], [], False, 0

    def _flush(self):
        t = re.sub(r"\s+", " ", "".join(self.buf)).strip()
        self.buf = []
        if t:
            self.paras.append((HEAD_MARK if self.in_head else "") + t)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif not self.skip and tag in self.BLOCKS:
            self._flush()
            if tag in ("h1", "h2"):
                self.in_head = True

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif not self.skip and tag in self.BLOCKS:
            self._flush()
            if tag in ("h1", "h2"):
                self.in_head = False

    def handle_data(self, data):
        if not self.skip:
            self.buf.append(data)


def _html_paragraphs(html: str):
    parser = _HtmlText()
    parser.feed(html)
    parser.close()
    parser._flush()
    return parser.paras


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "replace")


def _open_zip(path: Path, what: str) -> zipfile.ZipFile:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError):
        raise PdfProblem(f"Die {what}-Datei ist beschädigt oder keine gültige {what}-Datei.")
    if sum(i.file_size for i in z.infolist()) > MAX_UNPACKED:
        z.close()
        raise PdfProblem(f"Die {what}-Datei ist entpackt unplausibel groß und wird nicht verarbeitet.")
    return z


def _check_epub_drm(z: zipfile.ZipFile):
    if "META-INF/encryption.xml" in z.namelist():
        enc = z.read("META-INF/encryption.xml").decode("utf-8", "ignore")
        algs = re.findall(r'EncryptionMethod[^>]*Algorithm="([^"]+)"', enc)
        if any(a not in _FONT_ALGS for a in algs):
            raise PdfProblem("Dieses E-Book ist durch einen Kopierschutz (DRM) gesperrt und kann "
                             "nicht vorgelesen werden.")


def _read_epub(path: Path):
    with _open_zip(path, "EPUB") as z:
        _check_epub_drm(z)
        names = set(z.namelist())
        try:
            container = ET.fromstring(z.read("META-INF/container.xml"))
            opf_path = next(el.get("full-path") for el in container.iter()
                            if el.tag.rsplit("}", 1)[-1] == "rootfile")
            opf = ET.fromstring(z.read(opf_path))
        except Exception:  # noqa: BLE001
            raise PdfProblem("Die EPUB-Datei hat keine lesbare Struktur (container.xml/OPF fehlt).")
        base = posixpath.dirname(opf_path)
        manifest, spine = {}, []
        for el in opf.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "item":
                manifest[el.get("id")] = (el.get("href", ""), el.get("media-type", ""),
                                          el.get("properties", ""))
            elif tag == "itemref":
                spine.append((el.get("idref"), el.get("linear", "yes")))
        paras = []
        for idref, linear in spine:
            item = manifest.get(idref)
            if not item or linear == "no":
                continue
            href, media, props = item
            if "nav" in props.split() or not ("html" in media or "xml" in media):
                continue
            member = posixpath.normpath(posixpath.join(base, unquote(href.split("#")[0])))
            if member in names:
                paras += _html_paragraphs(z.read(member).decode("utf-8", "replace"))
        return paras


_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _read_docx(path: Path):
    with _open_zip(path, "DOCX") as z:
        try:
            root = ET.fromstring(z.read("word/document.xml"))
        except Exception:  # noqa: BLE001
            raise PdfProblem("Die DOCX-Datei hat keinen lesbaren Inhalt (word/document.xml fehlt).")
    paras = []
    for p_el in root.iter(_W + "p"):
        text = "".join((" " if e.tag in (_W + "tab", _W + "br") else (e.text or ""))
                       for e in p_el.iter() if e.tag in (_W + "t", _W + "tab", _W + "br"))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        style = p_el.find(f"{_W}pPr/{_W}pStyle")
        sid = style.get(_W + "val", "") if style is not None else ""
        head = re.match(r"(?i)^(heading|überschrift|berschrift)\s*[12]$", sid) or sid.lower() == "title"
        paras.append((HEAD_MARK if head else "") + text)
    return paras


def _read_odt(path: Path):
    ns = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    with _open_zip(path, "ODT") as z:
        try:
            root = ET.fromstring(z.read("content.xml"))
        except Exception:  # noqa: BLE001
            raise PdfProblem("Die ODT-Datei hat keinen lesbaren Inhalt (content.xml fehlt).")
    paras = []
    for el in root.iter():
        if el.tag in (ns + "h", ns + "p"):
            text = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if text:
                level = el.get(ns + "outline-level", "9")
                head = el.tag == ns + "h" and level in ("1", "2")
                paras.append((HEAD_MARK if head else "") + text)
    return paras


def _read_fb2(path: Path):
    try:
        root = ET.fromstring(path.read_bytes())
    except ET.ParseError:
        raise PdfProblem("Die FB2-Datei ist beschädigt (kein gültiges XML).")
    paras = []

    def walk(el, in_title=False):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("binary", "description"):
            return
        if tag == "title":
            text = re.sub(r"\s+", " ", " ".join(el.itertext())).strip()
            if text:
                paras.append(HEAD_MARK + text)
            return
        if tag in ("p", "v", "subtitle", "text-author"):
            text = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
            if text:
                paras.append(text)
            return
        for child in el:
            walk(child)

    walk(root)
    return paras


def _read_markdown(text: str):
    paras, buf = [], []
    for line in text.splitlines():
        m = re.match(r"^#{1,2}\s+(.*?)\s*#*\s*$", line)
        if m:
            if buf:
                paras.append(" ".join(buf))
                buf = []
            paras.append(HEAD_MARK + m.group(1))
        elif not line.strip():
            if buf:
                paras.append(" ".join(buf))
                buf = []
        else:
            buf.append(line.strip())
    if buf:
        paras.append(" ".join(buf))
    out = []
    for t in paras:  # einfache Markdown-Zeichen entfernen
        t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
        t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
        t = re.sub(r"[*_`]{1,3}", "", t)
        out.append(t)
    return out


def _convert_external(path: Path, ext: str, should_cancel=None) -> str:
    """Formate wie MOBI/AZW3/RTF ueber Calibre (ebook-convert) bzw. pandoc in Text umwandeln."""
    exe = shutil.which("ebook-convert")
    if exe:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.txt"
            run_cancellable([exe, str(path), str(out), "--txt-output-encoding=utf-8"],
                            should_cancel, what="Umwandlung des E-Books")
            return out.read_text(encoding="utf-8", errors="replace")
    if ext == ".rtf" and shutil.which("pandoc"):
        r = subprocess.run(["pandoc", "-f", "rtf", "-t", "plain", "--wrap=none", str(path)],
                           capture_output=True, text=True, timeout=600)
        if r.returncode == 0:
            return r.stdout
    raise PdfProblem(f"Für das Format {ext} wird das Programm Calibre gebraucht "
                     f"(sudo apt install calibre).")


def check_document(path: Path, ext: str):
    """Schnelle Pruefung beim Hochladen (nur Struktur, kein Einlesen des Textes).
    Rueckgabe: Hinweistext. Bei Problemen: PdfProblem."""
    if ext == ".epub":
        with _open_zip(path, "EPUB") as z:
            _check_epub_drm(z)
    elif ext in (".docx", ".odt"):
        _open_zip(path, ext[1:].upper()).close()
    return ""


def read_document(path: Path, ext: str, pages=None, should_cancel=None) -> str:
    """Text aus einer Datei lesen. Absaetze sind durch Leerzeilen getrennt, erkannte
    Kapitelueberschriften tragen den Marker HEAD_MARK."""
    ext = ext.lower()
    if ext == ".pdf":
        return extract_text(path, pages)
    if ext == ".epub":
        paras = _read_epub(path)
    elif ext == ".docx":
        paras = _read_docx(path)
    elif ext == ".odt":
        paras = _read_odt(path)
    elif ext == ".fb2":
        paras = _read_fb2(path)
    elif ext in (".html", ".htm", ".xhtml"):
        paras = _html_paragraphs(_decode(path.read_bytes()))
    elif ext in (".md", ".markdown"):
        paras = _read_markdown(_decode(path.read_bytes()))
    elif ext == ".txt":
        return _decode(path.read_bytes())
    else:
        return _convert_external(path, ext, should_cancel)
    return "\n\n".join(paras)


# -------------------------------------------------- Qualitaet des erkannten Textes
def text_quality(text: str) -> float:
    """Anteil haeufiger deutscher/englischer Woerter (Kauderwelsch aus schlechter Texterkennung
    liegt meist unter 5 %, normaler Text bei 20-35 %). 1.0 = nicht beurteilbar (zu kurz)."""
    words = re.findall(r"[A-Za-zÄÖÜäöüß]{2,}", text.lower())
    if len(words) < 80:
        return 1.0
    de = sum(1 for w in words if w in STOP_DE)
    en = sum(1 for w in words if w in STOP_EN)
    return max(de, en) / len(words)


def looks_garbled(text: str, threshold: float = 0.10) -> bool:
    return text_quality(text) < threshold


# ------------------------------------------------------------------- Text
_NUM = (r"([0-9]{1,3}|[ivxlc]{1,8}|eins|zwei|drei|vier|fünf|sechs|sieben|acht|neun|zehn|elf|zwölf|"
        r"one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
        r"un|une|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|"
        r"uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|"
        r"due|tre|quattro|cinque|sei|sette|otto|nove|dieci|"
        r"een|twee|drie|vier|vijf|zes|zeven|acht|negen|tien)")
# Wort fuer "Kapitel/Teil/Buch ..." in den gaengigen Sprachen (Piper-Stimmen gibt es in vielen)
_HEAD_WORDS = (
    "kapitel|teil|buch|abschnitt|akt|gesang|"                                   # de
    "chapter|part|book|act|canto|"                                              # en
    "chapitre|partie|livre|acte|"                                               # fr
    "capítulo|capitulo|parte|libro|acto|livro|"                                 # es, pt
    "capitolo|atto|"                                                            # it
    "hoofdstuk|deel|boek|bedrijf|"                                              # nl
    "rozdział|część|księga|kapitola|část|kniha|"                                # pl, cs
    "kapittel|del|bok|luku|osa|kirja|"                                          # no, sv/da, fi
    "bölüm|kısım|kitap|fejezet|rész|könyv|capitolul|partea|cartea|"             # tr, hu, ro
    "глава|часть|книга|розділ|частина|"                                         # ru, uk
    "κεφάλαιο|μέρος|βιβλίο"                                                     # el
)
HEADING_RES = [
    re.compile(rf"^({_HEAD_WORDS})\s+{_NUM}\b[.:]?(\s.*)?$", re.I),
    re.compile(rf"^[0-9]{{1,3}}\.\s*({_HEAD_WORDS})\b.*$", re.I),
    re.compile(r"^(vorwort|prolog|einleitung|epilog|nachwort|anhang|danksagung|vorbemerkung|"
               r"schlusswort|inhalt|inhaltsverzeichnis|"
               r"preface|foreword|prologue|introduction|epilogue|afterword|appendix|acknowledg(?:e)?ments|contents|table of contents|"
               r"préface|avant-propos|introduction|épilogue|postface|annexe|remerciements|table des matières|sommaire|"
               r"prefacio|prólogo|introducción|epílogo|apéndice|agradecimientos|índice|"
               r"prefazione|introduzione|appendice|ringraziamenti|indice|"
               r"voorwoord|proloog|inleiding|epiloog|nawoord|bijlage|inhoud|inhoudsopgave|"
               r"prefácio|introdução|apêndice|"
               r"przedmowa|wstęp|spis treści|"
               r"предисловие|пролог|введение|эпилог|послесловие|оглавление|содержание)\s*[.:]?\s*$", re.I),
    re.compile(r"^[IVXL]{2,6}\.?$"),
]


def is_heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 70 or "..." in s:
        return False
    return any(rx.match(s) for rx in HEADING_RES)


def mark_headings(raw: str) -> str:
    """Kapitelueberschriften im Rohtext freistellen (Leerzeilen davor/danach),
    damit sie spaeter als eigener Absatz erkannt werden."""
    out = []
    for line in raw.split("\n"):
        if is_heading(line):
            out += ["", line.strip(), ""]
        else:
            out.append(line)
    return "\n".join(out)


_LIGATURES = {"ſ": "s", "ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st",
              "\u00ad": ""}


def clean_text(text: str) -> str:
    for old, new in _LIGATURES.items():  # langes s und Ligaturen (typisch bei Fraktur-OCR)
        text = text.replace(old, new)
    text = text.replace("\f", "\n\n")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # Silbentrennung am Zeilenende
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)  # Absaetze behalten
    text = re.sub(r"(?<!\n)\n(?!\n)", " ", text)  # einzelne Umbrueche -> Leerzeichen
    # Alleinstehende Seitenzahlen entfernen
    text = re.sub(r"(?m)^\s*\d{1,4}\s*$", "", text)
    return text.strip()


def hard_split(text: str, limit: int):
    """Zu lange Stuecke an Leerzeichen teilen (nie mitten im Wort)."""
    while len(text) > limit:
        cut = text.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        yield text[:cut].strip()
        text = text[cut:].strip()
    if text:
        yield text


def make_chapter_chunks(text: str, detect: bool = False):
    """Text in Sprachabschnitte teilen. Rueckgabe: Liste (Text, Kapiteltitel oder None);
    ein Titel steht nur beim ersten Abschnitt eines Kapitels."""
    result = []
    chunk = ""
    title = None

    def flush():
        nonlocal chunk, title
        if chunk.strip():
            result.append((chunk, title))
        chunk, title = "", None

    for para in text.split("\n\n"):
        para = para.strip()
        if not para:
            continue
        marked = para.startswith(HEAD_MARK)
        if marked:
            para = para.lstrip(HEAD_MARK).strip()
            if not para:
                continue
        if detect and (marked or is_heading(para)):
            flush()
            title = para
        # lange Absaetze an Satzenden teilen, uebrig gebliebene Riesensaetze hart
        parts = re.split(r"(?<=[.!?])\s+", para) if len(para) > MAX_CHUNK else [para]
        pieces = []
        for part in parts:
            pieces.extend(hard_split(part, MAX_CHUNK))
        for part in pieces:
            if len(chunk) + len(part) + 2 > MAX_CHUNK and chunk:
                flush()
            chunk += part + "\n\n"
    flush()
    return result


def make_chunks(text: str):
    return [c for c, _ in make_chapter_chunks(text, False)]


# ------------------------------------------------------------- Sprachausgabe
# ------------------------------------------------- Weitere Sprachausgabe-Engines
# Eine Stimme ist entweder eine Piper-Stimme ("de_DE-thorsten-high") oder hat ein Praefix:
#   edge:de-DE-KatjaNeural      Microsoft Edge (online, kostenlos)
#   azure:de-DE-KatjaNeural     Microsoft Azure Speech (online, Schluessel noetig)
#   gtts:de                     Google Translate TTS (online)
#   coqui:tts_models/de/thorsten/vits   Coqui (offline, schwer)
#   hf:facebook/mms-tts-deu             Hugging Face (offline, schwer)
#   pocket:german/jane                  Kyutai Pocket TTS (offline, CPU; Sprachmodell/Stimme)
# Die Umgebung dafuer richtet das Installationsskript unter /opt/tts ein (TTS_ROOT).
ENGINES = {
    "piper": ("Piper", False), "edge": ("Edge", True), "azure": ("Azure", True),
    "gtts": ("Google", True), "coqui": ("Coqui", False), "hf": ("Hugging Face", False),
    "pocket": ("Pocket TTS", False),
}
DEFAULT_EDGE = ["de-DE-KatjaNeural", "de-DE-ConradNeural", "de-DE-AmalaNeural", "de-DE-KillianNeural",
                "de-AT-IngridNeural", "de-AT-JonasNeural", "de-CH-LeniNeural", "de-CH-JanNeural",
                "en-US-JennyNeural", "en-US-GuyNeural", "en-GB-SoniaNeural"]

# Stimmen der Kyutai-Demoseite (kyutai.org/tts). Die Stimme ist eine Klangvorlage: das gewaehlte
# Sprachmodell (z. B. "german") spricht den Text, die Stimme gibt nur den Klang vor. Wie gut eine
# Stimme in einer Sprache klingt, ist Hoersache. Lizenz je Stimme: siehe THIRD_PARTY.md.
POCKET_VOICES = ["jane", "alba", "bill_boerst", "caro_davy", "peter_yearsley", "stuart_bell", "anna",
                 "azelma", "charles", "eponine", "eve", "fantine", "george", "mary", "michael", "paul",
                 "vera", "jean", "daan", "estelle", "giovanni", "juergen", "lola", "rafael"]
POCKET_NONCOMMERCIAL = {"jean"}   # EARS-Datensatz, CC BY-NC: nur nicht-kommerziell
POCKET_DEFAULT_LANGS = ["german"]


def tts_root() -> Path:
    return Path(os.environ.get("TTS_ROOT", "/opt/tts"))


def pocket_ready(root: Path = None) -> bool:
    """Pocket TTS ist nur nutzbar, wenn seine Umgebung wirklich vollstaendig ist (torch und pocket_tts
    installiert) - eine halb fertige Installation darf keine Stimmen anbieten."""
    root = root or tts_root()
    if not (root / "venv-pocket" / "bin" / "python").exists():
        return False
    return any((d / "torch").is_dir() and (d / "pocket_tts").is_dir()
               for d in (root / "venv-pocket" / "lib").glob("python3*/site-packages"))


# ---------------------------------------------------------------------------
#  Zahlen, Jahreszahlen, Daten, Uhrzeiten, Euro, Prozent -> ausgeschriebene deutsche Woerter
#  (fuer Stimmen, die Ziffern nicht selbst lesen koennen, z. B. Pocket TTS)
# ---------------------------------------------------------------------------
_DE_ONES = ["null", "eins", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun", "zehn", "elf",
            "zwölf", "dreizehn", "vierzehn", "fünfzehn", "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
_DE_TENS = {2: "zwanzig", 3: "dreißig", 4: "vierzig", 5: "fünfzig", 6: "sechzig", 7: "siebzig", 8: "achtzig",
            9: "neunzig"}
_DE_MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
              "November", "Dezember"]
_DE_UNITS = {"km": "Kilometer", "kg": "Kilogramm", "cm": "Zentimeter", "mm": "Millimeter"}


def _de_below_100(n: int, compound: bool = False) -> str:
    """0-99; compound=True: "ein" statt "eins" (einhundert, einundzwanzig)."""
    if n < 20:
        return "ein" if (n == 1 and compound) else _DE_ONES[n]
    t, o = divmod(n, 10)
    if o == 0:
        return _DE_TENS[t]
    return ("ein" if o == 1 else _DE_ONES[o]) + "und" + _DE_TENS[t]


def _de_below_1000(n: int, compound: bool = False) -> str:
    h, r = divmod(n, 100)
    out = (("ein" if h == 1 else _DE_ONES[h]) + "hundert") if h else ""
    return out + (_de_below_100(r, compound) if r else "")


def number_to_german(n: int) -> str:
    """Ganze Zahl als deutsches Wort ("1989" -> "eintausendneunhundertneunundachtzig")."""
    if n == 0:
        return "null"
    if n < 0:
        return "minus " + number_to_german(-n)
    if n >= 10 ** 12:
        return " ".join(_DE_ONES[int(c)] for c in str(n))      # zu gross: Ziffer fuer Ziffer
    parts = []
    mrd, mio, rest = n // 10 ** 9, (n // 10 ** 6) % 1000, n % 10 ** 6
    if mrd:
        parts.append("eine Milliarde" if mrd == 1 else _de_below_1000(mrd, True) + " Milliarden")
    if mio:
        parts.append("eine Million" if mio == 1 else _de_below_1000(mio, True) + " Millionen")
    th, low = divmod(rest, 1000)
    word = ""
    if th:
        word += ("ein" if th == 1 else _de_below_1000(th, True)) + "tausend"
    if low:
        word += _de_below_1000(low)
    if word:
        parts.append(word)
    return " ".join(parts)


def year_to_german(y: int) -> str:
    """Jahreszahl wie gesprochen: 1989 -> neunzehnhundertneunundachtzig, 2024 -> zweitausendvierundzwanzig."""
    if 1100 <= y <= 1999:
        h, r = divmod(y, 100)
        return _de_below_100(h) + "hundert" + (_de_below_100(r, True) if r else "")
    return number_to_german(y)


def _de_ordinal(n: int, dative: bool) -> str:
    irregular = {1: "erst", 2: "zweit", 3: "dritt", 7: "siebt", 8: "acht"}
    stem = irregular.get(n) or (number_to_german(n) + ("t" if n < 20 else "st"))
    return stem + ("en" if dative else "e")


_DATIVE_BEFORE = re.compile(r"(?:\b(?:am|vom|zum|im|bis|ab|seit|dem|den|vor|nach|zur|beim|um)\s+)$", re.I)
# Vierstellige Zahlen von 1100 bis 1999 werden im Zweifel als Jahr gelesen (neunzehnhundert...), ausser sie
# stehen erkennbar fuer eine Menge: "etwa 1500 Menschen", "1500 Euro", "1200 Seiten".
_NOT_YEAR_BEFORE = re.compile(r"(?:\b(?:etwa|rund|circa|ca|über|knapp|fast|insgesamt|genau|nur|mehr als|weniger als"
                              r"|bis zu|zirka|gut|ungefähr|beinahe)\.?\s+)$", re.I)
_NOT_YEAR_AFTER = re.compile(r"\s?(?:Euro|€|%|Prozent|Dollar|\$|Franken|Pfund|Mark|kg|km|m\b|cm|mm|Meter|Kilo|Gramm|"
                             r"Tonnen|Liter|Hektar|Watt|Volt|Seiten|Stück|Zeichen|Wörter|Worte|Personen|Menschen|"
                             r"Fälle|Einwohner|Mitarbeiter|Teilnehmer|Besucher|Zuschauer|Soldaten|Opfer|Schritte|"
                             r"Tage|Stunden|Minuten|Sekunden|Jahre|Jahren|Mal\b|mal\b)", re.I)


def normalize_de(text: str) -> str:
    """Ziffern in gesprochene deutsche Woerter umwandeln. Reine Textumformung, keine Netzverbindung.
    Bewusst vorsichtig: Was nicht sicher erkannt wird, bleibt unveraendert."""
    # 1) Datum 15.03.2024
    def _date(m):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1 <= d <= 31 and 1 <= mo <= 12):
            return m.group(0)
        dative = bool(_DATIVE_BEFORE.search(m.string[max(0, m.start() - 12):m.start()]))
        return f"{_de_ordinal(d, dative)} {_DE_MONTHS[mo - 1]} {year_to_german(y)}"
    text = re.sub(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d{4})(?!\d)", _date, text)
    # 2) Uhrzeit 14:30
    def _time(m):
        h, mi = int(m.group(1)), int(m.group(2))
        if h > 24 or mi > 59:
            return m.group(0)
        return f"{number_to_german(h)} Uhr" + (f" {number_to_german(mi)}" if mi else "")
    text = re.sub(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])(?:\s?Uhr)?", _time, text)
    # 3) Tausenderpunkte: 1.234.567 -> 1234567
    text = re.sub(r"(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d])", lambda m: m.group(0).replace(".", ""), text)
    # 4) Euro, Prozent, Einheiten, Dezimalzahlen
    def _euro(m):
        eur = int(m.group(1))
        cents = m.group(2)
        out = number_to_german(eur) + " Euro"
        if cents and int(cents):
            out += " " + number_to_german(int(cents.ljust(2, "0")[:2]))
        return out
    text = re.sub(r"(?<![\w.,])(\d+)(?:,(\d{1,2}))?\s?(?:€|EUR\b)", _euro, text)
    text = re.sub(r"(?<![\w.,])(\d+)(?:,(\d+))?\s?(?:%|Prozent\b)",
                  lambda m: _dec(m) + " Prozent", text)
    text = re.sub(r"(?<![\w.,])(\d+)(?:,(\d+))?\s?(km|kg|cm|mm)\b",
                  lambda m: _dec(m) + " " + _DE_UNITS[m.group(3)], text)
    text = re.sub(r"(?<![\w.,])(\d+)(?:,(\d+))?\s?°\s?C\b", lambda m: _dec(m) + " Grad Celsius", text)
    text = re.sub(r"(?<![\w.,])(\d+),(\d+)(?![\w])", lambda m: _dec(m), text)
    # 5) uebrige ganze Zahlen (Jahreszahlen nur im Jahreskontext)
    def _int(m):
        n = int(m.group(0))
        if 1100 <= n <= 1999 and not _NOT_YEAR_BEFORE.search(m.string[max(0, m.start() - 16):m.start()]) \
                and not _NOT_YEAR_AFTER.match(m.string[m.end():m.end() + 16]):
            return year_to_german(n)
        return number_to_german(n)
    text = re.sub(r"(?<![\w.,])\d+(?![\wäöüÄÖÜß])", _int, text)
    return text


def _dec(m) -> str:
    """Treffer (ganzer Teil, Nachkommastellen) -> "drei Komma eins vier"."""
    out = number_to_german(int(m.group(1)))
    if m.group(2):
        out += " Komma " + " ".join(_DE_ONES[int(c)] for c in m.group(2))
    return out


# ---------------------------------------------------------------------------
#  Aussprache-Woerterbuch: "Schreibweise = so sprechen" (ersetzt Text vor der Sprachausgabe, fuer alle Stimmen)
# ---------------------------------------------------------------------------
# Eingebaute Abkuerzungen, nur fuer deutsche Stimmen; Eintraege des Benutzers haben Vorrang
GERMAN_ABBREVIATIONS = {
    "z. B.": "zum Beispiel", "z.B.": "zum Beispiel", "d. h.": "das heißt", "d.h.": "das heißt",
    "u. a.": "unter anderem", "u.a.": "unter anderem", "usw.": "und so weiter.", "etc.": "et cetera.",
    "bzw.": "beziehungsweise", "ca.": "circa", "evtl.": "eventuell", "ggf.": "gegebenenfalls",
    "inkl.": "inklusive", "vgl.": "vergleiche", "Nr.": "Nummer", "Dr.": "Doktor", "Prof.": "Professor",
    "Hrsg.": "Herausgeber", "Jh.": "Jahrhundert", "Mio.": "Millionen", "Mrd.": "Milliarden",
}
_WORD = r"\wäöüÄÖÜß"


_LANG_TOKENS = {
    "de": "de", "deu": "de", "ger": "de", "german": "de", "en": "en", "eng": "en", "english": "en",
    "fr": "fr", "fra": "fr", "fre": "fr", "french": "fr", "es": "es", "spa": "es", "spanish": "es",
    "ru": "ru", "rus": "ru", "russian": "ru", "ar": "ar", "ara": "ar", "arabic": "ar",
    "zh": "zh", "cmn": "zh", "chinese": "zh", "pt": "pt", "por": "pt", "portuguese": "pt",
    "it": "it", "ita": "it", "italian": "it", "nl": "nl", "nld": "nl", "dutch": "nl",
}
LEXIKA_DIR = Path(__file__).resolve().parent / "lexika"     # mitgelieferte Standardbibliotheken: <sprache>.txt


def voice_language(voice_id: str) -> str:
    """Sprachcode der Stimme (de, en, fr, es, ru, ar, zh, pt, it, nl) nach ihrem Namen geraten, sonst ''."""
    if not voice_id:
        return ""
    for tok in re.split(r"[/:_.\-\s]+", split_voice(voice_id)[1].lower()):
        if tok in _LANG_TOKENS:
            return _LANG_TOKENS[tok]
    return ""


def voice_is_german(voice_id: str) -> bool:
    return voice_language(voice_id) == "de"


_LIB_CACHE = {}


def default_library(lang: str) -> list:
    """Mitgelieferte Standardbibliothek fuer eine Sprache (lexika/<sprache>.txt); leer, wenn es keine gibt."""
    if lang not in _LIB_CACHE:
        try:
            _LIB_CACHE[lang] = parse_lexicon((LEXIKA_DIR / f"{lang}.txt").read_text(encoding="utf-8")) if lang else []
        except OSError:
            _LIB_CACHE[lang] = []
    return _LIB_CACHE[lang]


def parse_lexicon(text: str) -> list:
    """Zeilen 'Schreibweise = Aussprache'; Zeilen mit # sind Kommentare; leere Aussprache = Text entfernen."""
    out = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        left, _, right = line.partition("=")
        left, right = left.strip(), right.strip()
        if left:
            out.append((left, right))
    return out


def lexicon_replacer(entries):
    """Liefert eine Funktion text -> text. Ganze Woerter, Gross-/Kleinschreibung wird beachtet, laengste zuerst."""
    table = dict(entries)
    if not table:
        return lambda text: text
    keys = sorted(table, key=len, reverse=True)
    rx = re.compile(r"(?<![" + _WORD + r"])(?:" + "|".join(re.escape(k) for k in keys) + r")(?![" + _WORD + r"])")
    return lambda text: rx.sub(lambda m: table[m.group(0)], text)


# ---------------------------------------------------------------------------
#  "Nicht vorlesen": wiederkehrende Texte (Stempel, Kopf- und Fusszeilen ...) vor der Verarbeitung entfernen
# ---------------------------------------------------------------------------
SKIP_MAX_ENTRIES = 500
SKIP_MAX_LEN = 200


def parse_skiplist(text: str) -> list:
    """Ein Eintrag je Zeile; Zeilen mit # am Anfang sind Kommentare. Zu kurze Eintraege (unter 3 echten Zeichen)
    werden ignoriert, damit nicht aus Versehen halbe Woerter oder der ganze Text verschwinden."""
    out = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"\s+", " ", line)[:SKIP_MAX_LEN]
        if len(re.sub(r"[*#\s]", "", line)) >= 3:
            out.append(line)
        if len(out) >= SKIP_MAX_ENTRIES:
            break
    return out


def _skip_regex(entry: str):
    """Text -> Muster. Leerzeichen = beliebiger Zwischenraum (auch Zeilenumbruch), # = Ziffern, * = beliebiger Text
    innerhalb der Zeile, Gross-/Kleinschreibung egal, ganze Woerter."""
    pat = "".join(r"\s+" if ch == " " else r"[^\n]*?" if ch == "*" else r"\d+" if ch == "#" else re.escape(ch)
                  for ch in entry)
    if entry.endswith("*"):
        pat = pat[:-len(r"[^\n]*?")] + r"[^\n]*"       # ein * am Ende nimmt den Rest der Zeile mit
    if entry[0].isalnum() or entry[0] == "#":
        pat = r"(?<!\w)" + pat
    if entry[-1].isalnum() or entry[-1] == "#":
        pat += r"(?!\w)"
    return re.compile(pat, re.I)


def strip_unwanted(text: str, entries) -> str:
    """Entfernt alle Fundstellen der Eintraege aus dem Text (der Rest bleibt unveraendert)."""
    entries = list(entries or [])
    if not entries:
        return text
    for e in entries:
        text = _skip_regex(e).sub(" ", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return re.sub(r"[ \t]*\n[ \t]*", "\n", text)


# Herkunft und Lizenz der Pocket-Stimmen (Angaben teils aus Drittquellen, ohne Gewaehr - siehe THIRD_PARTY.md)
_POCKET_LICENSES = {
    **{v: ("VCTK", "CC BY 4.0, Namensnennung erforderlich") for v in (
        "jane", "anna", "azelma", "charles", "eponine", "eve", "fantine", "george", "mary", "michael", "paul", "vera")},
    **{v: ("voice-zero", "CC0") for v in ("bill_boerst", "caro_davy", "peter_yearsley", "stuart_bell")},
    "jean": ("EARS", "CC BY-NC 4.0, NUR nicht-kommerzielle Nutzung"),
    **{v: ("Common Voice/Unmute", "CC0") for v in ("estelle", "giovanni", "lola", "rafael")},
}
_PRIVATE_NOTICE = ("Nur fuer den privaten Gebrauch gedacht: Rechte am Buchtext und Lizenz der Stimme "
                   "vor einer Veroeffentlichung oder gewerblichen Nutzung pruefen.")


def voice_credit(voice_id: str) -> str:
    """Kurzer Text fuer die Metadaten (Kommentar): wer spricht, Herkunft/Lizenz der Stimme, Nutzungshinweis."""
    if not voice_id:
        return _PRIVATE_NOTICE
    backend, rest = split_voice(voice_id)
    if backend == "pocket":
        voice = rest.partition("/")[2]
        src = _POCKET_LICENSES.get(voice)
        name = voice.replace("_", " ").title()
        lic = f"Quelle {src[0]}, {src[1]}" if src else "Lizenz dieser Stimme nicht geklaert"
        return f"Stimme {name} (Pocket TTS von Kyutai; {lic}). " + _PRIVATE_NOTICE
    return _PRIVATE_NOTICE


def split_voice(voice_id: str):
    """"edge:de-DE-KatjaNeural" -> ("edge", "de-DE-KatjaNeural"); Piper -> ("piper", id)."""
    head, sep, rest = voice_id.partition(":")
    return (head, rest) if sep and head in ENGINES else ("piper", voice_id)


def engine_name(voice_id: str) -> str:
    return ENGINES[split_voice(voice_id)[0]][0]


def is_online(voice_id: str) -> bool:
    return ENGINES[split_voice(voice_id)[0]][1]


def read_conf_array(name: str, root: Path | None = None) -> list:
    """Liest eine Bash-Liste NAME=( ... ) aus /opt/tts/config/voices.conf."""
    try:
        text = ((root or tts_root()) / "config" / "voices.conf").read_text(encoding="utf-8")
    except OSError:
        return []
    m = re.search(rf"^{name}=\(([^)]*)\)", text, re.M | re.S)
    if not m:
        return []
    body = re.sub(r"#[^\n]*", "", m.group(1))
    return [t.strip("\"'") for t in body.split() if t.strip("\"'")]


def azure_credentials():
    """(Schluessel, Region) oder None. Quellen: Umgebung, ~/.config/tts/azure.env, <TTS_ROOT>/config/azure.env."""
    vals = {k: os.environ.get(k, "") for k in ("AZURE_SPEECH_KEY", "AZURE_SPEECH_REGION")}
    for f in (Path.home() / ".config/tts/azure.env", tts_root() / "config/azure.env"):
        try:
            for line in f.read_text(encoding="utf-8").splitlines():
                k, sep, v = line.strip().partition("=")
                if sep and k in vals and not vals[k]:
                    vals[k] = v.strip().strip("\"'")
        except OSError:
            continue
    return (vals["AZURE_SPEECH_KEY"], vals["AZURE_SPEECH_REGION"]) if all(vals.values()) else None


def _edge_voice_names() -> list:
    root = tts_root()
    try:
        data = json.loads((root / "cache" / "edge-voices.json").read_text(encoding="utf-8"))
        names = [d["ShortName"] for d in data if isinstance(d, dict) and d.get("ShortName")]
        if names:
            return names
    except (OSError, ValueError):
        pass
    return list(dict.fromkeys(read_conf_array("EDGE_VOICES", root) + DEFAULT_EDGE))


def backend_voices() -> dict:
    """Nutzbare Stimmen der Nicht-Piper-Engines: {Stimmen-ID: Anzeigename}.
    Nur Engines, die auf diesem Rechner eingerichtet sind."""
    root, out = tts_root(), {}
    venv, mlvenv = root / "venv", root / "venv-ml"
    if (venv / "bin" / "edge-tts").exists():
        for n in _edge_voice_names():
            out["edge:" + n] = n
    if azure_credentials():
        for n in dict.fromkeys(read_conf_array("AZURE_VOICES", root) + _edge_voice_names()):
            out["azure:" + n] = n
    if (venv / "bin" / "python").exists():
        for n in read_conf_array("GTTS_LANGS", root) or ["de", "en"]:
            out["gtts:" + n] = n
    if pocket_ready(root):
        for lang in read_conf_array("POCKET_LANGS", root) or POCKET_DEFAULT_LANGS:
            for v in POCKET_VOICES:
                out[f"pocket:{lang}/{v}"] = f"{v.replace('_', ' ').title()} ({lang})"
    if (mlvenv / "bin" / "python").exists():
        for n in read_conf_array("COQUI_MODELS", root):
            out["coqui:" + n] = n
        for n in read_conf_array("HF_MODELS", root):
            out["hf:" + n] = n
    return out


def _to_wav(src: Path, wav: Path):
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-ac", "1", str(wav)],
                       capture_output=True, text=True)
    if r.returncode or not wav.exists() or wav.stat().st_size < 100:
        raise RuntimeError("Audio konnte nicht umgewandelt werden: " + (r.stderr or "").strip()[-200:])


# Wartezeiten (Sekunden) zwischen Wiederholungen bei Online-Stimmen: Drosselung und Aussetzer
# der Dienste sind meist voruebergehend, deshalb nicht gleich aufgeben.
ONLINE_WAITS = (5, 15, 45, 90)
# Netzwerkaussetzer (DNS, WLAN, Router) dauern oft laenger: insgesamt gut 7 Minuten Geduld
NET_WAITS = (10, 30, 60, 120, 240)
_NET_MARKERS = ("name or service not known", "temporary failure in name resolution", "network is unreachable",
                "no route to host", "connection refused", "connection reset", "timed out", "timeout",
                "getaddrinfo", "cannot connect", "connect call failed", "dns", "nodename nor servname")


def is_network_error(msg: str) -> bool:
    m = (msg or "").lower()
    return any(x in m for x in _NET_MARKERS)


def explain_online_error(backend: str, msg: str):
    """Technische Fehlermeldung eines Online-Dienstes -> (verstaendliche Erklaerung, dauerhaft?).
    dauerhaft=True: Wiederholen hilft nicht (falscher Schluessel, abgelehnter Text usw.)."""
    m = (msg or "").lower()
    name = ENGINES[backend][0]
    if any(x in m for x in ("429", "too many requests", "quota", "throttl", "rate limit")):
        extra = (" Im Gratis-Tarif (F0) von Azure sind nur 500.000 Zeichen pro Monat frei; ist das Kontingent "
                 "aufgebraucht, geht es erst im naechsten Monat oder mit bezahltem Tarif weiter."
                 if backend == "azure" else "")
        return (f"{name} nimmt gerade keine weiteren Anfragen an (Fehler 429: Anfragelimit oder Kontingent "
                f"erreicht).{extra} Meist hilft es, eine Weile zu warten und den Auftrag dann fortzusetzen."), False
    if backend == "azure" and any(x in m for x in ("401", "unauthorized", "subscription key", "access denied")):
        return ("Azure lehnt den Schluessel ab (Fehler 401). Schluessel und Region in ~/.config/tts/azure.env "
                "pruefen: Die Region muss die des Speech-Dienstes sein, z. B. germanywestcentral."), True
    if backend == "azure" and "403" in m:
        return ("Azure verweigert den Zugriff (Fehler 403): Schluessel, Region oder Tarif pruefen "
                "(Kontingent evtl. aufgebraucht oder Dienst gesperrt)."), True
    if backend == "azure" and ("400" in m or "bad request" in m):
        return ("Azure lehnt den Text oder die Stimme ab (Fehler 400). Stimmenname richtig? "
                "Enthaelt der Abschnitt ungewoehnliche Zeichen?"), True
    if backend == "edge" and any(x in m for x in ("403", "invalid response status", "401")):
        return ("Microsoft hat die Verbindung abgelehnt (Fehler 403). Haeufige Ursachen: (1) zu viele Anfragen in "
                "kurzer Zeit, dann hilft Warten; (2) falsche Uhrzeit auf dem Geraet, bitte mit `timedatectl` "
                "pruefen; (3) eine veraltete edge-tts-Version, aktualisieren mit "
                "`sudo /opt/tts/venv/bin/pip install -U edge-tts`."), False
    if is_network_error(m):
        dns = ("name or service not known" in m or "name resolution" in m or "dns" in m or "getaddrinfo" in m)
        host = {"edge": "speech.platform.bing.com", "gtts": "translate.google.com"}.get(backend, "dem Dienst")
        return (f"Keine stabile Verbindung zu {name}"
                + (f": Der Name {host} liess sich nicht aufloesen (DNS-Problem)." if dns else ".")
                + " Das liegt am Netzwerk des Geraets (WLAN-Aussetzer, Router/DNS), nicht am Buch oder an der Stimme. "
                  "Pruefen: `ping -c3 1.1.1.1` (Internet) und `getent hosts speech.platform.bing.com` (Namensaufloesung). "
                  "Kurze Aussetzer korrigiert das Programm durch Wiederholen selbst; sonst spaeter fortsetzen."), False
    return "", False


def _retry(fn, backend="", waits=ONLINE_WAITS, net_waits=NET_WAITS):
    """fn() bei Fehlern wiederholen (mit wachsender Wartezeit); dauerhafte Fehler sofort melden.
    Netzwerkaussetzer bekommen mehr Geduld als andere Fehler. Die Meldung wird um eine
    verstaendliche Erklaerung ergaenzt."""
    used = {"net": 0, "other": 0}
    while True:
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            net = is_network_error(str(e))
            seq = net_waits if net else waits
            key = "net" if net else "other"
            hint, permanent = explain_online_error(backend, str(e)) if backend in ENGINES else ("", False)
            if permanent or used[key] >= len(seq):
                if hint:
                    raise RuntimeError(f"{hint} (Technische Meldung: ...{str(e).strip()[-200:]})") from e
                raise
            time.sleep(seq[used[key]])
            used[key] += 1


class _CliEngine:
    """Online-Engines ueber die Python-Umgebung unter TTS_ROOT (Text -> Datei -> WAV)."""

    def __init__(self, backend: str, voice: str):
        self.backend, self.voice = backend, voice
        self.venv = tts_root() / "venv"
        if backend == "edge" and not (self.venv / "bin" / "edge-tts").exists():
            raise RuntimeError("edge-tts ist nicht installiert (Installationsskript erneut ausfuehren).")
        if backend == "gtts" and not (self.venv / "bin" / "python").exists():
            raise RuntimeError("gTTS ist nicht installiert (Installationsskript erneut ausfuehren).")
        if backend == "azure" and not azure_credentials():
            raise RuntimeError("Azure-Schluessel fehlt: AZURE_SPEECH_KEY und AZURE_SPEECH_REGION "
                               "in ~/.config/tts/azure.env eintragen.")

    def speak(self, text: str, wav: Path):
        mp3 = wav.with_suffix(".dl.mp3")
        txt = wav.with_suffix(".txt")
        txt.write_text(text, encoding="utf-8")
        try:
            _retry(lambda: self._fetch(txt, mp3, text), self.backend)
            _to_wav(mp3, wav)
        finally:
            txt.unlink(missing_ok=True)
            mp3.unlink(missing_ok=True)

    def _fetch(self, txt: Path, out: Path, text: str):
        out.unlink(missing_ok=True)
        if self.backend == "edge":
            cmd = [str(self.venv / "bin" / "edge-tts"), "--voice", self.voice,
                   "--file", str(txt), "--write-media", str(out)]
        elif self.backend == "gtts":
            code = ("import sys\nfrom gtts import gTTS\nlang, f, out = sys.argv[1:4]\ntld = 'com'\n"
                    "if '-' in lang:\n    lang, region = lang.split('-', 1)\n"
                    "    tld = {'US': 'com', 'GB': 'co.uk', 'AU': 'com.au', 'CA': 'ca', 'IN': 'co.in'}"
                    ".get(region.upper(), 'com')\n"
                    "gTTS(text=open(f, encoding='utf-8').read(), lang=lang.lower(), tld=tld).save(out)\n")
            cmd = [str(self.venv / "bin" / "python"), "-c", code, self.voice, str(txt), str(out)]
        else:
            return self._azure(text, out)
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if r.returncode or not out.exists() or out.stat().st_size == 0:
            raise RuntimeError(f"{ENGINES[self.backend][0]} fehlgeschlagen (Internet? Stimme richtig?): "
                               + (r.stderr or r.stdout).strip()[-200:])

    def _azure(self, text: str, out: Path):
        import urllib.error
        import urllib.request
        from xml.sax.saxutils import escape
        key, region = azure_credentials()
        locale = "-".join(self.voice.split("-")[:2])
        ssml = (f'<speak version="1.0" xml:lang="{locale}"><voice name="{self.voice}">'
                f"{escape(text)}</voice></speak>")
        req = urllib.request.Request(
            f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1",
            data=ssml.encode("utf-8"), method="POST",
            headers={"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/ssml+xml",
                     "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm", "User-Agent": "doc2audio"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out.write_bytes(r.read())
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace").strip()[:200]
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"HTTP Error {e.code}: {e.reason} {body}".strip()) from e

    def close(self):
        pass


# Hilfsprogramm fuer Coqui / Hugging Face: laedt das Modell einmal und spricht dann viele Abschnitte.
# Protokoll: je Zeile JSON {"text", "out"} auf stdin, Antwort "OK" oder "ERR ..." auf stdout.
_ML_WORKER = r'''
import sys, json
real_out = sys.stdout
sys.stdout = sys.stderr          # Bibliotheken duerfen nicht in den Protokollkanal schreiben
backend, name = sys.argv[1], sys.argv[2]
if backend == "coqui":
    from TTS.api import TTS
    tts = TTS(model_name=name)
    def speak(text, out):
        tts.tts_to_file(text=text, file_path=out)
else:
    import torch
    import scipy.io.wavfile as wavfile
    from transformers import VitsModel, AutoTokenizer
    model = VitsModel.from_pretrained(name)
    tok = AutoTokenizer.from_pretrained(name)
    def speak(text, out):
        with torch.no_grad():
            audio = model(**tok(text, return_tensors="pt")).waveform
        wavfile.write(out, model.config.sampling_rate, audio.squeeze().numpy())
real_out.write("READY\n"); real_out.flush()
for line in sys.stdin:
    try:
        req = json.loads(line)
        speak(req["text"], req["out"])
        real_out.write("OK\n")
    except Exception as e:
        real_out.write("ERR " + str(e).replace("\n", " ")[:300] + "\n")
    real_out.flush()
'''


def _hf_cache_miss(t: str) -> bool:
    """Meldet das Hugging-Face-Paket, dass etwas nicht im lokalen Speicher liegt (und nicht geladen werden darf)?"""
    low = t.lower()
    return ("local cache" in low or "localentrynotfound" in low or "hf_hub_offline" in low
            or "outgoing traffic has been disabled" in low or "offline mode" in low)


def _worker_death_message(returncode, tail: str) -> str:
    """Erklaert, warum der Sprachmodell-Prozess endete - nicht jeder Abbruch ist Speichermangel."""
    t = (tail or "").strip()
    if "ModuleNotFoundError" in t or "No module named" in t:
        m = re.search(r"No module named '([^']+)'", t)
        return ("Im Sprachmodell-Prozess fehlt ein Python-Modul" + (f" ({m.group(1)})" if m else "")
                + ". Die Umgebung ist unvollstaendig: das Installationsskript mit der passenden Option "
                  "(z. B. --with-pocket) erneut ausfuehren. Technische Meldung: " + t)
    if _hf_cache_miss(t):
        return ("Die Stimme oder das Sprachmodell ist nicht im lokalen Speicher, und Nachladen aus dem Internet ist hier "
                "nicht möglich. Das Installationsskript mit --with-pocket erneut ausführen (lädt alle Stimmen vorab). "
                "Technische Meldung: " + t)
    if "PermissionError" in t or "Permission denied" in t:
        m = re.search(r"Permission denied: '([^']+)'", t)
        d = re.sub(r"(/voices/pocket)(/.*)?$", r"\1", m.group(1)) if m else "/opt/tts/voices/pocket"
        return (f"Keine Schreibrechte im Stimmen-Ordner {d}: der Dienstbenutzer darf dort nicht schreiben. "
                f"Reparatur: sudo chown -R {getpass.getuser()}: {d}   (oder das Installationsskript erneut ausführen). "
                "Technische Meldung: " + t)
    if returncode in (-9, 137) or not t:
        return "Das Sprachmodell wurde unerwartet beendet (zu wenig Arbeitsspeicher?): " + t
    return "Das Sprachmodell wurde unerwartet beendet: " + t


class _MlEngine:
    def __init__(self, backend: str, model: str):
        import select  # noqa: F401  (nur unter Linux/macOS noetig)
        root = tts_root()
        py = root / "venv-ml" / "bin" / "python"
        if not py.exists():
            raise RuntimeError("Die schwere Umgebung (Coqui/Hugging Face) ist nicht installiert: "
                               "Installationsskript mit --with-coqui oder --with-hf ausfuehren.")
        env = {**os.environ, "TTS_HOME": str(root / "voices" / "coqui"), "HF_HOME": str(root / "voices" / "hf"),
               "COQUI_TOS_AGREED": "1", "PYTHONUNBUFFERED": "1"}
        self.errlog = tempfile.TemporaryFile()
        self.p = subprocess.Popen([str(py), "-c", _ML_WORKER, backend, model], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=self.errlog, text=True, env=env)
        first = self._readline(1800)  # Modell laden darf dauern
        if first != "READY":
            raise RuntimeError(f"Das Modell {model} konnte nicht geladen werden: {self._tail()}")

    def _tail(self) -> str:
        try:
            self.errlog.seek(0)
            return self.errlog.read().decode(errors="replace").strip()[-300:]
        except Exception:  # noqa: BLE001
            return ""

    def _readline(self, timeout: int) -> str:
        import select
        r, _, _ = select.select([self.p.stdout], [], [], timeout)
        line = self.p.stdout.readline().strip() if r else ""
        if not line and r:   # Ende des Datenstroms: der Prozess beendet sich gerade, kurz abwarten
            try:
                self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        if not line and self.p.poll() is not None:
            raise RuntimeError(_worker_death_message(self.p.returncode, self._tail()))
        if not line:
            raise RuntimeError("Zeitueberschreitung beim Sprechen.")
        return line

    def speak(self, text: str, wav: Path, extra: dict = None):
        raw = wav.with_suffix(".raw.wav")
        self.p.stdin.write(json.dumps({"text": text, "out": str(raw), **(extra or {})}) + "\n")
        self.p.stdin.flush()
        ans = self._readline(900)
        if ans != "OK":
            raise RuntimeError(f"Sprachausgabe fehlgeschlagen: {ans[4:]}")
        try:
            _to_wav(raw, wav)
        finally:
            raw.unlink(missing_ok=True)

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:  # noqa: BLE001
            self.p.kill()
        self.errlog.close()

# Hilfsprogramm fuer Pocket TTS (eigene Umgebung venv-pocket): laedt das Sprachmodell und die Stimme
# einmal und spricht dann viele Abschnitte. Gleiches Protokoll wie _ML_WORKER.
_POCKET_WORKER = r"""
import os, sys, json, wave
real_out = sys.stdout
sys.stdout = sys.stderr          # Bibliotheken duerfen nicht in den Protokollkanal schreiben
lang, voice = sys.argv[1], sys.argv[2]
threads = 0
try:
    import torch
    n = int(os.environ.get("POCKET_THREADS", "0") or 0)
    if n > 0:
        torch.set_num_threads(n)           # Rechenkerne begrenzen (Standard: so viele wie Kerne da sind)
    threads = torch.get_num_threads()
except Exception:
    pass
import numpy as np
from pocket_tts import TTSModel
model = TTSModel.load_model(language=lang)
state = model.get_state_for_audio_prompt(voice)
base_temp = getattr(model, "temp", None)
def speak(text, out, tf=1.0):
    if base_temp is not None:
        model.temp = base_temp * tf       # niedrigere Temperatur = ruhigeres, weniger zufaelliges Sprechen
    audio = model.generate_audio(state, text)
    a = np.clip(np.asarray(audio.numpy(), dtype="float32").reshape(-1), -1.0, 1.0)
    pcm = (a * 32767.0).astype("<i2")          # 16 Bit mono, nur mit Python-Standardbibliothek + numpy
    with wave.open(out, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(model.sample_rate))
        w.writeframes(pcm.tobytes())
real_out.write("READY %d\n" % threads); real_out.flush()
for line in sys.stdin:
    try:
        req = json.loads(line)
        speak(req["text"], req["out"], float(req.get("tf", 1.0)))
        real_out.write("OK\n")
    except Exception as e:
        real_out.write("ERR " + str(e).replace("\n", " ")[:300] + "\n")
    real_out.flush()
"""


# Qualitaetspruefung: Pocket TTS verhaspelt sich gelegentlich (Wiederholungen, Kauderwelsch, abgebrochene Saetze).
# Das zeigt sich meist an einer Sprechdauer, die nicht zum Text passt. Dann wird der Abschnitt mit ruhigerer
# Einstellung neu gesprochen. Die Grenzwerte sind Schaetzungen und noch nicht an echten Aufnahmen geeicht.
POCKET_CHARS_PER_SECOND = 15.0
POCKET_RATIO_OK = (0.35, 2.2)          # erlaubtes Verhaeltnis tatsaechliche / erwartete Dauer
POCKET_TRY_FACTORS = (1.0, 0.7, 0.5)   # Temperatur-Faktoren der Versuche (1.0 = Voreinstellung des Modells)
POCKET_QC_MIN_CHARS = 12               # kuerzere Texte sind zu ungenau zum Pruefen


def _dur(sec: float) -> str:
    """Sekunden als '3 h 12 min', '4 min 05 s' oder '37 s'."""
    sec = int(round(sec))
    if sec >= 3600:
        return f"{sec // 3600} h {sec % 3600 // 60:02d} min"
    if sec >= 60:
        return f"{sec // 60} min {sec % 60:02d} s"
    return f"{sec} s"


def speech_ratio(text: str, seconds: float) -> float:
    """Verhaeltnis von echter zu erwarteter Sprechdauer (Zeichen / Zeichen pro Sekunde)."""
    n = len(re.sub(r"\s+", " ", text).strip())
    return seconds / max(n / POCKET_CHARS_PER_SECOND, 0.5)


class _PocketEngine(_MlEngine):
    """Kyutai Pocket TTS lokal (CPU). Teilt sich speak/close/Fehlerbehandlung mit _MlEngine."""

    def __init__(self, lang: str, voice: str):
        import select  # noqa: F401  (nur unter Linux/macOS noetig)
        root = tts_root()
        py = root / "venv-pocket" / "bin" / "python"
        if not pocket_ready(root):
            raise RuntimeError("Pocket TTS ist nicht (vollstaendig) installiert: Installationsskript mit "
                               "--with-pocket erneut ausfuehren.")
        cache = root / "voices" / "pocket"
        self.lang = lang
        self.threads = 0           # vom Modell tatsaechlich benutzte Rechen-Threads (0 = unbekannt)
        self.stat_compute = self.stat_audio = 0.0   # Messwerte: Rechenzeit / erzeugte Hoerbuchlaenge in Sekunden
        self.stat_words = 0
        self.qc_retried = 0        # wie oft ein Abschnitt neu gesprochen wurde
        self.quality_notes = []    # Abschnitte, die auch nach allen Versuchen auffaellig blieben
        self.errlog = None
        self.p = None
        # Datenschutz und Rechte: Zuerst nur aus dem lokalen Speicher lesen (kein Internet, kein Schreiben noetig).
        # Nur wenn etwas fehlt UND der Speicherordner beschreibbar ist, wird einmal online nachgeladen.
        last = None
        for offline in (True, False):
            if not offline and not (cache.exists() and os.access(cache, os.W_OK)):
                break
            env = {**os.environ, "HF_HOME": str(cache), "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"}
            th = os.environ.get("DOC2AUDIO_POCKET_THREADS", "").strip()
            if th.isdigit() and int(th) > 0:             # z. B. 3: auf einem Pi 4 einen Kern fuers System frei lassen
                env["POCKET_THREADS"] = th
                env["OMP_NUM_THREADS"] = th
            if offline:
                env["HF_HUB_OFFLINE"] = "1"
            else:
                env.pop("HF_HUB_OFFLINE", None)
            self.close()
            self.errlog = tempfile.TemporaryFile()
            self.p = subprocess.Popen([str(py), "-c", _POCKET_WORKER, lang, voice], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=self.errlog, text=True, env=env)
            try:
                first = self._readline(1800)   # Modell laden (und beim ersten Mal herunterladen) darf dauern
            except RuntimeError as e:
                first, last = None, str(e)
            if first and first.split()[0] == "READY":
                parts = first.split()
                self.threads = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
                return
            last = last or f"Pocket TTS ({lang}/{voice}) konnte nicht geladen werden: {self._tail()}"
            if not _hf_cache_miss(last):
                break                           # anderer Fehler: Nachladen wuerde nichts aendern
        self.close()
        raise RuntimeError(last)

    def close(self):
        if self.p is None:
            return
        super().close()
        self.p = None

    def speak(self, text: str, wav):
        t0 = time.monotonic()
        try:
            return self._speak_checked(text, wav)
        finally:
            self.stat_compute += time.monotonic() - t0
            self.stat_words += len(text.split())
            try:
                self.stat_audio += _wav_seconds(wav)
            except Exception:  # noqa: BLE001  (bei einem Fehler gibt es keine Datei)
                pass

    def _speak_checked(self, text: str, wav):
        # Pocket TTS liest Ziffern auf Deutsch unzuverlaessig (Kauderwelsch, Wiederholungen): vorher ausschreiben
        if self.lang.startswith("german"):
            text = normalize_de(text)
        n = len(re.sub(r"\s+", " ", text).strip())
        if n < POCKET_QC_MIN_CHARS or os.environ.get("DOC2AUDIO_POCKET_QC") == "0":
            return super().speak(text, wav)
        tries = []                                  # (Abweichung, Verhaeltnis, Datei)
        try:
            for i, tf in enumerate(POCKET_TRY_FACTORS):
                cand = wav.with_name(f"{wav.stem}.q{i}.wav")
                super().speak(text, cand, {"tf": tf})
                ratio = speech_ratio(text, _wav_seconds(cand))
                tries.append((abs(math.log(max(ratio, 1e-3))), ratio, cand))
                if POCKET_RATIO_OK[0] <= ratio <= POCKET_RATIO_OK[1]:
                    break
                print(f"[Pocket] Abschnitt auffaellig (Dauer x{ratio:.2f} der erwarteten), Versuch {i + 1}: "
                      f"{text[:50]!r}", file=sys.stderr)
            best = min(tries, key=lambda t: t[0])
            os.replace(best[2], wav)
            if len(tries) > 1:
                self.qc_retried += 1
            if not (POCKET_RATIO_OK[0] <= best[1] <= POCKET_RATIO_OK[1]):
                self.quality_notes.append(text[:40].strip())
        finally:
            for t in tries:
                t[2].unlink(missing_ok=True)


def open_voice(voice_id: str, piper_dir=None):
    """Gibt fuer Piper den Pfad der .onnx-Datei zurueck, sonst ein Engine-Objekt (speak/close)."""
    backend, name = split_voice(voice_id)
    if backend == "piper":
        path = find_voices(piper_dir).get(voice_id)
        if not path:
            raise RuntimeError(f"Stimme nicht gefunden: {voice_id}")
        return path
    if backend in ("coqui", "hf"):
        return _MlEngine(backend, name)
    if backend == "pocket":
        lang, _, voice = name.partition("/")
        return _PocketEngine(lang, voice)
    return _CliEngine(backend, name)


def _run_piper(chunk: str, model, wav: Path):
    if not isinstance(model, Path):   # andere Engine (Edge, Azure, Google, Coqui, Hugging Face)
        model.speak(chunk, wav)
        return
    subprocess.run(
        [sys.executable, "-m", "piper", "-m", str(model), "-f", str(wav)],
        input=chunk, text=True, check=True, capture_output=True,
    )


def _wav_seconds(wav: Path) -> float:
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def synth_chunk(chunk: str, model: Path, tmp: Path, name: str, speed: float = 1.0):
    """Einen Abschnitt sprechen und verlustfrei (FLAC) zwischenspeichern.
    Bei Speichermangel (Prozess wird beendet) erst nochmal versuchen, dann den Abschnitt
    teilen. Rueckgabe: Liste (Datei, Sekunden)."""
    wav = tmp / f"s{name}.wav"
    flac = tmp / f"s{name}.flac"
    for attempt in range(2):
        try:
            _run_piper(chunk, model, wav)
            break
        except subprocess.CalledProcessError as e:
            if e.returncode not in (-9, 137):  # kein Speicherproblem: weitergeben
                raise
            wav.unlink(missing_ok=True)
            if attempt == 0:
                time.sleep(5)  # kurz warten, vielleicht wird RAM frei
                continue
            if len(chunk) < 120:
                raise
            cut = chunk.rfind(" ", 0, len(chunk) // 2)
            cut = cut if cut > 0 else len(chunk) // 2
            out = []
            for k, half in zip("ab", (chunk[:cut].strip(), chunk[cut:].strip())):
                if half:
                    out += synth_chunk(half, model, tmp, f"{name}{k}", speed)
            return out
    secs = _wav_seconds(wav)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav)]
    if abs(speed - 1.0) > 0.001:
        cmd += ["-filter:a", f"atempo={speed:.3f}"]  # Tempo aendern, Tonhoehe bleibt
        secs /= speed
    cmd += ["-codec:a", "flac", "-compression_level", "1", str(flac)]
    subprocess.run(cmd, check=True, capture_output=True)
    wav.unlink(missing_ok=True)
    return [(flac, secs)]


# ------------------------------------------------------- Aufteilen und Ausgabe
def safe_name(text: str, maxlen: int = 60) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", text)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return (s[:maxlen].strip() or "Teil")


def plan_groups(chunk_meta, split, base_title: str):
    """chunk_meta: Liste (Sekunden, Kapiteltitel oder None) je Abschnitt.
    split: "none", "chapters" oder Minuten (Zahl).
    Rueckgabe: (Liste (start, ende, titel), Hinweistext)."""
    n = len(chunk_meta)
    note = ""
    if split in ("none", None, 0, "0"):
        return [(0, n, base_title)], note

    def by_minutes(minutes):
        limit = float(minutes) * 60
        groups, start, acc = [], 0, 0.0
        for i, (sec, _) in enumerate(chunk_meta):
            acc += sec
            if acc >= limit and i < n - 1:
                groups.append([start, i + 1])
                start, acc = i + 1, 0.0
        groups.append([start, n])
        if len(groups) > 1 and sum(s for s, _ in chunk_meta[groups[-1][0]:]) < limit * 0.2:
            last = groups.pop()
            groups[-1][1] = last[1]  # zu kurzen Rest an den vorigen Teil haengen
        return [(a, b, f"Teil {k}") for k, (a, b) in enumerate(groups, 1)]

    if split != "chapters":
        return by_minutes(split), note

    starts = [0] + [i for i in range(1, n) if chunk_meta[i][1]]
    if len(starts) == 1:
        note = "Keine Kapitelüberschriften gefunden – stattdessen alle 60 Minuten geteilt."
        return by_minutes(60), note
    groups = []
    for k, a in enumerate(starts):
        b = starts[k + 1] if k + 1 < len(starts) else n
        title = chunk_meta[a][1] or "Anfang"
        groups.append([a, b, title])
    # sehr kurze Kapitel (Inhaltsverzeichnis, Titelseiten) mit dem naechsten zusammenlegen
    MIN_SEC = 90
    i = 0
    while i < len(groups) - 1:
        dur = sum(s for s, _ in chunk_meta[groups[i][0]:groups[i][1]])
        if dur < MIN_SEC:
            groups[i + 1][0] = groups[i][0]
            del groups[i]
        else:
            i += 1
    if len(groups) > 1 and sum(s for s, _ in chunk_meta[groups[-1][0]:groups[-1][1]]) < MIN_SEC:
        last = groups.pop()
        groups[-1][1] = last[1]
    if len(groups) == 1:
        note = "Nur ein Kapitel erkannt – keine Teilung."
    return [tuple(g) for g in groups], note


def voice_label(voice_id: str) -> str:
    """"de_DE-thorsten-medium" -> "Thorsten"; "edge:de-DE-KatjaNeural" -> "Katja (Edge)"."""
    backend, rest = split_voice(voice_id)
    if backend == "piper":
        parts = voice_id.split("-")
        name = parts[1] if len(parts) >= 3 else voice_id
        return name.replace("_", " ").title()
    if backend in ("edge", "azure"):
        parts = rest.split("-")
        name = parts[2] if len(parts) >= 3 else rest
        name = re.sub(r"Neural$", "", name)
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    elif backend == "gtts":
        name = rest
    elif backend == "pocket":
        lang, _, voice = rest.partition("/")
        name = f"{voice.replace('_', ' ').title()} {lang}"
    else:
        parts = rest.split("/")
        name = parts[-2].title() if backend == "coqui" and len(parts) >= 4 else parts[-1]
    return f"{name.replace('_', ' ').strip()} ({ENGINES[backend][0]})"


def audio_duration(path) -> float:
    """Dauer einer Audiodatei in Sekunden (0.0, wenn sie sich nicht ermitteln laesst)."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        return float(r.stdout.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return 0.0


def prepare_background(bgs, tmp: Path, should_cancel=None) -> Path:
    """Hintergrundstuecke (eines oder mehrere nacheinander) zu einer sauberen FLAC-Datei verbinden,
    die spaeter als Schleife untergemischt wird. Exakte Laenge und lueckenloses Wiederholen; die
    Datei wird wiederverwendet, wenn ein Auftrag fortgesetzt wird."""
    bgs = [Path(b) for b in bgs]
    out = tmp / "bgseq.flac"
    if out.is_file() and out.stat().st_size > 0:
        return out
    part = out.with_name("bgseq.part.flac")
    fm = "aformat=sample_rates=44100:channel_layouts=stereo"
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for b in bgs:
        cmd += ["-i", str(b)]
    graph = ";".join(f"[{i}:a:0]{fm}[a{i}]" for i in range(len(bgs)))
    graph += ";" + "".join(f"[a{i}]" for i in range(len(bgs))) + f"concat=n={len(bgs)}:v=0:a=1[out]"
    cmd += ["-filter_complex", graph, "-map", "[out]", "-codec:a", "flac", "-compression_level", "1", str(part)]
    try:
        run_cancellable(cmd, should_cancel, what="Vorbereiten des Hintergrundtons")
        os.replace(part, out)
    finally:
        part.unlink(missing_ok=True)
    return out


def _concat_list(parts, listfile: Path):
    lines = []
    for p in parts:
        escaped = str(Path(p).resolve()).replace("'", "'\\''")
        lines.append(f"file '{escaped}'\n")
    listfile.write_text("".join(lines))


def bg_concat_list(bg: Path, offset: float, need_seconds: float, listfile: Path) -> Path:
    """Liste fuer den ffmpeg-concat-Leser: der Hintergrundton beginnt bei `offset` Sekunden (modulo Laenge) und
    wird so oft wiederholt, dass er sicher laenger als `need_seconds` ist. Das braucht fast keinen
    Arbeitsspeicher. Die fruehere Loesung (Schleife per Filter verschieben) musste bis zu eine Stunde Ton
    im Speicher puffern und wurde bei langen Stuecken auf kleinen Rechnern vom System beendet (Code -9)."""
    bg = Path(bg)
    dur = audio_duration(bg)
    esc = str(bg).replace("'", "'\\''")
    lines = []
    if dur <= 1.0:               # Laenge unbekannt: einfach oft wiederholen
        lines = [f"file '{esc}'"] * 200
    else:
        x = offset % dur
        if x >= 0.05 and dur - x >= 0.05:
            lines += [f"file '{esc}'", f"inpoint {x:.3f}"]
            remaining = need_seconds - (dur - x)
        else:
            lines += [f"file '{esc}'"]
            remaining = need_seconds - dur
        lines += [f"file '{esc}'"] * (max(0, int(remaining // dur) + 1) + 1)
    listfile.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return listfile


def encode_group(parts, out: Path, tmp: Path, fmt: str, kbps: int, bg=None, bgvol=5,
                 title="", album="", track=None, artist="", comment="", should_cancel=None, bg_offset=0.0,
                 group_seconds=None):
    """Teilstuecke zusammenfuegen, ggf. Hintergrundton (Schleife) untermischen und
    im gewuenschten Format speichern. bg_offset: so viele Sekunden Hintergrundton sind in den
    vorherigen Teilen schon gelaufen; die Musik setzt hier genau dort wieder ein."""
    spec = FORMATS[fmt]
    listfile = tmp / "group.txt"
    _concat_list(parts, listfile)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(listfile)]
    rate = 48000 if fmt == "opus" else 44100
    if bg:
        vol = max(1, min(100, int(bgvol))) / 100
        fm = f"aformat=sample_rates={rate}:channel_layouts=stereo"
        graph = (f"[0:a]{fm}[s];[1:a]{fm},volume={vol}[b];"
                 f"[s][b]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                 f"alimiter=limit=0.97[a]")
        if group_seconds is None:
            group_seconds = sum(audio_duration(p) for p in parts)
        bglist = bg_concat_list(Path(bg), float(bg_offset or 0), float(group_seconds) + 5, tmp / "bglist.txt")
        cmd += ["-f", "concat", "-safe", "0", "-i", str(bglist), "-filter_complex", graph, "-map", "[a]"]
    else:
        cmd += ["-map", "0:a"]
        if fmt == "opus":
            cmd += ["-ar", str(rate)]  # Opus kennt nur 8/12/16/24/48 kHz
    cmd += spec["args"]
    if fmt != "wav":
        cmd += ["-b:a", f"{int(kbps)}k"]
    if title:
        cmd += ["-metadata", f"title={title}"]
    if album:
        cmd += ["-metadata", f"album={album}"]
    if artist:
        cmd += ["-metadata", f"artist={artist}", "-metadata", f"album_artist={artist}"]
    cmd += ["-metadata", "genre=Hörbuch"]
    if comment:
        cmd += ["-metadata", f"comment={comment}"]
    if track:
        cmd += ["-metadata", f"track={track[0]}/{track[1]}" if track[1] else f"track={track[0]}"]
    cmd.append(str(out))
    run_cancellable(cmd, should_cancel, what="Erzeugen der Audiodatei")


def render_audio(chunks, model: Path, workdir: Path, outdir: Path, basename: str, *,
                 speed=1.0, fmt="mp3", kbps=64, split="none", bg=None, bgvol=5,
                 album="", voice_id="", progress=None, should_cancel=None, subdir_for_multi=False,
                 on_file=None, cache=False, resume=None, should_pause=None, before_step=None, lexicon=None):
    """chunks: Liste (Text, Kapiteltitel). lexicon: Liste (Schreibweise, Aussprache) aus parse_lexicon(). Rueckgabe: (Liste der Ausgabedateien, Hinweistext).
    progress(stufe, fertig, gesamt) mit stufe "sprechen" oder "codieren".

    Bei Aufteilung (Kapitel oder Minuten) wird jeder Teil sofort fertig codiert und gespeichert,
    sobald er vollstaendig gesprochen ist. Bricht der Auftrag spaeter ab (Stromausfall, Abbruch,
    Fehler), bleiben die fertigen Teile erhalten. on_file(liste) wird nach jedem fertigen Teil
    mit allen bisher fertigen Ausgabedateien und dem Fortsetzungsstand aufgerufen:
    on_file(dateien, {"next": naechster_abschnitt, "n": anzahl_teile, "info": [(sek, titel), ...]}).

    cache=True: jeder gesprochene Abschnitt wird mit einer Begleitdatei in workdir vermerkt
    (workdir muss dann dauerhaft sein). resume={"next", "n", "files", "info"}: ab diesem Abschnitt
    weitermachen; bereits fertig gesprochene Abschnitte aus workdir werden wiederverwendet."""
    ext = FORMATS[fmt]["ext"]
    # Aussprache-Woerterbuch vor allem anderen anwenden (Benutzereintraege schlagen die eingebauten Abkuerzungen)
    lang = voice_language(voice_id)
    table = dict(GERMAN_ABBREVIATIONS) if lang == "de" else {}
    table.update(dict(default_library(lang)))      # mitgelieferte Standardbibliothek der Sprache
    table.update(dict(lexicon or []))              # eigene Eintraege haben Vorrang
    if table:
        replace = lexicon_replacer(table.items())
        chunks = [(replace(t), c) for t, c in chunks]
    # Lokale deutsche Stimmen lesen Ziffern unzuverlaessig (Jahreszahlen, Daten, Uhrzeiten ...): vorher ausschreiben.
    # Pocket macht das selbst in seiner Engine; Online-Stimmen (Edge, Azure, Google) koennen es von sich aus.
    if lang == "de" and voice_id and split_voice(voice_id)[0] in ("piper", "coqui", "hf"):
        chunks = [(normalize_de(t), c) for t, c in chunks]
    total = len(chunks)
    label = voice_label(voice_id) if voice_id else ""
    engine = engine_name(voice_id) if voice_id else ""
    artist = (f"{label} (Piper-Stimme)" if engine == "Piper" else f"{label} (Sprachsynthese)") if label else ""
    comment = (f"Vorgelesen mit {engine}, Stimme {voice_id}. " + voice_credit(voice_id)) if voice_id else ""
    book = safe_name(basename, 70)
    tail = f" - {label}" if label else ""
    bg_list = [bg] if isinstance(bg, (str, Path)) else list(bg or [])
    bg_file = prepare_background(bg_list, workdir, should_cancel) if bg_list else None

    # Aufteilung festlegen
    note, mode, limit, starts = "", "none", 0.0, set()
    if split not in ("none", None, 0, "0"):
        if split == "chapters":
            starts = {i for i in range(1, total) if chunks[i][1]}
            if starts:
                mode = "chapters"
            else:
                mode, limit = "minutes", 3600.0
                note = "Keine Kapitelüberschriften gefunden – stattdessen alle 60 Minuten geteilt."
        else:
            mode, limit = "minutes", float(split) * 60
    MIN_CHAPTER_SEC = 90  # kuerzere Kapitel (Inhaltsverzeichnis, Titelseite) mit dem naechsten zusammenlegen

    start = int(resume["next"]) if resume else 0
    bg_origin = float(resume.get("bg_origin") or 0) if resume else 0.0   # Musik-Position gilt ab hier (nach Wechsel des Hintergrunds)
    parts_by_chunk, secs = [[] for _ in range(start)], [0.0] * start
    files, info = [], []          # fertige Dateien und (Sekunden, Titel) je Datei
    state = {"dir": None, "m3u": None, "n": 0}
    if resume:
        files = [Path(f) for f in resume["files"]]
        info = [(float(a), b) for a, b in resume["info"]]
        state["n"], state["dir"] = int(resume["n"]), outdir

    def write_m3u():
        m3u = state["dir"] / f"{book}{tail}.m3u"
        lines = ["#EXTM3U", f"#PLAYLIST:{album or basename}"]
        for f, (sec, title) in zip(files, info):
            lines += [f"#EXTINF:{int(sec)},{(label + ' - ') if label else ''}{title}", f.name]
        m3u.write_text("\n".join(lines) + "\n", encoding="utf-8")
        state["m3u"] = m3u

    def emit(a, b, title, multi):
        """Teilstuecke a..b-1 zu einer Datei codieren und sofort speichern."""
        if before_step:
            before_step()   # z. B. warten, solange der Arbeitsspeicher knapp ist
        if state["dir"] is None:
            state["dir"] = outdir / basename if (subdir_for_multi and multi) else outdir
            state["dir"].mkdir(parents=True, exist_ok=True)
        state["n"] += 1
        gi = state["n"]
        name = f"{book} - {gi:02d} - {safe_name(title, 50)}{tail}" if multi else f"{book}{tail}"
        out = state["dir"] / f"{name}.{ext}"
        tmp_out = out.with_name(".tmp-" + out.name)  # erst fertig schreiben, dann umbenennen
        parts = [p for ps in parts_by_chunk[a:b] for p, _ in ps]
        try:
            encode_group(parts, tmp_out, workdir, fmt, kbps, bg_file, bgvol,
                         title=(f"{gi:02d} {title}" if multi else (album or basename)),
                         album=album or basename, track=(gi, None) if multi else None,
                         artist=artist, comment=comment, should_cancel=should_cancel,
                         bg_offset=max(0.0, sum(x[0] for x in info) - bg_origin),  # Musik laeuft ueber alle Teile durch
                         group_seconds=sum(secs[a:b]))
            os.replace(tmp_out, out)
        finally:
            tmp_out.unlink(missing_ok=True)
        files.append(out)
        info.append((sum(secs[a:b]), title))
        for p in parts:  # Platz sparen
            p.unlink(missing_ok=True)
        for k in range(a, b):
            parts_by_chunk[k] = []
        if multi:
            write_m3u()
        if cache:
            for k in range(a, b):
                (workdir / f"c{k + 1:05d}.json").unlink(missing_ok=True)
        if on_file:
            on_file(files + ([state["m3u"]] if state["m3u"] else []),
                    {"next": b, "n": gi, "info": [list(x) for x in info], "bg_origin": bg_origin})

    def group_title(a, b):
        t = "Anfang"
        for j in range(a, b):
            if chunks[j][1]:
                t = chunks[j][1]
        return t

    def cached(i):
        """Bereits gesprochener Abschnitt aus einem frueheren Lauf (nur bei cache=True)."""
        try:
            data = json.loads((workdir / f"c{i + 1:05d}.json").read_text(encoding="utf-8"))
            ps = [(workdir / n, float(d)) for n, d in data]
        except (OSError, ValueError):
            return None
        return ps if ps and all(p.is_file() for p, _ in ps) else None

    def remember(i, ps):
        side = workdir / f"c{i + 1:05d}.json"
        tmp_side = side.with_name(side.name + ".tmp")
        tmp_side.write_text(json.dumps([[p.name, d] for p, d in ps]), encoding="utf-8")
        os.replace(tmp_side, side)

    if state["n"] and state["dir"]:
        for old_m3u in Path(state["dir"]).glob("*.m3u"):   # kann anders heissen (z. B. andere Stimme im Namen)
            old_m3u.unlink(missing_ok=True)
        write_m3u()  # Wiedergabeliste nach Fortsetzung wieder anlegen
    g_start, acc = start, 0.0
    try:
        for i in range(start, total):
            text = chunks[i][0]
            if before_step:
                before_step()                           # z. B. warten, solange der Arbeitsspeicher knapp ist
            while should_pause and should_pause():      # Pause: zwischen den Abschnitten anhalten, CPU wird frei
                if should_cancel and should_cancel():
                    raise JobCancelled()
                time.sleep(1)
            if should_cancel and should_cancel():
                raise JobCancelled()
            ps = cached(i) if cache else None
            if ps is None:
                ps = synth_chunk(text, model, workdir, f"{i + 1:05d}", speed)
                if cache:
                    remember(i, ps)
            parts_by_chunk.append(ps)
            secs.append(sum(d for _, d in ps))
            if progress:
                progress("sprechen", i + 1, total)
            nxt = i + 1
            if nxt >= total or mode == "none":
                continue
            acc += secs[i]
            if mode == "minutes" and acc >= limit:
                emit(g_start, nxt, f"Teil {state['n'] + 1}", True)
                g_start, acc = nxt, 0.0
            elif mode == "chapters" and nxt in starts and sum(secs[g_start:nxt]) >= MIN_CHAPTER_SEC:
                emit(g_start, nxt, group_title(g_start, nxt), True)
                g_start, acc = nxt, 0.0
    finally:
        if hasattr(model, "close"):
            model.close()

    # Rest (bei "keine Aufteilung": das ganze Buch)
    if g_start < total:
        multi = state["n"] > 0
        if progress:
            progress("codieren", 0, 1)
        if multi:
            title = f"Teil {state['n'] + 1}" if mode == "minutes" else group_title(g_start, total)
        else:
            title = album or basename
            if mode == "chapters":
                note = "Nur ein Kapitel erkannt – keine Teilung."
        emit(g_start, total, title, multi)
        if progress:
            progress("codieren", 1, 1)
    if getattr(model, "stat_audio", 0) > 0 and getattr(model, "stat_words", 0) > 0:
        comp, aud, words = model.stat_compute, model.stat_audio, model.stat_words
        rtf = comp / aud
        thr = getattr(model, "threads", 0)
        extra = (f"Pocket TTS Messwerte: {words} Wörter in {_dur(comp)} Rechenzeit, {_dur(aud)} Hörbuch, "
                 f"Echtzeitfaktor {rtf:.2f} (1 Minute Hörbuch braucht {rtf:.1f} Minuten), "
                 f"1000 Wörter in {comp / words * 1000 / 60:.1f} Minuten, "
                 f"Rechen-Threads: {thr if thr else 'unbekannt'}.")
        extra = re.sub(r"(?<=\d)\.(?=\d)", ",", extra)
        note = f"{note} {extra}".strip()
    retried = getattr(model, "qc_retried", 0)
    if retried:
        extra = f"Pocket TTS: {retried} Abschnitt(e) wurden wegen auffälliger Sprechdauer automatisch neu gesprochen."
        note = f"{note} {extra}".strip()
    qn = getattr(model, "quality_notes", None)
    if qn:
        extra = (f"Bitte anhören: {len(qn)} Abschnitt(e) blieben auffällig, z. B. „{qn[0]} …“. "
                 "Diese Stellen bitte im fertigen Hörbuch anhören.")
        note = f"{note} {extra}".strip()
    return files + ([state["m3u"]] if state["m3u"] else []), note


# ------------------------------------------------------------------- Konsole
def main():
    ap = argparse.ArgumentParser(description="PDF -> Hoerbuch mit Piper (Deutsch)")
    ap.add_argument("--version", action="version", version=f"Doc2AudIO {__version__} (MIT-Lizenz, {__author__})")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--voice", default="de_DE-thorsten-medium",
                    help="Piper-Stimme oder Engine:Stimme, z. B. edge:de-DE-KatjaNeural, azure:..., gtts:de, coqui:..., hf:...")
    ap.add_argument("--voice-dir", type=Path, default=VOICE_DIR)
    ap.add_argument("--pages", help="Seitenbereich, z. B. 5-20 (nur bei PDF)")
    ap.add_argument("--no-check", action="store_true",
                    help="Pruefung auf unlesbaren Text (Kauderwelsch) abschalten")
    ap.add_argument("--speed", type=float, default=1.0,
                    help="Sprechgeschwindigkeit, 0.7 bis 1.6 (Standard 1.0)")
    ap.add_argument("--format", choices=list(FORMATS), default="mp3")
    ap.add_argument("--bitrate", type=int, default=64,
                    help="Qualitaet in kbit/s (z. B. 32, 64, 128); bei wav ohne Wirkung")
    ap.add_argument("--split", default="none",
                    help='"none", "chapters" oder Minuten (z. B. 30)')
    ap.add_argument("--password", default="", help="Passwort eines geschuetzten PDFs")
    ap.add_argument("--background", type=Path, nargs="+",
                    help="Hintergrundton(e) (mp3/wav/mp4); mehrere werden nacheinander als Schleife untergemischt")
    ap.add_argument("--skip", metavar="DATEI",
                    help="Liste mit Texten, die nicht vorgelesen werden sollen (ein Eintrag je Zeile, # = Zahl, * = beliebig)")
    ap.add_argument("--lexicon", metavar="DATEI",
                    help="Aussprache-Woerterbuch (Zeilen 'Schreibweise = Aussprache') fuer diesen Lauf")
    ap.add_argument("--bg-volume", type=int, default=5,
                    help="Lautstaerke des Hintergrunds in Prozent (Standard 5: ganz leise im Hintergrund)")
    args = ap.parse_args()

    for tool in ("pdftotext", "pdfinfo", "ffmpeg"):
        if not shutil.which(tool):
            sys.exit(f"'{tool}' fehlt. Installieren: sudo apt install poppler-utils ffmpeg")
    if not 0.5 <= args.speed <= 2.0:
        sys.exit("--speed muss zwischen 0.5 und 2.0 liegen.")
    if args.format not in available_formats():
        sys.exit(f"Das Format {args.format} wird von dieser ffmpeg-Version nicht unterstuetzt.")
    split = args.split if args.split in ("none", "chapters") else args.split
    if split not in ("none", "chapters"):
        try:
            float(split)
        except ValueError:
            sys.exit('--split: "none", "chapters" oder eine Zahl (Minuten).')

    if split_voice(args.voice)[0] == "piper":
        model = find_voices(args.voice_dir if args.voice_dir != VOICE_DIR else None).get(args.voice) \
            or args.voice_dir / f"{args.voice}.onnx"
        if not model.exists():
            sys.exit(
                f"Stimme nicht gefunden: {model}\n"
                f"Herunterladen: python -m piper.download_voices {args.voice} "
                f"--download-dir {args.voice_dir}"
            )
    else:
        try:
            model = open_voice(args.voice)
        except RuntimeError as e:
            sys.exit(f"Fehler: {e}")
        if is_online(args.voice):
            print(f"Hinweis: {engine_name(args.voice)} ist ein Online-Dienst, der Text wird ins Internet gesendet.")
    for b in args.background or []:
        if not has_audio(b):
            sys.exit(f"Keine Tonspur gefunden in: {b}")

    ext = FORMATS[args.format]["ext"]
    doc_ext = args.pdf.suffix.lower()
    if doc_ext not in DOC_EXTS:
        sys.exit("Dateiformat nicht unterstuetzt. Moeglich: " + " ".join(DOC_EXTS))
    out = args.output or args.pdf.with_suffix("." + ext)
    out = out.with_suffix("." + ext)

    with tempfile.TemporaryDirectory(dir=out.resolve().parent) as tmp:
        tmp = Path(tmp)
        pdf = tmp / ("work" + doc_ext)
        shutil.copyfile(args.pdf, pdf)  # Original bleibt unveraendert
        try:
            if doc_ext == ".pdf":
                n_pages, note = check_pdf(pdf, args.password)
                check_pages(args.pages or "", n_pages)
            else:
                note = check_document(pdf, doc_ext)
            raw = read_document(pdf, doc_ext, args.pages)
            if args.skip:
                raw = strip_unwanted(raw, parse_skiplist(Path(args.skip).read_text(encoding="utf-8")))
            text = clean_text(mark_headings(raw) if split == "chapters" else raw)
        except PdfProblem as e:
            sys.exit(f"Fehler: {e}")
        if note:
            print(note)
        if len(text) < 50:
            sys.exit("Kaum Text gefunden - vermutlich ein eingescanntes PDF (OCR noetig).")
        if not args.no_check and looks_garbled(text):
            sys.exit(f"Der Text ergibt kaum zusammenhaengende Woerter (Anteil haeufiger Woerter: "
                     f"{text_quality(text):.0%}). Bei Fraktur-Scans erst mit ocrmypdf -l frk "
                     f"--force-ocr neu erkennen. Mit --no-check trotzdem vorlesen.")

        chunks = make_chapter_chunks(text, detect=(split == "chapters"))
        print(f"{len(text)} Zeichen, {len(chunks)} Abschnitte.")

        def progress(stage, done, total):
            label = "Abschnitt" if stage == "sprechen" else "Datei"
            print(f"\r{label} {done}/{total}", end="", flush=True)
            if done == total:
                print()

        files, note = render_audio(
            chunks, model, tmp, out.parent, out.stem, speed=args.speed, fmt=args.format,
            kbps=args.bitrate, split=split, bg=args.background, bgvol=args.bg_volume,
            album=out.stem, voice_id=args.voice, progress=progress, subdir_for_multi=True,
            lexicon=parse_lexicon(Path(args.lexicon).read_text(encoding="utf-8")) if args.lexicon else None)
    if note:
        print(note)
    print("Fertig:" if len(files) == 1 else f"Fertig ({len(files)} Dateien):")
    for f in files:
        print("  ", f)


if __name__ == "__main__":
    main()
