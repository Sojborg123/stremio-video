"""Removes a lot of noise from a drawn video (SCUNet) and makes it twice as smooth in the most natural way (GMFSS), which takes about an hour each. prepare.py uses it for "best".
Usage: best.py INPUT OUTPUT [noise] [smooth]
It works in pieces of half a minute that it keeps in OUTPUT.parts, so that it goes on where it was after a crash. Prints how far it is: AT seconds"""
import functools, os, sys, types
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
EXTRA, TENSORRT = Path(__file__).resolve().parent / 'extra', r'C:\workspace\HyperMPV\vs-plugins\vsmlrt-cuda'
sys.path.insert(0, str(EXTRA))   # gmfss and scunet
import av, torch
from torch.nn.functional import avg_pool2d, interpolate, pad, prelu, scaled_dot_product_attention

PIECE = 720    # frames
CUT = 0.08     # part of the full brightness that the picture must suddenly change by, on average, to be another scene
SAME = 0.006   # a picture that changes less than this in every spot is the same drawing
FADE = 0.001   # one that changes more than this on average fades, however evenly
SURE = 6.8     # how many times as strong as the noise a difference is that cannot be noise. For a held drawing, the strongest was 6.7.
SHAPES = (4, 4), (8, 8), (16, 16), (32, 32), (2, 16), (16, 2), (4, 24), (24, 4)   # the spots to look at for that: also thin ones, for lines that move
ENCODER, FORMAT, OPTIONS = 'hevc_nvenc', 'p010le', {'preset': 'p4', 'tune': 'hq', 'rc': 'constqp', 'qp': '12', 'bf': '0'}
torch.set_grad_enabled(False)
KERNELS = '''
// Moves every spot along the flow and adds up what lands in the same place, each with its weight. The last channel is the sum of the weights.
extern "C" __global__ void splat(int n, int c, int h, int w, const float* in, const float* flow, const float* weight, float* out) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x, size = h * w, one = i / size, at = i % size;
    if (i >= n * size) return;
    const float x = at % w + flow[one * 2 * size + at], y = at / w + flow[(one * 2 + 1) * size + at], much = weight[one * size + at];
    if (!(fabsf(x) < 1e6f && fabsf(y) < 1e6f)) return;
    const int left = (int)floorf(x), top = (int)floorf(y);
    for (int k = 0; k <= c; k++) {
        const float value = k < c ? in[((size_t)one * c + k) * size + at] * much : much;
        for (int corner = 0; corner < 4; corner++) {
            const int tx = left + corner % 2, ty = top + corner / 2;
            if (tx >= 0 && tx < w && ty >= 0 && ty < h)
                atomicAdd(out + ((size_t)one * (c + 1) + k) * size + ty * w + tx, value * (corner % 2 ? x - left : left + 1 - x) * (corner / 2 ? y - top : top + 1 - y));
        }
    }
}
// How far each spot of one picture is from its likeness in the other, at most r away.
extern "C" __global__ void near(int n, int c, int h, int w, int r, const float* a, const float* b, float* flow) {
    const int i = blockIdx.x * blockDim.x + threadIdx.x, size = h * w, one = i / size, at = i % size, x = at % w, y = at / w;
    if (i >= n * size) return;
    float most = -1e30f, sum = 0, sx = 0, sy = 0;
    for (int dy = max(-r, -y); dy <= min(r, h - 1 - y); dy++)
        for (int dx = max(-r, -x); dx <= min(r, w - 1 - x); dx++) {
            float score = 0;
            for (int k = 0; k < c; k++)
                score += a[((size_t)one * c + k) * size + at] * b[((size_t)one * c + k) * size + at + dy * w + dx];
            score /= sqrtf(c);
            if (score > most) {
                const float less = expf(most - score);
                sum *= less, sx *= less, sy *= less, most = score;
            }
            const float part = expf(score - most);
            sum += part, sx += part * dx, sy += part * dy;
        }
    flow[one * 2 * size + at] = sx / sum, flow[(one * 2 + 1) * size + at] = sy / sum;
}'''


