import json, os, re, zipfile, tempfile, subprocess, unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import nullcontext
from bisect import bisect_left, bisect_right
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
from pathlib import Path
import gradio as gr

FPS = 30
IMG_EXT = ('.png', '.jpg', '.jpeg', '.webp')
MOTIONS = ('none', 'zoom_in', 'zoom_out', 'pan_left', 'pan_right', 'pan_up', 'pan_down')
CYCLE = ('zoom_in', 'pan_right', 'zoom_out', 'pan_left', 'pan_up', 'pan_down')
MS = Decimal('0.001')
MIN_SCENE = Decimal('0.2')
QUALITY = {'fast': ('ultrafast', 23), 'balanced': ('veryfast', 21), 'best': ('medium', 18)}
DISSOLVE = 12  # khung hình (0.4 giây) của chuyển cảnh mờ chồng
SNAP = Decimal('0.25')
NAME_TIME = re.compile(r'g\d+[-_](\d+)_(\d+)_(\d+)[-_](\d+)_(\d+)_(\d+)')  # g001-0_0_0-0_0_3 (giờ_phút_giây bắt đầu - kết thúc)


def run(*args, cwd=None):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)], cwd=cwd, stderr=subprocess.PIPE, text=True, errors='replace')
    if r.returncode: raise RuntimeError('ffmpeg lỗi: ' + r.stderr.strip()[-400:])


def seconds(s):
    if isinstance(s, (int, float)): return Decimal(str(s))
    m = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d)(?:[.,](\d{1,3}))?', str(s).strip())
    if not m: raise ValueError('Mốc thời gian sai: ' + str(s))
    h, mn, ss, ms = m.groups()
    return Decimal(int(h) * 3600 + int(mn) * 60 + int(ss)) + Decimal('0.' + (ms or '0'))


def fmt(t):
    ms = int((t * 1000).to_integral_value(ROUND_HALF_UP))
    h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d}.{ms:03d}'


def frame(t):
    return int((t * FPS).to_integral_value(ROUND_HALF_UP))


