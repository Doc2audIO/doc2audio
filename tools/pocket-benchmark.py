#!/usr/bin/env python3
"""Misst, wie schnell Pocket TTS auf diesem Rechner spricht (Echtzeitfaktor, Rechenzeit je 1000 Woerter,
Kernauslastung, Speicher, Swap, Temperatur/Takt auf dem Raspberry Pi).

Aufruf mit der Python-Umgebung von Pocket TTS, ohne Administratorrechte:
    /opt/tts/venv-pocket/bin/python tools/pocket-benchmark.py
    /opt/tts/venv-pocket/bin/python tools/pocket-benchmark.py --threads 1,2,3,4 --words 150 --voice jane
Optionen:
    --threads   Liste der Rechen-Threads, z. B. 1,2,3,4 (Standard: "auto" = Voreinstellung von PyTorch)
    --words     Wortzahl je Messung (Standard 120; mehr = genauer, dauert laenger)
    --voice     Stimme (Standard jane), --language Sprachmodell (Standard german)
    --repeats   Wiederholungen je Einstellung (Standard 1; die Zufallsanteile der Stimme schwanken etwas)
    --json DATEI  Ergebnisse zusaetzlich als JSON speichern
Wichtig: Messung nur, wenn gerade kein Auftrag laeuft, sonst verfaelscht der die Werte. Der Dienst darf laufen.
"""
import argparse
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import threading
import time

TEXT = ("Es war einmal ein kleines Dorf am Rande eines grossen Waldes. Die Menschen dort lebten einfach und zufrieden, "
        "und jeden Morgen gingen die Kinder zur Schule. Am Abend sassen alle zusammen am Feuer und erzaehlten sich "
        "Geschichten aus alter Zeit. Im Jahr 1989 aenderte sich vieles, doch das Dorf blieb in seinem Herzen "
        "immer dasselbe. Wer genau hinhoerte, konnte im Wind noch die Stimmen der Vorfahren vernehmen.")


def sentences(words: int):
    """Beispieltext in Saetzen, bis die gewuenschte Wortzahl erreicht ist."""
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", TEXT) if s.strip()]
    out, n, i = [], 0, 0
    while n < words:
        s = parts[i % len(parts)]
        out.append(s)
        n += len(s.split())
        i += 1
    return out, n


def cpu_times():
    """Pro Kern (busy, gesamt) aus /proc/stat; ohne Linux leer."""
    try:
        res = []
        for line in open("/proc/stat"):
            if re.match(r"cpu\d+ ", line):
                v = [int(x) for x in line.split()[1:]]
                idle = v[3] + (v[4] if len(v) > 4 else 0)
                res.append((sum(v[:8]) - idle, sum(v[:8])))
        return res
    except OSError:
        return []


def swap_used_mb():
    try:
        m = dict((l.split(":")[0], int(l.split()[1])) for l in open("/proc/meminfo") if ":" in l)
        return (m["SwapTotal"] - m["SwapFree"]) / 1024
    except (OSError, KeyError, ValueError):
        return None


def vc(*args):
    exe = shutil.which("vcgencmd")
    if not exe:
        return None
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        return None


def temp_and_clock():
    t, c, th = vc("measure_temp"), vc("measure_clock", "arm"), vc("get_throttled")
    out = {}
    if t:
        m = re.search(r"([\d.]+)", t)
        out["temp_c"] = float(m.group(1)) if m else None
    if c and "=" in c:
        out["arm_mhz"] = round(int(c.split("=")[1]) / 1e6)
    if th and "=" in th:
        out["throttled"] = th.split("=")[1]
    return out


