// Removes noise and grain inside the graphics card. No picture has to go through the PC's memory, which in 4K is what takes the time.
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

//!HOOK LUMA
//!BIND HOOKED
//!BIND LUMAS
//!SAVE KEPT
//!WIDTH HOOKED.w 24 + 1 *
//!HEIGHT HOOKED.h 24 +
//!COMPONENTS 4
//!COMPUTE 16 16 4 16
//!WHEN HOOKED.w 4097 < HOOKED.h 2305 < *
//!DESC noise removal: three pictures
// The last three pictures are kept below each other, four pixels in each texel. The next pass gets them on top of each other: this one, the one after and the one
// before are the three colours of a pixel. Around them, the picture goes on mirrored for 12 pixels.
#define TALL 2304
#define PLACE(n) (at + ivec2(p * next, (n) * TALL))
shared uint other;
void hook() {
    ivec2 at = ivec2(gl_GlobalInvocationID.xy), size = ivec2(HOOKED_size), note = ivec2(0, 3 * TALL) + ivec2(gl_WorkGroupID.xy);
    int next = (size.x + 3) / 4;
    // For each tile: which place has which picture, and whether the newest one is not the one that is shown, but the one after.
    ivec4 known = ivec4(imageLoad(LUMAS, note) * 65535.0 + 0.5);
    ivec3 place = (known.xyz + ivec3(0, 1, 2)) % 3;
    bool ahead = known.w > 0, within = at.x < next && at.y < size.y;
    vec4 now[1], shown[1], after[1], before[1];
    if (gl_LocalInvocationIndex == 0u) other = 0u;
    barrier();
    for (int i = 0; i < 4; i++) { vec2 c = HOOKED_tex((vec2(min(at.x * 4 + i, size.x - 1), at.y) + 0.5) * HOOKED_pt).xy; now[0][i] = c.x; }
    for (int p = 0; p < 1; p++) {
        shown[p] = imageLoad(LUMAS, PLACE(place.x)); after[p] = imageLoad(LUMAS, PLACE(place.y)); before[p] = imageLoad(LUMAS, PLACE(place.z));
        if (within && any(greaterThan(abs(now[p] - (ahead ? after[p] : shown[p])), vec4(0.0004)))) atomicOr(other, 1u);
    }
    barrier();
    // A picture that is drawn again changes nothing, but then the newest one is shown.
    bool fresh = other != 0u;
    place = fresh ? ahead ? place.yzx : place.xzy : ahead ? place.yxz : place;
    if (gl_LocalInvocationIndex == 0u) imageStore(LUMAS, note, vec4((place + ivec3(0, 2, 1)) % 3, fresh) / 65535.0);
    if (!within) return;
    for (int p = 0; p < 1; p++) {
        vec4 a = ahead ? after[p] : shown[p], b = fresh ? now[p] : ahead ? shown[p] : after[p], c = !fresh ? before[p] : ahead ? shown[p] : after[p];
        if (fresh) imageStore(LUMAS, PLACE(place.y), b);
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

//!HOOK LUMA
//!BIND HOOKED
//!BIND KEPT
//!COMPUTE 84 52 64 1
//!WHEN HOOKED.w 4097 < HOOKED.h 2305 < *
//!DESC noise removal
#define TILE ivec2(84, 52)
#define PLANES 1
#define AREA 2184
// Numbers lie so that the workers of a card's team never want the same bank of the shared memory at the same time.
#define CELL(picture, row, column) kept[(picture) * 1024 + (row) * 64 + my * 8 + ((column) + ((row) >> 1) & 7)]
shared uint kept[3 * 1024];   // for 8 blocks at a time: rows of 8 frequencies
shared float means[8];
shared int sums[AREA * PLANES];   // two rows in one number
void four(inout vec2 a, inout vec2 b, inout vec2 c, inout vec2 d) {
    vec2 p = a + c, q = a - c, r = b + d, s = vec2(b.y - d.y, d.x - b.x);
    a = p + r; b = q + s; c = p - r; d = q - s;
}
void transform(inout vec2 z0, inout vec2 z1, inout vec2 z2, inout vec2 z3, inout vec2 z4, inout vec2 z5, inout vec2 z6, inout vec2 z7, inout vec2 z8, inout vec2 z9, inout vec2 z10, inout vec2 z11, inout vec2 z12, inout vec2 z13, inout vec2 z14, inout vec2 z15) {
    four(z0, z4, z8, z12); four(z1, z5, z9, z13); four(z2, z6, z10, z14); four(z3, z7, z11, z15);
    z5 = z5 * 0.92387953 + z5.yx * vec2(0.38268343, -0.38268343); z6 = z6 * 0.70710678 + z6.yx * vec2(0.70710678, -0.70710678); z7 = z7 * 0.38268343 + z7.yx * vec2(0.92387953, -0.92387953);
    z9 = z9 * 0.70710678 + z9.yx * vec2(0.70710678, -0.70710678); z10 = vec2(z10.y, -z10.x); z11 = z11 * -0.70710678 + z11.yx * vec2(0.70710678, -0.70710678);
    z13 = z13 * 0.38268343 + z13.yx * vec2(0.92387953, -0.92387953); z14 = z14 * -0.70710678 + z14.yx * vec2(0.70710678, -0.70710678); z15 = z15 * -0.92387953 + z15.yx * vec2(-0.38268343, 0.38268343);
    four(z0, z1, z2, z3); four(z4, z5, z6, z7); four(z8, z9, z10, z11); four(z12, z13, z14, z15);
}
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
    z = (z * max(1.0 - ratio * ratio, 0.0) + stays) * 0.035714286;
}
// To the nearest number that fits into 16 bits. Some cards would cut off the rest instead, which makes the picture darker.
float rounded(float v) { return uintBitsToFloat((floatBitsToUint(max(v, 1e-4)) + 4096u) & 0xffffe000u); }
void hook() {
    int me = int(gl_LocalInvocationIndex), my = me >> 3, one = me & 7;   // my block, and which part of it
    float limit = (sigma + 1e-3) * (11000.0 * 11000.0 * 16.0 / 65025.0), trust = limit * 3.0;
    vec2 tall = 0.40824829 - 0.40824829 * cos(vec2(0.39269908 * (float(one * 2) + 0.5), 0.39269908 * (float(one * 2) + 1.5)));   // hann window: squares add up to 1
    limit *= 0.11111111;
    for (int i = me; i < AREA * PLANES; i += 64) sums[i] = 0;
    for (int round = 0; round < 24; round++) {
        // Blocks of 16 x 16 pixels in steps of 4, every other one of them. Eight at a time, and those never overlap.
        int n = round / 8, turn = round % 8, plane = round / 8 % 1;
        ivec2 at = ivec2((n * 2 + (my >> 2)) % 3 * 2 + (my & 1), (n * 2 + (my >> 2)) / 3 * 2 + (my >> 1 & 1)) * 16 + ivec2((turn & 1) * 2 + ((turn >> 1) + int(gl_WorkGroupID.x) * 1 + int(gl_WorkGroupID.y) * 1 & 1), turn >> 1) * 4 - 12;
        // Four pixels at a time, of each picture.
        vec2 from = (vec2(ivec2(gl_WorkGroupID.xy) * TILE + at + ivec2(plane * (int(HOOKED_size.x) + 24) + 12, one * 2 + 12)) + 1.0) * KEPT_pt;
        vec4 g0, g1, g2, g3, g4, g5, g6, g7, g8, g9, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23;
        g0 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 0); g1 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 1); g2 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 2);
        g3 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 0); g4 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 1); g5 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 2);
        g6 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 0); g7 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 1); g8 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 2);
        g9 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 0); g10 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 1); g11 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 2);
        g12 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 0); g13 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 1); g14 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 2);
        g15 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 0); g16 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 1); g17 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 2);
        g18 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 0); g19 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 1); g20 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 2);
        g21 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 0); g22 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 1); g23 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 2);
        vec2 z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15;
        barrier();
        // Two rows at a time, as the two parts of one complex number.
        for (int picture = 0; picture < 3; picture++) {
            g0 = picture == 0 ? g0 : picture == 1 ? g1 : g2; z0 = g0.wx * tall * 43.14407; z1 = g0.zy * tall * 378.41233;
            g3 = picture == 0 ? g3 : picture == 1 ? g4 : g5; z2 = g3.wx * tall * 997.90731; z3 = g3.zy * tall * 1807.3165;
            g6 = picture == 0 ? g6 : picture == 1 ? g7 : g8; z4 = g6.wx * tall * 2683.4147; z5 = g6.zy * tall * 3492.8239;
            g9 = picture == 0 ? g9 : picture == 1 ? g10 : g11; z6 = g9.wx * tall * 4112.3189; z7 = g9.zy * tall * 4447.5871;
            g12 = picture == 0 ? g12 : picture == 1 ? g13 : g14; z8 = g12.wx * tall * 4447.5871; z9 = g12.zy * tall * 4112.3189;
            g15 = picture == 0 ? g15 : picture == 1 ? g16 : g17; z10 = g15.wx * tall * 3492.8239; z11 = g15.zy * tall * 2683.4147;
            g18 = picture == 0 ? g18 : picture == 1 ? g19 : g20; z12 = g18.wx * tall * 1807.3165; z13 = g18.zy * tall * 997.90731;
            g21 = picture == 0 ? g21 : picture == 1 ? g22 : g23; z14 = g21.wx * tall * 378.41233; z15 = g21.zy * tall * 43.14407;
            transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
            // Grey is the zero from here on.
            z0 = z0 * 2.0 - tall * 35925.85; vec2 grey = tall * -17617.772, grey2 = tall * -3504.3928;
            CELL(picture, one * 2, 0) = pack(vec2(z0.x, z2.x * 2.0)); CELL(picture, one * 2 + 1, 0) = pack(vec2(z0.y, z2.y * 2.0));
            CELL(picture, one * 2, 1) = pack(vec2(z4.x + z15.x, z4.y - z15.y) - vec2(grey.x, grey2.x)); CELL(picture, one * 2 + 1, 1) = pack(vec2(z4.y + z15.y, z15.x - z4.x) - vec2(grey.y, grey2.y));
            CELL(picture, one * 2, 2) = pack(vec2(z8.x + z11.x, z8.y - z11.y)); CELL(picture, one * 2 + 1, 2) = pack(vec2(z8.y + z11.y, z11.x - z8.x));
            CELL(picture, one * 2, 3) = pack(vec2(z12.x + z7.x, z12.y - z7.y)); CELL(picture, one * 2 + 1, 3) = pack(vec2(z12.y + z7.y, z7.x - z12.x));
            CELL(picture, one * 2, 4) = pack(vec2(z1.x + z3.x, z1.y - z3.y)); CELL(picture, one * 2 + 1, 4) = pack(vec2(z1.y + z3.y, z3.x - z1.x));
            CELL(picture, one * 2, 5) = pack(vec2(z5.x + z14.x, z5.y - z14.y)); CELL(picture, one * 2 + 1, 5) = pack(vec2(z5.y + z14.y, z14.x - z5.x));
            CELL(picture, one * 2, 6) = pack(vec2(z9.x + z10.x, z9.y - z10.y)); CELL(picture, one * 2 + 1, 6) = pack(vec2(z9.y + z10.y, z10.x - z9.x));
            CELL(picture, one * 2, 7) = pack(vec2(z13.x + z6.x, z13.y - z6.y)); CELL(picture, one * 2 + 1, 7) = pack(vec2(z13.y + z6.y, z6.x - z13.x));
        }
        barrier();
        vec2 a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15;
        vec2 b0, b1, b2, b3, b4, b5, b6, b7, b8, b9, b10, b11, b12, b13, b14, b15;
        z0 = unpack(CELL(0, 0, one)); z1 = unpack(CELL(0, 1, one)); z2 = unpack(CELL(0, 2, one)); z3 = unpack(CELL(0, 3, one));
        z4 = unpack(CELL(0, 4, one)); z5 = unpack(CELL(0, 5, one)); z6 = unpack(CELL(0, 6, one)); z7 = unpack(CELL(0, 7, one));
        z8 = unpack(CELL(0, 8, one)); z9 = unpack(CELL(0, 9, one)); z10 = unpack(CELL(0, 10, one)); z11 = unpack(CELL(0, 11, one));
        z12 = unpack(CELL(0, 12, one)); z13 = unpack(CELL(0, 13, one)); z14 = unpack(CELL(0, 14, one)); z15 = unpack(CELL(0, 15, one));
        a0 = unpack(CELL(1, 0, one)); a1 = unpack(CELL(1, 1, one)); a2 = unpack(CELL(1, 2, one)); a3 = unpack(CELL(1, 3, one));
        a4 = unpack(CELL(1, 4, one)); a5 = unpack(CELL(1, 5, one)); a6 = unpack(CELL(1, 6, one)); a7 = unpack(CELL(1, 7, one));
        a8 = unpack(CELL(1, 8, one)); a9 = unpack(CELL(1, 9, one)); a10 = unpack(CELL(1, 10, one)); a11 = unpack(CELL(1, 11, one));
        a12 = unpack(CELL(1, 12, one)); a13 = unpack(CELL(1, 13, one)); a14 = unpack(CELL(1, 14, one)); a15 = unpack(CELL(1, 15, one));
        b0 = unpack(CELL(2, 0, one)); b1 = unpack(CELL(2, 1, one)); b2 = unpack(CELL(2, 2, one)); b3 = unpack(CELL(2, 3, one));
        b4 = unpack(CELL(2, 4, one)); b5 = unpack(CELL(2, 5, one)); b6 = unpack(CELL(2, 6, one)); b7 = unpack(CELL(2, 7, one));
        b8 = unpack(CELL(2, 8, one)); b9 = unpack(CELL(2, 9, one)); b10 = unpack(CELL(2, 10, one)); b11 = unpack(CELL(2, 11, one));
        b12 = unpack(CELL(2, 12, one)); b13 = unpack(CELL(2, 13, one)); b14 = unpack(CELL(2, 14, one)); b15 = unpack(CELL(2, 15, one));
        transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
        transform(a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15);
        transform(b0, b1, b2, b3, b4, b5, b6, b7, b8, b9, b10, b11, b12, b13, b14, b15);
        if (one == 0) {
            apart(z4, z15); apart(z8, z11); apart(z12, z7); apart(z1, z3); apart(z5, z14); apart(z9, z10); apart(z13, z6);
            apart(a4, a15); apart(a8, a11); apart(a12, a7); apart(a1, a3); apart(a5, a14); apart(a9, a10); apart(a13, a6);
            apart(b4, b15); apart(b8, b11); apart(b12, b7); apart(b1, b3); apart(b5, b14); apart(b9, b10); apart(b13, b6);
        }
        float l0, l1, l2, l3, l4, l5, l6, l7, l8, l9, l10, l11, l12, l13, l14, l15;
        l0 = merge(z0, a0, b0, trust); l1 = merge(z1, a1, b1, trust); l2 = merge(z2, a2, b2, trust); l3 = merge(z3, a3, b3, trust);
        l4 = merge(z4, a4, b4, trust); l5 = merge(z5, a5, b5, trust); l6 = merge(z6, a6, b6, trust); l7 = merge(z7, a7, b7, trust);
        l8 = merge(z8, a8, b8, trust); l9 = merge(z9, a9, b9, trust); l10 = merge(z10, a10, b10, trust); l11 = merge(z11, a11, b11, trust);
        l12 = merge(z12, a12, b12, trust); l13 = merge(z13, a13, b13, trust); l14 = merge(z14, a14, b14, trust); l15 = merge(z15, a15, b15, trust);
        if (one == 0) means[my] = z0.x;
        barrier();
        // Through the window, the brightness of the block is also in the frequencies next to zero.
        float mean = means[my];
        vec2 side = vec2(-0.49039264, -0.097545161) * mean, aside = one == 0 ? vec2(mean, 0.0) : one == 1 ? side : vec2(0.0), none = vec2(0.0), up = one == 0 ? side : one == 1 ? vec2(0.23096988, 0.095670858) * mean : none, down = one == 1 ? vec2(0.25, 0.0) * mean : none;
        sift(z0, l0, aside, limit); sift(z1, l1, none, limit); sift(z2, l2, none, limit); sift(z3, l3, none, limit);
        sift(z4, l4, up, limit); sift(z5, l5, none, limit); sift(z6, l6, none, limit); sift(z7, l7, none, limit);
        sift(z8, l8, none, limit); sift(z9, l9, none, limit); sift(z10, l10, none, limit); sift(z11, l11, none, limit);
        sift(z12, l12, none, limit); sift(z13, l13, none, limit); sift(z14, l14, none, limit); sift(z15, l15, down, limit);
        if (one == 0) {
            together(z4, z15); together(z8, z11); together(z12, z7); together(z1, z3); together(z5, z14); together(z9, z10); together(z13, z6);
        }
        // With its parts swapped, the same transform goes back.
        a0 = z0.yx; a1 = z4.yx; a2 = z8.yx; a3 = z12.yx; a4 = z1.yx; a5 = z5.yx; a6 = z9.yx; a7 = z13.yx;
        a8 = z2.yx; a9 = z6.yx; a10 = z10.yx; a11 = z14.yx; a12 = z3.yx; a13 = z7.yx; a14 = z11.yx; a15 = z15.yx;
        transform(a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15);
        CELL(0, 0, one) = pack(a0.yx); CELL(0, 1, one) = pack(a4.yx); CELL(0, 2, one) = pack(a8.yx); CELL(0, 3, one) = pack(a12.yx);
        CELL(0, 4, one) = pack(a1.yx); CELL(0, 5, one) = pack(a5.yx); CELL(0, 6, one) = pack(a9.yx); CELL(0, 7, one) = pack(a13.yx);
        CELL(0, 8, one) = pack(a2.yx); CELL(0, 9, one) = pack(a6.yx); CELL(0, 10, one) = pack(a10.yx); CELL(0, 11, one) = pack(a14.yx);
        CELL(0, 12, one) = pack(a3.yx); CELL(0, 13, one) = pack(a7.yx); CELL(0, 14, one) = pack(a11.yx); CELL(0, 15, one) = pack(a15.yx);
        barrier();
        vec2 first, second = unpack(CELL(0, one * 2 + 1, 0)); first = unpack(CELL(0, one * 2, 0));
        z0 = vec2(second.x, first.x); z8 = vec2(second.y, first.y);
        first = unpack(CELL(0, one * 2, 1)); second = unpack(CELL(0, one * 2 + 1, 1)); z1 = vec2(first.y + second.x, first.x - second.y); z15 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 2)); second = unpack(CELL(0, one * 2 + 1, 2)); z2 = vec2(first.y + second.x, first.x - second.y); z14 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 3)); second = unpack(CELL(0, one * 2 + 1, 3)); z3 = vec2(first.y + second.x, first.x - second.y); z13 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 4)); second = unpack(CELL(0, one * 2 + 1, 4)); z4 = vec2(first.y + second.x, first.x - second.y); z12 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 5)); second = unpack(CELL(0, one * 2 + 1, 5)); z5 = vec2(first.y + second.x, first.x - second.y); z11 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 6)); second = unpack(CELL(0, one * 2 + 1, 6)); z6 = vec2(first.y + second.x, first.x - second.y); z10 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 7)); second = unpack(CELL(0, one * 2 + 1, 7)); z7 = vec2(first.y + second.x, first.x - second.y); z9 = vec2(second.x - first.y, first.x + second.y);
        transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
        // Into the sums.
        at.y += one * 2;
        if (uint(at.y) < uint(TILE.y)) {
            int to = plane * AREA + (at.y >> 1) * 84 + at.x;
            ivec2 v; vec2 much;
            if (uint(at.x + 0) < uint(TILE.x)) { v = floatBitsToInt(z0.yx * tall * 0.0062398449 + 12582912.0); sums[to + 0] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z4.yx * tall * 0.054729057 + 12582912.0); sums[to + 1] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z8.yx * tall * 0.14432544 + 12582912.0); sums[to + 2] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z12.yx * tall * 0.26138875 + 12582912.0); sums[to + 3] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 4) < uint(TILE.x)) { v = floatBitsToInt(z1.yx * tall * 0.38809717 + 12582912.0); sums[to + 4] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z5.yx * tall * 0.50516048 + 12582912.0); sums[to + 5] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z9.yx * tall * 0.59475686 + 12582912.0); sums[to + 6] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z13.yx * tall * 0.64324607 + 12582912.0); sums[to + 7] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 8) < uint(TILE.x)) { v = floatBitsToInt(z2.yx * tall * 0.64324607 + 12582912.0); sums[to + 8] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z6.yx * tall * 0.59475686 + 12582912.0); sums[to + 9] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z10.yx * tall * 0.50516048 + 12582912.0); sums[to + 10] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z14.yx * tall * 0.38809717 + 12582912.0); sums[to + 11] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 12) < uint(TILE.x)) { v = floatBitsToInt(z3.yx * tall * 0.26138875 + 12582912.0); sums[to + 12] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z7.yx * tall * 0.14432544 + 12582912.0); sums[to + 13] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z11.yx * tall * 0.054729057 + 12582912.0); sums[to + 14] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z15.yx * tall * 0.0062398449 + 12582912.0); sums[to + 15] += (v.y << 16) + v.x - 0x4b400000; }
        }
    }
    barrier();
    for (int i = me; i < TILE.x * TILE.y; i += 64) {
        ivec2 at = ivec2(i % TILE.x, i / TILE.x);
        int from = (at.y >> 1) * 84 + at.x;
        vec2 v = vec2(float(at.y % 2 == 0 ? (sums[from] << 16) >> 16 : (sums[from] + 32768) >> 16), 0.0);
        at += ivec2(gl_WorkGroupID.xy) * TILE;
        vec2 wave = cos((vec2(at) + 0.5) * 0.78539816); float much = 2.5e-05 / (1.0 + wave.x * wave.y * 0.11111111);
        v = v * much + 0.5;
        imageStore(out_image, at, vec4(rounded(v.x), 0.0, 0.0, 1.0));
    }
}