def scunet():
    """The network that removes noise, for half a picture (1088x1024)."""
    try:   # with NVIDIA's TensorRT, which is twice as fast
        os.environ['PATH'] += os.pathsep + TENSORRT
        import tensorrt_bindings as trt
        engine = trt.Runtime(trt.Logger(trt.Logger.ERROR)).deserialize_cuda_engine((EXTRA / 'scunet/1088x1024.engine').read_bytes())
        context = engine.create_execution_context()

        def run(x):
            x = x.contiguous()
            out = torch.empty_like(x)
            context.set_tensor_address('input', x.data_ptr())
            context.set_tensor_address('output', out.data_ptr())
            if not context.execute_async_v3(torch.cuda.current_stream().cuda_stream):
                raise RuntimeError('TensorRT stopped')
            return out
        run.needs = engine   # for as long as the context is there
        return run
    except Exception as why:   # the engine fits only one TensorRT and one kind of graphics card
        print('Without TensorRT:', why, flush=True)
    from scunet.network_scunet import SCUNet
    network = SCUNet(config=[4] * 7)
    network.load_state_dict(torch.load(EXTRA / 'scunet/scunet_color_real_psnr.pth', weights_only=True))
    network = network.half().cuda().eval().to(memory_format=torch.channels_last)
    return lambda x: network(x.half().to(memory_format=torch.channels_last)).float()