def duration(p):
    return Decimal(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', str(p)], text=True).strip())


def natural(name):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', name.lower())]


def parse_effect(effect):
    """'zoom_in', 'fade', hoặc kết hợp 'zoom_in+fade' -> (chuyển động, có_fade)"""
    parts = [p.strip() for p in str(effect or 'none').lower().split('+') if p.strip()]
    motion = [p for p in parts if p != 'fade']
    if len(motion) > 1 or any(m not in MOTIONS for m in motion): raise ValueError('Hiệu ứng không hợp lệ: ' + str(effect))
    return (motion[0] if motion else 'none'), 'fade' in parts


def read_names(z):
    names = {}
    if isinstance(z, (list, tuple)):  # thư mục ảnh: danh sách đường dẫn file
        for p in z:
            p = str(getattr(p, 'name', p)); n = Path(p).name
            if n.startswith('.') or Path(n).suffix.lower() not in IMG_EXT: continue
            if n in names: raise ValueError('Trùng tên ảnh: ' + n)
            names[n] = p
        return names
    with zipfile.ZipFile(z) as f:
        for x in f.infolist():
            n = Path(x.filename).name
            if x.is_dir() or n.startswith('.') or '__MACOSX' in x.filename: continue
            if Path(n).suffix.lower() not in IMG_EXT: continue
            if n in names: raise ValueError('Trùng tên ảnh: ' + n)
            names[n] = x.filename
    return names


def read_text(p):
    return Path(p).read_text(encoding='utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')


def words(text):
    return re.findall(r'\w+', unicodedata.normalize('NFC', text).lower())


def parse_srt(p):
    cues = []
    for block in re.split(r'\n\s*\n', read_text(p).strip()):
        lines = [l for l in block.split('\n') if l.strip()]
        i = next((k for k, l in enumerate(lines) if '-->' in l), None)
        if i is None: continue
        a, b = (x.strip().split()[0] for x in lines[i].split('-->'))
        text = re.sub(r'<[^>]+>', '', ' '.join(lines[i + 1:]))
        cues.append((seconds(a), seconds(b), text))
    if not cues: raise ValueError('SRT trống hoặc sai định dạng')
    return cues


def finish(imgs, bounds, texts, effect, fade):
    for k in range(1, len(bounds)):
        if bounds[k] - bounds[k - 1] < MIN_SCENE:
            raise ValueError(f'Đoạn {k} (ảnh {imgs[k - 1]}) chỉ dài {bounds[k] - bounds[k - 1]}s — kiểm tra lại dữ liệu đầu vào')
    scenes = []
    for i, n in enumerate(imgs):
        fx = CYCLE[i % len(CYCLE)] if effect == 'xoay_vong' else effect
        if fade: fx = 'fade' if fx == 'none' else fx + '+fade'
        scenes.append({'scene': i + 1, 'image': n, 'start': fmt(bounds[i]), 'end': fmt(bounds[i + 1]), 'text': ' '.join(texts[i].split()), 'effect': fx})
    return scenes


def auto_scenes_srt(names, srt, total, effect, fade):
    """Không cần script.txt: lấy mốc đổi ảnh từ tên ảnh (g001-0_0_0-0_0_3.png) hoặc 1 ảnh = 1 câu SRT."""
    imgs = sorted(names, key=natural); cues = parse_srt(srt)
    found = [NAME_TIME.fullmatch(Path(n).stem.lower()) for n in imgs]
    if all(found):
        secs = [int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) for m in found]
        begins = [Decimal(0)]
        for k in range(1, len(imgs)):
            same = [c[0] for c in cues if int(c[0]) == secs[k]]
            if same: b = same[0]
            else:
                b = min((c[0] for c in cues), key=lambda x: abs(x - secs[k]))
                if abs(b - secs[k]) > 1: raise ValueError(f'Không có câu SRT nào bắt đầu quanh giây {secs[k]} (ảnh {imgs[k]})')
            begins.append(b)
        note = 'mốc đổi ảnh lấy từ tên ảnh + SRT'
    elif len(imgs) == len(cues):
        begins = [Decimal(0)] + [c[0] for c in cues[1:]]; note = 'mỗi ảnh một câu SRT'
    else:
        raise ValueError(f'Số ảnh ({len(imgs)}) khác số câu SRT ({len(cues)}). Đặt tên ảnh dạng g001-0_0_0-0_0_3.png, hoặc thêm script.txt')
    edges = [quant(b) for b in begins] + [quant(total)]
    texts = [' '.join(c[2] for c in cues if edges[i] <= c[0] < edges[i + 1] or (i == 0 and c[0] < edges[1])) for i in range(len(imgs))]
    return finish(imgs, edges, texts, effect, fade), note


def quant(t): return (Decimal(frame(t)) / FPS).quantize(MS, ROUND_HALF_UP)


def auto_scenes(names, srt, script, total, effect, fade):
    """Đối chiếu script.txt với SRT, tính thời gian hiển thị cho từng ảnh (1 ảnh = 1 đoạn kịch bản)."""
    imgs = sorted(names, key=natural)
    raw = read_text(script).strip()
    blocks = [b.strip() for b in re.split(r'\n\s*\n', raw) if b.strip()]
    lines = [l.strip() for l in raw.split('\n') if l.strip()]
    segs = next((c for c in (blocks, lines) if len(c) == len(imgs)), None)
    if segs is None:
        raise ValueError(f'Số ảnh ({len(imgs)}) không khớp số đoạn kịch bản (chia theo dòng trống: {len(blocks)}, theo từng dòng: {len(lines)})')
    S, first = [], []
    for k, s in enumerate(segs):
        w = words(s)
        if not w: raise ValueError(f'Đoạn kịch bản {k + 1} không có chữ')
        first.append(len(S)); S += w
    cues = parse_srt(srt); T, tt = [], []
    for st, en, tx in cues:
        w = words(tx)
        for p, x in enumerate(w):
            T.append(x); tt.append(st + (en - st) * Decimal(p) / Decimal(len(w)))
    if not T: raise ValueError('SRT không có chữ')
    m = [None] * len(S)
    for a, b, n in SequenceMatcher(None, S, T, autojunk=False).get_matching_blocks():
        for k in range(n): m[a + k] = b + k
    known = [i for i, v in enumerate(m) if v is not None]
    if len(known) < 0.5 * len(S): raise ValueError('Kịch bản và SRT khác nhau quá nhiều, không đối chiếu được')
    edges = sorted({c[0] for c in cues} | {c[1] for c in cues})

    def locate(i):
        if m[i] is not None: return m[i]
        p = bisect_left(known, i) - 1; q = bisect_right(known, i)
        lo = known[p] if p >= 0 else None; hi = known[q] if q < len(known) else None
        if lo is not None and hi is not None: return m[lo] + round((m[hi] - m[lo]) * (i - lo) / (hi - lo))
        if lo is not None: return m[lo] + (i - lo)
        return m[hi] - (hi - i)

    def snap(t):
        near = min(edges, key=lambda e: abs(e - t))
        return near if abs(near - t) <= SNAP else t

    bounds = [Decimal(0)] + [quant(snap(tt[min(max(locate(i), 0), len(T) - 1)])) for i in first[1:]] + [quant(total)]
    return finish(imgs, bounds, segs, effect, fade)