//!HOOK CHROMA
//!BIND HOOKED
//!BIND CHROMAS
//!SAVE KEPT
//!WIDTH HOOKED.w 24 + 2 *
//!HEIGHT HOOKED.h 24 +
//!COMPONENTS 4
//!COMPUTE 16 16 4 16
//!WHEN HOOKED.w 2049 < HOOKED.h 1153 < *
//!DESC noise removal: three pictures
// The last three pictures are kept below each other, four pixels in each texel. The next pass gets them on top of each other: this one, the one after and the one
// before are the three colours of a pixel. Around them, the picture goes on mirrored for 12 pixels.
#define TALL 1152
#define PLACE(n) (at + ivec2(p * next, (n) * TALL))
shared uint other;
void hook() {
    ivec2 at = ivec2(gl_GlobalInvocationID.xy), size = ivec2(HOOKED_size), note = ivec2(0, 3 * TALL) + ivec2(gl_WorkGroupID.xy);
    int next = (size.x + 3) / 4;
    // For each tile: which place has which picture, and whether the newest one is not the one that is shown, but the one after.
    ivec4 known = ivec4(imageLoad(CHROMAS, note) * 65535.0 + 0.5);
    ivec3 place = (known.xyz + ivec3(0, 1, 2)) % 3;
    bool ahead = known.w > 0, within = at.x < next && at.y < size.y;
    vec4 now[2], shown[2], after[2], before[2];
    if (gl_LocalInvocationIndex == 0u) other = 0u;
    barrier();
    for (int i = 0; i < 4; i++) { vec2 c = HOOKED_tex((vec2(min(at.x * 4 + i, size.x - 1), at.y) + 0.5) * HOOKED_pt).xy; now[0][i] = c.x; now[1][i] = c.y; }
    for (int p = 0; p < 2; p++) {
        shown[p] = imageLoad(CHROMAS, PLACE(place.x)); after[p] = imageLoad(CHROMAS, PLACE(place.y)); before[p] = imageLoad(CHROMAS, PLACE(place.z));
        if (within && any(greaterThan(abs(now[p] - (ahead ? after[p] : shown[p])), vec4(0.0004)))) atomicOr(other, 1u);
    }
    barrier();
    // A picture that is drawn again changes nothing, but then the newest one is shown.
    bool fresh = other != 0u;
    place = fresh ? ahead ? place.yzx : place.xzy : ahead ? place.yxz : place;
    if (gl_LocalInvocationIndex == 0u) imageStore(CHROMAS, note, vec4((place + ivec3(0, 2, 1)) % 3, fresh) / 65535.0);
    if (!within) return;
    for (int p = 0; p < 2; p++) {
        vec4 a = ahead ? after[p] : shown[p], b = fresh ? now[p] : ahead ? shown[p] : after[p], c = !fresh ? before[p] : ahead ? shown[p] : after[p];
        if (fresh) imageStore(CHROMAS, PLACE(place.y), b);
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

//!HOOK CHROMA
//!BIND HOOKED
//!BIND KEPT
//!COMPUTE 52 52 64 1
//!WHEN HOOKED.w 2049 < HOOKED.h 1153 < *
//!DESC noise removal
#define TILE ivec2(52, 52)
#define PLANES 2
#define AREA 1352
// Numbers lie so that the workers of a card's team never want the same bank of the shared memory at the same time.
#define CELL(picture, row, column) kept[(picture) * 1024 + (row) * 64 + my * 8 + ((column) + ((row) >> 1) & 7)]
shared uint kept[3 * 1024];   // for 8 blocks at a time: rows of 8 frequencies
shared float means[8];
shared int sums[AREA * PLANES];   // two rows in one number
void four(inout vec2 a, inout vec2 b, inout vec2 c, inout vec2 d) {
    vec2 p = a + c, q = a - c, r = b + d, s = vec2(b.y - d.y, d.x - b.x);
    a = p + r; b = q + s; c = p - r; d = q - s;
}
void transform(inout vec2 z0, inout vec2 z1, inout vec2 z2, inout vec2 z3, inout vec2 z4, inout vec2 z5, inout vec2 z6, inout vec2 z7, inout vec2 z8, inout vec2 z9, inout vec2 z10, inout vec2 z11, inout vec2 z12, inout vec2 z13, inout vec2 z14, inout vec2 z15) {
    four(z0, z4, z8, z12); four(z1, z5, z9, z13); four(z2, z6, z10, z14); four(z3, z7, z11, z15);
    z5 = z5 * 0.92387953 + z5.yx * vec2(0.38268343, -0.38268343); z6 = z6 * 0.70710678 + z6.yx * vec2(0.70710678, -0.70710678); z7 = z7 * 0.38268343 + z7.yx * vec2(0.92387953, -0.92387953);
    z9 = z9 * 0.70710678 + z9.yx * vec2(0.70710678, -0.70710678); z10 = vec2(z10.y, -z10.x); z11 = z11 * -0.70710678 + z11.yx * vec2(0.70710678, -0.70710678);
    z13 = z13 * 0.38268343 + z13.yx * vec2(0.92387953, -0.92387953); z14 = z14 * -0.70710678 + z14.yx * vec2(0.70710678, -0.70710678); z15 = z15 * -0.92387953 + z15.yx * vec2(-0.38268343, 0.38268343);
    four(z0, z1, z2, z3); four(z4, z5, z6, z7); four(z8, z9, z10, z11); four(z12, z13, z14, z15);
}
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
    z = (z * max(1.0 - ratio * ratio, 0.0) + stays) * 0.035714286;
}
// To the nearest number that fits into 16 bits. Some cards would cut off the rest instead, which makes the picture darker.
float rounded(float v) { return uintBitsToFloat((floatBitsToUint(max(v, 1e-4)) + 4096u) & 0xffffe000u); }
void hook() {
    int me = int(gl_LocalInvocationIndex), my = me >> 3, one = me & 7;   // my block, and which part of it
    float limit = (sigma + 1e-3) * (11000.0 * 11000.0 * 16.0 / 65025.0), trust = limit * 3.0;
    vec2 tall = 0.40824829 - 0.40824829 * cos(vec2(0.39269908 * (float(one * 2) + 0.5), 0.39269908 * (float(one * 2) + 1.5)));   // hann window: squares add up to 1
    limit *= 0.11111111;
    for (int i = me; i < AREA * PLANES; i += 64) sums[i] = 0;
    for (int round = 0; round < 32; round++) {
        // Blocks of 16 x 16 pixels in steps of 4, every other one of them. Eight at a time, and those never overlap.
        int n = round / 16, turn = round % 8, plane = round / 8 % 2;
        ivec2 at = ivec2((n * 2 + (my >> 2)) % 2 * 2 + (my & 1), (n * 2 + (my >> 2)) / 2 * 2 + (my >> 1 & 1)) * 16 + ivec2((turn & 1) * 2 + ((turn >> 1) + int(gl_WorkGroupID.x) * 1 + int(gl_WorkGroupID.y) * 1 & 1), turn >> 1) * 4 - 12;
        // Four pixels at a time, of each picture.
        vec2 from = (vec2(ivec2(gl_WorkGroupID.xy) * TILE + at + ivec2(plane * (int(HOOKED_size.x) + 24) + 12, one * 2 + 12)) + 1.0) * KEPT_pt;
        vec4 g0, g1, g2, g3, g4, g5, g6, g7, g8, g9, g10, g11, g12, g13, g14, g15, g16, g17, g18, g19, g20, g21, g22, g23;
        g0 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 0); g1 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 1); g2 = textureGather(KEPT_raw, from + vec2(0.0, 0.0) * KEPT_pt, 2);
        g3 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 0); g4 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 1); g5 = textureGather(KEPT_raw, from + vec2(2.0, 0.0) * KEPT_pt, 2);
        g6 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 0); g7 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 1); g8 = textureGather(KEPT_raw, from + vec2(4.0, 0.0) * KEPT_pt, 2);
        g9 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 0); g10 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 1); g11 = textureGather(KEPT_raw, from + vec2(6.0, 0.0) * KEPT_pt, 2);
        g12 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 0); g13 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 1); g14 = textureGather(KEPT_raw, from + vec2(8.0, 0.0) * KEPT_pt, 2);
        g15 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 0); g16 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 1); g17 = textureGather(KEPT_raw, from + vec2(10.0, 0.0) * KEPT_pt, 2);
        g18 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 0); g19 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 1); g20 = textureGather(KEPT_raw, from + vec2(12.0, 0.0) * KEPT_pt, 2);
        g21 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 0); g22 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 1); g23 = textureGather(KEPT_raw, from + vec2(14.0, 0.0) * KEPT_pt, 2);
        vec2 z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15;
        barrier();
        // Two rows at a time, as the two parts of one complex number.
        for (int picture = 0; picture < 3; picture++) {
            g0 = picture == 0 ? g0 : picture == 1 ? g1 : g2; z0 = g0.wx * tall * 43.14407; z1 = g0.zy * tall * 378.41233;
            g3 = picture == 0 ? g3 : picture == 1 ? g4 : g5; z2 = g3.wx * tall * 997.90731; z3 = g3.zy * tall * 1807.3165;
            g6 = picture == 0 ? g6 : picture == 1 ? g7 : g8; z4 = g6.wx * tall * 2683.4147; z5 = g6.zy * tall * 3492.8239;
            g9 = picture == 0 ? g9 : picture == 1 ? g10 : g11; z6 = g9.wx * tall * 4112.3189; z7 = g9.zy * tall * 4447.5871;
            g12 = picture == 0 ? g12 : picture == 1 ? g13 : g14; z8 = g12.wx * tall * 4447.5871; z9 = g12.zy * tall * 4112.3189;
            g15 = picture == 0 ? g15 : picture == 1 ? g16 : g17; z10 = g15.wx * tall * 3492.8239; z11 = g15.zy * tall * 2683.4147;
            g18 = picture == 0 ? g18 : picture == 1 ? g19 : g20; z12 = g18.wx * tall * 1807.3165; z13 = g18.zy * tall * 997.90731;
            g21 = picture == 0 ? g21 : picture == 1 ? g22 : g23; z14 = g21.wx * tall * 378.41233; z15 = g21.zy * tall * 43.14407;
            transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
            // Grey is the zero from here on.
            z0 = z0 * 2.0 - tall * 35925.85; vec2 grey = tall * -17617.772, grey2 = tall * -3504.3928;
            CELL(picture, one * 2, 0) = pack(vec2(z0.x, z2.x * 2.0)); CELL(picture, one * 2 + 1, 0) = pack(vec2(z0.y, z2.y * 2.0));
            CELL(picture, one * 2, 1) = pack(vec2(z4.x + z15.x, z4.y - z15.y) - vec2(grey.x, grey2.x)); CELL(picture, one * 2 + 1, 1) = pack(vec2(z4.y + z15.y, z15.x - z4.x) - vec2(grey.y, grey2.y));
            CELL(picture, one * 2, 2) = pack(vec2(z8.x + z11.x, z8.y - z11.y)); CELL(picture, one * 2 + 1, 2) = pack(vec2(z8.y + z11.y, z11.x - z8.x));
            CELL(picture, one * 2, 3) = pack(vec2(z12.x + z7.x, z12.y - z7.y)); CELL(picture, one * 2 + 1, 3) = pack(vec2(z12.y + z7.y, z7.x - z12.x));
            CELL(picture, one * 2, 4) = pack(vec2(z1.x + z3.x, z1.y - z3.y)); CELL(picture, one * 2 + 1, 4) = pack(vec2(z1.y + z3.y, z3.x - z1.x));
            CELL(picture, one * 2, 5) = pack(vec2(z5.x + z14.x, z5.y - z14.y)); CELL(picture, one * 2 + 1, 5) = pack(vec2(z5.y + z14.y, z14.x - z5.x));
            CELL(picture, one * 2, 6) = pack(vec2(z9.x + z10.x, z9.y - z10.y)); CELL(picture, one * 2 + 1, 6) = pack(vec2(z9.y + z10.y, z10.x - z9.x));
            CELL(picture, one * 2, 7) = pack(vec2(z13.x + z6.x, z13.y - z6.y)); CELL(picture, one * 2 + 1, 7) = pack(vec2(z13.y + z6.y, z6.x - z13.x));
        }
        barrier();
        vec2 a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15;
        vec2 b0, b1, b2, b3, b4, b5, b6, b7, b8, b9, b10, b11, b12, b13, b14, b15;
        z0 = unpack(CELL(0, 0, one)); z1 = unpack(CELL(0, 1, one)); z2 = unpack(CELL(0, 2, one)); z3 = unpack(CELL(0, 3, one));
        z4 = unpack(CELL(0, 4, one)); z5 = unpack(CELL(0, 5, one)); z6 = unpack(CELL(0, 6, one)); z7 = unpack(CELL(0, 7, one));
        z8 = unpack(CELL(0, 8, one)); z9 = unpack(CELL(0, 9, one)); z10 = unpack(CELL(0, 10, one)); z11 = unpack(CELL(0, 11, one));
        z12 = unpack(CELL(0, 12, one)); z13 = unpack(CELL(0, 13, one)); z14 = unpack(CELL(0, 14, one)); z15 = unpack(CELL(0, 15, one));
        a0 = unpack(CELL(1, 0, one)); a1 = unpack(CELL(1, 1, one)); a2 = unpack(CELL(1, 2, one)); a3 = unpack(CELL(1, 3, one));
        a4 = unpack(CELL(1, 4, one)); a5 = unpack(CELL(1, 5, one)); a6 = unpack(CELL(1, 6, one)); a7 = unpack(CELL(1, 7, one));
        a8 = unpack(CELL(1, 8, one)); a9 = unpack(CELL(1, 9, one)); a10 = unpack(CELL(1, 10, one)); a11 = unpack(CELL(1, 11, one));
        a12 = unpack(CELL(1, 12, one)); a13 = unpack(CELL(1, 13, one)); a14 = unpack(CELL(1, 14, one)); a15 = unpack(CELL(1, 15, one));
        b0 = unpack(CELL(2, 0, one)); b1 = unpack(CELL(2, 1, one)); b2 = unpack(CELL(2, 2, one)); b3 = unpack(CELL(2, 3, one));
        b4 = unpack(CELL(2, 4, one)); b5 = unpack(CELL(2, 5, one)); b6 = unpack(CELL(2, 6, one)); b7 = unpack(CELL(2, 7, one));
        b8 = unpack(CELL(2, 8, one)); b9 = unpack(CELL(2, 9, one)); b10 = unpack(CELL(2, 10, one)); b11 = unpack(CELL(2, 11, one));
        b12 = unpack(CELL(2, 12, one)); b13 = unpack(CELL(2, 13, one)); b14 = unpack(CELL(2, 14, one)); b15 = unpack(CELL(2, 15, one));
        transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
        transform(a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15);
        transform(b0, b1, b2, b3, b4, b5, b6, b7, b8, b9, b10, b11, b12, b13, b14, b15);
        if (one == 0) {
            apart(z4, z15); apart(z8, z11); apart(z12, z7); apart(z1, z3); apart(z5, z14); apart(z9, z10); apart(z13, z6);
            apart(a4, a15); apart(a8, a11); apart(a12, a7); apart(a1, a3); apart(a5, a14); apart(a9, a10); apart(a13, a6);
            apart(b4, b15); apart(b8, b11); apart(b12, b7); apart(b1, b3); apart(b5, b14); apart(b9, b10); apart(b13, b6);
        }
        float l0, l1, l2, l3, l4, l5, l6, l7, l8, l9, l10, l11, l12, l13, l14, l15;
        l0 = merge(z0, a0, b0, trust); l1 = merge(z1, a1, b1, trust); l2 = merge(z2, a2, b2, trust); l3 = merge(z3, a3, b3, trust);
        l4 = merge(z4, a4, b4, trust); l5 = merge(z5, a5, b5, trust); l6 = merge(z6, a6, b6, trust); l7 = merge(z7, a7, b7, trust);
        l8 = merge(z8, a8, b8, trust); l9 = merge(z9, a9, b9, trust); l10 = merge(z10, a10, b10, trust); l11 = merge(z11, a11, b11, trust);
        l12 = merge(z12, a12, b12, trust); l13 = merge(z13, a13, b13, trust); l14 = merge(z14, a14, b14, trust); l15 = merge(z15, a15, b15, trust);
        if (one == 0) means[my] = z0.x;
        barrier();
        // Through the window, the brightness of the block is also in the frequencies next to zero.
        float mean = means[my];
        vec2 side = vec2(-0.49039264, -0.097545161) * mean, aside = one == 0 ? vec2(mean, 0.0) : one == 1 ? side : vec2(0.0), none = vec2(0.0), up = one == 0 ? side : one == 1 ? vec2(0.23096988, 0.095670858) * mean : none, down = one == 1 ? vec2(0.25, 0.0) * mean : none;
        sift(z0, l0, aside, limit); sift(z1, l1, none, limit); sift(z2, l2, none, limit); sift(z3, l3, none, limit);
        sift(z4, l4, up, limit); sift(z5, l5, none, limit); sift(z6, l6, none, limit); sift(z7, l7, none, limit);
        sift(z8, l8, none, limit); sift(z9, l9, none, limit); sift(z10, l10, none, limit); sift(z11, l11, none, limit);
        sift(z12, l12, none, limit); sift(z13, l13, none, limit); sift(z14, l14, none, limit); sift(z15, l15, down, limit);
        if (one == 0) {
            together(z4, z15); together(z8, z11); together(z12, z7); together(z1, z3); together(z5, z14); together(z9, z10); together(z13, z6);
        }
        // With its parts swapped, the same transform goes back.
        a0 = z0.yx; a1 = z4.yx; a2 = z8.yx; a3 = z12.yx; a4 = z1.yx; a5 = z5.yx; a6 = z9.yx; a7 = z13.yx;
        a8 = z2.yx; a9 = z6.yx; a10 = z10.yx; a11 = z14.yx; a12 = z3.yx; a13 = z7.yx; a14 = z11.yx; a15 = z15.yx;
        transform(a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, a12, a13, a14, a15);
        CELL(0, 0, one) = pack(a0.yx); CELL(0, 1, one) = pack(a4.yx); CELL(0, 2, one) = pack(a8.yx); CELL(0, 3, one) = pack(a12.yx);
        CELL(0, 4, one) = pack(a1.yx); CELL(0, 5, one) = pack(a5.yx); CELL(0, 6, one) = pack(a9.yx); CELL(0, 7, one) = pack(a13.yx);
        CELL(0, 8, one) = pack(a2.yx); CELL(0, 9, one) = pack(a6.yx); CELL(0, 10, one) = pack(a10.yx); CELL(0, 11, one) = pack(a14.yx);
        CELL(0, 12, one) = pack(a3.yx); CELL(0, 13, one) = pack(a7.yx); CELL(0, 14, one) = pack(a11.yx); CELL(0, 15, one) = pack(a15.yx);
        barrier();
        vec2 first, second = unpack(CELL(0, one * 2 + 1, 0)); first = unpack(CELL(0, one * 2, 0));
        z0 = vec2(second.x, first.x); z8 = vec2(second.y, first.y);
        first = unpack(CELL(0, one * 2, 1)); second = unpack(CELL(0, one * 2 + 1, 1)); z1 = vec2(first.y + second.x, first.x - second.y); z15 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 2)); second = unpack(CELL(0, one * 2 + 1, 2)); z2 = vec2(first.y + second.x, first.x - second.y); z14 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 3)); second = unpack(CELL(0, one * 2 + 1, 3)); z3 = vec2(first.y + second.x, first.x - second.y); z13 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 4)); second = unpack(CELL(0, one * 2 + 1, 4)); z4 = vec2(first.y + second.x, first.x - second.y); z12 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 5)); second = unpack(CELL(0, one * 2 + 1, 5)); z5 = vec2(first.y + second.x, first.x - second.y); z11 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 6)); second = unpack(CELL(0, one * 2 + 1, 6)); z6 = vec2(first.y + second.x, first.x - second.y); z10 = vec2(second.x - first.y, first.x + second.y);
        first = unpack(CELL(0, one * 2, 7)); second = unpack(CELL(0, one * 2 + 1, 7)); z7 = vec2(first.y + second.x, first.x - second.y); z9 = vec2(second.x - first.y, first.x + second.y);
        transform(z0, z1, z2, z3, z4, z5, z6, z7, z8, z9, z10, z11, z12, z13, z14, z15);
        // Into the sums.
        at.y += one * 2;
        if (uint(at.y) < uint(TILE.y)) {
            int to = plane * AREA + (at.y >> 1) * 52 + at.x;
            ivec2 v; vec2 much;
            if (uint(at.x + 0) < uint(TILE.x)) { v = floatBitsToInt(z0.yx * tall * 0.0062398449 + 12582912.0); sums[to + 0] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z4.yx * tall * 0.054729057 + 12582912.0); sums[to + 1] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z8.yx * tall * 0.14432544 + 12582912.0); sums[to + 2] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z12.yx * tall * 0.26138875 + 12582912.0); sums[to + 3] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 4) < uint(TILE.x)) { v = floatBitsToInt(z1.yx * tall * 0.38809717 + 12582912.0); sums[to + 4] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z5.yx * tall * 0.50516048 + 12582912.0); sums[to + 5] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z9.yx * tall * 0.59475686 + 12582912.0); sums[to + 6] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z13.yx * tall * 0.64324607 + 12582912.0); sums[to + 7] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 8) < uint(TILE.x)) { v = floatBitsToInt(z2.yx * tall * 0.64324607 + 12582912.0); sums[to + 8] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z6.yx * tall * 0.59475686 + 12582912.0); sums[to + 9] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z10.yx * tall * 0.50516048 + 12582912.0); sums[to + 10] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z14.yx * tall * 0.38809717 + 12582912.0); sums[to + 11] += (v.y << 16) + v.x - 0x4b400000; }
            if (uint(at.x + 12) < uint(TILE.x)) { v = floatBitsToInt(z3.yx * tall * 0.26138875 + 12582912.0); sums[to + 12] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z7.yx * tall * 0.14432544 + 12582912.0); sums[to + 13] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z11.yx * tall * 0.054729057 + 12582912.0); sums[to + 14] += (v.y << 16) + v.x - 0x4b400000; v = floatBitsToInt(z15.yx * tall * 0.0062398449 + 12582912.0); sums[to + 15] += (v.y << 16) + v.x - 0x4b400000; }
        }
    }
    barrier();
    for (int i = me; i < TILE.x * TILE.y; i += 64) {
        ivec2 at = ivec2(i % TILE.x, i / TILE.x);
        int from = (at.y >> 1) * 52 + at.x;
        vec2 v = vec2(float(at.y % 2 == 0 ? (sums[from] << 16) >> 16 : (sums[from] + 32768) >> 16), float(at.y % 2 == 0 ? (sums[from + AREA] << 16) >> 16 : (sums[from + AREA] + 32768) >> 16));
        at += ivec2(gl_WorkGroupID.xy) * TILE;
        vec2 wave = cos((vec2(at) + 0.5) * 0.78539816); float much = 2.5e-05 / (1.0 + wave.x * wave.y * 0.11111111);
        v = v * much + 0.5;
        imageStore(out_image, at, vec4(rounded(v.x), rounded(v.y), 0.0, 1.0));
    }
}
