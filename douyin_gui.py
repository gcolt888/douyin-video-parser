#!/usr/bin/env python
"""
Douyin Video Parser - GUI Version
依赖: 无需安装任何第三方库 (Python 内置 tkinter)
"""

import re
import json
import os
import ssl
import threading
import urllib.request
import urllib.error
import urllib.parse
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from datetime import datetime


# ============================================================
# 核心解析逻辑 (与命令行版相同)
# ============================================================

class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.0 Mobile/15E148 Safari/604.1"
)


def http_get(url, headers=None, follow_redirect=True):
    if headers is None:
        headers = {}
    headers.setdefault("User-Agent", MOBILE_UA)
    ctx = ssl.create_default_context()

    if not follow_redirect:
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


def extract_json(content, marker):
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


def extract_douyin_url(text):
    m = re.search(r'https?://v\.douyin\.com/[a-zA-Z0-9]+/?', text)
    return m.group(0) if m else None


def resolve_share_link(share_url):
    result = http_get(share_url, follow_redirect=False)
    location = result["headers"].get("Location") or result["headers"].get("location")
    if location:
        return location
    result = http_get(share_url, follow_redirect=True)
    final_url = result.get("url", "")
    if "iesdouyin.com" in final_url:
        return final_url
    return None


def parse_video_page(url):
    result = http_get(url)
    if result["status"] != 200:
        return None

    content = result["body"]
    data = extract_json(content, 'window._ROUTER_DATA = ')
    if not data:
        return None

    try:
        item = data['loaderData']['video_(id)/page']['videoInfoRes']['item_list'][0]
    except (KeyError, IndexError, TypeError):
        return None

    video = item.get('video', {})

    video_id = None
    play_addr = video.get('play_addr', {})
    for u in play_addr.get('url_list', []):
        m = re.search(r'video_id=([a-zA-Z0-9]+)', u)
        if m:
            video_id = m.group(1)
            break

    if not video_id:
        return None

    cover_url = None
    cover = video.get('cover', {})
    if cover.get('url_list'):
        cover_url = cover['url_list'][0]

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
        "tags": tags,
        "author": {
            "nickname": item.get('author', {}).get('nickname', ''),
            "unique_id": item.get('author', {}).get('unique_id', ''),
            "sec_uid": item.get('author', {}).get('sec_uid', ''),
            "signature": item.get('author', {}).get('signature', ''),
        },
        "music": {
            "title": item.get('music', {}).get('title', ''),
            "author": item.get('music', {}).get('author', ''),
        },
    }


def get_download_url(video_id):
    api_url = f"https://aweme.snssdk.com/aweme/v1/play/?video_id={video_id}&line=0"
    result = http_get(api_url, follow_redirect=False)
    location = result["headers"].get("Location") or result["headers"].get("location")
    return location


# ============================================================
# GUI
# ============================================================

class DouyinGUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("抖音视频下载器")
        self.root.geometry("560x620")
        self.root.resizable(False, False)

        # State
        self.video_info = None
        self.download_thread = None
        self.cancel_download = False

        # Parse icon (try to set if available)
        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass

        self._build_ui()

    def _build_ui(self):
        # ---- Title ----
        title = tk.Label(
            self.root, text="抖音视频解析下载器",
            font=("Microsoft YaHei", 16, "bold"), fg="#1a1a1a"
        )
        title.pack(pady=(15, 5))

        subtitle = tk.Label(
            self.root, text="粘贴抖音分享链接，一键下载无水印视频",
            font=("Microsoft YaHei", 9), fg="#888"
        )
        subtitle.pack(pady=(0, 15))

        # ---- URL Input Frame ----
        url_frame = ttk.LabelFrame(self.root, text=" 视频链接 ", padding=10)
        url_frame.pack(fill=tk.X, padx=20, pady=(0, 10))

        self.url_text = tk.Text(url_frame, height=4, font=("Microsoft YaHei", 10),
                                wrap=tk.WORD, relief=tk.SOLID, borderwidth=1)
        self.url_text.pack(fill=tk.X)
        self.url_text.insert("1.0", "")
        # Placeholder hint
        self._add_placeholder(self.url_text, "在这里粘贴抖音分享链接，整段粘贴即可...")

        btn_frame = tk.Frame(url_frame)
        btn_frame.pack(fill=tk.X, pady=(8, 0))

        self.parse_btn = tk.Button(
            btn_frame, text="🔍 解析视频信息", font=("Microsoft YaHei", 10),
            bg="#1677ff", fg="white", activebackground="#0958d9",
            activeforeground="white", relief=tk.FLAT, cursor="hand2",
            padx=20, pady=6, command=self._on_parse
        )
        self.parse_btn.pack(side=tk.LEFT, padx=(0, 10))

        self.clear_btn = tk.Button(
            btn_frame, text="清空", font=("Microsoft YaHei", 9),
            relief=tk.FLAT, cursor="hand2", command=self._on_clear
        )
        self.clear_btn.pack(side=tk.LEFT)

        # ---- Video Info Frame ----
        info_frame = ttk.LabelFrame(self.root, text=" 视频信息 ", padding=10)
        info_frame.pack(fill=tk.X, padx=20, pady=(0, 10))

        self.info_tree = ttk.Treeview(info_frame, columns=("key", "value"),
                                       show="headings", height=6)
        self.info_tree.heading("key", text="项目")
        self.info_tree.heading("value", text="内容")
        self.info_tree.column("key", width=100, anchor="e")
        self.info_tree.column("value", width=380, anchor="w")
        self.info_tree.pack(fill=tk.X)

        # ---- Save Path Frame ----
        path_frame = ttk.LabelFrame(self.root, text=" 保存位置 ", padding=10)
        path_frame.pack(fill=tk.X, padx=20, pady=(0, 10))

        path_inner = tk.Frame(path_frame)
        path_inner.pack(fill=tk.X)

        self.path_var = tk.StringVar(value=os.path.join(os.getcwd(), "downloads"))
        self.path_entry = tk.Entry(
            path_inner, textvariable=self.path_var,
            font=("Microsoft YaHei", 9), relief=tk.SOLID, borderwidth=1
        )
        self.path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=3)

        self.browse_btn = tk.Button(
            path_inner, text="浏览...", font=("Microsoft YaHei", 9),
            relief=tk.FLAT, cursor="hand2", padx=10,
            command=self._on_browse
        )
        self.browse_btn.pack(side=tk.RIGHT, padx=(5, 0))

        # ---- Download Button ----
        self.download_btn = tk.Button(
            self.root, text="⬇  下载无水印视频", font=("Microsoft YaHei", 12, "bold"),
            bg="#52c41a", fg="white", activebackground="#389e0d",
            activeforeground="white", relief=tk.FLAT, cursor="hand2",
            padx=30, pady=10, state=tk.DISABLED, command=self._on_download
        )
        self.download_btn.pack(pady=(5, 5))

        # ---- Progress Bar ----
        self.progress_var = tk.DoubleVar()
        self.progress_bar = ttk.Progressbar(
            self.root, variable=self.progress_var, maximum=100, mode='determinate'
        )
        self.progress_bar.pack(fill=tk.X, padx=20, pady=(0, 5))

        # ---- Status Label ----
        self.status_var = tk.StringVar(value="就绪 — 请粘贴抖音分享链接")
        self.status_label = tk.Label(
            self.root, textvariable=self.status_var,
            font=("Microsoft YaHei", 9), fg="#666"
        )
        self.status_label.pack(pady=(0, 10))

    def _add_placeholder(self, text_widget, placeholder):
        """Add click-to-clear placeholder to text widget."""
        text_widget.bind("<FocusIn>", lambda e: self._on_focus_in(text_widget, placeholder))
        text_widget.bind("<FocusOut>", lambda e: self._on_focus_out(text_widget, placeholder))
        text_widget.configure(fg="#aaa")
        text_widget._placeholder = placeholder

    def _on_focus_in(self, widget, placeholder):
        if widget.get("1.0", "end-1c") == placeholder:
            widget.delete("1.0", tk.END)
            widget.configure(fg="#000")

    def _on_focus_out(self, widget, placeholder):
        if not widget.get("1.0", "end-1c").strip():
            widget.insert("1.0", placeholder)
            widget.configure(fg="#aaa")

    def _on_clear(self):
        self.url_text.delete("1.0", tk.END)
        self._on_focus_out(self.url_text, self.url_text._placeholder)
        self._clear_info()

    def _clear_info(self):
        self.video_info = None
        for row in self.info_tree.get_children():
            self.info_tree.delete(row)
        self.download_btn.configure(state=tk.DISABLED)
        self.progress_var.set(0)

    def _show_info(self, info):
        """Display parsed video info in tree view."""
        for row in self.info_tree.get_children():
            self.info_tree.delete(row)

        dur = info['duration_ms']
        dur_str = f"{dur//60000}:{(dur%60000)//1000:02d}" if dur else "未知"

        items = [
            ("标题", info['desc'].split('\n')[0] if info['desc'] else "未知"),
            ("作者", f"{info['author']['nickname']} (@{info['author']['unique_id']})"),
            ("时长", f"{dur_str} ({dur//1000}秒)"),
            ("画质", f"{info['width']}×{info['height']}" if info['width'] else "未知"),
        ]
        if info.get('tags'):
            items.append(("标签", ", ".join(f"#{t}" for t in info['tags'])))
        if info.get('music', {}).get('title'):
            items.append(("音乐", info['music']['title'][:40]))

        for key, val in items:
            self.info_tree.insert("", tk.END, values=(key, val))

        self.video_info = info
        self.download_btn.configure(state=tk.NORMAL)
        self.status_var.set(f"解析完成 — 点击下载按钮保存视频")

    def _on_parse(self):
        """Parse button callback."""
        raw_text = self.url_text.get("1.0", "end-1c").strip()
        # Ignore placeholder
        if hasattr(self.url_text, '_placeholder') and raw_text == self.url_text._placeholder:
            messagebox.showwarning("提示", "请先粘贴抖音分享链接")
            return

        share_link = extract_douyin_url(raw_text)
        if not share_link:
            messagebox.showerror("错误", "未找到有效的抖音链接 (v.douyin.com)")
            return

        self.status_var.set("正在解析...")
        self.parse_btn.configure(state=tk.DISABLED, text="解析中...")
        self.root.update()

        try:
            page_url = resolve_share_link(share_link)
            if not page_url:
                messagebox.showerror("错误", "无法解析分享链接，请检查链接是否有效")
                self.status_var.set("解析失败")
                return

            info = parse_video_page(page_url)
            if not info:
                messagebox.showerror("错误", "无法获取视频信息，链接可能已失效")
                self.status_var.set("解析失败")
                return

            self._show_info(info)
        except Exception as e:
            messagebox.showerror("错误", f"解析出错: {e}")
            self.status_var.set("解析失败")
        finally:
            self.parse_btn.configure(state=tk.NORMAL, text="🔍 解析视频信息")

    def _on_browse(self):
        """Browse for download directory."""
        folder = filedialog.askdirectory(title="选择保存目录", initialdir=self.path_var.get())
        if folder:
            self.path_var.set(folder)

    def _on_download(self):
        """Download button callback."""
        if not self.video_info:
            return

        save_dir = self.path_var.get()
        if not os.path.exists(save_dir):
            try:
                os.makedirs(save_dir)
            except Exception as e:
                messagebox.showerror("错误", f"无法创建目录: {e}")
                return

        # Generate filename
        clean_desc = self.video_info['desc'].split('\n')[0].strip()
        safe_title = re.sub(r'[\\/*?:"<>|\n\r\t#]', '', clean_desc)[:40]
        filename = f"{safe_title}_{self.video_info['aweme_id']}.mp4"
        output_path = os.path.join(save_dir, filename)

        # Check if file exists
        if os.path.exists(output_path):
            if not messagebox.askyesno("文件已存在", f"文件已存在:\n{filename}\n\n是否覆盖？"):
                return

        self.download_btn.configure(state=tk.DISABLED, text="下载中...")
        self.progress_var.set(0)
        self.cancel_download = False
        self.status_var.set("正在获取下载链接...")
        self.root.update()

        def download_thread():
            try:
                # Get download URL
                download_url = get_download_url(self.video_info['video_id'])
                if not download_url:
                    self.root.after(0, lambda: messagebox.showerror("错误", "无法获取下载链接"))
                    self.root.after(0, self._download_done, False)
                    return

                self.root.after(0, lambda: self.status_var.set("正在下载视频..."))

                # Download with progress
                headers = {"User-Agent": MOBILE_UA, "Referer": "https://www.douyin.com/"}
                req = urllib.request.Request(download_url, headers=headers)
                ctx = ssl.create_default_context()
                resp = urllib.request.urlopen(req, context=ctx, timeout=120)
                total_size = int(resp.headers.get("Content-Length", 0))
                downloaded = 0

                with open(output_path, 'wb') as f:
                    while True:
                        if self.cancel_download:
                            resp.close()
                            self.root.after(0, lambda: self.status_var.set("已取消"))
                            self.root.after(0, self._download_done, False)
                            return

                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)

                        if total_size > 0:
                            pct = downloaded * 100 / total_size
                            self.root.after(0, lambda p=pct: self.progress_var.set(p))
                            mb_done = downloaded / (1024 * 1024)
                            mb_total = total_size / (1024 * 1024)
                            self.root.after(0, lambda d=mb_done, t=mb_total:
                                            self.status_var.set(
                                                f"下载中... {d:.1f}MB / {t:.1f}MB ({pct:.0f}%)"
                                            ))

                resp.close()

                # Save JSON info
                json_path = output_path.rsplit('.', 1)[0] + '.json'
                with open(json_path, 'w', encoding='utf-8') as f:
                    json.dump(self.video_info, f, ensure_ascii=False, indent=2)

                size_mb = os.path.getsize(output_path) / (1024 * 1024)
                self.root.after(0, lambda: messagebox.showinfo(
                    "下载完成",
                    f"视频已保存到:\n{output_path}\n\n大小: {size_mb:.1f} MB"
                ))
                self.root.after(0, lambda: self.status_var.set(f"下载完成! {size_mb:.1f}MB → {filename}"))
                self.root.after(0, self._download_done, True)

            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("下载错误", f"{e}"))
                self.root.after(0, self._download_done, False)

        self.download_thread = threading.Thread(target=download_thread, daemon=True)
        self.download_thread.start()

    def _download_done(self, success):
        self.download_btn.configure(
            state=tk.NORMAL,
            text="⬇  下载无水印视频" if not success else "⬇  再下一遍"
        )
        if success:
            self.progress_var.set(100)

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = DouyinGUI()
    app.run()
