"""Package only the specified application files. Run with the same Python used by PyInstaller."""
from __future__ import annotations
import argparse
import hashlib
from importlib.metadata import distribution
from pathlib import Path
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

APP = Path(__file__).resolve().parent
VERSION = "2.1.0"
BASE_FILES = """LICENSE README.md 使用说明.md CONTRIBUTING.md SECURITY.md NOTICE.md .gitignore .gitattributes
OpenTutor.spec app.ico requirements.txt antigravity.py connections.py
config.py curriculum.py desktop.py documents.py game.py gateway.py guide.py importer.py lecturer.py make_icon.py
materials.py memory.py model_provider.py narration.py paths.py quota.py release.py server.py teaching.py store.py studio.py
subscription.py tutor.py"""
STATIC = """app.js connect.js classic.html grind.js hero.svg home.js index.html logo.svg player.css player.js reference.js
sample-binary.json sample-bubble.json share.js standalone-entry.js standalone.html standalone.js studio.css style.css
ui.js voice.js"""
NOTICES = ("DSH-Grind.txt", "OpenTutor.txt", "third-party.txt")
TESTS = """test_ag_contract.py test_connections.py test_classroom.py test_desktop.py test_grind_review.py test_narration.py test_player_fixes.py
test_player_ui.py test_product_ui.py"""
MODULES = "build.mjs grind.tsx package-lock.json package.json standalone.mjs"


def sha256(p):
    with p.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def files_for_source():
    result = {}
    for part, names in [('', BASE_FILES.split()), ('static', STATIC.split()), ('static/licenses', NOTICES),
                        ('tests', TESTS.split()), ('integrations', MODULES.split()),
                        ('docs', ('README.en.md','class.png','home.png','ready.png','inclass.png'))]:
        for name in names:
            relative = Path(part) / name
            if not (APP/relative).resolve().is_relative_to(APP):
                raise ValueError(relative)
            result['OpenTutor/'+relative.as_posix()] = APP / relative
    return result


def files_for_app(exe: Path):
    result = {'OpenTutor/OpenTutor.exe': exe, 'OpenTutor/使用说明.md': APP/'使用说明.md',
              'OpenTutor/LICENSE': APP/'LICENSE','OpenTutor/SECURITY.md': APP/'SECURITY.md',
              'OpenTutor/NOTICE.md': APP/'NOTICE.md',
              'OpenTutor/licenses/python/CPython.txt': Path(sys.base_prefix)/'LICENSE.txt'}
    for name in NOTICES:
        result['OpenTutor/licenses/'+name] = APP/'static'/'licenses'/name
    dependencies = [s.partition('==')[0] for s in (APP/'requirements.txt').read_text(encoding='utf-8-sig').splitlines()
                    if '==' in s] + ['lxml', 'typing_extensions']
    for dep in dependencies:
        d = distribution(dep)
        prefix = 'OpenTutor/licenses/python/'+d.name+'-'+d.version+'/'
        for entry in d.files or ():
            if '.dist-info' not in entry.parts[0]:
                continue
            if not (entry.name.lower().startswith(('license', 'copying', 'notice'))
                    or dep=='pypdfium2' and 'licenses' in entry.parts):
                continue
            if '..' in entry.parts:
                raise ValueError(entry)
            portable = '/'.join(entry.parts[1:])
            result[prefix+portable] = Path(d.locate_file(entry))
    return result


def package(path, members):
    for name, source in members.items():
        if not source.is_file() or source.is_symlink():
            raise ValueError('Missing or linked file: '+name)
    if len({name.casefold() for name in members}) != len(members):
        raise ValueError("Duplicate archive members")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp)/path.name
        with ZipFile(staged, 'w', compression=ZIP_DEFLATED, compresslevel=9) as out:
            for name, source in sorted(members.items()):
                out.write(source, name, compress_type=ZIP_STORED if name.endswith('.exe') else ZIP_DEFLATED)
        with ZipFile(staged) as check:
            if check.testzip() is not None or set(check.namelist()) != set(members):
                raise ValueError('Archive verification failed')
            for name, source in members.items():
                with check.open(name) as archived:
                    if hashlib.file_digest(archived, 'sha256').hexdigest() != sha256(source):
                        raise ValueError('Mismatched file: '+name)
        staged.replace(path)
    print(path.name, len(members), path.stat().st_size, sha256(path))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--exe', type=Path, default=APP/'dist'/'OpenTutor.exe')
    cli.add_argument('--out', type=Path, default=APP/'dist')
    opts = cli.parse_args()
    opts.out.mkdir(parents=True, exist_ok=True)
    win = opts.out/f"OpenTutor-{VERSION}-Windows-x64.zip"
    source = opts.out/f"OpenTutor-{VERSION}-source.zip"
    package(win, files_for_app(opts.exe))
    package(source, files_for_source())
    sums = "".join(sha256(file)+"  "+file.name+"\n" for file in (win,source))
    (opts.out/"SHA256SUMS.txt").write_text(sums,encoding="ascii",newline="\n")
