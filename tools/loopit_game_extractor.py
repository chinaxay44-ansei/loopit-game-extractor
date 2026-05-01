#!/usr/bin/env python3
"""
Extract Loopit WebView mini-game bundles from a local app data dump.

Typical workflow:
  1. Pull app data from an Android emulator/device:
     python tools/loopit_game_extractor.py pull --adb "E:\\MuMuPlayer\\nx_main\\adb.exe" --serial 127.0.0.1:16384

  2. Extract games from the pulled data:
     python tools/loopit_game_extractor.py extract --appdata loopit_appdata --out loopit_games

  3. Preview locally:
     python tools/loopit_game_extractor.py serve --out loopit_games --port 8766

The script intentionally avoids printing cookies, access tokens, phone numbers,
or database rows. It only prints URLs and local paths for game assets.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import pathlib
import posixpath
import re
import shutil
import socketserver
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Iterable


PACKAGE = "com.seedleap.loopitappcn"
CDN_HOST = "cdn.loopit.com.cn"
GAME_INDEX_RE = re.compile(
    rb"https://cdn\.loopit\.com\.cn/public/game/[A-Za-z0-9_-]+/[0-9]+/workspace/dist/index\.html"
)
GAME_ASSET_RE = re.compile(
    r"https://cdn\.loopit\.com\.cn/public/game/([^\x00\s\"'<>]+?\.(?:png|jpg|jpeg|webp|gif|svg|mp3|wav|ogg|json|js|css|html))",
    re.IGNORECASE,
)
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass(frozen=True)
class DownloadResult:
    status: str
    url: str
    size: int | None
    path: pathlib.Path | None
    error: str | None = None


def log(message: str) -> None:
    print(message, flush=True)


def run(cmd: list[str], *, cwd: pathlib.Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def pull_appdata(args: argparse.Namespace) -> None:
    out = pathlib.Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    adb = args.adb
    serial_args = ["-s", args.serial] if args.serial else []

    log("Creating app data archive on device...")
    remote_tar = "/sdcard/loopit_appdata.tar"
    shell_cmd = (
        f"cd /data/user/0/{PACKAGE} && "
        "tar -cf /sdcard/loopit_appdata.tar "
        "app_webview cache code_cache databases files shared_prefs"
    )
    run([adb, *serial_args, "root"])
    run([adb, *serial_args, "shell", shell_cmd])

    local_tar = out.with_suffix(".tar")
    log(f"Pulling archive to {local_tar}...")
    run([adb, *serial_args, "pull", remote_tar, str(local_tar)])

    if out.exists() and args.clean:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    log(f"Extracting to {out}...")
    with tarfile.open(local_tar, "r") as tf:
        tf.extractall(out)
    log("Done.")


def read_rkstorage_value(appdata: pathlib.Path, key: str) -> str | None:
    db = appdata / "databases" / "RKStorage"
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(str(db))
        cur = con.cursor()
        cur.execute("select value from catalystLocalStorage where key=?", (key,))
        row = cur.fetchone()
        con.close()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def get_cdn_cookie_header(appdata: pathlib.Path) -> str | None:
    raw = read_rkstorage_value(appdata, "cdn_cookies")
    if not raw:
        return None
    try:
        cookies = json.loads(raw)
    except json.JSONDecodeError:
        return None

    if isinstance(cookies, dict):
        if "cookies" in cookies:
            cookies = cookies["cookies"]
        else:
            cookies = [{"Name": name, "Value": value} for name, value in cookies.items()]
    if isinstance(cookies, str):
        return cookies if "=" in cookies else None
    if not isinstance(cookies, list):
        return None

    parts: list[str] = []
    for cookie in cookies:
        if isinstance(cookie, str):
            if "=" in cookie:
                parts.append(cookie)
            continue
        if not isinstance(cookie, dict):
            continue
        name = cookie.get("Name") or cookie.get("name")
        value = cookie.get("Value") or cookie.get("value")
        if name and value:
            parts.append(f"{name}={value}")
    return "; ".join(parts) if parts else None


def request_headers(appdata: pathlib.Path) -> dict[str, str]:
    headers = {
        "User-Agent": "Mozilla/5.0 Android WebView Loopit",
        "Referer": "https://loopit.com.cn/",
    }
    cookie = get_cdn_cookie_header(appdata)
    if cookie:
        headers["Cookie"] = cookie
    return headers


def iter_files(root: pathlib.Path) -> Iterable[pathlib.Path]:
    if not root.exists():
        return
    for path in root.rglob("*"):
        if path.is_file():
            yield path


def find_index_urls(appdata: pathlib.Path) -> list[str]:
    urls: set[str] = set()
    search_roots = [appdata / "cache", appdata / "app_webview"]
    for root in search_roots:
        for path in iter_files(root):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            for match in GAME_INDEX_RE.finditer(data):
                urls.add(match.group(0).decode("ascii", "ignore"))
    return sorted(urls)


def local_path_for_url(out: pathlib.Path, url: str) -> pathlib.Path:
    marker = "/public/game/"
    if marker in url:
        rel = url.split(marker, 1)[1]
    else:
        parsed = urllib.parse.urlparse(url)
        rel = parsed.path.lstrip("/")
    rel = urllib.parse.unquote(rel).replace("/", os.sep)
    return out / rel


def download(url: str, out: pathlib.Path, headers: dict[str, str], overwrite: bool = False) -> DownloadResult:
    dest = local_path_for_url(out, url)
    if dest.exists() and not overwrite:
        return DownloadResult("cached", url, dest.stat().st_size, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as response:
            data = response.read()
        dest.write_bytes(data)
        return DownloadResult("ok", url, len(data), dest)
    except Exception as exc:  # noqa: BLE001 - tool should keep going
        return DownloadResult("err", url, None, dest, str(exc))


def refs_from_html(html_path: pathlib.Path, index_url: str) -> list[str]:
    text = html_path.read_text("utf-8", "replace")
    base = index_url.rsplit("/", 1)[0] + "/"
    refs = re.findall(r"""(?:src|href)=['"]([^'"]+)['"]""", text)
    return [
        urllib.parse.urljoin(base, ref)
        for ref in refs
        if ref and not ref.startswith("data:") and CDN_HOST in urllib.parse.urljoin(base, ref)
    ]


def dist_base_for_js(out: pathlib.Path, js_path: pathlib.Path) -> str | None:
    rel = js_path.relative_to(out).as_posix()
    if "/assets/" in rel:
        prefix = rel.split("/assets/", 1)[0] + "/"
    else:
        prefix = posixpath.dirname(rel) + "/"
    if not prefix:
        return None
    return f"https://{CDN_HOST}/public/game/{prefix}"


def refs_from_js(out: pathlib.Path, js_path: pathlib.Path) -> list[str]:
    text = js_path.read_text("utf-8", "replace")
    dist_base = dist_base_for_js(out, js_path)
    if not dist_base:
        return []

    refs: set[str] = set()
    asset_path = r"(?:image|music|sound_effect|sprite|tts|video)/[A-Za-z0-9_@./%+\-]+\.(?:png|jpg|jpeg|webp|gif|svg|mp3|wav|ogg|json)"
    for match in re.finditer(asset_path, text, re.IGNORECASE):
        refs.add(urllib.parse.urljoin(dist_base + "assets/", match.group(0)))

    vite_asset = r"assets/(?:image|music|sound_effect|sprite|tts|video)/[A-Za-z0-9_@./%+\-]+\.(?:png|jpg|jpeg|webp|gif|svg|mp3|wav|ogg|json)"
    for match in re.finditer(vite_asset, text, re.IGNORECASE):
        refs.add(urllib.parse.urljoin(dist_base, match.group(0)))

    chunk_path = r"(?:\./)?[A-Za-z0-9_-]+\.(?:js|css)"
    for match in re.finditer(chunk_path, text):
        token = match.group(0)
        if token.startswith("./"):
            refs.add(urllib.parse.urljoin(dist_base + "assets/", token))

    return sorted(refs)


def copy_cached_assets(appdata: pathlib.Path, out: pathlib.Path) -> int:
    cache_data = appdata / "cache" / "WebView" / "Default" / "HTTP Cache" / "Cache_Data"
    copied = 0
    if not cache_data.exists():
        return copied

    for path in cache_data.iterdir():
        if not path.is_file():
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue

        body_start = data.find(PNG_MAGIC)
        if body_start < 0:
            body_start = find_probable_body_start(data)
        if body_start < 0:
            continue

        head = data[:body_start].decode("latin1", "ignore")
        match = GAME_ASSET_RE.search(head)
        if not match:
            continue
        url = f"https://{CDN_HOST}/public/game/{match.group(1)}"
        dest = local_path_for_url(out, url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            dest.write_bytes(data[body_start:])
            copied += 1
    return copied


def find_probable_body_start(data: bytes) -> int:
    signatures = [b"\xff\xd8\xff", b"ID3", b"OggS", b"RIFF", b"<svg", b"{", b"["]
    for sig in signatures:
        pos = data.find(sig)
        if pos >= 0:
            return pos
    return -1


def summarize(out: pathlib.Path, results: list[DownloadResult], copied_cache_assets: int) -> dict[str, object]:
    files = [path for path in out.rglob("*") if path.is_file()]
    ext_counts: dict[str, int] = {}
    for path in files:
        ext = path.suffix.lower() or "(none)"
        ext_counts[ext] = ext_counts.get(ext, 0) + 1

    games = sorted(
        {
            path.relative_to(out).parts[0]
            for path in files
            if len(path.relative_to(out).parts) > 1
            and path.relative_to(out).parts[0] != "public"
            and path.name != "index.html"
        }
    )
    write_preview_index(out)
    report = {
        "games": games,
        "file_count": len(files),
        "extensions": dict(sorted(ext_counts.items())),
        "download_ok": sum(1 for item in results if item.status == "ok"),
        "download_cached": sum(1 for item in results if item.status == "cached"),
        "download_err": sum(1 for item in results if item.status == "err"),
        "cache_assets_copied": copied_cache_assets,
    }
    (out / "extraction_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    return report


def write_preview_index(out: pathlib.Path) -> None:
    entries = []
    for index in sorted(out.rglob("index.html")):
        if index.parent == out:
            continue
        rel = index.relative_to(out).as_posix()
        parts = index.relative_to(out).parts
        game_id = parts[0] if parts else rel
        task_id = parts[1] if len(parts) > 1 else ""
        entries.append((game_id, task_id, rel))

    lines = [
        "<!doctype html>",
        '<meta charset="utf-8">',
        "<title>Loopit Games</title>",
        "<style>",
        "body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:32px;line-height:1.5}",
        "a{color:#0b57d0;text-decoration:none}a:hover{text-decoration:underline}",
        "code{background:#f3f4f6;padding:2px 5px;border-radius:4px}",
        "li{margin:10px 0}",
        "</style>",
        "<h1>Loopit Games</h1>",
        "<p>Extracted game entries. Open DevTools to inspect bundled JS/CSS/assets.</p>",
        "<ol>",
    ]
    for game_id, task_id, rel in entries:
        label = f"{game_id} / {task_id}" if task_id else game_id
        lines.append(f'<li><a href="{rel}">{label}</a><br><code>{rel}</code></li>')
    lines.extend(["</ol>", ""])
    (out / "index.html").write_text("\n".join(lines), "utf-8")


def extract(args: argparse.Namespace) -> None:
    appdata = pathlib.Path(args.appdata).resolve()
    out = pathlib.Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    headers = request_headers(appdata)

    index_urls = set(find_index_urls(appdata))
    for url in args.url or []:
        index_urls.add(url)
    if not index_urls:
        raise SystemExit("No game index URLs found. Pass --url or pull/open games in the app first.")

    log(f"Found {len(index_urls)} game index URL(s).")
    results: list[DownloadResult] = []
    queue: list[str] = sorted(index_urls)
    seen: set[str] = set()

    while queue:
        url = queue.pop(0)
        if url in seen or CDN_HOST not in url:
            continue
        seen.add(url)
        result = download(url, out, headers, overwrite=args.overwrite)
        results.append(result)
        if result.status == "err":
            continue

        path = result.path
        if not path:
            continue
        suffix = path.suffix.lower()
        if suffix == ".html":
            queue.extend(ref for ref in refs_from_html(path, url) if ref not in seen)
        elif suffix == ".js":
            queue.extend(ref for ref in refs_from_js(out, path) if ref not in seen)

    copied = copy_cached_assets(appdata, out)
    report = summarize(out, results, copied)

    log(f"Output: {out}")
    log(f"Games: {len(report['games'])}")
    log(f"Files: {report['file_count']} ({report['extensions']})")
    log(f"Downloaded: ok={report['download_ok']} cached={report['download_cached']} err={report['download_err']}")
    log(f"Recovered from WebView cache: {copied}")
    log(f"Report: {out / 'extraction_report.json'}")


def serve(args: argparse.Namespace) -> None:
    out = pathlib.Path(args.out).resolve()
    if not out.exists():
        raise SystemExit(f"Output directory does not exist: {out}")
    os.chdir(out)
    handler = http.server.SimpleHTTPRequestHandler
    with socketserver.TCPServer((args.host, args.port), handler) as httpd:
        log(f"Serving {out}")
        log(f"URL: http://{args.host}:{args.port}/")
        httpd.serve_forever()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract Loopit WebView game code and assets.")
    sub = parser.add_subparsers(dest="command", required=True)

    pull_cmd = sub.add_parser("pull", help="Pull Loopit app data from an Android device/emulator.")
    pull_cmd.add_argument("--adb", default="adb", help="Path to adb executable.")
    pull_cmd.add_argument("--serial", help="ADB serial, for example 127.0.0.1:16384.")
    pull_cmd.add_argument("--out", default="loopit_appdata", help="Output appdata directory.")
    pull_cmd.add_argument("--clean", action="store_true", help="Delete existing output appdata directory before extracting.")
    pull_cmd.set_defaults(func=pull_appdata)

    extract_cmd = sub.add_parser("extract", help="Extract/download games from a local appdata dump.")
    extract_cmd.add_argument("--appdata", default="loopit_appdata", help="Local appdata directory.")
    extract_cmd.add_argument("--out", default="loopit_games", help="Output directory for game files.")
    extract_cmd.add_argument("--url", action="append", help="Extra index.html URL to fetch. Can be repeated.")
    extract_cmd.add_argument("--overwrite", action="store_true", help="Redownload files even if they already exist.")
    extract_cmd.set_defaults(func=extract)

    serve_cmd = sub.add_parser("serve", help="Serve extracted games with a local HTTP server.")
    serve_cmd.add_argument("--out", default="loopit_games", help="Output directory to serve.")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", default=8766, type=int)
    serve_cmd.set_defaults(func=serve)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
