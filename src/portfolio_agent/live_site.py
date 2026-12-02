"""Bounded credential-free HTTPS byte and relative-navigation verification on GitHub Pages."""

import time
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .pages import PageError
from .publishing import MAX_BUNDLE_BYTES, ManagedFile, digest_bytes, safe_path
from .release_models import pages_url


class NoSiteRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Navigation(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.links = set(), []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if data.get("id"):
            self.ids.add(data["id"])
        if tag == "a" and data.get("href"):
            self.links.append(data["href"])
        if tag in {"img", "link"}:
            self.links.append(data.get("src" if tag == "img" else "href", ""))


class LiveSite:
    def __init__(self, opener=None, monotonic=time.monotonic):
        self.opener = opener or build_opener(NoSiteRedirects())
        self.monotonic = monotonic

    def verify(self, site_url, payloads):
        site_url = pages_url(site_url)
        if (
            not payloads
            or len(payloads) > 201
            or sum(map(len, payloads.values())) > MAX_BUNDLE_BYTES
        ):
            raise PageError("publication_site_budget_exceeded")
        deadline, total = self.monotonic() + 120, 0
        urls, documents, evidence = {}, {}, []
        for path in payloads:
            safe_path(path)
            urls[site_url + path] = path
        for url, path in urls.items():
            remaining = deadline - self.monotonic()
            if remaining <= 0:
                raise PageError("publication_site_deadline_exceeded")
            request = Request(
                url, headers={"User-Agent": "portfolio-agent", "Accept-Encoding": "identity"}
            )
            try:
                with self.opener.open(request, timeout=min(15, remaining)) as response:
                    if (
                        response.status != 200
                        or response.geturl() != url
                        or response.headers.get("Content-Encoding", "identity")
                        not in {"", "identity"}
                    ):
                        raise PageError("publication_site_response_invalid")
                    expected_type = {
                        "html": "text/html",
                        "css": "text/css",
                        "svg": "image/svg+xml",
                        "png": "image/png",
                        "jpg": "image/jpeg",
                    }.get(path.rsplit(".", 1)[-1])
                    if (
                        expected_type
                        and response.headers.get("Content-Type", "")
                        .split(";", 1)[0]
                        .strip()
                        .lower()
                        != expected_type
                    ):
                        raise PageError("publication_site_content_type_invalid")
                    data = response.read(1024 * 1024 + 1)
            except (HTTPError, URLError, OSError):
                raise PageError("publication_site_unavailable") from None
            total += len(data)
            if self.monotonic() >= deadline or total > MAX_BUNDLE_BYTES:
                raise PageError("publication_site_budget_exceeded")
            if data != payloads[path]:
                raise PageError("publication_site_file_mismatch")
            evidence.append(ManagedFile(path=path, sha256=digest_bytes(data), size=len(data)))
            if path.endswith(".html"):
                documents[url] = Navigation(data.decode("utf-8"))
        for url, document in documents.items():
            for link in document.links:
                target, fragment = urldefrag(urljoin(url, link))
                if urlsplit(target).hostname == "github.com":
                    # Source links are evidence-bound; external browsing is outside this check.
                    if urlsplit(target).scheme == "https":
                        continue
                if (
                    target not in urls
                    or fragment
                    and (target not in documents or fragment not in documents[target].ids)
                ):
                    raise PageError("publication_site_navigation_mismatch")
        return tuple(evidence)
