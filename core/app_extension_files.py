"""Bounded external components and owned skill transactions; never import app code."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time
from datetime import datetime

import yaml

from core.profile_paths import _plain_directory, validate_profile_home

MAX_COMPONENT_BYTES = 1024 * 1024
# In IRIS' profile, outside the engine's skills: a guide found changed, before the new one replaces it.
KEPT_GUIDES = 'guias-cambiadas'
PART = re.compile(r'[a-z0-9][a-z0-9_-]{0,63}')


def component_files(files: dict[str, bytes], manifest: dict) -> dict[str, bytes]:
    extension = manifest.get('extension', {})
    output = {}
    for name, data in files.items():
        if not name.startswith(('backend/', 'skill/')):
            continue
        parts = name.split('/')
        if len(parts) > 3 or len(data) > 256 * 1024:
            raise ValueError(f'{name}: componente demasiado grande o con demasiadas carpetas.')
        leaf, dot, suffix = parts[-1].rpartition('.')
        if (any(not PART.fullmatch(part) for part in parts[1:-1]) or not dot
                or not (PART.fullmatch(leaf) or name == 'skill/SKILL.md')):
            raise ValueError(f'{name}: nombre de componente no válido.')
        if parts[0] == 'backend':
            if not extension.get('python') or suffix not in ('py', 'json', 'txt') or leaf in ('requirements', 'setup', 'sitecustomize', 'usercustomize'):
                raise ValueError(f'{name}: solo Python y datos propios; no se instalan dependencias.')
        elif not extension.get('skill') or suffix != 'md':
            raise ValueError(f'{name}: las skills de apps contienen SKILL.md y referencias Markdown, sin scripts.')
        try:
            data.decode('utf-8')
        except UnicodeDecodeError:
            raise ValueError(f'{name}: debe ser UTF-8.') from None
        output['__extension__/' + name] = data
    if sum(map(len, output.values())) > MAX_COMPONENT_BYTES:
        raise ValueError('Python y la skill superan 1 MiB.')
    if extension.get('python') and '__extension__/backend/' + extension['python'] not in output:
        raise ValueError('Falta el archivo declarado en extension.python.')
    if extension.get('skill'):
        raw = output.get('__extension__/skill/SKILL.md')
        if raw is None:
            raise ValueError('Falta skill/SKILL.md.')
        validate_skill(raw.decode(), manifest['id'])
    return output


def validate_skill(source: str, app_id: str):
    """A deliberately small scalar frontmatter, understood without app dependencies."""
    lines = source.splitlines()
    if not lines or lines[0] != '---' or '---' not in lines[1:]:
        raise ValueError('SKILL.md: falta el encabezado name y description entre --- .')
    end = lines.index('---', 1)
    if end > 12:
        raise ValueError('SKILL.md: encabezado demasiado largo.')
    fields = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, sep, value = line.partition(':')
        if not sep or key not in ('name', 'description', 'license') or key in fields:
            raise ValueError('SKILL.md: encabezado simple con name, description y license opcional.')
        value = value.strip()
        if value.startswith('"'):
            try:
                value = json.loads(value)
            except ValueError:
                raise ValueError('SKILL.md: usa texto en una línea o comillas JSON.') from None
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        if not isinstance(value, str) or not value or len(value) > 300 or any(ord(c) < 32 for c in value):
            raise ValueError('SKILL.md: valores de texto de 1 a 300 caracteres en una línea.')
        fields[key] = value
    # Hermes parses YAML first. Values accepted as plain strings here must not
    # turn into booleans/lists/dates, lose comments, or use its malformed-YAML fallback.
    try:
        interpreted = yaml.safe_load('\n'.join(lines[1:end]))
    except yaml.YAMLError:
        interpreted = None
    if (not isinstance(interpreted, dict) or interpreted != fields
            or any(not isinstance(value, str) for value in interpreted.values())):
        raise ValueError('SKILL.md: usa comillas JSON para que los valores sean texto YAML sin cambios.')
    if fields.get('name') != f'iris-app-{app_id}' or not fields.get('description'):
        raise ValueError(f'SKILL.md: name debe ser iris-app-{app_id} y description es obligatoria.')
    if not '\n'.join(lines[end + 1:]).strip():
        raise ValueError('SKILL.md: faltan las instrucciones de uso.')
    return fields


def plain_bytes(path: Path) -> bytes:
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 256 * 1024:
        raise ValueError('El componente contiene un enlace o archivo ajeno.')
    with path.open('rb') as handle:
        opened = os.fstat(handle.fileno())
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise ValueError('El componente cambió mientras se leía.')
        data = handle.read(256 * 1024 + 1)
    if len(data) > 256 * 1024:
        raise ValueError('El componente supera el tamaño permitido.')
    return data


def read_tree(folder: Path, home: Path) -> dict[str, bytes] | None:
    _plain_directory(folder, home)
    if not folder.exists():
        return None
    files = {}
    for path in folder.rglob('*'):
        if path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction()):
            raise ValueError('El componente contiene enlaces.')
        if path.is_dir():
            _plain_directory(path, home)
        else:
            files[path.relative_to(folder).as_posix()] = plain_bytes(path)
            if len(files) > 400 or sum(map(len, files.values())) > MAX_COMPONENT_BYTES:
                raise ValueError('El componente supera el tamaño permitido.')
    return files


def write_tree(folder: Path, files: dict[str, bytes], home: Path):
    _plain_directory(folder, home)
    if folder.exists():
        raise ValueError('La carpeta del componente ya existe.')
    folder.mkdir(parents=True)
    for name, data in files.items():
        target = folder / name
        if not target.is_relative_to(folder) or '..' in Path(name).parts or Path(name).is_absolute():
            raise ValueError('Ruta de componente no válida.')
        _plain_directory(target.parent, home)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as handle:
            handle.write(data)


def remove_tree(folder: Path, expected: dict[str, bytes], home: Path):
    # Never recursively delete a computed tree. Check its exact contents and remove
    # only those files and their now-empty directories, retaining anything foreign.
    if read_tree(folder, home) != expected:
        raise ValueError('El componente fue modificado; se conservó sin cambios.')
    for name in expected:
        (folder / name).unlink()
    for path in sorted((p for p in folder.rglob('*') if p.is_dir()), key=lambda p: len(p.parts), reverse=True):
        path.rmdir()
    folder.rmdir()


def encode_files(files):
    return None if files is None else {key: base64.b64encode(value).decode() for key, value in files.items()}


def decode_files(files):
    return None if files is None else {key: base64.b64decode(value, validate=True) for key, value in files.items()}


def is_app_guide(files: dict[str, bytes], app_id: str) -> bool:
    """Whether a folder found at an app's guide holds one: its SKILL.md still names that app.

    An empty folder counts (there is nothing in it to lose). Anything else of that name is
    somebody's own and stays where it is.
    """
    if not files:
        return True
    lines = files.get('SKILL.md', b'').decode('utf-8', 'replace').replace('\ufeff', '').splitlines()
    if not lines or lines[0].strip() != '---' or '---' not in [line.strip() for line in lines[1:]]:
        return False
    end = [line.strip() for line in lines].index('---', 1)
    try:
        fields = yaml.safe_load('\n'.join(lines[1:end]))
        name = fields.get('name') if isinstance(fields, dict) else None
    except yaml.YAMLError:  # an edit may have broken the header: its name line is enough
        name = next((line.partition(':')[2].strip().strip('"\'') for line in lines[1:end] if line.startswith('name:')), None)
    return name == f'iris-app-{app_id}'


def keep_guide_copy(profile: Path, name: str, files: dict[str, bytes]) -> Path:
    """Save a changed guide in ``<IRIS profile>/guias-cambiadas/<name>/<date>`` and return that folder.

    The same content is saved once, so an operation tried again after a cut adds nothing. The copy
    gets its name only when it is complete.
    """
    root = profile / KEPT_GUIDES / name
    _plain_directory(root, profile)
    if root.exists():
        for saved in sorted(root.iterdir()):
            if saved.is_dir() and not saved.name.startswith('.'):
                try:
                    if read_tree(saved, profile) == files:
                        return saved
                except (OSError, ValueError):
                    continue
    moment = datetime.now().strftime('%Y-%m-%d %H.%M.%S')
    staged = root / f'.{secrets.token_hex(8)}'
    write_tree(staged, files, profile)
    for number in range(1, 100):
        target = root / (moment if number == 1 else f'{moment} ({number})')
        if not target.exists():
            return staged.rename(target)
    raise OSError('No se pudo guardar la copia de la guía.')


def _rename(source: Path, target: Path):
    # Windows refuses while somebody reads a file inside; the engine opens guides for an instant.
    for attempt in range(8):
        try:
            source.rename(target)
            return
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(0.05)


class SkillChange:
    """Journaled rename. DB installation identity decides recovery after a crash.

    ``old`` is what the folder really holds when the change starts, also when that is not what the
    installed version brought: whoever creates the change saves a copy first (``keep_guide_copy``).
    """
    def __init__(self, home: Path, app_id: str, old, new, token: str):
        if not re.fullmatch(r'[a-z][a-z0-9-]{1,31}', app_id) or not re.fullmatch(r'ins_[0-9a-f]{32}', token):
            raise ValueError('Propietario de skill no válido.')
        self.home = validate_profile_home(home)
        self.name = 'iris-app-' + app_id
        self.folder = self.home / 'skills' / self.name
        self.backup = self.home / 'skills' / ('.' + self.name + '-backup-' + token)
        self.staged = self.home / 'skills' / ('.' + self.name + '-new-' + token)
        self.old, self.new = old, new

    def preflight(self):
        if read_tree(self.folder, self.home) != self.old:
            raise ValueError('La guía de esta app cambió en este momento. Se conservó; vuelve a intentarlo.')
        for folder in (self.backup, self.staged):
            if read_tree(folder, self.home) is not None:
                raise ValueError('Hay una operación de skill pendiente de recuperar.')

    def apply(self):
        self.preflight()
        if self.new is not None:
            write_tree(self.staged, self.new, self.home)
        if self.old is not None:
            _rename(self.folder, self.backup)
        if self.new is not None:
            _rename(self.staged, self.folder)

    def _from_this_change(self, files: dict[str, bytes]) -> bool:
        """Every file is one the journal holds, whole or cut short while it was written or deleted."""
        return all(any(source is not None and name in source and source[name].startswith(data)
                       for source in (self.old, self.new)) for name, data in files.items())

    def _clear(self, folder: Path, keep):
        files = read_tree(folder, self.home)
        if files is None:
            return
        if not self._from_this_change(files):
            if keep is None:
                raise ValueError('La skill cambió durante la recuperación; se conservó.')
            keep(files)
        remove_tree(folder, files, self.home)

    def recover(self, committed: bool, keep=None):
        """Finish the change or undo it, from any point where it was cut.

        ``keep`` receives files that belong to neither version (something wrote there meanwhile)
        before they are removed; without it they are a conflict and everything stays.
        """
        target, prepared = (self.new, self.staged) if committed else (self.old, self.backup)
        if read_tree(self.folder, self.home) != target:
            self._clear(self.folder, keep)
            if target is not None:
                if read_tree(prepared, self.home) == target:
                    _rename(prepared, self.folder)
                else:
                    write_tree(self.folder, target, self.home)
        self._clear(self.backup, keep)
        self._clear(self.staged, keep)
