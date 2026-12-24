# Third-party software and voices / Fremde Software und Stimmen

Doc2AudIO itself is released under the [MIT licence](LICENSE). It **uses** (installs and calls, but does not
include or redistribute) the following programs and data. They have their own licences. The list is given to
the best of our knowledge and **without warranty**; please check the upstream projects, especially if you
redistribute anything or use it commercially.

Doc2AudIO selbst steht unter der [MIT-Lizenz](LICENSE). Es **benutzt** die folgenden Programme und Daten
(installiert und ruft sie auf, liefert sie aber nicht mit). Sie haben eigene Lizenzen; die Liste ist nach bestem
Wissen und ohne Gewähr, bitte bei den jeweiligen Projekten nachprüfen.

| Component | Used for | Licence (as far as we know) |
|---|---|---|
| [Flask / Werkzeug](https://flask.palletsprojects.com/) | web interface | BSD-3-Clause |
| [Piper](https://github.com/OHF-Voice/piper1-gpl) (`piper-tts`) | offline text-to-speech | GPL-3.0 (older `rhasspy/piper`: MIT) – called as a separate program |
| [Piper voices](https://huggingface.co/rhasspy/piper-voices) | the voices themselves | **per voice** (CC0, CC BY, CC BY-SA, some non-commercial) – see each voice's model card |
| [ffmpeg](https://ffmpeg.org/) | audio conversion | LGPL-2.1+ or GPL, depending on the build |
| [poppler-utils](https://poppler.freedesktop.org/), [qpdf](https://qpdf.sourceforge.io/) | reading/checking PDFs | GPL / Apache-2.0 |
| [OCRmyPDF](https://ocrmypdf.readthedocs.io/), [Tesseract](https://github.com/tesseract-ocr/tesseract) | OCR for scanned books | MPL-2.0, Apache-2.0 |
| [edge-tts](https://github.com/rany2/edge-tts), [gTTS](https://github.com/pndurette/gTTS) | optional online voices | LGPL-3.0, MIT – the online services have their own terms |
| Azure AI Speech | optional online voices | commercial service, own terms and quotas |
| [Coqui TTS](https://github.com/idiap/coqui-ai-TTS), Hugging Face models | optional local AI voices | MPL-2.0; **models have their own licences, some non-commercial** |
| [Kyutai Pocket TTS](https://github.com/kyutai-labs/pocket-tts) | offline AI voices, installed by default (`--ohne-pocket` to skip) | code and model: see the project (MIT / CC BY 4.0 according to third-party sources – please verify); **the voices differ, see below** |
| [7-Zip](https://www.7-zip.org/) | encrypted archives | LGPL (with unRAR restriction) |
| [Calibre](https://calibre-ebook.com/), [Pandoc](https://pandoc.org/) | optional extra file formats | GPL-3.0, GPL-2.0+ |

**Audiobooks:** the licence of the *voice* you use may restrict how you may share or sell the generated audio.
Die Lizenz der benutzten *Stimme* kann einschränken, wie die erzeugten Hörbücher weitergegeben oder verkauft
werden dürfen.

**Book content:** you are responsible for having the right to convert the books you upload (copyright, DRM).
Für die Rechte an den hochgeladenen Büchern bist du selbst verantwortlich.

## Pocket TTS voices / Pocket-TTS-Stimmen

Pocket TTS uses short recordings as voice templates (listed on [kyutai.org/tts](https://kyutai.org/tts) and in the
[voice repository](https://huggingface.co/kyutai/tts-voices), where the licence of each voice is documented).
Wir bieten alle 24 Stimmen der Demoseite an; jede Person entscheidet selbst, welche sie benutzt.
Die Angaben unten stammen teils aus Drittquellen und sind **nicht geprüft** – vor einer Veröffentlichung der
Hörbücher bitte beim Kyutai-Stimmenarchiv nachlesen.

| Voices | Source dataset | Licence (to be verified) |
|---|---|---|
| jane, anna, azelma, charles, eponine, eve, fantine, george, mary, michael, paul, vera | VCTK | CC BY 4.0 – attribution required |
| bill_boerst, caro_davy, peter_yearsley, stuart_bell | voice-zero | CC0 (according to Kyutai's page) |
| jean | EARS | **CC BY-NC 4.0 – non-commercial only** |
| estelle, giovanni, lola, rafael | Unmute / Common Voice | CC0 (third-party source) |
| alba, daan, juergen | – | **licence not found, please check** |

The language model speaks the text (e.g. `german`); a voice only gives the sound. How well a voice sounds in a
given language has to be judged by listening. Eigene Referenzaufnahmen (Voice-Cloning) sind noch nicht eingebaut;
nur Stimmen verwenden, für die eine Einwilligung vorliegt.

## Basis / Origin

Doc2AudIO is an independent continuation (fork) of **[pdf2mp3](https://github.com/Vielfaltwald/pdf2mp3)** by Vielfaltwald, released under the MIT licence (Copyright (c) 2026 pdf2mp3 contributors). The original copyright and licence notice is kept in [LICENSE](LICENSE).

Doc2AudIO ist eine eigenständige Weiterentwicklung (Fork) von **[pdf2mp3](https://github.com/Vielfaltwald/pdf2mp3)** von Vielfaltwald (MIT-Lizenz, Copyright (c) 2026 pdf2mp3 contributors). Der Urheberrechts- und Lizenzhinweis des Originals bleibt in der [LICENSE](LICENSE) erhalten.
