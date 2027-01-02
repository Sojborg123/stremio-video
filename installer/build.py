"""Builds "Stremio Video Setup.exe": gathers the engine from its official releases, then packs everything with Inno Setup.
Usage: build.py WORK_FOLDER STREMIO_VIDEO_EXE ISCC_EXE      (downloads are kept in WORK_FOLDER/downloads)"""
import hashlib, shutil, subprocess, sys, urllib.request, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIVE = HERE.parent
GH, RIFE = 'https://github.com/', 'styler00dollar/VapourSynth-RIFE-ncnn-Vulkan'
RAW = f'https://raw.githubusercontent.com/{RIFE}/r9_mod_v33/'
MODEL = 'rife-v4.15_lite_ensembleFalse'   # rebuilt left-out frames of two real films best of the five fast models tried
DOWNLOADS = {   # name: (address, sha256)
    'python.zip': ('https://www.python.org/ftp/python/3.13.13/python-3.13.13-embed-amd64.zip', '8766a8775746235e23cf5aee5027ab1060bb981d93110577adcf3508aa0cbd55'),
    'vapoursynth.zip': (GH + 'vapoursynth/vapoursynth/releases/download/R73/VapourSynth64-Portable-R73.zip', '3326f10d0fdcdec45649a474cbc9810795ab3da422634d0f134bca6089afbb91'),
    'numpy.zip': ('https://files.pythonhosted.org/packages/45/74/bb9161943fb65caf24e4bb04c788f5c7815e6cb78ac595e7f46781033c82/'
                  'numpy-2.5.5-cp313-cp313-win_amd64.whl', 'e0608d1585557b68dcb6a70a41654f7536567960afad79d91752d2863b242b68'),
    'librife.dll': (GH + RIFE + '/releases/download/r9_mod_v33/librife_windows_x86-64.dll', '36a25b471be88e6f915320c818022dc8657dd9beac22a8c3158bd7f4260cc410'),
    'misc.7z': (GH + 'vapoursynth/vs-miscfilters-obsolete/releases/download/R2/miscfilters-r2.7z', '54cf54c4d66151c01c1c663ed0d47ca99c7f1b0a94927bd99b35362c02172bd2'),
    'flownet.bin': (RAW + f'models/{MODEL}/flownet.bin', '700f6d15fc365dfd99a8fb7b4f9986708d4e9fb89844f3ddc4b56e7f30d16cda'),
    'flownet.param': (RAW + f'models/{MODEL}/flownet.param', '9f1018d743a40d774b5b2276bf7fdcf99417df2ef1486563f61723ae15bc149d'),
    'rife-license.txt': (RAW + 'LICENSE', 'd37437f9a9276c5b5f966a4a314c8b08128b06d3fa5b7b5716b8db489dc4136a'),
    'rife-model-license.txt': ('https://raw.githubusercontent.com/hzwer/Practical-RIFE/main/LICENSE', '7932fb49341512b959b1744a6d9cbb39e5a1ec89da438a34d0454d5d8df9fecd'),
    'lgpl-3.txt': ('https://www.gnu.org/licenses/lgpl-3.0.txt', 'e3a994d82e644b03a792a930f574002658412f62407f5fee083f2555c5f23118'),
    'gpl-3.txt': ('https://www.gnu.org/licenses/gpl-3.0.txt', '3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986'),
    'apache-2.txt': ('https://www.apache.org/licenses/LICENSE-2.0.txt', 'cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30'),
    'cc-by-nc-4.txt': ('https://creativecommons.org/licenses/by-nc/4.0/legalcode.txt', '41003d4a74749c0220e33dd415042164b5a1093ed401f36277234f772d22d3d0'),
    'speech-license.txt': ('https://raw.githubusercontent.com/theMoro/EfficientSED/main/LICENSE', '399acc6d903cfd65a6cd5baba6a99af3ee534d79161b07854c1a6ffeab3dc88b'),
    'fsrcnnx.glsl': (GH + 'igv/FSRCNN-TensorFlow/releases/download/1.1/FSRCNNX_x2_16-0-4-1.glsl', 'd5a24a271e5d9a3f7f7a053b150c460a44c25b3cf7f770857d57cc3a2e1c9965'),
    'artcnn.glsl': (GH + 'Sirosky/Upscale-Hub/releases/download/Ani4k-v2-ArtCNN/Ani4Kv2_ArtCNN_C4F32_i2.glsl', 'c92fabe5990edb0582bae020e1b1d4728bc1bb2e8bdc45f68d7f2c94f1b046ab'),
}


def download(folder):
    folder.mkdir(parents=True, exist_ok=True)
    for name, (address, sha) in DOWNLOADS.items():
        file = folder / name
        if not file.exists():
            # Some of these sites refuse Python's default name.
            with urllib.request.urlopen(urllib.request.Request(address, headers={'User-Agent': 'stremio-video-build'}), timeout=60) as r:
                file.write_bytes(r.read())
        actual = hashlib.sha256(file.read_bytes()).hexdigest()
        if actual != sha:
            file.unlink()
            sys.exit(f'{name}: expected sha256 {sha or "(none yet)"}, got {actual}')


