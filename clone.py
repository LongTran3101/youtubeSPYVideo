import tkinter as tk
from tkinter import messagebox, filedialog, ttk, scrolledtext
from googleapiclient.discovery import build
import isodate
import csv
import re
import json
import os
from datetime import datetime, timedelta
import threading
import tempfile
import glob
import shutil
from urllib.parse import urlparse, parse_qs

# =================================================================================
# PHẦN 1: CẤU HÌNH & CÁC HÀM CHO TAB 1, TAB 2 (GIỮ NGUYÊN KHÔNG ĐỔI)
# =================================================================================

CONFIG_FILE = "config.json"
TIME_FORMAT = "%Y-%m-%d %H:%M:%S" 

def load_api_key():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f).get("api_key", "")
        except: return ""
    return ""

def save_api_key(api_key):
    try:
        with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
            json.dump({"api_key": api_key}, f, indent=4)
    except: pass

def parse_time(time_str):
    formats = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d"]
    for fmt in formats:
        try: return datetime.strptime(time_str, fmt)
        except ValueError: continue
    return None

# Hàm lấy ID cho Tab 1/2 (Regex đơn giản)
def get_video_id_simple(url):
    if not isinstance(url, str): return None
    regex = r"(?:v=|\/)([0-9A-Za-z_-]{11}).*"
    match = re.search(regex, url)
    return match.group(1) if match else None

def format_publish_time(iso_str):
    try:
        dt = datetime.strptime(iso_str, "%Y-%m-%dT%H:%M:%SZ")
        return dt.strftime(TIME_FORMAT)
    except:
        return iso_str

def call_youtube_api(youtube, video_ids):
    video_data_map = {}
    chunk_size = 50
    now = datetime.now()
    now_str = now.strftime(TIME_FORMAT)
    
    for i in range(0, len(video_ids), chunk_size):
        chunk_ids = video_ids[i:i+chunk_size]
        request = youtube.videos().list(
            part="snippet,statistics,contentDetails",
            id=','.join(chunk_ids)
        )
        try:
            response = request.execute()
        except Exception as e:
            raise e

        for item in response['items']:
            vid_id = item['id']
            stats = item.get('statistics', {})
            snippet = item.get('snippet', {})
            content = item.get('contentDetails', {})
            
            duration_min = 0
            try:
                d_obj = isodate.parse_duration(content.get('duration', 'PT0S'))
                duration_min = round(d_obj.total_seconds() / 60, 2)
            except: pass

            full_publish_time = format_publish_time(snippet.get('publishedAt', ''))

            video_data_map[vid_id] = {
                'Title': snippet.get('title', 'N/A'),
                'Views': int(stats.get('viewCount', 0)),
                'Comments': int(stats.get('commentCount', 0)),
                'Duration': duration_min,
                'Published': full_publish_time,
                'Tags': ",".join(snippet.get('tags', [])),
                'Scan_Time_Obj': now,
                'Scan_Time_Str': now_str
            }
    return video_data_map

def save_csv(data, filename_default):
    if not data: return False
    f = filedialog.asksaveasfilename(initialfile=filename_default, defaultextension=".csv", filetypes=[("CSV", "*.csv")])
    if f:
        try:
            with open(f, 'w', newline='', encoding='utf-8-sig') as file:
                writer = csv.DictWriter(file, fieldnames=list(data[0].keys()))
                writer.writeheader()
                writer.writerows(data)
            return True
        except Exception as e:
            messagebox.showerror("Lỗi Lưu File", f"Không thể lưu file: {str(e)}")
    return False

def enable_ui(elements):
    for e in elements: e.config(state=tk.NORMAL)

def disable_ui(elements):
    for e in elements: e.config(state=tk.DISABLED)