def plan(z, j, a, srt=None, script=None, effect='none', fade=False):
    if not z or not a: raise ValueError('Cần ZIP ảnh và âm thanh (MP3/WAV)')
    total = duration(a); names = read_names(z)
    note = ''
    if j: scenes = json.loads(Path(j).read_text(encoding='utf-8-sig')); auto = False
    elif srt and script: scenes = auto_scenes(names, srt, script, total, effect, fade); auto = True; note = 'đối chiếu SRT + script.txt'
    elif srt: scenes, note = auto_scenes_srt(names, srt, total, effect, fade); auto = True
    else: raise ValueError('Cần scenes.json, hoặc SRT (có thể kèm script.txt) để tự tạo timeline')
    if not isinstance(scenes, list) or not scenes: raise ValueError('JSON phải là danh sách cảnh')
    for cur, nxt in zip(scenes, scenes[1:]):  # khe hở giữa hai cảnh: giữ ảnh trước đến lúc cảnh sau bắt đầu
        try: e, s2 = seconds(cur['end']), seconds(nxt['start'])
        except (KeyError, ValueError, TypeError): continue
        if s2 > e: cur['end'] = fmt(s2)
    rows, items = [], []; prev = Decimal(0); ids = set(); used = set()
    for s in scenes:
        for k in ('scene', 'image', 'start', 'end'):
            if k not in s: raise ValueError(f'Cảnh thiếu trường "{k}"')
        n = s['image']; start = seconds(s['start']); end = seconds(s['end']); ident = str(s['scene']); fx = s.get('effect', 'none')
        if ident in ids or n in used: raise ValueError('Trùng cảnh hoặc ảnh: ' + n)
        ids.add(ident); used.add(n)
        if n not in names: raise ValueError('Thiếu ảnh: ' + n)
        if start != prev or end <= start: raise ValueError('Khoảng trống, chồng lấn hoặc thời lượng sai: ' + n)
        match = re.fullmatch(r'g\d+_(\d+-\d{2}-\d{2}-\d{3})_(\d+-\d{2}-\d{2}-\d{3})', Path(n).stem)
        if match and not auto:
            def parse(t):
                h, mm, s2, ms = t.split('-'); return seconds(f'{h}:{mm}:{s2}.{ms}')
            if (parse(match[1]), parse(match[2])) != (start, end): raise ValueError('Tên ảnh không khớp JSON: ' + n)
        parse_effect(fx)
        frames = frame(end) - frame(start)
        if frames <= 0: raise ValueError('Cảnh ngắn hơn một frame: ' + n)
        rows.append([ident, n, float(start), float(end), float(end - start), fx]); items.append((n, frames, fx)); prev = end
    if abs(prev - total) > Decimal('0.10'): raise ValueError(f'Timeline kết thúc {prev}s nhưng âm thanh dài {total}s')
    return rows, items, names, total, (scenes if auto else None), note


def preview(z, folder, j, a, srt, script, effect, fade):
    try:
        rows, _, _, total, auto, note = plan(folder or z, j, a, srt, script, effect, fade)
        msg = f'Hợp lệ: {len(rows)} cảnh; âm thanh {total}s'
        out = None
        if auto:
            out = str(Path(tempfile.mkdtemp(prefix='videosync_')) / 'scenes.json')
            Path(out).write_text(json.dumps(auto, ensure_ascii=False, indent=1), encoding='utf-8')
            msg += f' — timeline tự tạo ({note}); tải scenes.json bên dưới để chỉnh tay'
        return rows, msg, out
    except Exception as e:
        return [], str(e), None


