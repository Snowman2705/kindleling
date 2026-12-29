"""Read, guess and write e-book details (title, author, …) using Calibre's tools."""
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

FIELDS = ["title", "authors", "series", "series_index", "published", "publisher",
          "language", "isbn", "tags", "description"]

LABELS = {"title": "Title", "authors": "Author", "series": "Series",
          "series_index": "Book #", "published": "Published", "publisher": "Publisher",
          "language": "Language", "isbn": "ISBN", "tags": "Tags",
          "description": "Description"}

# Formats ebook-meta can write details into (that Kindleling may send as-is).
WRITABLE = {".epub", ".pdf", ".docx", ".rtf", ".azw3", ".mobi", ".azw", ".fb2", ".odt"}
# Formats that can only carry details after being converted to EPUB.
CONVERT_FOR_META = {".txt", ".htm", ".html", ".md", ".markdown"}
# Formats that can't carry details at all.
NO_META = {".png", ".gif", ".jpg", ".jpeg", ".bmp", ".doc"}

LANGUAGES = [("", "—"), ("en", "English"), ("af", "Afrikaans"), ("zu", "Zulu"),
             ("xh", "Xhosa"), ("st", "Sotho"), ("tn", "Tswana"), ("nl", "Dutch"),
             ("de", "German"), ("fr", "French"), ("es", "Spanish"), ("pt", "Portuguese"),
             ("it", "Italian"), ("ru", "Russian"), ("pl", "Polish"), ("sv", "Swedish"),
             ("ja", "Japanese"), ("zh", "Chinese"), ("ko", "Korean"), ("ar", "Arabic"),
             ("hi", "Hindi")]
_ISO3 = {"eng": "en", "afr": "af", "zul": "zu", "xho": "xh", "sot": "st", "tsn": "tn",
         "nld": "nl", "dut": "nl", "deu": "de", "ger": "de", "fra": "fr", "fre": "fr",
         "spa": "es", "por": "pt", "ita": "it", "rus": "ru", "pol": "pl", "swe": "sv",
         "jpn": "ja", "zho": "zh", "chi": "zh", "kor": "ko", "ara": "ar", "hin": "hi"}

NS = {"dc": "http://purl.org/dc/elements/1.1/", "opf": "http://www.idpf.org/2007/opf"}
OPF = "{http://www.idpf.org/2007/opf}"


class MetadataError(RuntimeError):
    pass


def available():
    return shutil.which("ebook-meta") is not None


def empty():
    return {k: "" for k in FIELDS}


def has_details(meta):
    return bool(meta) and any(str(meta.get(k) or "").strip() for k in FIELDS)


def can_carry(ext):
    """Can a book of this extension carry details when sent?"""
    return ext.lower() not in NO_META