# --- LOGIC TAB 1: QUÉT MỚI ---
def run_scan_new(api_key, urls, status_label, ui_elements):
    try:
        if not api_key:
            messagebox.showerror("Lỗi", "Chưa nhập API Key!")
            return

        status_label.config(text="Đang kết nối API...")
        youtube = build('youtube', 'v3', developerKey=api_key)
        ids = [get_video_id_simple(u) for u in urls if get_video_id_simple(u)]
        
        if not ids:
            messagebox.showerror("Lỗi", "Không tìm thấy URL hợp lệ.")
            return

        status_label.config(text=f"Đang quét {len(ids)} video...")
        data_map = call_youtube_api(youtube, ids)

        export_data = []
        for vid_id in ids:
            if vid_id in data_map:
                d = data_map[vid_id]
                row = {
                    'URL': f"https://www.youtube.com/watch?v={vid_id}",
                    'Title': d['Title'],
                    'Views': d['Views'],
                    'THỜI GIAN QUÉT': d['Scan_Time_Str'],
                    'Ngày đăng': d['Published'],
                    'Số comment': d['Comments'],
                    'Thời lượng (phút)': d['Duration'],
                    'Tags': d['Tags']
                }
                export_data.append(row)
        
        if save_csv(export_data, "youtube_scan_result.csv"):
            status_label.config(text="Hoàn thành Quét Mới!")
            messagebox.showinfo("Thành công", f"Đã xuất {len(export_data)} dòng.")
        else:
            status_label.config(text="Đã hủy lưu file.")

    except Exception as e:
        messagebox.showerror("Lỗi API", str(e))
    finally:
        enable_ui(ui_elements)

