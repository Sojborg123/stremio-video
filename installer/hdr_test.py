"""Makes hdr-test.mkv for "Find out what your screen can do": one picture for each brightness, with squares of that brightness in an area as bright as HDR goes. Where the screen can
do no more, both look the same and the squares are gone. page-look.js knows the same numbers.
Usage: hdr_test.py FFMPEG OUTPUT.mkv   (FFmpeg with libx265)"""
import subprocess, sys
import numpy as np

NITS = [round(25 * 1.06**i) * 10 for i in range(49)]   # 250 to 4100


def code(nits):
    """SMPTE ST 2084 in 10 bits, as video has it: 64 is black, 940 is 10,000 nits"""
    y = (nits / 10000) ** (2610 / 16384)
    return round(64 + 876 * ((3424 / 4096 + 2413 / 128 * y) / (1 + 2392 / 128 * y)) ** (2523 / 32))


if __name__ == '__main__':
    frames = []
    for nits in NITS:
        light = np.full((1080, 1920), 64, '<u2')
        light[390:690, 810:1110] = code(10000)                 # 4 % of the picture: an OLED screen gets darker when more of it is bright
        for row in range(5):
            for column in range(row % 2, 5, 2):
                light[415 + row * 50:465 + row * 50, 835 + column * 50:885 + column * 50] = code(nits)
        frames.append(light.tobytes() + np.full(1080 * 1920 // 2, 512, '<u2').tobytes())
    subprocess.run([sys.argv[1], '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'yuv420p10le', '-s', '1920x1080', '-r', '10', '-i', '-', '-c:v', 'libx265', '-preset', 'medium', '-x265-params',
        'log-level=error:lossless=1:keyint=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited', '-color_primaries', 'bt2020', '-color_trc', 'smpte2084', '-colorspace', 'bt2020nc', '-color_range', 'tv',
        '-fflags', '+bitexact', '-map_metadata', '-1', sys.argv[2]], input=b''.join(frames), check=True)
