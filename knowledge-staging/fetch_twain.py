#!/usr/bin/env python3
"""Fetch the Mark Twain originals onto the twin's shelf.

In the pattern of fetch_tax_policy.py (same input format, header,
skip/resume, per-host 429 stop, and honest logging), adapted for
books from Project Gutenberg:

- Reads knowledge-staging/twain-source-urls.md: 71 numbered sources
  from the Nov 5, 2026 Collected Works build manifest (Batches A-D),
  the Batch E biographies, and Letters from the Earth.
- Entries are `N. Title — URL`, `N. Title — NO-URL: <reason>` (a
  known gap, logged, never fabricated), or `N. Title — LOCAL: <path>`
  (a text already on hand — Letters from the Earth — reused instead
  of re-fetched).
- Gutenberg texts are plain .txt; on a 404 the script falls back
  from pg{PG#}.txt to pg{PG#}-0.txt (the manifest's documented
  variant) and logs which URL served.
- CAP differs from the web-document shelves on purpose: those cap a
  source at 60,000 chars because their sources are web pages and
  PDFs. These sources are whole books (the largest runs ~220K
  words); a 60K cap would keep only a fragment of each and falsify
  the shelf. notebook.py chunks full files at load, and the
  NotebookLM source cap this shelf mirrors is 500,000 words, so the
  cap here is 3,200,000 chars with the same truncation note if a
  text ever exceeds it.
- Writes knowledge/twain/<NNN>-<slug>.md with the standard
  title/Source/Fetched header. Never fabricates: bot walls,
  dead links and empty pages are skipped and logged.
"""
import html
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlparse

BASE = os.path.dirname(os.path.abspath(__file__))
INPUT = os.path.join(BASE, "twain-source-urls.md")
SHELF = os.path.join(BASE, "..", "knowledge", "twain")
LOG = os.path.join(BASE, "twain-fetch-log.md")
TODAY = date.today().isoformat()
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
CAP = 3_200_000
MIN_TEXT = 300

BOT_PHRASES = [
    "just a moment", "checking your browser", "verify you are human",
    "are you a robot", "enable javascript and cookies to continue",
    "attention required", "please complete the security check",
    "access denied", "403 forbidden", "sign in to continue reading",
    "subscribe to continue reading", "you have been blocked",
]


def slugify(title):
    s = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return (s[:60].rstrip("-") or "source")


class TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "header",
            "footer", "aside", "form", "button", "select", "iframe"}
    BLOCK = {"p", "div", "section", "article", "li", "tr", "h1", "h2",
             "h3", "h4", "h5", "h6", "blockquote", "pre", "br"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip_depth += 1
        elif tag in self.BLOCK and not self.skip_depth:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        elif tag in self.BLOCK and not self.skip_depth:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            self.parts.append(data)


def html_to_text(raw):
    try:
        text = raw.decode("utf-8", "replace")
    except Exception:
        text = raw.decode("latin-1", "replace")
    # Prefer main/article body when present.
    m = re.search(r"<(main|article)\b.*?</\1>", text, re.S | re.I)
    if m and len(m.group(0)) > 2000:
        text = m.group(0)
    p = TextExtractor()
    try:
        p.feed(text)
    except Exception:
        pass
    out = html.unescape("".join(p.parts))
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in out.splitlines()]
    lines = [ln for ln in lines if len(ln) >= 2]
    # Drop repeated boilerplate lines.
    seen, dedup = set(), []
    for ln in lines:
        if ln in seen and len(ln) < 80:
            continue
        seen.add(ln)
        dedup.append(ln)
    return "\n\n".join(dedup)


