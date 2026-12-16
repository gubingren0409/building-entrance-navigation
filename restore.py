"""Restore approved resources only. No network or implicit directory search."""
import argparse,hashlib,json,zipfile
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
    if missing:raise SystemExit(f'{len(missing)} missing/changed, first: {missing[0]}. See README.md and restore an approved ZIP in a fresh clone.')
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('archive',nargs='?',type=Path)
    args=parser.parse_args()
    if args.archive:
        with zipfile.ZipFile(args.archive) as z:
            if sorted(z.namelist())!=sorted(files) or z.testzip():raise SystemExit('Invalid resource ZIP')
            for n,h in files.items():
                if digest(z.read(n))!=h:raise SystemExit('Archive mismatch '+n)
                if path(n).exists():verify({n:h})
            for n in files:
                p=path(n)
                if not p.exists():
                    p.parent.mkdir(exist_ok=True,parents=True)
                    with p.open('xb') as f:f.write(z.read(n))
    verify(files)
    manifest=json.loads(path('demo/engine/manifest.json').read_bytes())
    verify({'demo/engine/'+n:h for n,h in manifest.items()})
    print('Verified local resources',len(files),'manifest',len(manifest))
if __name__=='__main__':main()

