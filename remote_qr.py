"""One QR layout for pairing: byte mode, version 9-L, mask 0."""


def multiply(x, y):
    product = 0
    while y:
        if y & 1:
            product ^= x
        y >>= 1
        x = (x << 1) ^ (0x11d if x & 128 else 0)
    return product


def parity(block):
    polynomial, root = [1], 1
    for _ in range(30):
        polynomial = [a ^ multiply(b, root) for a, b in zip(polynomial + [0], [0] + polynomial)]
        root = multiply(root, 2)
    result = [0] * 30
    for value in block:
        factor = value ^ result[0]
        result = [a ^ multiply(b, factor) for a, b in zip(result[1:] + [0], polynomial[1:])]
    return result


def codewords(data):
    if len(data) > 230:
        raise ValueError
    bits = f'0100{len(data):08b}' + ''.join(f'{x:08b}' for x in data) + '0000'
    data = [int(bits[i:i+8], 2) for i in range(0, len(bits), 8)]
    data += ([236, 17] * 116)[:232 - len(data)]
    a, b = data[:116], data[116:]
    return ''.join(f'{x:08b}' for pair in zip(a + parity(a), b + parity(b)) for x in pair)


def matrix(data):
    size = 53
    grid = [[None] * size for _ in range(size)]
    for i in range(size):
        grid[i][6] = grid[6][i] = 1 - i % 2

    def square(x, y, radius, white):
        for j in range(max(0, y - radius), min(size, y + radius + 1)):
            for i in range(max(0, x - radius), min(size, x + radius + 1)):
                grid[j][i] = int(max(abs(i - x), abs(j - y)) not in white)

    for x, y in ((3, 3), (49, 3), (3, 49)):
        square(x, y, 4, (2, 4))
    for x, y in ((6, 26), (26, 6), (26, 26), (26, 46), (46, 26), (46, 46)):
        square(x, y, 2, (1,))

    for i in range(18):
        x, y = 42 + i % 3, i // 3
        grid[x][y] = grid[y][x] = (0x09a99 >> i) & 1  # version 9
    for i in range(15):
        bit = (0x77c4 >> i) & 1  # L, mask 0
        if i < 8:
            grid[i if i < 6 else i + 1][8] = grid[8][52 - i] = bit
        else:
            grid[8][7 if i == 8 else 14 - i] = grid[38 + i][8] = bit
    grid[45][8] = 1

    bits = iter(codewords(data))
    for right in range(52, 0, -2):
        rows = reversed(range(size)) if right % 4 == 0 else range(size)
        if right <= 6:
            right -= 1
        for y in rows:
            for x in (right, right - 1):
                if grid[y][x] is None:
                    grid[y][x] = int(next(bits)) ^ (1 - (x + y) % 2)
    return [''.join(map(str, row)) for row in grid]
