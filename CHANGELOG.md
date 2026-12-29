# Changelog

All notable changes to Kindleling are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.0.0] - 2026-12-29

First public release.

### Added
- Send books to a Kindle by e-mail through any SMTP server, with presets for Gmail,
  Outlook, Yahoo, iCloud, Fastmail and Proton Bridge, and a *Test connection* button.
- Drag-and-drop queue for files and folders; per-book status.
- Automatic conversion of MOBI, AZW3, FB2, CBZ, ODT and other formats to EPUB via Calibre.
- Send history in SQLite: search, filter, details, resend, delete, CSV export.
- "Already sent" notice when re-queuing a delivered book.
- The mail server's final reply (including its queue ID) is saved for every send.
- Optional "convert" subject so Amazon converts PDFs.
- Blood-red-and-black theme with a black widow logo; About box and credits.
- Single-file executable build (`build.sh`), user install/uninstall scripts, app-menu entry
  and Dolphin right-click action.

### Fixed (during pre-release testing)
- The window froze after a send finished, which made History unresponsive and closing the
  app appear to crash.
- Status updates were applied to the window from the background sending thread.

[Unreleased]: https://github.com/Snowman2705/kindleling/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/Snowman2705/kindleling/releases/tag/v1.0.0