# --- LOGIC TAB 2: TRACKING ---
def run_tracking(api_key, file_path, status_label, ui_elements):
    try:
        if not api_key:
            messagebox.showerror("Lỗi", "Chưa nhập API Key!")
            return

        status_label.config(text="Đang đọc dữ liệu cũ...")
        youtube = build('youtube', 'v3', developerKey=api_key)
        
        old_data_map = {}
        ids_to_track = []
        
        with open(file_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = row.get('URL', '')
                vid_id = get_video_id_simple(url)
                
                old_views = row.get('Views', row.get('Views Hiện Tại', 0))
                old_time_str = row.get('THỜI GIAN QUÉT', row.get('Thời gian Quét Mới', ''))

                if vid_id:
                    new_dt = parse_time(old_time_str)
                    if vid_id not in old_data_map:
                        ids_to_track.append(vid_id)
                        old_data_map[vid_id] = {'Old_Views': int(old_views) if str(old_views).isdigit() else 0, 'Old_Time_Str': old_time_str}
                    else:
                        current_dt = parse_time(old_data_map[vid_id]['Old_Time_Str'])
                        if new_dt and current_dt and new_dt > current_dt:
                             old_data_map[vid_id] = {'Old_Views': int(old_views) if str(old_views).isdigit() else 0, 'Old_Time_Str': old_time_str}

        if not ids_to_track:
            messagebox.showwarning("Lỗi", "Không tìm thấy dữ liệu video trong file cũ.")
            return

        status_label.config(text=f"Đang cập nhật {len(ids_to_track)} video...")
        new_data_map = call_youtube_api(youtube, ids_to_track)

        export_data = []
        for vid_id in ids_to_track:
            if vid_id in new_data_map:
                new = new_data_map[vid_id]
                old = old_data_map.get(vid_id, {})
                
                views_curr = new['Views']
                views_old = old.get('Old_Views', 0)
                growth = views_curr - views_old
                
                hours_diff = 0
                old_time_str = old.get('Old_Time_Str', '')
                if old_time_str:
                    dt_old = parse_time(old_time_str)
                    if dt_old:
                        dt_new = new['Scan_Time_Obj']
                        diff = dt_new - dt_old
                        hours_diff = round(diff.total_seconds() / 3600, 2)
                    else: hours_diff = "Lỗi Format"
                else: hours_diff = "N/A"

                row = {
                    'URL': f"https://www.youtube.com/watch?v={vid_id}",
                    'Title': new['Title'],
                    'Views': views_curr,            
                    'THỜI GIAN QUÉT': new['Scan_Time_Str'],
                    'VIEW TĂNG': growth,      
                    'GIỜ TRÔI QUA': hours_diff,       
                    'Views Cũ': views_old,
                    'Thời gian Cũ': old_time_str,
                    'Ngày đăng': new['Published'],
                    'Số comment': new['Comments'],
                    'Thời lượng': new['Duration'],
                    'Tags': new['Tags']
                }
                export_data.append(row)
        
        if save_csv(export_data, "youtube_tracking_report.csv"):
            status_label.config(text="Hoàn thành Tracking!")
            messagebox.showinfo("Kết quả", f"Đã xuất file báo cáo (Có thể dùng làm input lần sau).")
        else:
            status_label.config(text="Đã hủy lưu file.")

    except Exception as e:
        messagebox.showerror("Lỗi", str(e))
    finally:
        enable_ui(ui_elements)


# =================================================================================
# PHẦN 2: CODE TRANSCRIPT - CHỈ DÙNG YT-DLP (THEO YÊU CẦU)
# =================================================================================

# Chỉ cần yt_dlp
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
        'subtitleslangs': ['vi', lang, 'auto'], # Ưu tiên tiếng Việt
        'outtmpl': os.path.join(tmpdir, '%(id)s.%(ext)s'),
        'quiet': True,
        'no_warnings': True,
        'ignoreerrors': True, # Thêm dòng này để tránh crash nếu gặp lỗi nhỏ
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
    entries = []
    s = srt_text.replace('\r\n', '\n').replace('\r', '\n').strip()
    blocks = re.split(r'\n\s*\n', s)
    for block in blocks:
        lines = block.strip().split('\n')
        if not lines: continue
        time_line = None
        for ln in lines:
            if '-->' in ln:
                time_line = ln
                break
        if not time_line: continue
        m = time_re_srt.search(time_line)
        if not m: continue
        def t_to_seconds(tstr):
            tstr = tstr.replace(',', '.')
            parts = tstr.split(':')
            val = 0.0
            if len(parts) == 3:
                val = float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
            elif len(parts) == 2:
                val = float(parts[0]) * 60 + float(parts[1])
            return val
            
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
    if not entries: return []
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

# ----------------- CLASS TRANSCRIPT CỦA BẠN -----------------
class TranscriptApp:
    def __init__(self, parent_frame):
        self.parent = parent_frame
        
        tk.Label(self.parent, text="YouTube URL:").pack(pady=6)
        self.url_entry = tk.Entry(self.parent, width=120)
        self.url_entry.pack(pady=2)

        btn_frame = tk.Frame(self.parent)
        btn_frame.pack(pady=6)

        # Đổi tên nút cho đúng chức năng
        tk.Button(btn_frame, text="Fetch transcript (yt-dlp ONLY)", command=self.on_fetch, bg="#e1f5fe").grid(row=0, column=0, padx=8)
        tk.Button(btn_frame, text="Load local subtitle file (.srt/.vtt)", command=self.on_load_file).grid(row=0, column=1, padx=8)
        tk.Button(btn_frame, text="Save formatted .txt", command=self.on_save_formatted).grid(row=0, column=2, padx=8)
        tk.Button(btn_frame, text="Save formatted .srt", command=self.on_save_formatted_srt).grid(row=0, column=3, padx=8)
        tk.Button(btn_frame, text="Save raw subtitle file", command=self.on_save_raw).grid(row=0, column=4, padx=8)

        ctrl_frame = tk.Frame(self.parent)
        ctrl_frame.pack(pady=4)
        tk.Label(ctrl_frame, text="Group window (seconds):").pack(side=tk.LEFT)
        self.block_seconds_var = tk.IntVar(value=20)
        tk.Spinbox(ctrl_frame, from_=5, to=120, increment=5, textvariable=self.block_seconds_var, width=6).pack(side=tk.LEFT, padx=6)

        self.text_box = scrolledtext.ScrolledText(self.parent, width=110, height=32)
        self.text_box.pack(padx=8, pady=8, expand=True, fill='both')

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
            # --- CHỈ DÙNG YT-DLP (BỎ QUA API) ---
            if not HAVE_YTDLP:
                messagebox.showerror("Error", "yt-dlp not installed. Run: pip install yt-dlp")
                return

            # Tải bằng yt-dlp
            subpath = try_yt_dlp_download(url, lang='en')
            if not subpath:
                messagebox.showwarning("No subtitle", "No English/Vietnamese (manual or auto) subtitles found via yt-dlp.\n(Check if video has captions or if IP is blocked)")
                return
            
            self.current_tmpdir = os.path.dirname(subpath)
            self.current_raw_sub_path = subpath
            
            title = f"YouTube Transcript ({vid})"
            try:
                with yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True}) as ydl:
                    info = ydl.extract_info(url, download=False)
                    title = info.get('title') or title
            except Exception:
                pass

            s = read_file_text(subpath)
            entries = parse_srt_text(s)
            blocks = group_entries_into_blocks(entries, block_seconds=self.block_seconds_var.get())
            self.current_blocks = blocks
            self.current_title = title
            self.current_url = url
            formatted = format_transcript(title, url, blocks)
            self.text_box.insert(tk.END, formatted)
            messagebox.showinfo("Done", f"Downloaded subtitle via yt-dlp: {subpath}\n(Temp dir kept until app close.)")
            return
        except Exception as e:
            messagebox.showerror("Error", f"Failed to fetch transcript: {e}")

    # --------------- Save handlers ---------------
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


