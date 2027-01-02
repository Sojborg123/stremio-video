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
installer['download'](resources)
(resources / 'Credits.txt').write_text(Path('../../installer/third-party.txt').read_text(encoding='utf-8'), encoding='utf-8')
