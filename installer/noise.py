"""Writes noise.glsl, which removes noise and grain inside the graphics card: noise.py OUTPUT.glsl
The comments in the shader say what it does. A program writes it, because each step of its transforms has to stand there by itself: with loops over a block, the
compilers of graphics cards put its numbers into slow memory. The sizes of the tiles are the fastest of those tried on an RTX 4080."""
import math, sys
from pathlib import Path

N = range(16)   # a block has 16 x 16 pixels
AT = [(k & 3) * 4 + (k >> 2) for k in N]   # where the transform leaves frequency k
WINDOW = [(0.5 - 0.5 * math.cos(math.pi / 8 * (n + 0.5))) * math.sqrt(2 / 3) for n in N]   # hann
SIDE = -0.5 * math.cos(math.pi / 16), -0.5 * math.sin(math.pi / 16)   # the window's own frequencies are 0 and these, next to it
ROWS, BACK, SUMS = 11000.0, 1 / 28, 80000.0   # scales with which every number on the way fits into 16 bits

HEAD = '''// Removes noise and grain inside the graphics card. No picture has to go through the PC's memory, which in 4K is what takes the time.
// Every block of 16 x 16 pixels is taken apart into its frequencies. There it is brought together with the same block of the picture before and after, as far as
// they are alike (the way Google's HDR+ does it), and what is no stronger than the noise that is left goes. Blocks overlap, and each pixel is the average of 8.
// To know the next picture, it shows the one before the newest: video.lua moves the video's time by one picture to match.
// Made by installer/noise.py.

//!PARAM sigma
//!DESC How much is taken away
//!TYPE float
//!MINIMUM 0
//!MAXIMUM 10000
60.0

//!TEXTURE LUMAS
//!SIZE 1024 7056
//!FORMAT rgba16
//!STORAGE

//!TEXTURE CHROMAS
//!SIZE 1024 3528
//!FORMAT rgba16
//!STORAGE
'''

KEEP = '''
//!HOOK %(hook)s
//!BIND HOOKED
//!BIND %(store)s
//!SAVE KEPT
//!WIDTH HOOKED.w 24 + %(planes)d *
//!HEIGHT HOOKED.h 24 +
//!COMPONENTS 4
//!COMPUTE 16 16 4 16
//!WHEN HOOKED.w %(most)s
//!DESC noise removal: three pictures
// The last three pictures are kept below each other, four pixels in each texel. The next pass gets them on top of each other: this one, the one after and the one
// before are the three colours of a pixel. Around them, the picture goes on mirrored for 12 pixels.
#define TALL %(tall)d
#define PLACE(n) (at + ivec2(p * next, (n) * TALL))
shared uint other;
void hook() {
    ivec2 at = ivec2(gl_GlobalInvocationID.xy), size = ivec2(HOOKED_size), note = ivec2(0, 3 * TALL) + ivec2(gl_WorkGroupID.xy);
    int next = (size.x + 3) / 4;
    // For each tile: which place has which picture, and whether the newest one is not the one that is shown, but the one after.
    ivec4 known = ivec4(imageLoad(%(store)s, note) * 65535.0 + 0.5);
    ivec3 place = (known.xyz + ivec3(0, 1, 2)) %% 3;
    bool ahead = known.w > 0, within = at.x < next && at.y < size.y;
    vec4 now[%(planes)d], shown[%(planes)d], after[%(planes)d], before[%(planes)d];
    if (gl_LocalInvocationIndex == 0u) other = 0u;
    barrier();
    for (int i = 0; i < 4; i++) { vec2 c = HOOKED_tex((vec2(min(at.x * 4 + i, size.x - 1), at.y) + 0.5) * HOOKED_pt).xy; %(take)s }
    for (int p = 0; p < %(planes)d; p++) {
        shown[p] = imageLoad(%(store)s, PLACE(place.x)); after[p] = imageLoad(%(store)s, PLACE(place.y)); before[p] = imageLoad(%(store)s, PLACE(place.z));
        if (within && any(greaterThan(abs(now[p] - (ahead ? after[p] : shown[p])), vec4(0.0004)))) atomicOr(other, 1u);
    }
    barrier();
    // A picture that is drawn again changes nothing, but then the newest one is shown.
    bool fresh = other != 0u;
    place = fresh ? ahead ? place.yzx : place.xzy : ahead ? place.yxz : place;
    if (gl_LocalInvocationIndex == 0u) imageStore(%(store)s, note, vec4((place + ivec3(0, 2, 1)) %% 3, fresh) / 65535.0);
    if (!within) return;
    for (int p = 0; p < %(planes)d; p++) {
        vec4 a = ahead ? after[p] : shown[p], b = fresh ? now[p] : ahead ? shown[p] : after[p], c = !fresh ? before[p] : ahead ? shown[p] : after[p];
        if (fresh) imageStore(%(store)s, PLACE(place.y), b);
        for (int i = 0; i < 4 && at.x * 4 + i < size.x; i++) {
            ivec2 to = ivec2(at.x * 4 + i, at.y), far = ivec2(to.x < 12 ? -1 - to.x : 2 * size.x - 1 - to.x, to.y < 12 ? -1 - to.y : 2 * size.y - 1 - to.y), from = ivec2(p * (size.x + 24) + 12, 12);
            bvec2 near = lessThan(far, size + 12);
            vec4 v = vec4(a[i], b[i], c[i], 0.0);
            imageStore(out_image, from + to, v);
            if (near.x) imageStore(out_image, from + ivec2(far.x, to.y), v);
            if (near.y) imageStore(out_image, from + ivec2(to.x, far.y), v);
            if (near.x && near.y) imageStore(out_image, from + far, v);
        }
    }
}
'''