# -------------------------------------------------------------- reading ----
def read(path, want_cover=True, timeout=30):
    """Return (details dict, cover bytes or None) stored inside the book file."""
    path = Path(path)
    meta = empty()
    exe = shutil.which("ebook-meta")
    if not exe or path.suffix.lower() in NO_META or not path.is_file():
        return meta, None
    with tempfile.TemporaryDirectory(prefix="kindleling-meta-") as tmp:
        opf, cover = Path(tmp) / "m.opf", Path(tmp) / "cover.jpg"
        cmd = [exe, str(path), f"--to-opf={opf}"]
        if want_cover:
            cmd.append(f"--get-cover={cover}")
        try:
            subprocess.run(cmd, capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            return meta, None
        if opf.exists():
            meta.update(_parse_opf(opf))
        data = cover.read_bytes() if want_cover and cover.exists() and cover.stat().st_size else None
    if meta["title"].strip() in ("", "Unknown"):
        meta["title"] = ""
    return meta, data


def is_junk_title(title, filename):
    """True when a 'title' is really just a download's file name, e.g.
    'Carmilla (J. Sheridan Le Fanu) (z-library.sk, 1lib.sk)'."""
    t = (title or "").strip()
    stem = Path(filename).stem
    if not t:
        return True
    if t == stem and re.search(r"[(\[]", t):
        return True
    return bool(_SITE.search(t)) or "_" in t


def _parse_opf(opf):
    out = {}
    try:
        md = ET.parse(opf).getroot().find("opf:metadata", NS)
    except ET.ParseError:
        return out
    if md is None:
        return out

    def texts(tag):
        return [(e.text or "").strip() for e in md.findall(f"dc:{tag}", NS) if (e.text or "").strip()]

    t = texts("title")
    out["title"] = t[0] if t else ""
    authors = [(e.text or "").strip() for e in md.findall("dc:creator", NS)
               if e.get(f"{OPF}role", "aut") == "aut"]
    authors = [a for a in authors if a and a.lower() != "unknown"]
    out["authors"] = " & ".join(authors)
    d = texts("date")
    out["published"] = _short_date(d[0]) if d else ""
    p = texts("publisher")
    out["publisher"] = p[0] if p else ""
    lang = texts("language")
    if lang:
        code = lang[0].lower()
        out["language"] = _ISO3.get(code, code if len(code) == 2 else "")
    desc = texts("description")
    out["description"] = _strip_html(desc[0]) if desc else ""
    out["tags"] = ", ".join(texts("subject"))
    for e in md.findall("dc:identifier", NS):
        scheme = (e.get(f"{OPF}scheme") or "").lower()
        val = (e.text or "").strip()
        if scheme == "isbn" or val.lower().startswith("isbn:"):
            out["isbn"] = val.split(":", 1)[-1]
    for m in md.findall("opf:meta", NS):
        if m.get("name") == "calibre:series":
            out["series"] = m.get("content", "")
        elif m.get("name") == "calibre:series_index":
            out["series_index"] = _fmt_index(m.get("content", ""))
    return out


def _short_date(s):
    m = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", s)
    if not m or m.group(1) in ("0100", "0101"):  # calibre's "undefined" date
        return ""
    y, mo, d = m.groups()
    if mo and d and not (mo == "01" and d == "01"):
        return f"{y}-{mo}-{d}"
    return y


def _fmt_index(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return ""
    return str(int(f)) if f.is_integer() else str(f)


def _strip_html(s):
    s = re.sub(r"<br\s*/?>|</p>", "\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


# ------------------------------------------------------------- guessing ----
_SITE = re.compile(r"z-?lib|1lib|libgen|anna'?s|archive|\.(?:sk|org|com|net|io|is|rs|li|gs)\b|"
                   r"www\.|epub|mobi|azw|retail|calibre|ebook", re.I)
_SERIES = re.compile(r"^(?P<series>.+?)[\s,]*(?:book|bk\.?|vol\.?|volume|#|no\.?|part)\s*"
                     r"(?P<n>\d+(?:\.\d+)?)$", re.I)


def guess_from_filename(name):
    """Pull title / author / series out of names like
    'Masked (Faceless Sins Book 1) (Elle Kay) (z-library.sk, 1lib.sk)'."""
    stem = Path(name).stem if Path(name).suffix else name
    s = re.sub(r"[_]+", " ", stem)
    meta = empty()
    groups = re.findall(r"[(\[]([^()\[\]]*)[)\]]", s)
    rest = re.sub(r"\s*[(\[][^()\[\]]*[)\]]", "", s).strip(" -–—.,")
    people = []
    for g in groups:
        g = g.strip()
        if not g or _SITE.search(g):
            continue
        sm = _SERIES.match(g)
        if sm and not meta["series"]:
            meta["series"] = sm.group("series").strip(" ,-")
            meta["series_index"] = _fmt_index(sm.group("n"))
        elif re.fullmatch(r"\d{4}", g) and not meta["published"]:
            meta["published"] = g
        elif not re.search(r"\d", g) and 1 <= len(g.split()) <= 6:
            people.append(g)
    if people:
        meta["authors"] = people[-1]
    # "Author - Title" when no author was found in brackets
    if not meta["authors"] and re.search(r"\s[-–—]\s", rest):
        left, right = re.split(r"\s[-–—]\s", rest, maxsplit=1)
        if 1 <= len(left.split()) <= 4 and not re.search(r"\d", left):
            meta["authors"], rest = left.strip(), right.strip()
    meta["title"] = _nice_title(rest)
    return meta


_SMALL = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "nor", "of", "on",
          "or", "the", "to", "up", "via", "vs", "with"}


def _nice_title(t):
    t = re.sub(r"\s+", " ", t).strip()
    if not t:
        return ""
    if t.islower() or t.isupper() or sum(w[:1].isupper() for w in t.split()) <= 1:
        words = t.lower().split()
        t = " ".join(w if (i and w in _SMALL) else w[:1].upper() + w[1:]
                     for i, w in enumerate(words))
    return t


# -------------------------------------------------------------- writing ----
def _date_arg(s):
    s = s.strip()
    if re.fullmatch(r"\d{4}", s):
        return f"{s}-01-01T12:00:00"
    if re.fullmatch(r"\d{4}-\d{2}", s):
        return f"{s}-01T12:00:00"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return f"{s}T12:00:00"  # noon, so time zones can't shift the day
    return s


def valid_date(s):
    s = (s or "").strip()
    return not s or bool(re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", s))


def _args(meta, cover, style):
    """Command-line flags for ebook-meta (style='meta') or ebook-convert ('convert')."""
    flag = {"meta": {"title": "--title", "authors": "--authors", "series": "--series",
                     "series_index": "--index", "published": "--date",
                     "publisher": "--publisher", "language": "--language",
                     "isbn": "--isbn", "tags": "--tags", "description": "--comments"},
            "convert": {"title": "--title", "authors": "--authors", "series": "--series",
                        "series_index": "--series-index", "published": "--pubdate",
                        "publisher": "--publisher", "language": "--language",
                        "isbn": "--isbn", "tags": "--tags", "description": "--comments"}}[style]
    out = []
    for k in FIELDS:
        v = str((meta or {}).get(k) or "").strip()
        if not v:
            continue
        if k == "authors":
            v = " & ".join(a.strip() for a in re.split(r"\s*(?:&|;|\band\b)\s*", v) if a.strip())
        if k == "published":
            v = _date_arg(v)
        out.append(f"{flag[k]}={v}")
    if cover and Path(cover).is_file():
        out.append(f"--cover={cover}")
    return out


def convert_args(meta, cover=None):
    return _args(meta, cover, "convert")


def write(path, meta, cover=None, timeout=120):
    """Write details into the book file in place."""
    exe = shutil.which("ebook-meta")
    if not exe:
        raise MetadataError("Calibre's ebook-meta is needed to save book details "
                            "(sudo apt install calibre)")
    args = _args(meta, cover, "meta")
    if not args:
        return
    proc = subprocess.run([exe, str(path), *args], capture_output=True, text=True,
                          timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()[-2:]
        raise MetadataError("Couldn't save details: " + " ".join(tail))


def display_name(meta, fallback):
    """'Title - Author' for attachments, safe as a file name."""
    title = (meta or {}).get("title") or fallback
    author = ((meta or {}).get("authors") or "").split("&")[0].strip()
    name = f"{title} - {author}" if author else title
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", name)
    return re.sub(r"\s+", " ", name).strip()[:150] or fallback
