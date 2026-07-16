#!/usr/bin/env python
"""
Douyin Video Parser & Downloader
Usage: python douyin.py <share_link>
Example: python douyin.py https://v.douyin.com/N3qrI1NScr4/
"""

import re
import json
import sys
import os
import urllib.request
import urllib.error
import urllib.parse
import ssl
from datetime import datetime


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """A redirect handler that does NOT follow redirects."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DouyinParser:
    """Parse douyin share links and download watermark-free videos."""

    MOBILE_UA = (
        "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
        "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
    )

    def __init__(self, quiet=False):
        self.quiet = quiet

    def log(self, msg):
        if not self.quiet:
            print(f"  {msg}")

    def http_get(self, url, headers=None, follow_redirect=True):
        """HTTP GET, optionally following redirects."""
        if headers is None:
            headers = {}
        headers.setdefault("User-Agent", self.MOBILE_UA)

        ctx = ssl.create_default_context()

        if not follow_redirect:
            # Use opener that doesn't follow redirects
            opener = urllib.request.build_opener(NoRedirectHandler())
            req = urllib.request.Request(url, headers=headers)
            try:
                resp = opener.open(req, timeout=15)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")
                return {"status": e.code, "body": body, "url": url, "headers": dict(e.headers)}
            except Exception as e:
                return {"status": 0, "body": str(e), "url": url, "headers": {}}

            body = resp.read().decode("utf-8", errors="replace")
            result = {"status": resp.status, "url": resp.url if hasattr(resp, 'url') else url,
                      "headers": dict(resp.headers), "body": body}
            resp.close()
            return result

        # Follow redirects manually (up to 10)
        current_url = url
        for _ in range(10):
            req = urllib.request.Request(current_url, headers=headers)
            try:
                resp = urllib.request.urlopen(req, context=ctx, timeout=15)
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")
                return {"status": e.code, "body": body, "url": current_url, "headers": dict(e.headers)}
            except Exception as e:
                return {"status": 0, "body": str(e), "url": current_url, "headers": {}}

            if resp.status in (301, 302, 303, 307, 308):
                location = resp.headers.get("Location") or resp.headers.get("location")
                if location:
                    current_url = urllib.parse.urljoin(current_url, location)
                    resp.close()
                    continue

            body = resp.read().decode("utf-8", errors="replace")
            result = {"status": resp.status, "url": resp.url if hasattr(resp, 'url') else current_url,
                      "headers": dict(resp.headers), "body": body}
            resp.close()
            return result

        return {"status": -1, "body": "Too many redirects", "url": current_url, "headers": {}}

    def extract_json(self, content, marker):
        """Extract JSON object from JavaScript assignment using brace counting."""
        start = content.find(marker)
        if start == -1:
            return None
        start += len(marker)
        while start < len(content) and content[start] in ' \t\n\r':
            start += 1
        if start >= len(content) or content[start] != '{':
            return None

        depth = 0
        i = start
        in_str = False
        esc = False
        while i < len(content):
            c = content[i]
            if esc:
                esc = False
                i += 1
                continue
            if c == '\\':
                esc = True
                i += 1
                continue
            if c == '"' and not esc:
                in_str = not in_str
                i += 1
                continue
            if in_str:
                i += 1
                continue
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    i += 1
                    break
            i += 1

        try:
            return json.loads(content[start:i])
        except json.JSONDecodeError:
            return None

    def resolve_share_link(self, share_url):
        """Follow v.douyin.com short link to get the SSR page URL."""
        self.log(f"Resolving share link: {share_url[:60]}...")
        result = self.http_get(share_url, follow_redirect=False)
        location = result["headers"].get("Location") or result["headers"].get("location")
        if location:
            self.log(f"-> Redirected to: {location[:80]}...")
            return location
        # Try following
        result = self.http_get(share_url, follow_redirect=True)
        final_url = result.get("url", "")
        if "iesdouyin.com" in final_url:
            return final_url
        return None

    def parse_video_page(self, url):
        """Fetch and parse the SSR video page, extract metadata."""
        self.log("Fetching video page...")
        result = self.http_get(url)
        if result["status"] != 200:
            print(f"Error: HTTP {result['status']}")
            return None

        content = result["body"]
        data = self.extract_json(content, 'window._ROUTER_DATA = ')
        if not data:
            print("Error: Could not extract ROUTER_DATA from page")
            return None

        try:
            item = data['loaderData']['video_(id)/page']['videoInfoRes']['item_list'][0]
        except (KeyError, IndexError, TypeError) as e:
            print(f"Error: Unexpected page structure - {e}")
            return None

        video = item.get('video', {})

        # Extract video_id from play_addr URLs
        video_id = None
        play_addr = video.get('play_addr', {})
        for u in play_addr.get('url_list', []):
            m = re.search(r'video_id=([a-zA-Z0-9]+)', u)
            if m:
                video_id = m.group(1)
                break

        if not video_id:
            print("Error: Could not extract video_id")
            return None

        # Extract cover image
        cover_url = None
        cover = video.get('cover', {})
        if cover.get('url_list'):
            cover_url = cover['url_list'][0]

        origin_cover_url = None
        origin_cover = video.get('origin_cover', {})
        if origin_cover.get('url_list'):
            origin_cover_url = origin_cover['url_list'][0]

        # Extract tags
        tags = []
        for t in item.get('text_extra', []):
            tag = t.get('hashtag_name', '')
            if tag:
                tags.append(tag)

        return {
            "aweme_id": item.get('aweme_id', ''),
            "desc": item.get('desc', ''),
            "create_time": item.get('create_time', 0),
            "duration_ms": video.get('duration', 0),
            "width": video.get('width', 0),
            "height": video.get('height', 0),
            "video_id": video_id,
            "cover_url": cover_url,
            "origin_cover_url": origin_cover_url,
            "tags": tags,
            "author": {
                "nickname": item.get('author', {}).get('nickname', ''),
                "unique_id": item.get('author', {}).get('unique_id', ''),
                "sec_uid": item.get('author', {}).get('sec_uid', ''),
                "signature": item.get('author', {}).get('signature', ''),
                "avatar_url": (item.get('author', {}).get('avatar_thumb', {}).get('url_list', [''])[0]),
            },
            "music": {
                "title": item.get('music', {}).get('title', ''),
                "author": item.get('music', {}).get('author', ''),
            },
        }

    def get_download_url(self, video_id, ratio=""):
        """Get the actual CDN download URL via the play (no-watermark) API."""
        params = f"video_id={video_id}"
        if ratio:
            params += f"&ratio={ratio}"
        else:
            params += "&line=0"

        api_url = f"https://aweme.snssdk.com/aweme/v1/play/?{params}"
        result = self.http_get(api_url, follow_redirect=False)
        location = result["headers"].get("Location") or result["headers"].get("location")
        return location

    def download_video(self, url, output_path):
        """Download video from CDN URL to local file."""
        self.log(f"Downloading to: {output_path}")
        headers = {
            "User-Agent": self.MOBILE_UA,
            "Referer": "https://www.douyin.com/",
        }
        req = urllib.request.Request(url, headers=headers)
        ctx = ssl.create_default_context()

        try:
            resp = urllib.request.urlopen(req, context=ctx, timeout=60)
        except Exception as e:
            print(f"Error downloading: {e}")
            return False

        total_size = int(resp.headers.get("Content-Length", 0))
        downloaded = 0
        chunk_size = 8192
        last_report = 0  # only update progress every 100KB

        with open(output_path, 'wb') as f:
            while True:
                chunk = resp.read(chunk_size)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                # Update progress only every 100KB or on completion
                if total_size > 0 and not self.quiet:
                    if downloaded - last_report >= 102400 or downloaded >= total_size:
                        last_report = downloaded
                        pct = downloaded * 100 // total_size
                        bar_len = 30
                        filled = bar_len * downloaded // total_size
                        bar = '#' * filled + '-' * (bar_len - filled)
                        print(f"\r  [{bar}] {pct}% ({downloaded//1024}/{total_size//1024} KB)", end='')
        resp.close()

        if not self.quiet:
            print()
            size_mb = os.path.getsize(output_path) / (1024 * 1024)
            print(f"  Done! {size_mb:.1f} MB saved.")
        return True

    def run(self, share_link, output_dir=".", filename=None):
        """Main entry: parse and download a douyin video."""
        print(f"\n{'='*60}")
        print(f"Douyin Video Parser")
        print(f"{'='*60}")

        # Step 1: Resolve share link
        page_url = self.resolve_share_link(share_link)
        if not page_url:
            print("Error: Could not resolve share link")
            return False

        # Step 2: Parse page for metadata
        info = self.parse_video_page(page_url)
        if not info:
            return False

        # Display info
        print(f"\n  Title:    {info['desc'][:60]}")
        print(f"  Author:   {info['author']['nickname']} (@{info['author']['unique_id']})")
        print(f"  Duration: {info['duration_ms']//1000}s ({info['duration_ms']//60000}:{(info['duration_ms']%60000)//1000:02d})")
        print(f"  Quality:  {info['width']}x{info['height']}")
        if info.get('tags'):
            print(f"  Tags:     {' '.join('#'+t for t in info['tags'])}")
        if info.get('music', {}).get('title'):
            print(f"  Music:    {info['music']['title'][:50]}")

        # Step 3: Get no-watermark download URL
        self.log("\nGetting no-watermark download URL...")
        download_url = self.get_download_url(info['video_id'])
        if not download_url:
            # Fallback to watermarked
            self.log("No-watermark failed, trying watermarked...")
            download_url = self.get_download_url(info['video_id'], ratio="720p")
            if not download_url:
                print("Error: Could not get download URL")
                return False

        self.log(f"Got CDN URL: {download_url[:80]}...")

        # Step 4: Generate filename and download
        if not filename:
            # Use first line of description, remove all special chars
            clean_desc = info['desc'].split('\n')[0].strip()
            safe_title = re.sub(r'[\\/*?:"<>|\n\r\t#]', '', clean_desc)[:40]
            timestamp = datetime.fromtimestamp(info['create_time']).strftime('%Y%m%d')
            filename = f"{safe_title}_{info['aweme_id']}.mp4"

        output_path = os.path.join(output_dir, filename)
        os.makedirs(output_dir, exist_ok=True)

        success = self.download_video(download_url, output_path)
        if success:
            # Also save info JSON
            json_path = output_path.rsplit('.', 1)[0] + '.json'
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(info, f, ensure_ascii=False, indent=2)
            if not self.quiet:
                print(f"  Info saved to: {json_path}")
        return success


def extract_douyin_url(text):
    """Extract v.douyin.com URL from share text (e.g. copied from app)."""
    m = re.search(r'https?://v\.douyin\.com/[a-zA-Z0-9]+/?', text)
    if m:
        url = m.group(0)
        if url != text.strip():
            print(f"从分享文本中提取链接: {url}")
        return url
    return None


def main():
    if len(sys.argv) < 2:
        # No arguments: either double-clicked or need help
        print(__doc__)
        print("-" * 60)
        try:
            raw_input = input("请输入抖音分享链接（直接粘贴整段分享文本即可）: ").strip()
            if not raw_input:
                print("未输入链接，退出。")
                input("按回车键关闭...")
                sys.exit(1)
            share_link = extract_douyin_url(raw_input)
            if not share_link:
                print(f"错误: 未找到有效的抖音链接")
                input("按回车键关闭...")
                sys.exit(1)
        except (EOFError, KeyboardInterrupt):
            print("\n退出。")
            sys.exit(1)
    else:
        raw_input = sys.argv[1]
        share_link = extract_douyin_url(raw_input)
        if not share_link:
            print(f"错误: 未找到有效的抖音链接")
            print(f"输入内容: {raw_input[:100]}...")
            sys.exit(1)

    output_dir = sys.argv[2] if len(sys.argv) > 2 else "downloads"

    parser = DouyinParser()
    success = parser.run(share_link, output_dir)

    # If double-clicked (no args), wait before closing
    if len(sys.argv) < 2:
        input("\n按回车键关闭...")
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
