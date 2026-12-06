"""Resolve the Windows font manifest shipped with the preview to installed fonts.
No system font is copied into distributable assets. Missing families use a
local fallback; identical pagination still requires the document's own fonts.
"""
import json
import os
import re
from functools import lru_cache
from pathlib import Path

ALIASES = {'arialbd':'arialbold','arialbi':'arialbolditalic','ariali':'arialitalic',
           'times':'timesnewroman','timesbd':'timesnewromanbold','timesbi':'timesnewromanbolditalic','timesi':'timesnewromanitalic',
           'calibri':'carlitoregular','calibrib':'carlitobold','calibrii':'carlitoitalic','calibriz':'carlitobolditalic',
           'cour':'couriernew','courbd':'couriernewbold','courbi':'couriernewbolditalic','couri':'couriernewitalic'}

def normalize(value):return re.sub(r'[^a-z0-9]','',value.lower())

@lru_cache(maxsize=4)
def installed_fonts(extra):
    directories=[Path(extra)] if extra else []
    directories += [Path('/System/Library/Fonts'),Path('/Library/Fonts'),Path.home()/'Library/Fonts',Path('/usr/share/fonts'),Path('/usr/local/share/fonts'),Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts']
    directories.append(Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/native/libreoffice-headless/libreoffice/LibreOfficeDev.app/Contents/Resources/fonts/truetype')
    result={}
    for directory in directories:
        if not directory.is_dir():continue
        for path in sorted(directory.rglob('*')):
            if path.suffix.lower() in {'.ttf','.ttc','.otf'}:result.setdefault(normalize(path.stem),path)
    return result

@lru_cache(maxsize=4)
def font_manifest(manifest_path):
    manifest = Path(manifest_path)
    if not manifest.is_file():
        return []
    match = re.search(r'window\.__fonts_files=(\[.*?\])[,;]', manifest.read_text())
    return json.loads(match.group(1)) if match else []

@lru_cache(maxsize=512)
def resolve_font(font_id, manifest_path, extra=''):
    if not re.fullmatch(r'\d{1,4}',font_id):return None
    files = font_manifest(manifest_path)
    index = int(font_id)
    if index>=len(files):return None
    requested=normalize(Path(files[index].replace('\\','/')).stem)
    fonts=installed_fonts(extra)
    exact=fonts.get(requested) or fonts.get(ALIASES.get(requested,''))
    if exact:return exact
    # Prefer a CJK font to avoid boxes and missing glyphs in Chinese documents.
    serif=any(word in requested for word in ('simsun','song','times','cambria','serif','ming'))
    fallbacks=['songti','songtisc','notoserifcjksc','notoserifcjk'] if serif else ['pingfang','pingfangsc','notosanscjksc','notosanscjk','heiti','heitisc']
    fallbacks+=['arialunicode','arial','dejavusans','liberationsans']
    for name in fallbacks:
        if name in fonts:return fonts[name]
        for key,path in fonts.items():
            if key.startswith(name):return path
    return None