WORK = '''
//!HOOK %(hook)s
//!BIND HOOKED
//!BIND KEPT
//!COMPUTE %(wide)d %(high)d 64 1
//!WHEN HOOKED.w %(most)s
//!DESC noise removal
#define TILE ivec2(%(wide)d, %(high)d)
#define PLANES %(planes)d
#define AREA %(area)d
// Numbers lie so that the workers of a card's team never want the same bank of the shared memory at the same time.
#define CELL(picture, row, column) kept[(picture) * 1024 + (row) * 64 + my * 8 + ((column) + ((row) >> 1) & 7)]
shared uint kept[3 * 1024];   // for 8 blocks at a time: rows of 8 frequencies
shared float means[8];
shared int sums[AREA * PLANES];   // two rows in one number
void four(inout vec2 a, inout vec2 b, inout vec2 c, inout vec2 d) {
    vec2 p = a + c, q = a - c, r = b + d, s = vec2(b.y - d.y, d.x - b.x);
    a = p + r; b = q + s; c = p - r; d = q - s;
}
%(transform)s
// Two numbers in 16 bits each. The sum with this big number has them, rounded, in its last bits.
uint pack(vec2 v) { uvec2 u = floatBitsToUint(v + 8421376.0); return (u.x & 0xffffu) | (u.y << 16); }
vec2 unpack(uint u) { return uintBitsToFloat(uvec2(u & 0xffffu, u >> 16) | 0x4b000000u) - 8421376.0; }
// The first and the last frequency of a row are plain numbers, so one transform does both of those columns. This tells them apart, and that brings them together.
void apart(inout vec2 a, inout vec2 b) { vec2 p = vec2(a.x + b.x, a.y - b.y), q = vec2(a.y + b.y, b.x - a.x); a = 0.5 * p; b = 0.5 * q; }
void together(inout vec2 a, inout vec2 b) { vec2 p = vec2(a.x - b.y, a.y + b.x), q = vec2(a.x + b.y, b.x - a.y); a = p; b = q; }
// The picture before and the one after count fully where they differ no more than noise does, and not at all where something moved. Gives the noise that is left.
float merge(inout vec2 z, vec2 a, vec2 b, float trust) {
    a = z - a; b = z - b;
    vec2 use = trust / (trust + vec2(dot(a, a), dot(b, b)));
    z -= (use.x * a + use.y * b) * 0.33333333;
    float left = 3.0 - use.x - use.y;
    return left * left + dot(use, use);
}
// What is no stronger than that noise goes. The brightness of the block as a whole stays.
void sift(inout vec2 z, float left, vec2 stays, float limit) {
    z -= stays;
    float ratio = limit * left / (dot(z, z) + 1e-9);
    z = (z * max(1.0 - ratio * ratio, 0.0) + stays) * %(back)s;
}
// To the nearest number that fits into 16 bits. Some cards would cut off the rest instead, which makes the picture darker.
float rounded(float v) { return uintBitsToFloat((floatBitsToUint(max(v, 1e-4)) + 4096u) & 0xffffe000u); }
void hook() {
    int me = int(gl_LocalInvocationIndex), my = me >> 3, one = me & 7;   // my block, and which part of it
    float limit = (sigma + 1e-3) * (%(rows)s * %(rows)s * 16.0 / 65025.0), trust = limit * 3.0;
    vec2 tall = 0.40824829 - 0.40824829 * cos(vec2(0.39269908 * (float(one * 2) + 0.5), 0.39269908 * (float(one * 2) + 1.5)));   // hann window: squares add up to 1
    limit *= 0.11111111;
    for (int i = me; i < AREA * PLANES; i += 64) sums[i] = 0;
    for (int round = 0; round < %(rounds)d; round++) {
        // Blocks of 16 x 16 pixels in steps of 4, every other one of them. Eight at a time, and those never overlap.
        int n = round / %(turns)d, turn = round %% 8, plane = round / 8 %% %(planes)d;
        ivec2 at = ivec2((n * 2 + (my >> 2)) %% %(pairs)d * 2 + (my & 1), (n * 2 + (my >> 2)) / %(pairs)d * 2 + (my >> 1 & 1)) * 16 + ivec2((turn & 1) * 2 + ((turn >> 1) + int(gl_WorkGroupID.x) * %(odd_x)d + int(gl_WorkGroupID.y) * %(odd_y)d & 1), turn >> 1) * 4 - 12;
        // Four pixels at a time, of each picture.
        vec2 from = (vec2(ivec2(gl_WorkGroupID.xy) * TILE + at + ivec2(plane * (int(HOOKED_size.x) + 24) + 12, one * 2 + 12)) + 1.0) * KEPT_pt;
        vec4 %(gs)s;
        %(gather)s
        vec2 %(zs)s;
        barrier();
        // Two rows at a time, as the two parts of one complex number.
        for (int picture = 0; picture < 3; picture++) {
            %(load)s
            %(tz)s
            // Grey is the zero from here on.
            z0 = z0 * 2.0 - tall * %(grey)s; vec2 grey = tall * %(grey1)s, grey2 = tall * %(grey2)s;
            CELL(picture, one * 2, 0) = pack(vec2(z0.x, z%(eighth)d.x * 2.0)); CELL(picture, one * 2 + 1, 0) = pack(vec2(z0.y, z%(eighth)d.y * 2.0));
            %(split)s
        }
        barrier();
        vec2 %(as)s;
        vec2 %(bs)s;
        %(columns)s
        %(tz)s
        %(ta)s
        %(tb)s
        if (one == 0) {
            %(apart)s
        }
        float %(ls)s;
        %(merge)s
        if (one == 0) means[my] = z0.x;
        barrier();
        // Through the window, the brightness of the block is also in the frequencies next to zero.
        float mean = means[my];
        vec2 side = vec2(%(side)s) * mean, aside = one == 0 ? vec2(mean, 0.0) : one == 1 ? side : vec2(0.0), none = vec2(0.0), up = one == 0 ? side : one == 1 ? vec2(%(up)s) * mean : none, down = one == 1 ? vec2(%(down)s) * mean : none;
        %(sift)s
        if (one == 0) {
            %(together)s
        }
        // With its parts swapped, the same transform goes back.
        %(swap)s
        %(ta)s
        %(store_back)s
        barrier();
        vec2 first, second = unpack(CELL(0, one * 2 + 1, 0)); first = unpack(CELL(0, one * 2, 0));
        z0 = vec2(second.x, first.x); z8 = vec2(second.y, first.y);
        %(join)s
        %(tz)s
        // Into the sums.
        at.y += one * 2;
        if (uint(at.y) < uint(TILE.y)) {
            int to = plane * AREA + (at.y >> 1) * %(wide)d + at.x;
            ivec2 v; vec2 much;
            %(add)s
        }
    }
    barrier();
    for (int i = me; i < TILE.x * TILE.y; i += 64) {
        ivec2 at = ivec2(i %% TILE.x, i / TILE.x);
        int from = (at.y >> 1) * %(wide)d + at.x;
        vec2 v = vec2(%(first)s, %(second)s);
        at += ivec2(gl_WorkGroupID.xy) * TILE;
        vec2 wave = cos((vec2(at) + 0.5) * 0.78539816); float much = %(sums)s / (1.0 + wave.x * wave.y * 0.11111111);
        v = v * much + 0.5;
        imageStore(out_image, at, vec4(rounded(v.x), %(two)s, 0.0, 1.0));
    }
}
'''


