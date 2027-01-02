"""Use the same shader sources and checksums as the Windows installer."""
import runpy, sys
from pathlib import Path

resources = Path(sys.argv[1])
installer = runpy.run_path('../../installer/build.py')
downloads = installer['DOWNLOADS']
keep = {'artcnn.glsl', 'fsrcnnx.glsl', 'lgpl-3.txt', 'gpl-3.txt', 'speech-license.txt', 'apache-2.txt', 'cc-by-nc-4.txt'}
for key in list(downloads):
    if key not in keep:
        del downloads[key]
opencv = 'opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7/models/face_detection_yunet/'
aura = 'https://huggingface.co/fal/AuraFace-v1/resolve/af6d057c9b0ec4071d4c49c80e3539258798b609/'
words = 'https://huggingface.co/hotchpotch/bekko-embedding-v1-a25m/resolve/44f0b8af0f487acd0ccf1a7cb7ae7a29a6dfc09c/'
downloads.update({
    'yunet.onnx': ('https://media.githubusercontent.com/media/' + opencv + 'face_detection_yunet_2026may.onnx',
                   'ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0'),
    'yunet-license.txt': ('https://raw.githubusercontent.com/' + opencv + 'LICENSE',
                          'c83b8120c50ccbd4c4f96edf53141bdd566ebb8f8e9227e415326aa1b1aba958'),
    'glintr100.onnx': (aura + 'glintr100.onnx', 'a7933ea5330113b01c9b60351d8f4c33003f145d8470ac5f0e52ee2effe25c60'),
    'model.onnx': (words + 'onnx/model_quint8_avx2_not_recommended.onnx',
                   '0048a14dfdc9adc105920810e4faa467ce66b5311f863ebb5e22cf4842e09c3b'),
    'tokenizer.json': (words + 'tokenizer.json', '8bd47075711f75a143d1b78e01a41cc65c1c591b00d3cfeffc23db07adce1392'),
})
installer['download'](resources)
(resources / 'Credits.txt').write_text(Path('../../installer/third-party.txt').read_text(encoding='utf-8'), encoding='utf-8')
