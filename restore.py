"""Check the bundled data. No network or implicit directory search."""
import hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parent
def digest(b):return hashlib.sha256(b).hexdigest()
files=json.loads((root/'resources.json').read_bytes())
def path(n):
    p=(root/n).resolve()
    if not p.is_relative_to(root/'demo/engine'):raise ValueError(n)
    return p
def verify(items):
    missing=[n for n,h in items.items() if not path(n).is_file() or digest(path(n).read_bytes())!=h]
    if missing:raise SystemExit(f'{len(missing)} missing/changed, first: {missing[0]}. See README.md and check out a fresh clone.')
def verify_cv():
    cv = root/'cv/final'
    assets = root/'demo/local'
    scenes = json.loads(path('demo/engine/CV_HANDOFF/massgis.json').read_bytes())
    summary = json.loads((cv/'summary.json').read_bytes())
    gallery = json.loads((cv/'gallery.json').read_bytes())
    entries = {assets/'yolo-final'/name:h for name,h in summary['artifacts'].items()}
    for item in gallery['samples']:
        entries[assets/'yolo-final/gallery'/Path(item['name']).name] = item['sha256']
    for item in scenes.values():
        entries[assets/item['png_member']] = item['png_sha256']
    for file,h in entries.items():
        if not file.resolve().is_relative_to(assets) or not file.is_file() or digest(file.read_bytes())!=h:
            raise SystemExit(f'Missing or changed CV asset: {file.relative_to(root)}')
    if json.loads((assets/'massgis/index.json').read_bytes())!=scenes:
        raise SystemExit('MassGIS index mismatch')
    print('Verified final CV assets',len(entries)+1)


def main():
    verify(files)
    verify_cv()
    manifest=json.loads(path('demo/engine/manifest.json').read_bytes())
    verify({'demo/engine/'+n:h for n,h in manifest.items()})
    print('Verified local resources',len(files),'manifest',len(manifest))
if __name__=='__main__':main()

