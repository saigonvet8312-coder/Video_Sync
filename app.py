import json, os, re, zipfile, tempfile, subprocess, unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from functools import lru_cache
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
# (preset x264, crf, preset NVENC, cq NVENC)
QUALITY = {'fast': ('ultrafast', 23, 'p2', 24), 'balanced': ('veryfast', 21, 'p4', 22), 'best': ('medium', 18, 'p6', 19)}
DISSOLVE = 12  # khung hình (0.4 giây) của chuyển cảnh mờ chồng
SNAP = Decimal('0.25')
GRADES = {  # chỉnh màu
    'cinematic': 'eq=contrast=1.08:saturation=0.92,colorbalance=rs=-0.05:bs=0.06:rh=0.08:bh=-0.06',
    'grimdark': 'eq=contrast=1.18:brightness=-0.03:saturation=0.75:gamma=0.95,colorbalance=rs=0.04:bs=-0.03:rm=0.06:bm=-0.04:rh=0.05:bh=-0.05',
    'bw': 'hue=s=0,eq=contrast=1.15',
    'sepia': 'colorchannelmixer=.393:.769:.189:0:.349:.686:.168:0:.272:.534:.131',
    'cool': 'colorbalance=bs=0.08:bm=0.05:rh=-0.03,eq=saturation=0.95',
    'warm': 'colorbalance=rs=0.06:rm=0.05:bh=-0.05,eq=saturation=1.05',
}
VIGNETTE = {'low': 'PI/3.5', 'mid': 'PI/4.5', 'high': 'PI/6'}  # góc càng nhỏ càng tối viền
GRAIN = {'low': 8, 'mid': 16, 'high': 28}                      # hạt phim / nhiễu điện ảnh
FOG = {'low': 0.22, 'mid': 0.35, 'high': 0.5}                  # độ đậm sương mù
EMBERS = {'low': 25, 'mid': 50, 'high': 90}                    # số hạt tàn lửa
ASH = {'low': 40, 'mid': 90, 'high': 160}                      # số hạt bụi / tro
LOOP = 20                                                      # giây: lớp phủ lặp liền mạch sau mỗi chu kỳ này
NAME_TIME = re.compile(r'g\d+[-_](\d+)_(\d+)_(\d+)[-_](\d+)_(\d+)_(\d+)')  # g001-0_0_0-0_0_3 (giờ_phút_giây bắt đầu - kết thúc)


def run(*args, cwd=None):
    r = subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *map(str, args)], cwd=cwd, stderr=subprocess.PIPE, text=True, errors='replace')
    if r.returncode: raise RuntimeError('ffmpeg lỗi: ' + r.stderr.strip()[-400:])


@lru_cache(maxsize=None)
def has_nvenc():
    """Thử mã hoá 1 video nhỏ bằng card NVIDIA; lỗi (thiếu card/driver cũ) thì coi như không có."""
    try: run('-f', 'lavfi', '-i', 'color=c=black:s=256x256:d=0.2', '-c:v', 'h264_nvenc', '-f', 'null', '-'); return True
    except Exception: return False


def video_args(kind, quality, intermediate=False):
    p, c, gp, gq = QUALITY.get(quality, QUALITY['fast'])
    if intermediate: p, c, gp, gq = 'ultrafast', 16, 'p1', 14
    if kind == 'nvenc': return ['-c:v', 'h264_nvenc', '-preset', gp, '-rc', 'vbr', '-cq', gq, '-b:v', '0', '-pix_fmt', 'yuv420p']
    return ['-c:v', 'libx264', '-preset', p, '-crf', c, '-pix_fmt', 'yuv420p']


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


