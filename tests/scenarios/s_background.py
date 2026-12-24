"""Hintergrundton: laeuft lueckenlos ueber alle Teile und braucht wenig Arbeitsspeicher."""
import resource
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, finish, silence  # noqa: E402

common.setup()
import doc2audio as core  # noqa: E402

tmp, out, work = (Path(tempfile.mkdtemp()) for _ in range(3))
bg = tmp / "Musik 'Test' (1).mp3"                 # Apostroph und Leerzeichen im Namen
# 25 s, Tonhoehe steigt staendig (200 -> 1200 Hz): jede Stelle ist eindeutig erkennbar
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "aevalsrc=0.8*sin(2*PI*(200*t+20*t*t)):d=25:s=44100",
                "-ac", "2", "-b:a", "192k", str(bg)], check=True)


def synth(text, model, tmpd, name, speed=1.0):
    p = Path(tmpd) / ("s%s.flac" % name)
    silence(p, 30)                                   # Stille: nur der Hintergrund ist hoerbar
    return [(p, 30.0)]


core.synth_chunk = synth
files, note = core.render_audio([("x", None)] * 6, object(), work, out, "T", fmt="wav", split=1, bg=[bg], bgvol=50)
parts = sorted(f for f in files if f.suffix == ".wav")
check(len(parts) == 3 and all(abs(core.audio_duration(p) - 60) < 0.5 for p in parts), "drei Teile zu je 60 s")


def samples(path):
    r = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True)
    return struct.unpack("<%dh" % (len(r.stdout) // 2), r.stdout)


actual = []
for p in parts:
    actual += samples(p)
DUR = core.audio_duration(work / "bgseq.flac")


def freq_at(sig, t, win=0.25):
    seg = sig[int(t * 8000): int((t + win) * 8000)]
    return sum(1 for a, b in zip(seg, seg[1:]) if (a < 0) != (b < 0)) / 2 / win


ok = True
for t in (0.5, 20, 59.5, 60.5, 85, 119.5, 120.5, 149.7, 150.6, 179):
    exp = 200 + 40 * ((t + 0.125) % DUR)
    got = freq_at(actual, t)
    if abs(got - exp) >= 60:
        ok = False
        print("   Abweichung bei %.1f s: %.0f Hz statt %.0f Hz" % (t, got, exp))
check(ok, "Musik laeuft ueber die Teilgrenzen (60 s, 120 s) lueckenlos durch (10 Zeitpunkte geprueft)")

# --- Arbeitsspeicher: Teil mit langem Hintergrund bei grossem Versatz
long_bg = tmp / "lang.flac"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=f=440:d=1800:r=44100", "-ac", "2", "-c:a", "flac", "-compression_level", "1", str(long_bg)], check=True)
speech = work / "speech.flac"
silence(speech, 300)
core.encode_group([speech], tmp / "teil.mp3", work, "mp3", 64, bg=long_bg, bgvol=50, bg_offset=1500.0, group_seconds=300.0)
peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
check(abs(core.audio_duration(tmp / "teil.mp3") - 300) < 1, "Teil mit 30-Minuten-Hintergrund bei Versatz 25 Minuten ist 300 s lang")
check(peak < 250, "Spitzen-Speicher %.0f MB (die alte Methode brauchte ueber 300 MB; Grenze 250 MB)" % peak)
finish()
