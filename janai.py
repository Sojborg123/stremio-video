"""The engine inside VideoJaNai, for a video that plays: RIFE makes the pictures in between, and AnimeJaNai doubles their size.
It has its own programs for NVIDIA cards from the RTX 30 series on, which are two to three times as fast there as NVIDIA's TensorRT, and need no engine
that is built first. Its functions are described in https://github.com/the-database/animejanai-inference/blob/HEAD/include/aji.h"""
import ctypes as C
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import vapoursynth as vs
from vapoursynth import core

from prepare import BAKED, MODELS, settings


class Create(C.Structure):
    _fields_ = [('version', C.c_uint32), ('context', C.c_void_p), ('settings', C.c_char_p), ('models', C.c_char_p), ('trtexec', C.c_char_p), ('variables', C.c_char_p), ('slot', C.c_int),
                ('rife', C.c_char_p), ('builds', C.c_int), ('d3d11', C.c_void_p), ('engine', C.c_char_p), ('width', C.c_int), ('height', C.c_int), ('log', C.c_void_p), ('opaque', C.c_void_p)]


class Picture(C.Structure):
    """In the graphics card's memory, as NV12 or P010: the brightness, and below it the two colors in turns. Its rows are as long as VapourSynth's."""
    _fields_ = [(key, C.c_int) for key in ('width', 'height', 'format', 'matrix', 'range', 'siting')] + [('plane', C.c_void_p * 3), ('stride', C.c_ssize_t * 3)]

    @property
    def size(self):
        return C.c_size_t(self.stride[0] * self.height * 3 // 2)

    @property
    def at(self):
        return C.c_uint64(self.plane[0])


class Engine:
    def __init__(self, width, height, matrix, limits, times, upscale, drawn, bits):
        models = BAKED['janai'][not drawn] if upscale else None
        self.lib, self.cuda, self.turn = C.CDLL(str(MODELS / 'inference' / 'aji.dll'), winmode=0x1100), C.WinDLL('nvcuda'), threading.Lock()   # it finds its own parts next to it
        self.lib.aji_create.restype, self.lib.aji_last_error.restype = C.c_void_p, C.c_char_p
        self.device, self.context, self.stream, self.fetching, self.engine = C.c_int(), C.c_void_p(), C.c_void_p(), C.c_void_p(), C.c_void_p()
        self.pictures, self.rooms, self.bytes = [], [], bits // 8
        self.done, self.sent = ([C.c_void_p(), C.c_void_p()] for _ in range(2))
        self.gpu('cuInit', 0)
        self.gpu('cuDeviceGet', C.byref(self.device), 0)
        self.gpu('cuDevicePrimaryCtxRetain', C.byref(self.context), self.device)
        self.gpu('cuCtxPushCurrent_v2', self.context)
        self.helper = ThreadPoolExecutor(1, initializer=lambda: self.gpu('cuCtxSetCurrent', self.context))
        try:
            for stream in (self.stream, self.fetching):   # 1: does not wait for the others
                self.gpu('cuStreamCreate', C.byref(stream), 1)
            file = os.path.join(tempfile.gettempdir(), f'stremio-video-{times}{bool(models):d}{drawn:d}.conf')
            with open(file, 'w') as f:
                f.write(settings(models, times, drawn))
            self.engine = C.c_void_p(self.lib.aji_create(C.byref(Create(version=9, settings=file.encode(), models=str(MODELS / 'onnx').encode(), rife=str(MODELS / 'rife').encode(), slot=1))))
            wide, high = C.c_int(), C.c_int()
            if not self.engine or self.lib.aji_configure(self.engine, width, height, C.c_double(24), C.byref(wide), C.byref(high)) < 0:
                raise RuntimeError(f'AnimeJaNai did not start: {self.lib.aji_last_error(self.engine)}')
            self.width, self.height = wide.value, high.value
            look = {'matrix': {5: 1, 6: 1, 9: 3}.get(matrix, 2), 'range': 2 if limits == 0 else 1}
            self.sources = [self.picture(width, height, **look) for _ in range(2)]
            self.between = self.picture(width, height, **look)
            self.results = [self.picture(self.width, self.height, **look) for _ in range(2)]
            self.numbers, self.begun, self.past = [None, None], [None, None], 0
            for event in self.done + self.sent:
                self.gpu('cuEventCreate', C.byref(event), 0)
            for p in self.sources:
                room = C.c_void_p()
                self.gpu('cuMemHostAlloc', C.byref(room), p.size, 0)
                self.rooms.append((room, np.frombuffer((C.c_ubyte * p.size.value).from_address(room.value), f'u{self.bytes}').reshape(height * 3 // 2, -1)))
        except Exception:
            self.close()   # the graphics card's memory is full: at least it gets back what was taken so far
            raise
        finally:
            self.gpu('cuCtxPopCurrent_v2', None)

    def gpu(self, name, *args):
        code = getattr(self.cuda, name)(*args)
        if code:
            raise RuntimeError(f'{name}: error {code}')

    def ask(self, name, *args):
        code = getattr(self.lib, name)(self.engine, *args)
        if code < 0:
            raise RuntimeError(f'{name}: {self.lib.aji_last_error(self.engine)}')
        return code

    def picture(self, width, height, **look):
        # Always as if the colors sat to the left, also where they do not: they come back in the same place.
        p, at, row = Picture(width=width, height=height, format=self.bytes, siting=1, **look), C.c_uint64(), (width * self.bytes + 63) // 64 * 64   # 1 is NV12, 2 is P010
        self.gpu('cuMemAlloc_v2', C.byref(at), C.c_size_t(row * height * 3 // 2))
        p.plane[0], p.plane[1], p.stride[0], p.stride[1] = at.value, at.value + row * height, row, row
        self.pictures.append(p)
        return p

    def source(self, n, frame, other=-1):
        """Picture n of the video, on the graphics card. Two are there at a time, and the other one stays: VapourSynth does not always ask in order."""
        if n not in self.numbers:
            i = min((0, 1), key=lambda i: (self.numbers[i] == other, -1 if self.numbers[i] is None else self.numbers[i]))
            p, (room, rows), w, h = self.sources[i], self.rooms[i], frame.width, frame.height
            self.numbers[i] = None
            self.gpu('cuEventSynchronize', self.sent[i])   # the picture before may still be on its way from this room
            rows[:h, :w], rows[h:, 0:w:2], rows[h:, 1:w:2] = (np.asarray(frame[plane]) for plane in range(3))
            self.gpu('cuMemcpyHtoDAsync_v2', p.at, room, p.size, self.stream)
            self.gpu('cuEventRecord', self.sent[i], self.stream)
            self.numbers[i] = n
        return self.sources[self.numbers.index(n)]

    def begin(self, i, wanted, first, frames, scene):
        """Tells the graphics card to make a picture, as result i."""
        n, part = self.begun[i] = wanted
        p, result = self.source(n, frames[n - first], n + 1), self.results[i]
        if part:
            after, between = self.source(n + 1, frames[n + 1 - first], n), self.between if self.width > self.between.width else result
            if self.ask('aji_infer_rife_ids', C.byref(p), C.c_int64(self.past + n), C.byref(after), C.c_int64(self.past + n + 1), C.c_double(part), C.byref(between), self.stream, -1 if scene else 0) == 0:
                p = between
        if self.width > self.between.width:
            self.ask('aji_infer', C.byref(p), C.byref(result), self.stream)
        elif p is not result:   # another scene begins
            self.gpu('cuMemcpyDtoDAsync_v2', result.at, p.at, p.size, self.stream)
        self.gpu('cuEventRecord', self.done[i], self.stream)

    def make(self, wanted, then, frames, scene, out):
        """Writes a picture into out. It is wanted as (n, part), that part of the way from picture n of the video to the next, and then another one.
        frames are picture n and those after it. With scene, there is nothing between two scenes."""
        with self.turn:
            if not self.engine:
                raise RuntimeError('closed')
            self.gpu('cuCtxPushCurrent_v2', self.context)
            try:
                if wanted not in self.begun:
                    self.begin(int(self.begun[0] == then), wanted, wanted[0], frames, scene)
                i = self.begun.index(wanted)
                # The next one begins while this one is fetched. One after the other takes too long in 4K when other programs are busy as well.
                ahead = then not in self.begun and then[0] + (then[1] > 0) < wanted[0] + len(frames)
                begins = self.helper.submit(self.begin, 1 - i, then, wanted[0], frames, scene) if ahead else None
                try:
                    self.gpu('cuEventSynchronize', self.done[i])
                    self.gpu('cuMemcpyDtoHAsync_v2', out.get_write_ptr(0), self.results[i].at, self.results[i].size, self.fetching)
                    self.gpu('cuStreamSynchronize', self.fetching)
                finally:
                    if begins:
                        begins.result()
            finally:
                self.gpu('cuCtxPopCurrent_v2', None)

    def close(self):
        with self.turn:
            self.helper.shutdown()
            self.gpu('cuCtxPushCurrent_v2', self.context)
            if self.engine:
                self.lib.aji_destroy(C.byref(self.engine))
            for p in self.pictures:
                self.gpu('cuMemFree_v2', p.at)
            for room, _ in self.rooms:
                self.gpu('cuMemFreeHost', room)
            for event in filter(None, self.done + self.sent):
                self.gpu('cuEventDestroy_v2', event)
            for stream in filter(None, (self.stream, self.fetching)):
                self.gpu('cuStreamDestroy_v2', stream)
            self.gpu('cuCtxPopCurrent_v2', None)
            self.gpu('cuDevicePrimaryCtxRelease', self.device)


ready, turn = {}, threading.Lock()   # engines that nothing uses now, and what ends each of them


def lend(*how):
    """An engine for such a video. The player starts its script anew after every jump, and one that is there already saves a third of a second."""
    with turn:
        engine, end = ready.pop(how, (None, None))
    if not engine:
        return Engine(*how)
    end.cancel()
    # The next pictures are others than those that had the same numbers before.
    engine.numbers, engine.begun, engine.past = [None, None], [None, None], engine.past + (1 << 32)
    return engine


def keep(engine, how):
    """For the next minute."""
    def finish():
        with turn:
            if ready.get(how, (None,))[0] is not engine:
                return   # it is in use again
            del ready[how]
        engine.close()
    end = threading.Timer(60, finish)
    end.daemon = True
    with turn:
        spare = how in ready
        if not spare:
            ready[how] = engine, end
    engine.close() if spare else end.start()


def improve(clip, props, times, scene, upscale, drawn):
    """So many times as many pictures, and with upscale each of them twice as wide and high. props are those of the video's first picture."""
    bits = 16 if upscale or clip.format.bits_per_sample > 8 else 8   # more than the video has would only be more to copy
    how = clip.width, clip.height, props.get('_Matrix', props.get('_ColorSpace')), props.get('_ColorRange'), times, upscale, drawn, bits   # the player has its own name for the matrix
    kinds = {8: (vs.YUV420P8, vs.GRAY8), 16: (vs.YUV420P16, vs.GRAY16)}
    engine, clip = lend(*how), core.resize.Point(clip, format=kinds[bits][0])
    vs.register_on_destroy(lambda: keep(engine, how))
    w, h, parts = engine.width, engine.height, [i / times for i in range(not upscale, times)]   # without upscaling, the video's own pictures stay as they are
    wanted = lambda n: (n // len(parts), parts[n % len(parts)])

    def make(n, f):
        out = core.create_video_frame(kinds[bits][1], w, h * 3 // 2)
        for key, value in f[0].props.items():
            out.props[key] = value
        engine.make(wanted(n), wanted(n + 1), f, scene, out)
        return out
    ahead = [clip, clip[1:] + clip[-1:], clip[2:] + clip[-1:] * 2][:3 - upscale]   # without upscaling, the next picture in between needs yet another one
    given = [core.std.Interleave([c] * len(parts)) for c in ahead]
    made = core.std.ModifyFrame(core.std.BlankClip(given[0], w, h * 3 // 2, kinds[bits][1], keep=True), given, make)
    colors = core.std.Crop(made, top=h)
    made = core.std.ShufflePlanes([core.std.Crop(made, bottom=h // 2), *(core.resize.Point(colors, width=w // 2, src_left=at) for at in (-0.5, 0.5))], [0, 0, 0], vs.YUV)
    return made if upscale else core.std.Interleave([clip, *(made[i::len(parts)] for i in range(len(parts)))])