def render(z, folder, j, a, srt=None, script=None, effect='none', fade=False, burn=False, res='1920x1080', quality='fast', progress=gr.Progress(), audio=True):
    try: out = _render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress, audio)
    except Exception as e: raise gr.Error(f'Không xuất được video: {e}')
    return out, gr.update(value=out, interactive=True)


def render_audio(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress=gr.Progress()):
    return render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress, True)


def render_silent(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress=gr.Progress()):
    return render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress, False)


def _render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, progress, audio):
    z = folder or z
    _, items, names, _, _, _ = plan(z, j, a, srt, script, effect, fade)
    if burn and not srt: raise ValueError('Cần SRT để chèn phụ đề')
    w, h = map(int, res.split('x')); root = Path(tempfile.mkdtemp(prefix='videosync_')); a = Path(a).resolve()
    preset, crf = QUALITY.get(quality, QUALITY['fast']); n = len(items)
    flags = [parse_effect(fx)[1] for _, _, fx in items]
    starts = [sum(f for _, f, _ in items[:i]) for i in range(n)]
    hb = [0] * n  # nửa độ rộng chuyển cảnh mờ chồng tại ranh giới trước cảnh i (0 = cắt thẳng)
    for i in range(1, n):
        if flags[i - 1] or flags[i]: hb[i] = min(DISSOLVE // 2, items[i - 1][1] // 4, items[i][1] // 4)
    dissolve = any(hb); direct = not dissolve and not burn  # direct: clip chính là sản phẩm cuối nên dùng chất lượng đã chọn
    cp, cc = (preset, crf) if direct else ('ultrafast', 16)
    cpus = os.cpu_count() or 2; workers = max(1, min(cpus, 4)); threads = max(1, cpus // workers)
    srcs = []
    with (nullcontext() if isinstance(z, (list, tuple)) else zipfile.ZipFile(z)) as archive:
        for i, (nm, _, _) in enumerate(items):
            src = root / f'img{i}{Path(nm).suffix}'
            src.write_bytes(Path(names[nm]).read_bytes() if archive is None else archive.read(names[nm])); srcs.append(src)

    def make_clip(i):
        _, frames, fx = items[i]; motion, _ = parse_effect(fx)
        pre = hb[i]; post = hb[i + 1] if i + 1 < n else 0; total = pre + frames + post; out = root / f'clip{i}.mp4'
        vf = f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1'
        if motion == 'none': vf += f',fps={FPS}'
        else:
            t = f'clip((on-{pre})/{max(1, frames - 1)},0,1)'
            zoom = {'zoom_in': f'1+0.12*{t}', 'zoom_out': f'1.12-0.12*{t}'}.get(motion, '1.12')
            x = {'pan_left': f'(iw-iw/zoom)*(1-{t})', 'pan_right': f'(iw-iw/zoom)*{t}'}.get(motion, '(iw-iw/zoom)/2')
            y = {'pan_up': f'(ih-ih/zoom)*(1-{t})', 'pan_down': f'(ih-ih/zoom)*{t}'}.get(motion, '(ih-ih/zoom)/2')
            vf += f",scale={w * 2}:{h * 2},zoompan=z='{zoom}':x='{x}':y='{y}':d={total}:s={w}x{h}:fps={FPS}"
        run('-loop', '1', '-i', srcs[i], '-vf', vf, '-frames:v', total, '-an', '-c:v', 'libx264', '-preset', cp, '-crf', cc, '-pix_fmt', 'yuv420p', '-threads', threads, out)
        return i, out

    clips = [None] * n
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(make_clip, i) for i in range(n)]
        for done, fut in enumerate(as_completed(futures), 1):
            i, clips[i] = fut.result(); progress(done / n, desc=f'Đã xong {done}/{n} cảnh')
    if burn: (root / 'subtitle.srt').write_bytes(Path(srt).read_bytes())
    enc = ['-c:v', 'libx264', '-preset', preset, '-crf', crf, '-pix_fmt', 'yuv420p']; output = root / 'output.mp4'
    tail = ['-c:a', 'aac', '-b:a', '192k', '-shortest'] if audio else []
    if dissolve:  # một lượt mã hoá: chuyển cảnh mờ chồng (xfade) + phụ đề + âm thanh
        parts = [f'[{k}:v]fps={FPS},settb=AVTB,setsar=1[v{k}]' for k in range(n)]; acc = 'v0'
        for k in range(1, n):
            if hb[k]: parts.append(f'[{acc}][v{k}]xfade=transition=fade:duration={2 * hb[k] / FPS:.4f}:offset={(starts[k] - hb[k]) / FPS:.4f},settb=AVTB[a{k}]')
            else: parts.append(f'[{acc}][v{k}]concat=n=2:v=1:a=0,settb=AVTB[a{k}]')
            acc = f'a{k}'
        if burn: parts.append(f'[{acc}]subtitles=subtitle.srt[vout]'); acc = 'vout'
        args = [x for c in clips for x in ('-i', c)] + (['-i', a] if audio else [])
        args += ['-filter_complex', ';'.join(parts), '-map', f'[{acc}]'] + (['-map', f'{n}:a:0'] if audio else ['-an'])
        run(*args, *enc, *tail, '-movflags', '+faststart', output, cwd=root)
    else:
        listing = root / 'concat.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in clips))
        args = ['-f', 'concat', '-safe', '0', '-i', listing]
        args += ['-i', a, '-map', '0:v:0', '-map', '1:a:0'] if audio else ['-map', '0:v:0', '-an']
        args += ['-vf', 'subtitles=subtitle.srt', *enc] if burn else ['-c:v', 'copy']
        run(*args, *tail, '-movflags', '+faststart', output, cwd=root)
    for p in clips + srcs: p.unlink()
    return str(output)


def build():
    with gr.Blocks(title='Steven Video Sync V2') as demo:
        gr.Markdown('# Steven Video Sync V2\nDựng video từ ảnh + giọng đọc — dùng `scenes.json`, hoặc tự tạo timeline từ `SRT` (kèm `script.txt` nếu có). Ảnh: chọn file ZIP hoặc cả thư mục. Không cần AI.')
        with gr.Row():
            z = gr.File(label='Ảnh ZIP', file_types=['.zip']); folder = gr.File(label='hoặc Thư mục ảnh', file_count='directory'); a = gr.File(label='Giọng đọc (MP3/WAV)', file_types=['.mp3', '.wav'])
            j = gr.File(label='scenes.json (tùy chọn)', file_types=['.json']); s = gr.File(label='SRT', file_types=['.srt']); sc = gr.File(label='script.txt (tùy chọn)', file_types=['.txt'])
        with gr.Row():
            effect = gr.Dropdown([('Không', 'none'), ('Zoom vào', 'zoom_in'), ('Zoom ra', 'zoom_out'), ('Pan trái', 'pan_left'), ('Pan phải', 'pan_right'), ('Pan lên', 'pan_up'), ('Pan xuống', 'pan_down'), ('Xoay vòng', 'xoay_vong')], value='xoay_vong', label='Hiệu ứng (khi tự tạo từ SRT)')
            fade = gr.Checkbox(value=False, label='Chuyển cảnh mờ chồng (crossfade, không nháy đen) — khi tự tạo từ SRT')
        check = gr.Button('Kiểm tra / tạo timeline'); status = gr.Textbox(label='Kết quả'); gen = gr.File(label='scenes.json tự tạo')
        table = gr.Dataframe(headers=['Cảnh', 'Ảnh', 'Bắt đầu (s)', 'Kết thúc (s)', 'Thời lượng (s)', 'Hiệu ứng'], interactive=False)
        check.click(preview, [z, folder, j, a, s, sc, effect, fade], [table, status, gen])
        res = gr.Radio(['1920x1080', '1080x1920', '1280x720'], value='1920x1080', label='Độ phân giải (30 FPS)'); quality = gr.Dropdown([('Nhanh', 'fast'), ('Cân bằng', 'balanced'), ('Đẹp (chậm)', 'best')], value='fast', label='Tốc độ / chất lượng'); burn = gr.Checkbox(label='Chèn phụ đề vào video')
        with gr.Row():
            go = gr.Button('Xuất MP4 có âm thanh', variant='primary'); go2 = gr.Button('Xuất MP4 không âm thanh', variant='secondary')
        player = gr.Video(label='Xem video'); output = gr.DownloadButton('Tải video MP4 về máy', variant='primary', interactive=False)
        go.click(render_audio, [z, folder, j, a, s, sc, effect, fade, burn, res, quality], [player, output])
        go2.click(render_silent, [z, folder, j, a, s, sc, effect, fade, burn, res, quality], [player, output])
    return demo


if __name__ == '__main__': build().queue().launch()
