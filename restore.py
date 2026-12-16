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
def main():
    verify(files)
    manifest=json.loads(path('demo/engine/manifest.json').read_bytes())
    verify({'demo/engine/'+n:h for n,h in manifest.items()})
    print('Verified local resources',len(files),'manifest',len(manifest))
if __name__=='__main__':main()