def pdf_to_text(raw):
    proc = subprocess.run(["pdftotext", "-enc", "UTF-8", "-", "-"],
                          input=raw, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError(f"pdftotext rc={proc.returncode}")
    text = proc.stdout.decode("utf-8", "replace")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def plain_to_text(raw):
    """Gutenberg plain text: decode, normalize newlines, keep the
    text itself (including the Gutenberg header/footer) intact —
    the shelf holds originals, unedited."""
    try:
        text = raw.decode("utf-8-sig")
    except Exception:
        text = raw.decode("latin-1", "replace")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def fetch(url):
    proc = subprocess.run(
        ["curl", "-sSL", "--max-time", "120", "--max-filesize", "30000000",
         "-A", UA, "-H", "Accept-Language: en-US,en;q=0.9",
         "-w", "\n%{http_code} %{content_type} %{url_effective}", url],
        capture_output=True, timeout=150)
    out = proc.stdout
    meta = out.rsplit(b"\n", 1)[-1].decode("utf-8", "replace")
    raw = out[:len(out) - len(meta) - 1] if b"\n" in out else b""
    parts = meta.split(" ", 2)
    status = int(parts[0]) if parts and parts[0].isdigit() else 0
    ctype = (parts[1].split(";")[0] if len(parts) > 1 else "")
    final_url = parts[2] if len(parts) > 2 else url
    if status >= 400:
        raise urllib.error.HTTPError(url, status, f"HTTP {status}", None, None)
    if proc.returncode != 0 and not raw:
        raise RuntimeError(f"curl rc={proc.returncode}: "
                           f"{proc.stderr.decode('utf-8','replace')[:200]}")
    return status, ctype, raw, final_url


def fallback_url(url):
    """pg{PG#}.txt -> pg{PG#}-0.txt (the manifest's documented variant)."""
    m = re.match(r"^(https://www\.gutenberg\.org/cache/epub/\d+/pg\d+)\.txt$", url)
    return (m.group(1) + "-0.txt") if m else None


def main():
    os.makedirs(SHELF, exist_ok=True)
    entries = []  # (num, title, kind, value) kind: url | skip | local
    for line in open(INPUT, encoding="utf-8"):
        m = re.match(r"^(\d+)\.\s+(.*?)\s+—\s+(https?://\S+)\s*$", line)
        if m:
            entries.append((int(m.group(1)), m.group(2), "url", m.group(3)))
            continue
        m = re.match(r"^(\d+)\.\s+(.*?)\s+—\s+NO-URL:\s*(.*?)\s*$", line)
        if m:
            entries.append((int(m.group(1)), m.group(2), "skip", m.group(3)))
            continue
        m = re.match(r"^(\d+)\.\s+(.*?)\s+—\s+LOCAL:\s*(\S+)", line)
        if m:
            entries.append((int(m.group(1)), m.group(2), "local", m.group(3)))
    entries.sort(key=lambda e: e[0])

    log = [f"# Mark Twain — fetch log ({TODAY})",
           "",
           "Shelf: knowledge/twain/ — originals fetched from Project "
           "Gutenberg per the Nov 5, 2026 Collected Works manifest "
           "(Batches A–E) plus Letters from the Earth from the local "
           "file. Skips are honest: no content was fabricated for a "
           "failed fetch.",
           ""]
    ok = skipped = failed = 0
    rate_limited_hosts = set()

    for num, title, kind, value in entries:
        fname = f"{num:03d}-{slugify(title)}.md"
        path = os.path.join(SHELF, fname)
        if os.path.exists(path):
            log.append(f"- {num:03d} | OK (already fetched) | {title} | "
                       f"{fname}, {os.path.getsize(path)} bytes")
            ok += 1
            continue
        if kind == "skip":
            log.append(f"- {num:03d} | SKIPPED (no text edition) | {title} | {value}")
            skipped += 1
            continue
        if kind == "local":
            local_path = os.path.expanduser(value)
            try:
                with open(local_path, "rb") as fh:
                    text = plain_to_text(fh.read())
            except Exception as e:  # noqa: BLE001
                log.append(f"- {num:03d} | FAILED local {type(e).__name__}: {e} "
                           f"| {title} | {local_path}")
                failed += 1
                continue
            if len(text) < MIN_TEXT:
                log.append(f"- {num:03d} | SKIPPED local too little text "
                           f"({len(text)} chars) | {title} | {local_path}")
                skipped += 1
                continue
            header = (f"# {title}\n\nSource: local file {local_path} "
                      f"(already on hand; not re-fetched)\n"
                      f"Fetched: {TODAY}\n\n---\n\n")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(header + text + "\n")
            size = os.path.getsize(path)
            log.append(f"- {num:03d} | OK LOCAL {size} bytes | {title} | {fname}")
            ok += 1
            print(f"{num:03d} OK local {size} {title[:60]}", flush=True)
            continue

        url = value
        host = urlparse(url).netloc
        if host in rate_limited_hosts:
            log.append(f"- {num:03d} | SKIPPED (429 earlier on host) | {title} | {url}")
            skipped += 1
            continue
        try:
            status, ctype, raw, final_url = fetch(url)
        except urllib.error.HTTPError as e:
            alt = fallback_url(url) if e.code == 404 else None
            if alt:
                try:
                    status, ctype, raw, final_url = fetch(alt)
                    log.append(f"- note | {num:03d} primary URL 404; "
                               f"fallback served: {alt}")
                    url = alt
                except Exception as e2:  # noqa: BLE001
                    log.append(f"- {num:03d} | FAILED HTTP 404 + fallback "
                               f"{type(e2).__name__} | {title} | {value}")
                    failed += 1
                    time.sleep(1.0)
                    continue
            else:
                if e.code == 429:
                    rate_limited_hosts.add(host)
                log.append(f"- {num:03d} | FAILED HTTP {e.code} | {title} | {url}")
                failed += 1
                time.sleep(1.0)
                continue
        except Exception as e:  # noqa: BLE001
            log.append(f"- {num:03d} | FAILED {type(e).__name__}: {e} | {title} | {url}")
            failed += 1
            time.sleep(1.0)
            continue
        try:
            if raw[:5] == b"%PDF-" or ctype == "application/pdf":
                text = pdf_to_text(raw)
                kind_label = "PDF"
            elif url.endswith(".txt") or ctype.startswith("text/plain"):
                text = plain_to_text(raw)
                kind_label = "TXT"
            else:
                text = html_to_text(raw)
                kind_label = "HTML"
        except Exception as e:  # noqa: BLE001
            log.append(f"- {num:03d} | FAILED extract {type(e).__name__}: {e} | {title} | {url}")
            failed += 1
            time.sleep(1.0)
            continue
        low = text.lower()
        bot = next((p for p in BOT_PHRASES if p in low), None)
        if bot and len(text) < 4000:
            log.append(f"- {num:03d} | SKIPPED bot/paywall wall ({bot!r}, "
                       f"{len(text)} chars) | {title} | {url}")
            skipped += 1
            time.sleep(1.0)
            continue
        if len(text) < MIN_TEXT:
            log.append(f"- {num:03d} | SKIPPED too little text "
                       f"({len(text)} chars) | {title} | {url}")
            skipped += 1
            time.sleep(1.0)
            continue
        truncated = ""
        if len(text) > CAP:
            text = text[:CAP].rsplit("\n", 1)[0]
            truncated = (f"\n\n[Truncated at ~{CAP} chars for the twin's shelf; "
                         f"full document at the source URL above.]")
        header = (f"# {title}\n\nSource: {url}\nFetched: {TODAY}\n\n---\n\n")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(header + text + truncated + "\n")
        size = os.path.getsize(path)
        note = f", final URL {final_url}" if final_url != url else ""
        log.append(f"- {num:03d} | OK {kind_label} {size} bytes"
                   f"{' (truncated)' if truncated else ''} | {title} | {fname}{note}")
        ok += 1
        print(f"{num:03d} OK {size} {title[:60]}", flush=True)
        time.sleep(1.0)

    log += ["",
            f"Totals: {ok} fetched/on shelf, {skipped} skipped, "
            f"{failed} failed, of {len(entries)} numbered sources "
            f"(71 notebook sources; #46 has no text edition by design, "
            f"#71 is the local Letters from the Earth file)."]
    with open(LOG, "w", encoding="utf-8") as fh:
        fh.write("\n".join(log) + "\n")
    print(f"DONE ok={ok} skipped={skipped} failed={failed}")


if __name__ == "__main__":
    main()
