#!/usr/bin/env python3
"""Read-only checks for the published business pages and canonical sitemap.

Run from the repository: python tools/validate_seo.py
Optional --file-manifest accepts a JSON array of paths or Git tree entry objects
when verifying a source snapshot without downloading binary assets.
"""
import argparse
import collections
import json
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit
import xml.etree.ElementTree as ET

from generate_sitemap import BASE_URL, discover_candidates, deduplicate

ROOT = Path(__file__).resolve().parents[1]
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.links = []
        self.resources = []
        self.canonicals = []
        self.favicons = []
        self.title = ""
        self.in_title = False
        self.in_schema = False
        self.schema = []
        self.h1 = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            self.meta[a.get("name") or a.get("property") or ""] = a.get("content", "")
        if tag == "title":
            self.in_title = True
        if tag == "h1":
            self.h1 += 1
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag in {"img", "script", "source"} and a.get("src"):
            self.resources.append(a["src"])
        if tag == "link" and a.get("href"):
            if a.get("rel") == "canonical":
                self.canonicals.append(a["href"])
            elif a.get("rel") == "icon":
                self.favicons.append(a["href"])
                self.resources.append(a["href"])
            elif a.get("rel") == "stylesheet":
                self.resources.append(a["href"])
        if tag == "script" and a.get("type") == "application/ld+json":
            self.in_schema = True
            self.schema.append("")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag == "script":
            self.in_schema = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.in_schema:
            self.schema[-1] += data


def site_path(url):
    path = unquote(urlsplit(url).path.lstrip("/"))
    return path + "index.html" if not path or path.endswith("/") else path


def same_site(url):
    return urlsplit(url).netloc == urlsplit(BASE_URL).netloc


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file-manifest", type=Path)
    args = parser.parse_args()
    manifest = None
    if args.file_manifest:
        manifest = {x if isinstance(x, str) else x["path"]
                    for x in json.loads(args.file_manifest.read_text())}

    def exists(path):
        return path in manifest if manifest is not None else (ROOT / path).is_file()

    errors = []
    urls = [x.text for x in ET.parse(ROOT / "sitemap.xml").findall("s:url/s:loc", NS)]
    expected = {x.url for x in deduplicate(discover_candidates(ROOT)[0])}
    if set(urls) != expected or len(urls) != len(set(urls)):
        errors.append(f"Sitemap mismatch: missing={expected-set(urls)}, extra={set(urls)-expected}")

    pages = {}
    titles = collections.defaultdict(list)
    for url in urls:
        path = site_path(url)
        if not (ROOT / path).is_file():
            errors.append(f"{url}: missing HTML source")
            continue
        page = Page()
        page.feed((ROOT / path).read_text(encoding="utf-8"))
        pages[url] = page
        titles[page.title.strip()].append(path)
        checks = {
            "title": bool(page.title.strip()),
            "description": bool(page.meta.get("description")),
            "self canonical": page.canonicals == [url],
            "explicit root favicon": page.favicons == ["/favicon.svg"],
            "indexable": "noindex" not in page.meta.get("robots", "").lower(),
            "viewport": bool(page.meta.get("viewport")),
            "H1": page.h1 > 0,
            "Open Graph URL": page.meta.get("og:url") == url,
            "Open Graph title": bool(page.meta.get("og:title")),
            "Open Graph image": bool(page.meta.get("og:image")),
        }
        errors.extend(f"{path}: {name}" for name, passed in checks.items() if not passed)
        for block in page.schema:
            try:
                json.loads(block)
            except json.JSONDecodeError as exc:
                errors.append(f"{path}: invalid JSON-LD: {exc}")
        for ref in page.resources:
            full = urljoin(url, ref)
            if same_site(full) and not exists(site_path(full)):
                errors.append(f"{path}: missing local asset {ref}")
        for ref in page.links:
            full = urljoin(url, ref)
            if same_site(full) and not exists(site_path(full)):
                errors.append(f"{path}: missing local link target {ref}")

    for title, paths in titles.items():
        if len(paths) > 1:
            errors.append(f"Duplicate title {title!r}: {paths}")

    home = BASE_URL + "/"
    reached = {home}
    queue = [home]
    while queue:
        url = queue.pop()
        if url not in pages:
            continue
        for ref in pages[url].links:
            full = urlsplit(urljoin(url, ref))._replace(query="", fragment="").geturl()
            if full in pages and full not in reached:
                reached.add(full)
                queue.append(full)
    for url in sorted(set(urls) - reached):
        errors.append(f"Not reachable from homepage through static links: {url}")

    print(f"Sitemap: {len(urls)} URLs; generated candidates: {len(expected)}")
    print(f"Static homepage reachability: {len(reached & set(urls))}/{len(urls)}")
    if errors:
        print("\n".join("FAIL " + e for e in errors))
        return 1
    print("PASS: metadata, sitemap, local static assets/links, JSON-LD and reachability")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