# =================================================================================
# PHẦN 3: MAIN GUI (TÍCH HỢP)
# =================================================================================
def main():
    root = tk.Tk()
    root.title("YouTube Tool Pro v5.10 (Only yt-dlp)")
    root.geometry("950x700")
    
    api_var = tk.StringVar(value=load_api_key())

    # Header chung
    tk.Label(root, text="YOUTUBE DATA & TRANSCRIPT TOOLKIT", font=("Arial", 14, "bold"), fg="#c4302b").pack(pady=5)

    # API Key Input
    frame_api = tk.Frame(root)
    frame_api.pack(pady=5)
    tk.Label(frame_api, text="API Key:", font=("Arial", 10, "bold")).pack(side=tk.LEFT)
    tk.Entry(frame_api, textvariable=api_var, width=40).pack(side=tk.LEFT, padx=5)

    # --- TABS ---
    tabs = ttk.Notebook(root)
    
    tab1 = ttk.Frame(tabs); tabs.add(tab1, text="1. QUÉT DATA VIDEO")
    tab2 = ttk.Frame(tabs); tabs.add(tab2, text="2. TRACKING VIEW")
    tab3 = ttk.Frame(tabs); tabs.add(tab3, text="3. LẤY TRANSCRIPT (YT-DLP)")
    
    tabs.pack(expand=1, fill="both", padx=10, pady=10)

    # === SETUP TAB 1 (Scan) ===
    tk.Label(tab1, text="Dán danh sách Link Video (Mỗi dòng 1 link):").pack(pady=5)
    txt_urls_scan = tk.Text(tab1, height=15, width=80)
    txt_urls_scan.pack(padx=5, pady=5)
    
    lbl_status_1 = tk.Label(tab1, text="...", fg="blue")
    lbl_status_1.pack()
    
    btn_scan = tk.Button(tab1, text="CHẠY QUÉT DATA", bg="#4CAF50", fg="white", font=("Arial", 10, "bold"),
                         command=lambda: [
                            save_api_key(api_var.get()),
                            disable_ui([btn_scan]),
                            threading.Thread(target=run_scan_new, args=(api_var.get(), txt_urls_scan.get("1.0", tk.END).split('\n'), lbl_status_1, [btn_scan])).start()
                         ])
    btn_scan.pack(pady=10)

    # === SETUP TAB 2 (Tracking) ===
    tk.Label(tab2, text="Chức năng so sánh View tăng trưởng.", font=("Arial", 11, "bold")).pack(pady=20)
    tk.Label(tab2, text="* Có thể dùng file Tracking cũ làm Input để theo dõi liên tục.", fg="green").pack()
    
    lbl_status_2 = tk.Label(tab2, text="...", fg="blue")
    lbl_status_2.pack()

    def action_track():
        save_api_key(api_var.get())
        f_path = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if f_path:
            disable_ui([btn_track])
            threading.Thread(target=run_tracking, args=(api_var.get(), f_path, lbl_status_2, [btn_track])).start()

    btn_track = tk.Button(tab2, text="CHỌN FILE CŨ & TRACKING", bg="#FF9800", fg="white", font=("Arial", 10, "bold"), height=2, command=action_track)
    btn_track.pack(pady=20)

    # === SETUP TAB 3 (Transcript - Integrated Class) ===
    # Nhúng class TranscriptApp vào frame của Tab 3
    trans_app = TranscriptApp(tab3)

    # Cleanup khi đóng app
    def on_close():
        trans_app.cleanup_tmp()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.mainloop()

if __name__ == "__main__":
    main()