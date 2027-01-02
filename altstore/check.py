"""AltStore refuses an app that isn't what source.json says. Python 3: check.py Remote-for-Stremio.ipa"""
import json, os, plistlib, sys, zipfile

ipa = sys.argv[1]
with zipfile.ZipFile(ipa) as z:
    info = plistlib.loads(z.read(next(n for n in z.namelist() if n.count('/') == 2 and n.endswith('.app/Info.plist'))))
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'source.json'), encoding='utf-8') as f:
    app = json.load(f)['apps'][0]
newest = app['versions'][0]
said = [app['bundleIdentifier'], newest['version'], newest['buildVersion'], newest['minOSVersion'], app['appPermissions']['privacy']]
is_ = [info[k] for k in ('CFBundleIdentifier', 'CFBundleShortVersionString', 'CFBundleVersion', 'MinimumOSVersion')]
is_.append({k: v for k, v in info.items() if k.startswith('NS') and k.endswith('UsageDescription')})
print('size:', os.path.getsize(ipa), 'in source.json:', newest['size'])
if said != is_:
    sys.exit(f'source.json says {said}\nthe app is        {is_}')
print('source.json fits the app')
