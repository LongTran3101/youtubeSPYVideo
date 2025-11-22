import tkinter as tk
from tkinter import messagebox, scrolledtext, filedialog
from urllib.parse import urlparse, parse_qs
import tempfile
import os
import glob
import shutil
import re

# Try imports
try:
    from youtube_transcript_api import YouTubeTranscriptApi, NoTranscriptFound, TranscriptsDisabled
    HAVE_YTTRANS = True
except Exception:
    HAVE_YTTRANS = False

try:
    import yt_dlp
    HAVE_YTDLP = True
except Exception:
    yt_dlp = None
    HAVE_YTDLP = False

# ----------------- Utilities -----------------
def get_video_id(url):
    parsed = urlparse(url)
    hostname = (parsed.hostname or "").lower()
    if "youtu.be" in hostname:
        return parsed.path.lstrip("/")
    if "youtube.com" in hostname or "youtube-nocookie.com" in hostname:
        return parse_qs(parsed.query).get("v", [None])[0]
    return None

def try_youtube_transcript_api(video_id):
    """Try youtube-transcript-api (if available). Return list of dicts or None."""
    if not HAVE_YTTRANS:
        return None
    langs = ["en", "en-US", "en-GB", "auto"]
    last_exc = None
    for lang in langs:
        try:
            data = YouTubeTranscriptApi.get_transcript(video_id, languages=[lang])
            return data
        except NoTranscriptFound as e:
            last_exc = e
            continue
        except TranscriptsDisabled:
            # caller will handle
            raise
        except Exception as e:
            last_exc = e
            continue
    return None