class Sampler(threading.Thread):
    """Misst waehrend der Berechnung alle 0,5 s die Auslastung jedes Kerns (nur Linux)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.rows = []
        self.max_clock = None

    def run(self):
        prev = cpu_times()
        while not self.stop.wait(0.5):
            cur = cpu_times()
            if prev and len(cur) == len(prev):
                self.rows.append([100.0 * (c[0] - p[0]) / max(c[1] - p[1], 1) for p, c in zip(prev, cur)])
            prev = cur
            tc = temp_and_clock()
            if tc.get("arm_mhz") and (self.max_clock is None or tc["arm_mhz"] > self.max_clock):
                self.max_clock = tc["arm_mhz"]

    def per_core(self):
        if not self.rows:
            return []
        return [sum(r[i] for r in self.rows) / len(self.rows) for i in range(len(self.rows[0]))]


def audio_seconds(audio, sample_rate):
    n = audio.numel() if hasattr(audio, "numel") else len(audio)
    return n / float(sample_rate)


def main():
    ap = argparse.ArgumentParser(description="Pocket TTS auf diesem Rechner messen")
    ap.add_argument("--threads", default="auto")
    ap.add_argument("--words", type=int, default=120)
    ap.add_argument("--voice", default="jane")
    ap.add_argument("--language", default="german")
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--json")
    args = ap.parse_args()

    try:
        from pocket_tts import TTSModel
    except ImportError:
        sys.exit("pocket_tts nicht gefunden. Mit der Python-Umgebung von Pocket TTS starten, z. B. /opt/tts/venv-pocket/bin/python")
    try:
        import torch
    except ImportError:
        torch = None

    print(f"System: {os.uname().sysname} {os.uname().machine}, Kerne: {os.cpu_count()}, "
          f"PyTorch: {torch.__version__ if torch else 'nicht vorhanden'}")
    if torch:
        print(f"Standard-Threads von PyTorch: {torch.get_num_threads()}")
    t0 = time.monotonic()
    model = TTSModel.load_model(language=args.language)
    state = model.get_state_for_audio_prompt(args.voice)
    print(f"Modell geladen in {time.monotonic() - t0:.1f} s (Stimme {args.voice}, Sprache {args.language})")
    sr = model.sample_rate
    sents, nwords = sentences(args.words)
    model.generate_audio(state, sents[0])      # Aufwaermen (erste Berechnung ist langsamer)

    settings = [None] if args.threads == "auto" else [int(x) for x in args.threads.split(",") if x.strip()]
    if settings != [None] and torch is None:
        print("Hinweis: PyTorch fehlt, die Thread-Zahl laesst sich nicht einstellen.")
        settings = [None]
    results = []
    for n in settings:
        for rep in range(args.repeats):
            if n and torch:
                torch.set_num_threads(n)
            before, swap0 = temp_and_clock(), swap_used_mb()
            smp = Sampler()
            smp.start()
            w0, c0 = time.monotonic(), time.process_time()
            audio_s = 0.0
            for s in sents:
                audio_s += audio_seconds(model.generate_audio(state, s), sr)
            wall, cpu = time.monotonic() - w0, time.process_time() - c0
            smp.stop.set()
            smp.join(timeout=2)
            after, swap1 = temp_and_clock(), swap_used_mb()
            peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 if sys.platform != "darwin" else 1024 * 1024)
            res = {
                "threads": n if n else (torch.get_num_threads() if torch else None),
                "words": nwords, "wall_s": round(wall, 2), "audio_s": round(audio_s, 2),
                "rtf": round(wall / audio_s, 3) if audio_s else None,
                "min_per_1000_words": round(wall / nwords * 1000 / 60, 2),
                "cores_used": round(cpu / wall, 2) if wall else None,
                "per_core_percent": [round(x) for x in smp.per_core()],
                "peak_ram_mb": round(peak_mb), "swap_change_mb": None if swap0 is None else round(swap1 - swap0),
                "temp_before": before.get("temp_c"), "temp_after": after.get("temp_c"),
                "max_arm_mhz": smp.max_clock, "throttled_after": after.get("throttled"),
            }
            results.append(res)

    print()
    print("Threads | Wörter | Rechenzeit | Hörbuch | Echtzeitfaktor | Min./1000 Wörter | Kerne genutzt | Spitzen-RAM | Swap Δ | Temp. | Takt")
    for r in results:
        temp = f"{r['temp_before']}→{r['temp_after']} °C" if r["temp_after"] is not None else "-"
        print(f"{r['threads']!s:>7} | {r['words']:>6} | {r['wall_s']:>8.1f} s | {r['audio_s']:>5.1f} s | {r['rtf']:>14} | "
              f"{r['min_per_1000_words']:>16} | {r['cores_used']:>13} | {r['peak_ram_mb']:>6} MB | "
              f"{r['swap_change_mb'] if r['swap_change_mb'] is not None else '-':>6} | {temp} | {r['max_arm_mhz'] or '-'}")
        if r["per_core_percent"]:
            print(f"        Auslastung je Kern (Durchschnitt): {r['per_core_percent']} %")
        if r["throttled_after"] not in (None, "0x0"):
            print(f"        ACHTUNG: get_throttled = {r['throttled_after']} (Drosselung oder Unterspannung, siehe docs/PERFORMANCE.md)")
    print()
    print("Echtzeitfaktor = Rechenzeit / Länge des Hörbuchs. Unter 1,0 ist schneller als Echtzeit; 2,0 heißt: "
          "eine Minute Hörbuch braucht zwei Minuten Rechnen.")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
        print("Ergebnisse gespeichert in", args.json)


if __name__ == "__main__":
    main()
