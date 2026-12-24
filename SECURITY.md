# Security policy

## Supported versions
Only the latest release receives fixes.

## Reporting a vulnerability
Please **do not open a public issue** for security problems. Use GitHub's *Security → Report a vulnerability*
(private vulnerability reporting) on this repository. Describe the problem, the affected version and how to
reproduce it. This is a hobby project: there is no guaranteed response time, but reports are taken seriously.

## Design limits you should know
- The web interface uses **plain HTTP with HTTP Basic authentication**. Passwords (including archive passwords)
  are sent **unencrypted**. Run it only in a **trusted local network** or behind a VPN / a TLS-terminating reverse
  proxy. **Do not expose it directly to the internet.**
- Anyone who can log in can upload files, use CPU time and delete jobs.
- The password is stored in `webui.env` (file mode 600) in the programme folder.
- Archive passwords are kept only in memory, but are briefly visible in the process list (`ps`) of the machine
  while the 7-Zip archive is created.
- Online voices send the book text to the respective online service.
- Uploaded documents are processed by third-party tools (poppler, Tesseract, ffmpeg, Calibre …); keep them updated.

# Sicherheit (Kurzfassung)
Sicherheitsprobleme bitte **nicht öffentlich** als Issue melden, sondern über *Security → Report a
vulnerability* im GitHub-Repository. Die Seite läuft mit **HTTP ohne Verschlüsselung**: nur im vertrauenswürdigen
Heimnetz oder per VPN benutzen, **nie direkt aus dem Internet erreichbar machen**.
