# follow.py PLAIN.f32: what follow.swift recorded against what was wanted
import sys
import numpy as np
from lag import lags, plain, show
wanted = [(float(a), float(b), float(c), d) for a, b, c, d in map(str.split, open('follow.wanted'))]
def where(t): return next((b + t - a for a, b, c, _ in wanted if a <= t < c - 0.5), None)
show(lags(np.fromfile('follow.f32', '<f4'), np.loadtxt('follow.times'), plain(sys.argv[1]), where, np.arange(wanted[0][0] + 0.05, wanted[-1][2], 0.5)), [(a, d) for a, _, _, d in wanted] + [(wanted[-1][2], '')])
