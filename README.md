<p align="center">
  <img src="src/kindleling.svg" width="128" alt="Kindleling logo — a black widow spider">
</p>

<h1 align="center">Kindleling</h1>

<p align="center"><b>Send books to your Kindle from the Linux desktop.</b><br>
Drag, drop, delivered.</p>

<p align="center">
  <img src="docs/screenshots/send.png" width="720" alt="Kindleling main window">
</p>

---

Kindleling e-mails your books to your Kindle's personal **Send-to-Kindle address**, the
same delivery route Amazon itself supports. It's a native desktop app for Linux (built
and tested on Ubuntu with KDE Plasma) with a blood-red-and-black look.

## Features

- **Drag & drop** books, whole folders, or pick them from a file dialog — send many at once
- **Automatic conversion** — MOBI, AZW3, FB2, CBZ, ODT and more are converted to EPUB
  with Calibre before sending (Amazon no longer accepts MOBI)
- **Fix missing book details** — add or correct title, author, series, publication date,
  publisher, language, ISBN, tags, description and cover for books downloaded without them.
  *Guess from file name* reads names like `Title (Series Book 1) (Author) (z-library.sk)`.
  The details are written into the copy sent to your Kindle, so it shows the right title and
  author — your original file is only changed if you ask
- **Expandable send history** stored in a local SQLite database — click ▸ on any entry to see
  the full book and delivery details; search, filter, sort, resize columns, resend, export to CSV
- **Already-sent warning** when you queue a book you've delivered before
- **Mail-server receipts** — the server's "queued as …" ID is saved, so a lost book can be traced
- **Provider presets** for Gmail, Outlook, Yahoo, iCloud, Fastmail and Proton Bridge,
  plus any custom SMTP server, with a *Test connection* button
- **Dolphin integration** — right-click any book → *Send to Kindle with Kindleling*
- Optional *"convert"* subject so Amazon turns PDFs into reflowable Kindle books
- Size check against Amazon's 50 MB limit

<p align="center">
  <img src="docs/screenshots/history.png" width="720" alt="Send history">
</p>

## Adding missing book details

Books from some sites arrive with no author, a title like
`Carmilla (J. Sheridan Le Fanu) (z-library.sk, 1lib.sk)`, or no date. Books like this show
**＋ add details** in the queue.

<p align="center">
  <img src="docs/screenshots/details.png" width="560" alt="Book details editor">
</p>

1. Double-click the book (or select it and press **✎ Edit details…**). You can also edit from
   an expanded entry in **History**.
2. Press **✨ Guess from file name** to fill in what the file name gives away, then correct or
   add the rest: series and number, published date (`1872` or `1872-05-01`), publisher,
   language, ISBN, tags, description and a cover image.
3. **Save.** Next time you send that book, Kindleling writes these details into the copy it
   sends (TXT/HTML are converted to EPUB so they can hold them). Tick **Also save these
   details into the original file** to fix the file on disk too.

Details are remembered per file, and past history entries for that book are updated.

## Supported formats

| Sent as-is | Converted to EPUB first (needs Calibre) |
|---|---|
| EPUB, PDF, DOC, DOCX, TXT, RTF, HTM, HTML, PNG, GIF, JPG, BMP | MOBI, AZW, AZW3, AZW4, FB2, FBZ, LIT, PDB, LRF, ODT, CBZ, CBR, CB7, DJVU, SNB, TCR, TXTZ, HTMLZ, MD |

## Install

Requirements: Python 3.10+, PyQt6, and (optionally) Calibre for format conversion.

```bash
# Ubuntu / Debian
sudo apt install python3-pyqt6 python3-pyqt6.qtsvg calibre

git clone https://github.com/Snowman2705/kindleling.git
cd kindleling
./install.sh
```

This installs, for your user only (no root):

- the `kindleling` executable in `~/.local/bin`
- an app-menu entry and icon
- a Dolphin right-click action

Then launch **Kindleling** from your app menu, or run `kindleling book.epub other.pdf`.

To remove it: `./uninstall.sh` (add `--purge` to also delete settings and history).

**Single-file download:** each [release](https://github.com/Snowman2705/kindleling/releases)
also ships `kindleling`, a single executable file. Make it executable (`chmod +x kindleling`)
and run it — it only needs Python 3 and PyQt6 on the system.

## First-time setup

<img src="docs/screenshots/settings.png" width="360" align="right" alt="Settings dialog">

1. **Find your Kindle address** at amazon.com → *Manage Your Content and Devices* →
   *Preferences* → *Personal Document Settings* (it ends in `@kindle.com`).
2. **Approve your sending address.** On the same page, add the e-mail you'll send from to
   the **Approved Personal Document E-mail List**. Amazon silently ignores mail from
   anyone else.
3. **Use an app password.** Gmail, Yahoo, iCloud and Outlook need an *app password*
   (requires 2-step verification), not your normal password.
4. Open Kindleling → **⚙ Settings**, fill in the details, press **Test connection**, **Save**.

<br clear="right">

## Troubleshooting

**The app says "Sent" but nothing arrives on the Kindle**

- Check the sender's inbox (and spam) for a message from Amazon. It's either an approval
  request (click the link) or a rejection explaining why.
- Make sure the sending address is on Amazon's approved list (step 2 above).
- If you use your own domain, Amazon may drop mail that fails SPF/DKIM checks. Try a Gmail
  account to rule this out.
- Look for the book under *Manage Your Content and Devices → Content → Docs*.
- The **History** tab shows the mail server's reply ("queued as …"); your mail admin can
  use it to trace the message.

**Login failed:** you probably need an app password (see setup step 3).

**MOBI/AZW3 conversion fails:** install Calibre (`sudo apt install calibre`).

## Where your data lives

| What | Path |
|---|---|
| Settings | `~/.config/kindleling/config.json` (readable only by you) |
| Send history & book details | `~/.local/share/kindleling/history.db` (SQLite) |
| Covers you picked | `~/.local/share/kindleling/covers/` |

> **Note:** the SMTP password is stored in the settings file in plain text (file mode
> `600`). Use an app password, never your main account password.

## Development

```
kindleling/
├── src/
│   ├── app.py          # UI, settings, sending, conversion
│   ├── history.py      # SQLite send history + saved book details
│   ├── metadata.py     # read / guess / write book details via Calibre
│   ├── theme.py        # blood-red & black theme + embedded icon
│   ├── kindleling.svg  # logo
│   └── __main__.py     # entry point for the zipapp
├── build.sh            # builds dist/kindleling (single executable)
├── install.sh / uninstall.sh
└── CHANGELOG.md
```

Run from source without installing:

```bash
python3 src
```

Build the single-file executable:

```bash
./build.sh        # -> dist/kindleling
```

Versions follow [Semantic Versioning](https://semver.org/); see [CHANGELOG.md](CHANGELOG.md).

## Credits

Developed by **Snowman** © 2026. Released under the [MIT License](LICENSE).

Kindleling is an independent project and is not affiliated with or endorsed by Amazon.
Kindle is a trademark of Amazon.com, Inc. or its affiliates.