def engine(got, out):
    site = out / 'Lib/site-packages'
    plugins = out / 'vs-plugins'
    model = plugins / 'models' / MODEL
    model.mkdir(parents=True)
    (out / 'vs-coreplugins').mkdir()
    with zipfile.ZipFile(got / 'python.zip') as z:
        z.extractall(out)
    with (out / 'python313._pth').open('a') as f:
        f.write('\nLib\\site-packages\n')
    with zipfile.ZipFile(got / 'vapoursynth.zip') as z:
        for name in z.namelist():
            if name in ('VSScript.dll', 'VSPipe.exe', 'portable.vs') or name.startswith(('msvcp140', 'concrt140', 'vcruntime140')):
                z.extract(name, out)
            elif 'cp312-abi3' in name:
                with zipfile.ZipFile(z.open(name)) as wheel:
                    for part in wheel.namelist():
                        if part in ('vapoursynth.pyd',) or part.endswith(('METADATA', 'COPYING.LESSER', 'RECORD', 'WHEEL')):
                            wheel.extract(part, site)
                        elif part.endswith('/vapoursynth.dll'):
                            (site / 'vapoursynth.dll').write_bytes(wheel.read(part))
    with zipfile.ZipFile(got / 'numpy.zip') as z:
        z.extractall(site, [n for n in z.namelist() if '/tests/' not in n and not n.endswith(('.lib', '.pyi', '.h'))])
    subprocess.run([shutil.which('7z') or LIVE.parent / 'HyperMPV/7z.exe', 'x', '-y', f'-o{got / "misc"}', got / 'misc.7z'], check=True, stdout=subprocess.DEVNULL)
    shutil.copy(next((got / 'misc').rglob('*64*/*.dll'), None) or next((got / 'misc').rglob('*.dll')), plugins / 'MiscFilters.dll')
    shutil.copy(got / 'librife.dll', plugins)
    for name in ('flownet.bin', 'flownet.param'):
        shutil.copy(got / name, model)
    # librife needs Microsoft's OpenMP runtime, which the VapourSynth package lacks. Microsoft allows passing it on.
    shutil.copy('C:/Windows/System32/vcomp140.dll', out)
    for name in ('fsrcnnx.glsl', 'artcnn.glsl'):
        shutil.copy(got / name, out)


def licenses(got, dist):
    out = dist / 'licenses'
    out.mkdir()
    shutil.copy(HERE / 'third-party.txt', out)
    shutil.copy(got / 'rife-license.txt', out / 'RIFE (MIT).txt')
    shutil.copy(got / 'rife-model-license.txt', out / 'RIFE model (MIT).txt')
    shutil.copy(next((dist / 'engine').rglob('COPYING.LESSER')), out / 'VapourSynth and Miscellaneous Filters (LGPL 2.1).txt')
    shutil.copy(got / 'speech-license.txt', out / 'EfficientSED (MIT).txt')
    shutil.copy(got / 'lgpl-3.txt', out / 'FSRCNNX (LGPL 3).txt')
    shutil.copy(got / 'gpl-3.txt', out / 'GPL 3, which LGPL 3 builds on.txt')
    shutil.copy(got / 'cc-by-nc-4.txt', out / 'Ani4K v2 (CC BY-NC 4.0).txt')
    shutil.copy(got / 'apache-2.txt', out / 'SADIE II (Apache 2.0).txt')
    shutil.copy(LIVE / 'app/fonts/OFL.txt', out / 'Plus Jakarta Sans (OFL).txt')
    shutil.copy(LIVE / 'app/fonts/Lucide-license.txt', out / 'Lucide (ISC and MIT).txt')
    listing = subprocess.run(['cargo', 'tree', '--manifest-path', LIVE / 'app/Cargo.toml', '--target', 'x86_64-pc-windows-gnu', '-e', 'normal',
                              '--prefix', 'none', '--format', '{p} | {l} | {r}'], check=True, capture_output=True, text=True).stdout
    crates = sorted({line.replace(' (*)', '').replace(' (proc-macro)', '') for line in listing.splitlines() if 'stremio-video' not in line})
    (out / 'rust-libraries.txt').write_text('\n'.join(crates) + '\n', encoding='utf-8')


if __name__ == '__main__':
    work, app, iscc = (Path(p).resolve() for p in sys.argv[1:4])
    download(work / 'downloads')
    dist = work / 'dist'
    if dist.exists():
        shutil.rmtree(dist)
    engine(work / 'downloads', dist / 'engine')
    (dist / 'engine/VSPipe.exe').unlink()   # only for testing
    licenses(work / 'downloads', dist)
    for name in ('video.lua', 'jump.lua', 'menu.lua', 'english.lua', 'match_audio.py', 'find_english.py', 'titles.py', 'songs.py', 'speech.py', 'speech.npz', 'spare.py', 'enhance.vpy',
                 'noise.glsl', 'speed.py', 'surround.wav'):
        shutil.copy(LIVE / name, dist)
    shutil.copytree(LIVE / 'fonts', dist / 'fonts')
    shutil.copy(HERE / 'recommended.json', dist)
    shutil.copy(LIVE / 'app/logo/logo.ico', dist)
    shutil.copy(app, dist / 'Stremio Video.exe')
    output = LIVE / 'release'
    subprocess.run([iscc, '/Q', f'/DDist={dist}', f'/DOutput={output}', HERE / 'setup.iss'], check=True)
    print(output / 'Stremio Video Setup.exe')