def try_yt_dlp_download(video_url, lang='en'):
    """Download subtitles via yt-dlp. Return path to subtitle file or None."""
    if not HAVE_YTDLP:
        raise RuntimeError("yt-dlp not installed. Run: pip install yt-dlp")

    tmpdir = tempfile.mkdtemp(prefix="yt_subs_")
    ydl_opts = {
        'skip_download': True,
        'writesubtitles': True,
        'writeautomaticsub': True,
        'subtitlesformat': 'srt',
        'subtitleslangs': [lang],
        'outtmpl': os.path.join(tmpdir, '%(id)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.extract_info(video_url, download=False)
            ydl.download([video_url])
    except Exception as e:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise

    matches = glob.glob(os.path.join(tmpdir, "*.srt"))
    if not matches:
        matches = glob.glob(os.path.join(tmpdir, "*.vtt"))
    if not matches:
        shutil.rmtree(tmpdir, ignore_errors=True)
        return None
    return matches[0]  # caller should read & cleanup if desired

def read_file_text(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError:
        with open(path, "r", encoding="latin-1") as f:
            return f.read()

# ----------------- Subtitle parsing & formatting -----------------
time_re_srt = re.compile(r'(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})\s*--?>\s*(\d{1,2}:\d{2}:\d{2}[,\.]\d{1,3})')

def parse_srt_text(srt_text):
    """
    Parse SRT or simple VTT into list of entries:
    [{'start': seconds_float, 'end': seconds_float, 'text': '...'}, ...]
    """
    entries = []
    s = srt_text.replace('\r\n', '\n').replace('\r', '\n').strip()
    blocks = re.split(r'\n\s*\n', s)
    for block in blocks:
        lines = block.strip().split('\n')
        if not lines:
            continue
        time_line = None
        for ln in lines:
            if '-->' in ln:
                time_line = ln
                break
        if not time_line:
            continue
        m = time_re_srt.search(time_line)
        if not m:
            continue
        def t_to_seconds(tstr):
            tstr = tstr.replace(',', '.')
            hh, mm, ss = tstr.split(':')
            return float(hh) * 3600 + float(mm) * 60 + float(ss)
        start = t_to_seconds(m.group(1))
        end = t_to_seconds(m.group(2))
        idx = lines.index(time_line)
        text = '\n'.join(lines[idx+1:]).strip()
        text = ' '.join([ln.strip() for ln in text.split('\n') if ln.strip()])
        entries.append({'start': start, 'end': end, 'text': text})
    entries.sort(key=lambda x: x['start'])
    return entries

def seconds_to_mmss_label(sec):
    total_seconds = int(round(sec))
    mm = total_seconds // 60
    ss = total_seconds % 60
    return f"({mm:02d}:{ss:02d})"

def group_entries_into_blocks(entries, block_seconds=20):
    """
    Group consecutive entries into blocks. Start new block when entry.start - current_block_start >= block_seconds.
    Returns list of {'start': start_sec, 'text': combined_text}
    """
    if not entries:
        return []
    blocks = []
    current_start = entries[0]['start']
    current_texts = [entries[0]['text']]
    for e in entries[1:]:
        if e['start'] - current_start >= block_seconds:
            blocks.append({'start': current_start, 'text': ' '.join(current_texts)})
            current_start = e['start']
            current_texts = [e['text']]
        else:
            current_texts.append(e['text'])
    blocks.append({'start': current_start, 'text': ' '.join(current_texts)})
    return blocks

def format_transcript(title, url, blocks):
    lines = []
    lines.append(title)
    lines.append(url)
    lines.append("")
    lines.append("Transcript:")
    lines.append("")
    for b in blocks:
        lines.append(f"{seconds_to_mmss_label(b['start'])} {b['text']}")
    return '\n'.join(lines)

def format_blocks_to_srt(blocks):
    """
    Create a simple SRT from blocks.
    Each block will be given a start and end: end = next block start - small delta or heuristic.
    """
    out = []
    for i, b in enumerate(blocks, start=1):
        start = b['start']
        if i < len(blocks):
            end = blocks[i]['start'] - 0.01
            if end <= start:
                end = start + 2.0
        else:
            end = start + 5.0 + (len(b['text'].split()) / 2.0)
        def sec_to_srt(t):
            hh = int(t // 3600)
            mm = int((t % 3600) // 60)
            ss = int(t % 60)
            ms = int(round((t - int(t)) * 1000))
            return f"{hh:02d}:{mm:02d}:{ss:02d},{ms:03d}"
        out.append(str(i))
        out.append(f"{sec_to_srt(start)} --> {sec_to_srt(end)}")
        out.append(b['text'])
        out.append("")
    return '\n'.join(out)

# ----------------- GUI -----------------
class TranscriptApp:
    def __init__(self, root):
        self.root = root
        root.title("YouTube Transcript Downloader & Formatter")
        root.geometry("920x620")

        tk.Label(root, text="YouTube URL:").pack(pady=6)
        self.url_entry = tk.Entry(root, width=120)
        self.url_entry.pack(pady=2)

        btn_frame = tk.Frame(root)
        btn_frame.pack(pady=6)

        tk.Button(btn_frame, text="Fetch transcript (try api then yt-dlp)", command=self.on_fetch).grid(row=0, column=0, padx=8)
        tk.Button(btn_frame, text="Load local subtitle file (.srt/.vtt)", command=self.on_load_file).grid(row=0, column=1, padx=8)
        tk.Button(btn_frame, text="Save formatted .txt", command=self.on_save_formatted).grid(row=0, column=2, padx=8)
        tk.Button(btn_frame, text="Save formatted .srt", command=self.on_save_formatted_srt).grid(row=0, column=3, padx=8)
        tk.Button(btn_frame, text="Save raw subtitle file", command=self.on_save_raw).grid(row=0, column=4, padx=8)

        ctrl_frame = tk.Frame(root)
        ctrl_frame.pack(pady=4)
        tk.Label(ctrl_frame, text="Group window (seconds):").pack(side=tk.LEFT)
        self.block_seconds_var = tk.IntVar(value=20)
        tk.Spinbox(ctrl_frame, from_=5, to=120, increment=5, textvariable=self.block_seconds_var, width=6).pack(side=tk.LEFT, padx=6)

        self.text_box = scrolledtext.ScrolledText(root, width=110, height=32)
        self.text_box.pack(padx=8, pady=8)

        self.current_raw_sub_path = None
        self.current_title = None
        self.current_url = None
        self.current_blocks = None
        self.current_tmpdir = None

    def cleanup_tmp(self):
        if self.current_tmpdir and os.path.isdir(self.current_tmpdir):
            try:
                shutil.rmtree(self.current_tmpdir)
            except Exception:
                pass
        self.current_tmpdir = None

    def on_load_file(self):
        path = filedialog.askopenfilename(title="Open subtitle file", filetypes=[("Subtitles","*.srt *.vtt"),("All files","*.*")])
        if not path:
            return
        try:
            s = read_file_text(path)
            entries = parse_srt_text(s)
            bs = group_entries_into_blocks(entries, block_seconds=self.block_seconds_var.get())
            self.current_raw_sub_path = path
            self.current_title = os.path.splitext(os.path.basename(path))[0]
            self.current_url = f"file://{os.path.abspath(path)}"
            self.current_blocks = bs
            formatted = format_transcript(self.current_title, self.current_url, bs)
            self.text_box.delete(1.0, tk.END)
            self.text_box.insert(tk.END, formatted)
            messagebox.showinfo("Loaded", f"Loaded subtitle file: {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Cannot parse file: {e}")

    def on_fetch(self):
        url = self.url_entry.get().strip()
        if not url:
            messagebox.showwarning("Warning", "Please enter YouTube URL.")
            return
        vid = get_video_id(url)
        self.text_box.delete(1.0, tk.END)
        self.cleanup_tmp()
        try:
            if vid and HAVE_YTTRANS:
                try:
                    data = try_youtube_transcript_api(vid)
                    if data:
                        entries = []
                        for it in data:
                            start = float(it.get('start', 0.0))
                            dur = float(it.get('duration', 0.0))
                            end = start + dur if dur else start + 2.0
                            text = it.get('text', '').replace('\n',' ').strip()
                            entries.append({'start': start, 'end': end, 'text': text})
                        blocks = group_entries_into_blocks(entries, block_seconds=self.block_seconds_var.get())
                        self.current_blocks = blocks
                        self.current_title = f"YouTube Transcript ({vid})"
                        self.current_url = url
                        formatted = format_transcript(self.current_title, url, blocks)
                        self.text_box.insert(tk.END, formatted)
                        messagebox.showinfo("Done", "Fetched transcript via youtube-transcript-api.")
                        return
                except TranscriptsDisabled:
                    messagebox.showerror("Error", "Transcripts disabled for this video.")
                    return
                except Exception:
                    pass

            if not HAVE_YTDLP:
                messagebox.showerror("Error", "yt-dlp not installed. Run: pip install yt-dlp")
                return

            subpath = try_yt_dlp_download(url, lang='en')
            if not subpath:
                messagebox.showwarning("No subtitle", "No English (manual or auto) subtitles found via yt-dlp.")
                return
            self.current_tmpdir = os.path.dirname(subpath)
            self.current_raw_sub_path = subpath
            try:
                with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True}) as ydl:
                    info = ydl.extract_info(url, download=False)
                    title = info.get('title') or f"YouTube Transcript ({vid})"
            except Exception:
                title = f"YouTube Transcript ({vid})"
            s = read_file_text(subpath)
            entries = parse_srt_text(s)
            blocks = group_entries_into_blocks(entries, block_seconds=self.block_seconds_var.get())
            self.current_blocks = blocks
            self.current_title = title
            self.current_url = url
            formatted = format_transcript(title, url, blocks)
            self.text_box.insert(tk.END, formatted)
            messagebox.showinfo("Done", f"Downloaded subtitle: {subpath}\n(Temp dir kept until app close.)")
            return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to fetch transcript: {e}")

    # --------------- Save handlers (with default filename suggestion) ---------------
    def on_save_formatted(self):
        if not self.current_blocks:
            messagebox.showwarning("Warning", "No formatted transcript to save. Fetch or load first.")
            return

        default_name = (self.current_title or "transcript").replace("/", "_").replace("\\", "_") + ".txt"

        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[("Text Files","*.txt")]
        )
        if not path:
            return

        formatted = format_transcript(self.current_title, self.current_url, self.current_blocks)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(formatted)
            messagebox.showinfo("Saved", f"Formatted transcript saved: {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Cannot save file: {e}")

    def on_save_formatted_srt(self):
        if not self.current_blocks:
            messagebox.showwarning("Warning", "No formatted transcript to save. Fetch or load first.")
            return

        default_name = (self.current_title or "transcript").replace("/", "_").replace("\\", "_") + ".srt"

        path = filedialog.asksaveasfilename(
            defaultextension=".srt",
            initialfile=default_name,
            filetypes=[("SRT Files","*.srt")]
        )
        if not path:
            return

        srt_text = format_blocks_to_srt(self.current_blocks)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(srt_text)
            messagebox.showinfo("Saved", f"Formatted SRT saved: {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Cannot save file: {e}")

    def on_save_raw(self):
        if not self.current_raw_sub_path:
            messagebox.showwarning("Warning", "No raw subtitle file available to save.")
            return

        ext = os.path.splitext(self.current_raw_sub_path)[1]
        default_name = (self.current_title or "subtitle").replace("/", "_").replace("\\", "_") + ext

        dest = filedialog.asksaveasfilename(
            defaultextension=ext,
            initialfile=default_name,
            filetypes=[("Subtitles","*.srt *.vtt"),("All files","*.*")]
        )
        if not dest:
            return

        try:
            shutil.copy2(self.current_raw_sub_path, dest)
            messagebox.showinfo("Saved", f"Raw subtitle file copied to: {dest}")
        except Exception as e:
            messagebox.showerror("Error", f"Cannot copy file: {e}")

    def on_close(self):
        self.cleanup_tmp()
        self.root.destroy()

# ----------------- Run -----------------
if __name__ == "__main__":
    root = tk.Tk()
    app = TranscriptApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
