# Changelog

All notable changes to Kindleling are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.1.0] - 2026-12-29

### Added
- **Book details editor**: add or fix title, author, series and number, published date,
  publisher, language, ISBN, tags, description and cover for any book — from the queue
  (double-click or *Edit details…*) or from History.
- **Guess from file name** for downloads named like `Title (Series Book 1) (Author) (site)`.
- Saved details are written into the copy sent to the Kindle (TXT/HTML converted to EPUB
  so they can carry them); optionally also into the original file. Covers you pick are kept.
- Sent attachments get a clean name (`Title - Author.epub`) and the title as the subject.
- Send queue shows each book's title and author (read from the file in the background),
  with **＋ add details** for books that have none.
- **Expandable History**: every entry opens into a panel with all book and delivery
  details plus *Edit details*, *Resend* and *Open folder*; *Expand all* / *Collapse all*;
  resizable, movable columns with correct sorting by date, size and series.
- History search also covers author, series, publisher and tags; CSV export includes the
  new fields.

### Changed
- The history database is upgraded in place; existing entries are kept.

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

[Unreleased]: https://github.com/Snowman2705/kindleling/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/Snowman2705/kindleling/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/Snowman2705/kindleling/releases/tag/v1.0.0
