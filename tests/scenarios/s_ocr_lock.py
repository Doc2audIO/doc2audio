"""Texterkennung: immer nur ein Auftrag gleichzeitig, auch bei Parallelbetrieb (OCR wird durch eine Attrappe ersetzt)."""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import common  # noqa: E402
from common import check, fake_engine, finish, upload, wait_final  # noqa: E402

common.setup(DOC2AUDIO_PARALLEL="1", DOC2AUDIO_ONLINE_JOBS="3")
import webui as w  # noqa: E402


def mkpdf(text):
    """Kleinste gueltige PDF-Datei (ohne Text, wenn text leer ist)."""
    content = ("BT /F1 14 Tf 72 700 Td (%s) Tj ET" % text).encode() if text else b""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xr = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xr)


blank, texty = mkpdf(""), mkpdf("Dies ist ein kurzer Testtext fuer das Hoerbuch. " * 3)
ONLINE = "azure:de-DE-KatjaNeural"
fake_engine(w, voices=(ONLINE,))
lock, act, peak, order = threading.Lock(), [0], [0], []


def fake_ocr(job, src, dst, force):
    with lock:
        act[0] += 1
        peak[0] = max(peak[0], act[0])
        order.append(("start", job["name"]))
    time.sleep(0.8)
    dst.write_bytes(texty)
    with lock:
        act[0] -= 1
        order.append(("ende", job["name"]))


w.run_ocr = fake_ocr
c = w.app.test_client()
for i in range(3):
    r = upload(c, [("Scan%d.pdf" % i, blank)], voice=ONLINE, ocr="force")
    check(r.status_code == 302, "Scan %d wird angenommen" % i)
time.sleep(0.4)
status = sorted(j["status"] for j in w.jobs.values())
check(status == ["OCR läuft", "wartet", "wartet"], "waehrend die erste OCR laeuft, warten die anderen: %s" % status)
check(wait_final(w, 90), "alle drei Scans werden fertig")
check(all(j["status"] == "fertig" for j in w.jobs.values()), "Status: %s" % sorted(j["status"] for j in w.jobs.values()))
check(peak[0] == 1, "nie mehr als eine OCR gleichzeitig (Spitze %d)" % peak[0])
check([a for a, _ in order] == ["start", "ende"] * 3, "Reihenfolge strikt nacheinander")
finish()
