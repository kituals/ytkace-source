#!/usr/bin/env python3
"""Build a SideStore/AltStore source (apps.json) from itzzace/ytkace GitHub releases.

For each release, the main (non-iOS16) IPA's Info.plist is read with HTTP range
requests, so the 140 MB file is never downloaded in full. SideStore requires the
source `version` to match the IPA's CFBundleShortVersionString (the YouTube
version), so that is what gets listed; the YTKACE version goes in the notes.
Already-inspected IPAs are reused from the previous apps.json.
"""
import io
import json
import os
import plistlib
import re
import sys
import urllib.request
import zipfile

UPSTREAM = "itzzace/ytkace"
OUT = sys.argv[1] if len(sys.argv) > 1 else "apps.json"
MAX_VERSIONS = 10
RAW = f"https://raw.githubusercontent.com/{UPSTREAM}/main"
SCREENSHOTS = [
    "glass-home", "video-player", "video-download-menu", "player-settings",
    "sponsorblock-settings", "settings", "download-library", "audio-player",
]


def gh_api(path):
    req = urllib.request.Request(f"https://api.github.com{path}",
                                 headers={"Accept": "application/vnd.github+json",
                                          "User-Agent": "sidestore-source-generator"})
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


class HTTPRangeFile(io.RawIOBase):
    """Read-only seekable file over HTTP range requests."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "sidestore-source-generator"})
        with urllib.request.urlopen(req, timeout=60) as r:
            self.size = int(r.headers["Content-Length"])

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else self.pos + off if whence == 1 else self.size + off
        return self.pos

    def readinto(self, b):
        if self.pos >= self.size or len(b) == 0:
            return 0
        end = min(self.pos + len(b), self.size) - 1
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}",
                                                        "User-Agent": "sidestore-source-generator"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        b[:len(data)] = data
        self.pos += len(data)
        return len(data)


def inspect_ipa(url):
    zf = zipfile.ZipFile(io.BufferedReader(HTTPRangeFile(url), buffer_size=1 << 16))
    plist_name = next(n for n in zf.namelist() if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n))
    info = plistlib.loads(zf.read(plist_name))
    return {
        "bundleIdentifier": info["CFBundleIdentifier"],
        "version": info["CFBundleShortVersionString"],
        "buildVersion": str(info.get("CFBundleVersion", info["CFBundleShortVersionString"])),
        "minOSVersion": info.get("MinimumOSVersion"),
    }


def clean_notes(body, tag):
    body = (body or "").replace("\r\n", "\n")
    m = re.search(r"What's new:\s*(.*)", body, re.S)
    notes = (m.group(1) if m else body).strip()
    notes = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", notes)  # strip markdown links
    return f"YTKACE {tag}\n\n{notes}".strip()


def main():
    cache = {}
    if os.path.exists(OUT):
        try:
            for app in json.load(open(OUT)).get("apps", []):
                for v in app.get("versions", []):
                    cache[v["downloadURL"]] = v
        except Exception as e:  # corrupt/old file: rebuild from scratch
            print(f"ignoring existing {OUT}: {e}", file=sys.stderr)

    releases = [r for r in gh_api(f"/repos/{UPSTREAM}/releases?per_page=30")
                if not r["draft"] and not r["prerelease"]]

    versions, bundle_id = [], None
    for rel in releases:
        ipa = next((a for a in rel["assets"]
                    if a["name"].endswith(".ipa") and "ios16" not in a["name"].lower()), None)
        if not ipa:
            continue
        url = ipa["browser_download_url"]
        if url in cache and cache[url].get("size") == ipa["size"]:
            meta = {k: cache[url][k] for k in ("version", "buildVersion", "minOSVersion") if k in cache[url]}
            meta["bundleIdentifier"] = bundle_id or "com.google.ios.youtube"
        else:
            print(f"inspecting {ipa['name']}", file=sys.stderr)
            try:
                meta = inspect_ipa(url)
            except Exception as e:
                print(f"  skipped: {e}", file=sys.stderr)
                continue
        bundle_id = bundle_id or meta["bundleIdentifier"]
        if meta["bundleIdentifier"] != bundle_id:
            continue  # a different app slipped in; never mix bundle IDs
        if any(v["version"] == meta["version"] and v["buildVersion"] == meta["buildVersion"] for v in versions):
            continue  # same YouTube build re-released; keep the newest only
        v = {
            "version": meta["version"],
            "buildVersion": meta["buildVersion"],
            "date": rel["published_at"],
            "localizedDescription": clean_notes(rel["body"], rel["tag_name"]),
            "downloadURL": url,
            "size": ipa["size"],
        }
        if meta.get("minOSVersion"):
            v["minOSVersion"] = meta["minOSVersion"]
        versions.append(v)
        if len(versions) >= MAX_VERSIONS:
            break

    if not versions:
        sys.exit("no usable releases found; leaving existing source untouched")

    latest = versions[0]
    source = {
        "name": "YTKACE",
        "identifier": "io.github.kituals.ytkace-source",
        "subtitle": "Auto-updated from itzzace/ytkace releases",
        "description": "Unofficial source that mirrors the latest YTKACE IPA from GitHub releases.",
        "iconURL": f"{RAW}/SafariExtension/Resources/images/icon-512.png",
        "website": f"https://github.com/{UPSTREAM}",
        "tintColor": "#FF0033",
        "featuredApps": [bundle_id],
        "apps": [{
            "name": "YTKACE",
            "bundleIdentifier": bundle_id,
            "developerName": "itzzace",
            "subtitle": "YouTube enhancer with SponsorBlock, downloads and more",
            "localizedDescription": (
                "YTKACE is a free, open-source YouTube enhancer and downloader for iOS with "
                "SponsorBlock, background playback, player controls, and interface customization "
                "including liquid glass.\n\nThe version shown is the bundled YouTube version; the "
                "YTKACE version is in each release's notes."),
            "iconURL": f"{RAW}/SafariExtension/Resources/images/icon-512.png",
            "tintColor": "#FF0033",
            "category": "entertainment",
            "screenshots": [f"{RAW}/screenshots/source/{s}.jpg" if s != "video-player"
                            else f"{RAW}/screenshots/source/{s}.png" for s in SCREENSHOTS],
            "versions": versions,
            # Legacy fields for older SideStore/AltStore builds
            "version": latest["version"],
            "versionDate": latest["date"],
            "versionDescription": latest["localizedDescription"],
            "downloadURL": latest["downloadURL"],
            "size": latest["size"],
            "appPermissions": {"entitlements": [], "privacy": {}},
        }],
        "news": [],
    }

    with open(OUT, "w") as f:
        json.dump(source, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"wrote {OUT}: latest {latest['version']} ({versions[0]['localizedDescription'].splitlines()[0]})",
          file=sys.stderr)


if __name__ == "__main__":
    main()