def gmfss():
    """The network that draws the picture halfway two others. It calculates what its authors' code does, but the slow parts in a quicker way: both
    directions at once, on the graphics card's own routines, and without changing back and forth between half and full precision."""
    from gmfss import util
    from gmfss.GMFSS import GMFSS
    from gmfss.gmflow import gmflow, transformer
    # torch only asks this module for the folders with headers, and it would need setuptools.
    sys.modules.setdefault('torch.utils.cpp_extension', types.SimpleNamespace(include_paths=lambda kind: [], COMMON_NVCC_FLAGS=[], COMMON_HIPCC_FLAGS=[]))
    kernels = {name: torch.cuda._compile_kernel(KERNELS, name) for name in ('splat', 'near')}

    def run(name, count, *args):
        kernels[name](grid=((count + 255) // 256, 1, 1), block=(256, 1, 1), args=[x.float().contiguous() if torch.is_tensor(x) else x for x in args])

    def move(x, flow, weight):
        n, c, h, w = x.shape
        out = torch.zeros(n, c + 1, h, w, device=x.device)
        run('splat', n * h * w, n, c, h, w, x, flow, weight.float().exp(), out)
        return out[:, :-1] / (out[:, -1:] + 1e-7)

    def near(a, b, radius):
        n, c, h, w = a.shape
        flow = torch.empty(n, 2, h, w, device=a.device)
        run('near', n * h * w, n, c, h, w, radius, a, b, flow)
        return flow, None

    def attention(q, k, v):   # with a dimension for its one head, or it is ten times slower
        return scaled_dot_product_attention(q[:, None], k[:, None], v[:, None]).squeeze(1)

    def far(a, b, both=True):   # in full precision, because half of it rounds places to a quarter of a pixel
        n, c, h, w = a.shape
        y, x = torch.meshgrid(torch.arange(h, device=a.device), torch.arange(w, device=a.device), indexing='ij')
        grid = torch.stack((x, y), -1).view(1, -1, 2).float()
        a, b = (x.flatten(2).transpose(1, 2).float() for x in (a, b))
        return (attention(torch.cat((a, b)), torch.cat((b, a)), grid.expand(2 * n, -1, -1)) - grid).transpose(1, 2).view(-1, 2, h, w), None

    def windows(q, k, v, num_splits, with_shift, h, w, attn_mask):
        b, _, c = q.shape
        step = h // num_splits // 2, w // num_splits // 2

        def split(x):
            x = x.view(b, h, w, c)
            return transformer.split_feature(x.roll((-step[0], -step[1]), (1, 2)) if with_shift else x, num_splits, True).view(b, num_splits ** 2, -1, c)
        out = scaled_dot_product_attention(split(q), split(k), split(v), attn_mask if with_shift else None)   # as if the windows were its heads
        out = transformer.merge_splits(out.reshape(-1, h // num_splits, w // num_splits, c), num_splits, True)
        return (out.roll(step, (1, 2)) if with_shift else out).view(b, -1, c)

    def spread(self, feature, flow, local_window_attn, local_window_radius):
        n, c, h, w = feature.shape
        flat = feature.flatten(2).transpose(1, 2)
        q = self.q_proj(flat)
        if not local_window_attn:
            return attention(q, self.k_proj(q), flow.flatten(2).transpose(1, 2).to(q.dtype)).transpose(1, 2).view(n, 2, h, w).float()
        r = local_window_radius
        q, k, flow = q.transpose(1, 2).view(n, c, h, w), pad(self.k_proj(flat).transpose(1, 2).view(n, c, h, w), (r,) * 4), pad(flow, (r,) * 4)
        spots = [(slice(y, y + h), slice(x, x + w)) for y in range(2 * r + 1) for x in range(2 * r + 1)]
        chance = torch.stack([(q * k[..., y, x]).sum(1, dtype=torch.float32) for y, x in spots], 1).div_(c ** 0.5).softmax(1)
        return sum(chance[:, i:i + 1] * flow[..., y, x] for i, (y, x) in enumerate(spots))

    def halved(self, a, b, usual=transformer.FeatureTransformer.forward, **more):
        with torch.autocast('cuda', enabled=False):
            return usual(self, a.half(), b.half(), **more)
    usual_mask = transformer.generate_shift_window_attn_mask
    transformer.generate_shift_window_attn_mask = functools.lru_cache(8)(lambda *a, **sizes: usual_mask(*a, **sizes).half()[None])
    transformer.single_head_split_window_attention, transformer.FeatureFlowAttention.forward, transformer.FeatureTransformer.forward = windows, spread, halved
    gmflow.global_correlation_softmax, gmflow.local_correlation_softmax = far, near
    util.MyPReLU.forward = lambda self, x: prelu(x, self.weight)
    net = GMFSS(str(EXTRA / 'gmfss/models'), 'union', 1.0, False).cuda().eval().half()
    for part in (net.feat_ext, net.metricnet, net.fusionnet):
        part.to(memory_format=torch.channels_last)

    @torch.autocast('cuda')
    def between(a, b):
        h, w = a.shape[-2:]
        both = pad(torch.cat((a, b)), (0, -w % 64, 0, -h % 64), mode='replicate').half()
        small = interpolate(both, scale_factor=0.5, mode='bilinear')
        flows = net.flownet(*small.chunk(2), pred_bidir_flow=True)
        flow, weight, moved = flows / 2, torch.cat(net.metricnet(*small.chunk(2), *flows.chunk(2))).float() / 2, []
        for x, part in zip((small, *net.feat_ext(both)), (1, 1, 0.5, 0.25)):
            size = lambda y: y if part == 1 else interpolate(y, scale_factor=part, mode='bilinear')
            moved.append(move(x, size(flow) * part, size(weight)).half())
        rife = net.ifnet(*small.chunk(2), torch.full((1,), 0.5, device=a.device, dtype=torch.half))
        first, second = moved[0].chunk(2)
        return net.fusionnet(torch.cat((first, rife, second), 1), *(x.flatten(0, 1)[None] for x in moved[1:]))[..., :h, :w].float().clamp(0, 1)
    return between


def networks(noise, smooth):
    """The functions that clean a picture and that draw the one halfway two others."""
    torch.cuda.set_per_process_memory_fraction(0.6)   # some room stays for what else runs
    network = noise and scunet()

    def clean(x):   # in two halves that overlap, unless it is as wide as one
        h, w = x.shape[-2:]
        big = pad(x, (0, max(0, 1024 - w), 0, 1088 - h), mode='replicate')
        done = network(big[..., :1024])
        if w > 1024:
            done = torch.cat((done[..., :w // 2], network(big[..., -1024:])[..., w // 2 - w:]), -1)
        return done[..., :h, :w].clamp(0, 1)
    return clean if noise else None, gmfss() if smooth else None


def looks(change):
    """A difference between two pictures, averaged over spots of each shape, which overlap."""
    return [avg_pool2d(change, shape, tuple(side // 2 for side in shape)) for shape in SHAPES]


def only_new(clean):
    """Cleans just the part of a picture that changed, because a drawing is mostly shown for two or three frames, and then often only a mouth moves."""
    noisy = done = noise = None

    def go(x):
        nonlocal noisy, done, noise
        wide = x.shape[-1]
        first, last = 0, wide
        if done is not None:
            change = (x - noisy).mean(1, True)
            if change.mean().abs() < FADE:
                new = [(at.min().item() * (w // 2), at.max().item() * (w // 2) + w) for spots, usual, (_, w) in zip(looks(change), noise, SHAPES)
                       if len(at := (spots.abs() > SURE * usual).any(-2).flatten().nonzero())]
                if not new:
                    return done
                first, last = max(0, min(a for a, _ in new) - 32), min(wide, max(b for _, b in new) + 32)
        start = max(0, min((first + last) // 2 - 512, wide - 1024))   # the network takes 1024 columns at a time, and needs to see what is around
        if max(0, first - 64) >= start and min(wide, last + 64) <= start + 1024:
            fresh = clean(x[..., start:start + 1024])
        else:
            start, first, last, fresh = 0, 0, wide, clean(x)
        noisy, done = (torch.empty_like(x) if old is None else old.clone() for old in (noisy, done))
        noisy[..., first:last], done[..., first:last] = x[..., first:last], fresh[..., first - start:last - start]
        noise = []
        for spots, (h, w) in zip(looks((noisy - done).mean(1, True)), SHAPES):   # its strength within about 64 pixels, twice because two noisy pictures are compared
            around = max(1, 128 // h), max(1, 128 // w)
            power = interpolate(avg_pool2d(spots.square(), around, ceil_mode=True), scale_factor=around)[..., :spots.shape[-2], :spots.shape[-1]]
            noise.append((2 * power + 1e-6).sqrt())
        return done
    return go


def halfway(between, a, b, moving):
    """The picture between two others. The network only draws the part where something moves, with what is around it, and the rest stays as it is."""
    part = []
    for d, end in (1, a.shape[-2]), (0, a.shape[-1]):
        at = moving.any(d).nonzero()
        low, high = at.min().item() * 16 - 160, at.max().item() * 16 + 176
        room = max(0, 512 - (high - low)) // 2
        part.append(slice(max(0, (low - room) // 64 * 64), min(end, -(-(high + room) // 64) * 64)))
    out = a.clone()
    out[..., part[0], part[1]] = between(a[..., part[0], part[1]], b[..., part[0], part[1]])
    return out


def picture(frame):
    """A frame in red, green and blue from 0 to 1. FFmpeg's own conversion makes it a bit darker, so that every other frame would differ."""
    small, h, w = frame.format.name == 'yuv420p', frame.height, frame.width
    raw = torch.from_numpy((frame if small else frame.reformat(format='yuv420p10le')).to_ndarray()).to(DEVICE).float() * (4 if small else 1)
    y = (raw[None, None, :h] - 64) / 876
    u, v = interpolate((raw[h:].reshape(1, 2, h // 2, w // 2) - 512) / 896, scale_factor=2, mode='bicubic').split(1, 1)
    r, b = y + 1.5748 * v, y + 1.8556 * u
    return torch.cat((r, (y - 0.2126 * r - 0.0722 * b) / 0.7152, b), 1).clamp(0, 1)


def frame_of(x):
    r, g, b = x.split(1, 1)
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    color = avg_pool2d(torch.cat(((b - y) / 1.8556, (r - y) / 1.5748), 1), 2)
    raw = torch.cat((y.flatten() * 876 + 64, color.flatten() * 896 + 512)).round().to(torch.uint16).cpu().numpy()
    return av.VideoFrame.from_ndarray(raw.reshape(-1, x.shape[-1]), format='yuv420p10le').reformat(format=FORMAT)


def make(source, piece, start, end, clean, between):
    """The frames from one time up to another. Reading and writing happen in threads of their own, so that the graphics card need not wait for them."""
    draft, last, change, clean, waiting = piece.with_suffix('.tmp'), None, 0, clean and only_new(clean), deque()
    with av.open(str(source)) as video, av.open(str(draft), 'w', format='matroska') as out, ThreadPoolExecutor(1) as reader, ThreadPoolExecutor(1) as writer:
        stream = video.streams.video[0]
        stream.thread_type = 'AUTO'
        made = out.add_stream(ENCODER, rate=stream.average_rate * (2 if between else 1), options=OPTIONS)
        size, coder = stream.codec_context, made.codec_context
        coder.width, coder.height, coder.pix_fmt, coder.time_base = size.width, size.height, FORMAT, stream.time_base
        usual = 1 / stream.average_rate / stream.time_base

        def read():
            video.seek(start, stream=stream)
            for frame in video.decode(stream):
                if frame.pts is not None and frame.pts >= start:
                    yield picture(frame), frame, frame.pts

        def write(when, x, frame=None):   # as it was, if nothing changed it
            frame = frame_of(x) if clean or frame is None else frame.reformat(format=FORMAT)
            frame.pts, frame.time_base = when, stream.time_base
            out.mux(made.encode(frame))

        def show(*what):
            waiting.append(writer.submit(write, *what))
            if len(waiting) > 8:
                waiting.popleft().result()
        frames = read()
        ahead = reader.submit(next, frames, None)
        while step := ahead.result():
            ahead = reader.submit(next, frames, None)
            now, frame, at = step
            if clean:
                now = clean(now)
            if last is not None:
                show(last[2], *last[:2])
                if between and at - last[2] < 1.5 * usual:   # not over a part that was left out
                    spots = avg_pool2d((now - last[0]).abs().mean(1, True), 16, ceil_mode=True)
                    before, change = change, spots.mean().item()
                    still = spots.max().item() < SAME or min(change, abs(change - before)) > CUT   # the same drawing, or another scene
                    show((last[2] + at) // 2, *(last[:2] if still else [halfway(between, last[0], now, spots[0, 0] > SAME)]))
                print(f'AT {float(at * stream.time_base):.2f}', flush=True)
            if end is not None and at >= end:
                last = None
                break
            last = now, frame, at
        if last is not None:   # the very last one
            show(last[2], *last[:2])
        for written in waiting:
            written.result()
        out.mux(made.encode())
    finish(draft, piece)


def finish(draft, file):
    """Gives a file its name once all of it is on the disk, because the PC may crash at any time."""
    with open(draft, 'r+b') as f:
        os.fsync(f.fileno())
    draft.replace(file)


def main(source, output, *wanted, networks=networks):
    source, output, parts = Path(source), Path(output), Path(output + '.parts')
    parts.mkdir(exist_ok=True)
    with av.open(str(source)) as video:
        times = sorted(packet.pts for packet in video.demux(video.streams.video[0]) if packet.pts is not None)
    starts, tools = times[::PIECE], None
    pieces = [parts / f'{n:04}.mkv' for n in range(len(starts))]
    for piece, start, end in zip(pieces, starts, [*starts[1:], None]):
        if not piece.exists():
            tools = tools or networks('noise' in wanted, 'smooth' in wanted)
            make(source, piece, start, end, *tools)
    draft, made = output.with_suffix('.tmp'), None
    with av.open(str(draft), 'w', format='matroska') as out:
        for piece in pieces:
            with av.open(str(piece)) as part:
                stream = part.streams.video[0]
                made = made or out.add_stream_from_template(stream)
                for packet in part.demux(stream):
                    if packet.pts is not None:
                        packet.stream = made
                        out.mux(packet)
    finish(draft, output)


DEVICE = 'cuda' if torch.cuda.is_available() else 'cpu'
if __name__ == '__main__':
    main(*sys.argv[1:])