def number(v):
    text = f'{v:.8g}'
    return text if '.' in text or 'e' in text else text + '.0'


def lines(every, items, indent):
    return ('\n' + ' ' * indent).join(' '.join(items[i:i + every]) for i in range(0, len(items), every))


def names(letter):
    return ', '.join(f'{letter}{i}' for i in N)


def turned(z, sixteenths):
    if sixteenths == 4:
        return f'{z} = vec2({z}.y, -{z}.x);'
    c, s = math.cos(math.pi * sixteenths / 8), -math.sin(math.pi * sixteenths / 8)
    return f'{z} = {z} * {number(c)} + {z}.yx * vec2({number(-s)}, {number(s)});'


def transform():
    """Sixteen numbers into their frequencies: four times four, twice."""
    four = lambda *i: f'four({", ".join(f"z{k}" for k in i)});'
    return ('void transform(' + ', '.join(f'inout vec2 z{i}' for i in N) + ') {\n    ' + ' '.join(four(*range(i, 16, 4)) for i in range(4)) + '\n    '
            + lines(3, [turned(f'z{i + 4 * k}', i * k) for k in range(1, 4) for i in range(1, 4)], 4) + '\n    ' + ' '.join(four(*range(4 * i, 4 * i + 4)) for i in range(4)) + '\n}')