def make_overlay(root, w, h, seconds, fog, embers, ash):
    """Tạo video nền đen gồm sương mù + tàn lửa + bụi/tro (vẽ bằng code, không cần tải gì). Lặp liền mạch mỗi LOOP giây."""
    import numpy as np
    from PIL import Image
    ow, oh = max(2, w // 4 * 2), max(2, h // 4 * 2)  # nửa độ phân giải, lên khung hình sẽ mềm như có glow
    secs = min(LOOP, max(1.0, seconds)); nframes = int(secs * FPS); rng = np.random.default_rng(7)
    sc = max(ow, oh) / 640  # kích thước hạt tỉ lệ theo độ phân giải
    margin = int(14 * sc); span = oh + 2 * margin
    gw, gh = max(8, int(96 * ow / max(ow, oh))), max(8, int(96 * oh / max(ow, oh)))
    gx, gy = np.meshgrid(np.linspace(0, 1, gw), np.linspace(0, 1, gh))
    waves = [(rng.uniform(-3.4, 3.4), rng.uniform(-3.4, 3.4), rng.uniform(0, 6.283), int(rng.choice([-2, -1, 1, 2])), 1 / (k + 1) ** 0.7) for k in range(8)]
    wsum = sum(x[4] for x in waves); tint = np.array([150, 145, 140], np.float32)

    def group(n, ky_choices, direction, sigmas, weights, color, bright, flicker):
        return dict(n=n, dir=direction, color=np.array(color, np.float32), flicker=flicker,
                    x0=rng.uniform(0, ow, n), y0=rng.uniform(0, span, n), ky=rng.choice(ky_choices, n),
                    ax=rng.uniform(4, 22, n) * sc, mx=rng.integers(2, 6, n), phx=rng.uniform(0, 6.283, n),
                    sigma=rng.choice(sigmas, n, p=weights) * sc, bright=rng.uniform(*bright, n),
                    mf=rng.integers(20, 60, n), phf=rng.uniform(0, 6.283, n))
    groups = []
    if ash: groups.append(group(ash, [1, 1, 2], 1, [0.7, 1.0, 1.5], [0.5, 0.35, 0.15], (195, 195, 190), (0.25, 0.7), False))
    if embers: groups.append(group(embers, [2, 3, 4], -1, [0.8, 1.2, 1.8, 2.6], [0.35, 0.35, 0.2, 0.1], (255, 130, 40), (0.6, 1.3), True))
    out = Path(root) / 'fx.mp4'
    p = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{ow}x{oh}', '-r', str(FPS), '-i', '-',
                          '-an', '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '12', '-pix_fmt', 'yuv444p', str(out)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in range(nframes):
            t = f / FPS; ph = 2 * np.pi * t / LOOP; canvas = np.zeros((oh, ow, 3), np.float32)
            if fog:
                v = sum(a_ * np.sin(2 * np.pi * (fx_ * gx + fy_ * gy) + p0 + m * ph) for fx_, fy_, p0, m, a_ in waves) / wsum
                v = np.clip((v * 0.5 + 0.5 - 0.35) / 0.55, 0, 1); v = v * v * (3 - 2 * v) * fog
                big = Image.fromarray((v * 255).astype(np.uint8)).resize((ow, oh), Image.BICUBIC)
                canvas += (np.asarray(big, np.float32) / 255)[..., None] * tint
            for g in groups:
                ys = (g['y0'] + g['dir'] * g['ky'] * span * t / LOOP) % span - margin
                xs = g['x0'] + g['ax'] * np.sin(g['mx'] * ph + g['phx'])
                b = g['bright'].copy()
                if g['flicker']: b = b * (0.55 + 0.45 * np.sin(g['mf'] * ph + g['phf'])) * np.clip(ys / oh, 0, 1) ** 0.6  # tàn lửa lụi dần khi bay lên
                for k in range(g['n']):
                    if b[k] <= 0.01: continue
                    sg = float(g['sigma'][k]); r = int(np.ceil(3 * sg)); xi, yi = int(np.floor(xs[k])), int(np.floor(ys[k]))
                    rel = np.arange(-r, r + 1); px, py = xi + rel, yi + rel
                    wx = np.exp(-((px - xs[k]) ** 2) / (2 * sg * sg)); wy = np.exp(-((py - ys[k]) ** 2) / (2 * sg * sg))
                    mx_, my_ = (px >= 0) & (px < ow), (py >= 0) & (py < oh)
                    if not mx_.any() or not my_.any(): continue
                    canvas[np.ix_(py[my_], px[mx_])] += (wy[my_][:, None] * wx[mx_][None, :])[..., None] * (g['color'] * b[k])
            p.stdin.write(np.clip(canvas, 0, 255).astype(np.uint8).tobytes())
        p.stdin.close(); err = p.stderr.read().decode(errors='replace'); p.wait()
    except BrokenPipeError:
        err = p.stderr.read().decode(errors='replace'); p.wait()
        raise RuntimeError('Không tạo được lớp phủ hiệu ứng: ' + err.strip()[-300:])
    if p.returncode: raise RuntimeError('Không tạo được lớp phủ hiệu ứng: ' + err.strip()[-300:])
    return out


def render(z, folder, j, a, srt=None, script=None, effect='none', fade=False, burn=False, res='1920x1080', quality='fast', encoder='auto', progress=gr.Progress(), audio=True, fx=None):
    kinds = ['nvenc', 'cpu'] if encoder in ('auto', 'nvenc') and has_nvenc() else ['cpu']
    if encoder == 'nvenc' and kinds == ['cpu']: gr.Info('Không dùng được card NVIDIA (thiếu driver hoặc FFmpeg không hỗ trợ NVENC), chuyển sang CPU.')
    out = None
    for kind in kinds:
        try: out = _render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, kind, progress, audio, fx or {}); break
        except Exception as e:
            if kind == 'nvenc': gr.Info('Mã hoá bằng card NVIDIA lỗi, tự chuyển sang CPU.'); continue
            raise gr.Error(f'Không xuất được video: {e}')
    gr.Info('Bộ mã hoá: ' + ('card NVIDIA (NVENC)' if kind == 'nvenc' else 'CPU'))
    return out, gr.update(value=out, interactive=True)


