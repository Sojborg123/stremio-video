"""Makes speech.npz: the network with which speech.py hears if people speak. It is fmn10 of EfficientSED, which learned from thousands of hours of YouTube videos
in which people wrote down what is heard when. Usage: speech.py fmn10_strong.pt OUTPUT.npz   (needs torch; https://github.com/theMoro/EfficientSED, MIT licence)"""
import sys
import numpy as np
import torch

# The labels it answers for: a child, a man or a woman speaks, and someone sings (a child, a woman, a man, a machine, anyone). They are in alphabetical order.
SPEAK, SING = (78, 238, 157), (77, 156, 237, 373, 327)
w = {name.removeprefix('net.model.').removeprefix('net.'): value.double().numpy() for name, value in torch.load(sys.argv[1], map_location='cpu', weights_only=True).items()}
made = {}


def keep(name, kernel, bias):
    made[name], made[name + 'b'] = kernel.astype(np.float16), bias.astype(np.float16)


def fused(name, layer):
    """A convolution together with the normalisation after it."""
    scale = w[layer + '.1.weight'] / np.sqrt(w[layer + '.1.running_var'] + 0.001)
    kernel = w[layer + '.0.weight'] * scale[:, None, None, None]
    keep(name, kernel[:, 0] if kernel.shape[2] > 1 else kernel[:, :, 0, 0], w[layer + '.1.bias'] - w[layer + '.1.running_mean'] * scale)


fused('0', 'features.0')
for i in range(1, 16):
    layers = sorted({int(name.split('.')[3]) for name in w if name.startswith(f'features.{i}.block.')})
    squeeze = [n for n in layers if f'features.{i}.block.{n}.conc_se_layers.0.fc1.weight' in w]
    names = ['widen', 'spread', 'join'][-len(layers) + len(squeeze):]
    for name, n in zip(names, [n for n in layers if n not in squeeze]):
        fused(f'{i}{name}', f'features.{i}.block.{n}')
    for n in squeeze:
        for name, part in ('weigh', 'fc1'), ('scale', 'fc2'):
            layer = f'features.{i}.block.{n}.conc_se_layers.0.{part}'
            keep(f'{i}{name}', w[layer + '.weight'], w[layer + '.bias'])
fused('16', 'features.16')
keep('say', w['strong_head.weight'][[*SPEAK, *SING]], w['strong_head.bias'][[*SPEAK, *SING]])
np.savez_compressed(sys.argv[2], **made)