def part(hook, store, wide, high, tall, planes, most):
    """The passes for the brightness or the colours, in tiles of so many pixels. tall: rows that each kept picture has, most: the sizes it is meant for."""
    assert (wide + 12) % 32 == (high + 12) % 32 == 0 and (wide * high // 2 * planes + 384 * 8 + 8) * 4 <= 32768, 'the memory that every card has'
    grey = 0.5 * sum(WINDOW) * ROWS
    # A row's frequencies k and 16 - k, of the two rows that were one complex number.
    split = lambda k, less, less2: (f'CELL(picture, one * 2, {k}) = pack(vec2(z{AT[k]}.x + z{AT[16 - k]}.x, z{AT[k]}.y - z{AT[16 - k]}.y){less}); '
                                    f'CELL(picture, one * 2 + 1, {k}) = pack(vec2(z{AT[k]}.y + z{AT[16 - k]}.y, z{AT[16 - k]}.x - z{AT[k]}.x){less2});')
    stays = {0: 'aside', AT[1]: 'up', AT[15]: 'down'}
    # A sum holds two halves with a sign: the lower one may have borrowed from the upper one.
    half = lambda word: f'float(at.y % 2 == 0 ? (sums[{word}] << 16) >> 16 : (sums[{word}] + 32768) >> 16)'
    call = {f't{v}': f'transform({names(v)});' for v in 'zab'} | {f'{v}s': names(v) for v in 'zabl'}
    next8, next12 = '\n        ', '\n            '
    return (KEEP + WORK) % dict(call, hook=hook, store=store, wide=wide, high=high, tall=tall, planes=planes, most=most, area=wide * high // 2, pairs=(wide + 12) // 32,
        rounds=(wide + 12) * (high + 12) // 256 * planes, turns=8 * planes, odd_x=wide // 4 % 2, odd_y=high // 4 % 2, transform=transform(), eighth=AT[8],
        rows=number(ROWS), back=number(BACK), sums=number(2 / SUMS), take='now[0][i] = c.x;' + ' now[1][i] = c.y;' * (planes - 1),
        gs=', '.join(f'g{i}' for i in range(24)),
        gather=next8.join(' '.join(f'g{3 * i + p} = textureGather(KEPT_raw, from + vec2({2 * i}.0, 0.0) * KEPT_pt, {p});' for p in range(3)) for i in range(8)),
        load=next12.join(f'g{3 * i} = picture == 0 ? g{3 * i} : picture == 1 ? g{3 * i + 1} : g{3 * i + 2}; z{2 * i} = g{3 * i}.wx * tall * {number(WINDOW[2 * i] * ROWS / 2)}; '
                         f'z{2 * i + 1} = g{3 * i}.zy * tall * {number(WINDOW[2 * i + 1] * ROWS / 2)};' for i in range(8)),
        grey=number(grey), grey1=number(grey * SIDE[0]), grey2=number(grey * SIDE[1]), side=', '.join(map(number, SIDE)),
        up=f'{number(SIDE[0] ** 2 - SIDE[1] ** 2)}, {number(2 * SIDE[0] * SIDE[1])}', down=f'{number(SIDE[0] ** 2 + SIDE[1] ** 2)}, 0.0',
        split=next12.join(split(k, *(' - vec2(grey.x, grey2.x)', ' - vec2(grey.y, grey2.y)') if k == 1 else ('', '')) for k in range(1, 8)),
        columns=next8.join(' '.join(f'{v}{y} = unpack(CELL({p}, {y}, one));' for y in range(s, s + 4)) for p, v in enumerate('zab') for s in range(0, 16, 4)),
        apart=next12.join(' '.join(f'apart({v}{AT[k]}, {v}{AT[16 - k]});' for k in range(1, 8)) for v in 'zab'),
        together=' '.join(f'together(z{AT[k]}, z{AT[16 - k]});' for k in range(1, 8)),
        merge=lines(4, [f'l{i} = merge(z{i}, a{i}, b{i}, trust);' for i in N], 8), sift=lines(4, [f'sift(z{i}, l{i}, {stays.get(i, "none")}, limit);' for i in N], 8),
        swap=lines(8, [f'a{k} = z{AT[k]}.yx;' for k in N], 8), store_back=lines(4, [f'CELL(0, {y}, one) = pack(a{AT[y]}.yx);' for y in N], 8),
        join=next8.join(f'first = unpack(CELL(0, one * 2, {k})); second = unpack(CELL(0, one * 2 + 1, {k})); z{k} = vec2(first.y + second.x, first.x - second.y); '
                        f'z{16 - k} = vec2(second.x - first.y, first.x + second.y);' for k in range(1, 8)),
        add=next12.join(f'if (uint(at.x + {4 * i}) < uint(TILE.x)) {{ ' + ' '.join(
            f'v = floatBitsToInt(z{AT[x]}.yx * tall * {number(WINDOW[x] * SUMS / 256 / ROWS / BACK)} + 12582912.0); sums[to + {x}] += (v.y << 16) + v.x - 0x4b400000;'
            for x in range(4 * i, 4 * i + 4)) + ' }' for i in range(4)),
        first=half('from'), second=half('from + AREA') if planes == 2 else '0.0', two='rounded(v.y)' if planes == 2 else '0.0')


Path(sys.argv[1]).write_text(HEAD + part('LUMA', 'LUMAS', 84, 52, 2304, 1, '4097 < HOOKED.h 2305 < *')
                             + part('CHROMA', 'CHROMAS', 52, 52, 1152, 2, '2049 < HOOKED.h 1153 < *'), 'utf-8', newline='\n')