def _fx(grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck):
    return dict(grade=grade, vignette=vignette, grain=grain, fog=fog, embers=embers, ash=ash, blurbg=blurbg, music=music, music_vol=music_vol, duck=duck)


def render_audio(z, folder, j, a, srt, script, effect, fade, burn, res, quality, encoder, grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck, progress=gr.Progress()):
    return render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, encoder, progress, True, _fx(grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck))


def render_silent(z, folder, j, a, srt, script, effect, fade, burn, res, quality, encoder, grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck, progress=gr.Progress()):
    return render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, encoder, progress, False, _fx(grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck))


def _render(z, folder, j, a, srt, script, effect, fade, burn, res, quality, kind, progress, audio, fx):
    from PIL import Image
    z = folder or z
    _, items, names, _, _, _ = plan(z, j, a, srt, script, effect, fade)
    if burn and not srt: raise ValueError('Cần SRT để chèn phụ đề')
    w, h = map(int, res.split('x')); root = Path(tempfile.mkdtemp(prefix='videosync_')); a = Path(a).resolve(); n = len(items)
    music = Path(fx['music']).resolve() if audio and fx.get('music') else None
    grade, vig, grain = GRADES.get(fx.get('grade')), VIGNETTE.get(fx.get('vignette')), GRAIN.get(fx.get('grain'))
    fog, emb, ash = FOG.get(fx.get('fog')), EMBERS.get(fx.get('embers')), ASH.get(fx.get('ash'))
    overlay = bool(fog or emb or ash)
    flags = [parse_effect(f_)[1] for _, _, f_ in items]
    starts = [sum(f for _, f, _ in items[:i]) for i in range(n)]
    hb = [0] * n  # nửa độ rộng chuyển cảnh mờ chồng tại ranh giới trước cảnh i (0 = cắt thẳng)
    for i in range(1, n):
        if flags[i - 1] or flags[i]: hb[i] = min(DISSOLVE // 2, items[i - 1][1] // 4, items[i][1] // 4)
    dissolve = any(hb); video_post = dissolve or burn or bool(grade or vig or grain or overlay)
    clip_enc = video_args(kind, quality, intermediate=video_post)  # có xử lý hậu kỳ thì clip chỉ là bản trung gian
    cpus = os.cpu_count() or 2; workers = max(1, min(cpus, 4)); threads = max(1, cpus // workers)
    if kind == 'nvenc': workers = min(workers, 2)  # card GeForce giới hạn số phiên mã hoá song song
    srcs, odd = [], []
    with (nullcontext() if isinstance(z, (list, tuple)) else zipfile.ZipFile(z)) as archive:
        for i, (nm, _, _) in enumerate(items):
            src = root / f'img{i}{Path(nm).suffix}'
            src.write_bytes(Path(names[nm]).read_bytes() if archive is None else archive.read(names[nm])); srcs.append(src)
            with Image.open(src) as im: odd.append(abs(im.size[0] / im.size[1] - w / h) > 0.02 * (w / h))

    def make_clip(i):
        _, frames, fx_ = items[i]; motion, _ = parse_effect(fx_)
        pre = hb[i]; post = hb[i + 1] if i + 1 < n else 0; total = pre + frames + post; out = root / f'clip{i}.mp4'
        vf = f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1'
        if fx.get('blurbg') and odd[i]:  # nền mờ thay cho viền đen khi ảnh lệch tỉ lệ khung hình
            bw, bh = max(16, w // 8), max(16, h // 8)
            vf = (f'split[bg][fg];[bg]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},gblur=sigma=3,scale={w}:{h},eq=brightness=-0.06[b];'
                  f'[fg]scale={w}:{h}:force_original_aspect_ratio=decrease[f];[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1')
        if motion == 'none': vf += f',fps={FPS}'
        else:
            t = f'clip((on-{pre})/{max(1, frames - 1)},0,1)'
            zoom = {'zoom_in': f'1+0.12*{t}', 'zoom_out': f'1.12-0.12*{t}'}.get(motion, '1.12')
            x = {'pan_left': f'(iw-iw/zoom)*(1-{t})', 'pan_right': f'(iw-iw/zoom)*{t}'}.get(motion, '(iw-iw/zoom)/2')
            y = {'pan_up': f'(ih-ih/zoom)*(1-{t})', 'pan_down': f'(ih-ih/zoom)*{t}'}.get(motion, '(ih-ih/zoom)/2')
            vf += f",scale={w * 2}:{h * 2},zoompan=z='{zoom}':x='{x}':y='{y}':d={total}:s={w}x{h}:fps={FPS}"
        run('-loop', '1', '-i', srcs[i], '-vf', vf, '-frames:v', total, '-an', *clip_enc, '-threads', threads, out)
        return i, out

    clips = [None] * n; ov_path = None
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(make_clip, i) for i in range(n)]
        if overlay:
            progress(0, desc='Đang tạo lớp phủ sương mù / tàn lửa / bụi...')
            ov_path = make_overlay(root, w, h, sum(f for _, f, _ in items) / FPS, fog, emb, ash)
        for done, fut in enumerate(as_completed(futures), 1):
            i, clips[i] = fut.result(); progress(done / n, desc=f'Đã xong {done}/{n} cảnh')
    if burn: (root / 'subtitle.srt').write_bytes(Path(srt).read_bytes())
    enc = video_args(kind, quality); output = root / 'output.mp4'
    tail = ['-c:a', 'aac', '-b:a', '192k', '-shortest'] if audio else []
    if not video_post and not music:  # ghép thẳng, không mã hoá lại
        listing = root / 'concat.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in clips))
        args = ['-f', 'concat', '-safe', '0', '-i', listing]
        args += ['-i', a, '-map', '0:v:0', '-map', '1:a:0'] if audio else ['-map', '0:v:0', '-an']
        run(*args, '-c:v', 'copy', *tail, '-movflags', '+faststart', output, cwd=root)
    else:  # một lượt mã hoá: chuyển cảnh + màu + lớp phủ + vignette + hạt phim + phụ đề + âm thanh/nhạc nền
        args, parts, step = [], [], 0
        if dissolve:
            args += [x for c in clips for x in ('-i', c)]; ni = n
            parts += [f'[{k}:v]fps={FPS},settb=AVTB,setsar=1[v{k}]' for k in range(n)]; cur = 'v0'
            for k in range(1, n):
                if hb[k]: parts.append(f'[{cur}][v{k}]xfade=transition=fade:duration={2 * hb[k] / FPS:.4f}:offset={(starts[k] - hb[k]) / FPS:.4f},settb=AVTB[a{k}]')
                else: parts.append(f'[{cur}][v{k}]concat=n=2:v=1:a=0,settb=AVTB[a{k}]')
                cur = f'a{k}'
        else:
            listing = root / 'concat.txt'; listing.write_text(''.join(f"file '{p.name}'\n" for p in clips))
            args += ['-f', 'concat', '-safe', '0', '-i', listing]; ni = 1; cur = '0:v'

        def add(filt):
            nonlocal cur, step
            step += 1; parts.append(f'[{cur}]{filt}[s{step}]'); cur = f's{step}'

        if video_post:
            add('format=yuv420p')
            if grade: add(grade)
            if overlay:
                args += ['-stream_loop', '-1', '-i', ov_path]; oi = ni; ni += 1
                parts.append(f'[{oi}:v]scale={w}:{h},setsar=1,format=gbrp[ov]'); add('format=gbrp')
                step += 1; parts.append(f'[{cur}][ov]blend=all_mode=screen:shortest=1,format=yuv420p[s{step}]'); cur = f's{step}'
            if vig: add(f'vignette=angle={vig}')
            if grain: add(f'noise=alls={grain}:allf=t+u')
            if burn: add('subtitles=subtitle.srt')
        amap = None
        if audio:
            args += ['-i', a]; ai = ni; ni += 1; amap = f'{ai}:a:0'
            if music:
                args += ['-stream_loop', '-1', '-i', music]; mi = ni; ni += 1
                vol = max(0.0, min(100.0, float(fx.get('music_vol') or 20))) / 100
                if fx.get('duck', True):  # nhạc tự nhỏ lại khi có giọng đọc
                    parts += [f'[{mi}:a]volume={vol:.3f}[mus]', f'[{ai}:a]asplit=2[vm][vs]', '[mus][vs]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=600[duck]',
                              '[vm][duck]amix=inputs=2:duration=first:dropout_transition=0,volume=2,alimiter=limit=0.95[aout]']
                else:
                    parts += [f'[{mi}:a]volume={vol:.3f}[mus]', f'[{ai}:a][mus]amix=inputs=2:duration=first:dropout_transition=0,volume=2,alimiter=limit=0.95[aout]']
                amap = '[aout]'
        maps = ['-map', f'[{cur}]' if video_post else '0:v:0'] + (['-map', amap] if audio else ['-an'])
        run(*args, *(['-filter_complex', ';'.join(parts)] if parts else []), *maps, *(enc if video_post else ['-c:v', 'copy']), *tail, '-movflags', '+faststart', output, cwd=root)
    for p in clips + srcs: p.unlink()
    return str(output)


LEVELS = [('Tắt', 'off'), ('Nhẹ', 'low'), ('Vừa', 'mid'), ('Mạnh', 'high')]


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
        with gr.Accordion('Hiệu ứng hình ảnh và âm thanh', open=True):
            with gr.Row():
                grade = gr.Dropdown([('Không', 'off'), ('Điện ảnh (xanh ngọc - cam)', 'cinematic'), ('Grimdark (tối, ấm)', 'grimdark'), ('Đen trắng', 'bw'), ('Sepia', 'sepia'), ('Lạnh', 'cool'), ('Ấm', 'warm')], value='off', label='Chỉnh màu')
                vignette = gr.Dropdown(LEVELS, value='off', label='Vignette (tối viền)')
                grain = gr.Dropdown(LEVELS, value='off', label='Hạt phim / nhiễu điện ảnh')
            with gr.Row():
                fog = gr.Dropdown(LEVELS, value='off', label='Sương mù'); embers = gr.Dropdown(LEVELS, value='off', label='Tàn lửa bay'); ash = gr.Dropdown(LEVELS, value='off', label='Bụi / tro tàn')
                blurbg = gr.Checkbox(value=False, label='Nền mờ (thay viền đen khi ảnh lệch tỉ lệ)')
            with gr.Row():
                music = gr.File(label='Nhạc nền (MP3/WAV, tùy chọn)', file_types=['.mp3', '.wav']); music_vol = gr.Slider(0, 100, value=20, step=1, label='Âm lượng nhạc nền (%)'); duck = gr.Checkbox(value=True, label='Tự hạ nhạc khi có giọng đọc')
        res = gr.Radio(['1920x1080', '1080x1920', '1280x720'], value='1920x1080', label='Độ phân giải (30 FPS)'); quality = gr.Dropdown([('Nhanh', 'fast'), ('Cân bằng', 'balanced'), ('Đẹp (chậm)', 'best')], value='fast', label='Tốc độ / chất lượng'); encoder = gr.Dropdown([('Tự động (ưu tiên card NVIDIA)', 'auto'), ('CPU', 'cpu'), ('Card NVIDIA (NVENC)', 'nvenc')], value='auto', label='Bộ mã hoá'); burn = gr.Checkbox(label='Chèn phụ đề vào video')
        with gr.Row():
            go = gr.Button('Xuất MP4 có âm thanh', variant='primary'); go2 = gr.Button('Xuất MP4 không âm thanh', variant='secondary')
        player = gr.Video(label='Xem video'); output = gr.DownloadButton('Tải video MP4 về máy', variant='primary', interactive=False)
        ins = [z, folder, j, a, s, sc, effect, fade, burn, res, quality, encoder, grade, vignette, grain, fog, embers, ash, blurbg, music, music_vol, duck]
        go.click(render_audio, ins, [player, output])
        go2.click(render_silent, ins, [player, output])
    return demo


if __name__ == '__main__': build().queue().launch()
