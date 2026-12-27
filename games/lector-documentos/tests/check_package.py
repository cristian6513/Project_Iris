"""Revisión estructural del paquete según la guía SDK 2 (no es la herramienta oficial).

La validación oficial es `scripts/app_package_tool.py check` del repositorio de
Iris (usa el lector real de la Store). Este script solo repite las reglas
publicadas en la guía para detectar errores antes de llegar ahí.

Uso: python3 tests/check_package.py [carpeta-o-zip]   (por defecto, esta app)
"""
import ast
import io
import json
import pathlib
import re
import sys
import zipfile

KIB, MIB = 1024, 1024 * 1024
TYPES = {'string', 'integer', 'number', 'boolean', 'object', 'array'}
EFFECTS = {'read', 'local', 'external'}
FORBIDDEN_BACKEND = {'requirements.txt', 'setup.py', 'pyproject.toml'}
# Ampliación del 28 de octubre (fuente posterior a QA17): quién puede llamar.
AUDIENCES = {'all', 'ui', 'iris'}
OP_KEYS = {'action', 'label', 'effect', 'arguments', 'audience'}


# Acciones y argumentos (core/app_extension_contract.py, según la revisión de Codex).
NAME_PATTERN = r'[a-z][a-z0-9_]{0,47}'

def read_package(target):
    """Devuelve {ruta relativa: bytes} sin la carpeta superior del ZIP."""
    target = pathlib.Path(target)
    files = {}
    if target.is_dir():
        for path in sorted(target.rglob('*')):
            if path.is_file():
                files[path.relative_to(target).as_posix()] = path.read_bytes()
        return files
    with zipfile.ZipFile(target) as archive:
        names = [n for n in archive.namelist() if not n.endswith('/')]
        tops = {n.split('/', 1)[0] for n in names}
        prefix = ''
        if len(tops) == 1 and all('/' in n for n in names):
            prefix = tops.pop() + '/'
        for name in names:
            files[name[len(prefix):]] = archive.read(name)
    return files


def parse_skill_header(text):
    if '\r' in text:
        # Un checkout de Windows con core.autocrlf convierte los saltos; IRIS lee
        # el archivo tal cual, así que el paquete debe llevar LF.
        return None, 'la skill tiene saltos de línea CRLF (Windows): guárdala con LF'
    if not text.startswith('---\n'):
        return None, 'la skill debe empezar con un encabezado ---'
    end = text.find('\n---\n', 4)
    if end < 0:
        return None, 'el encabezado de la skill no se cierra con ---'
    fields = {}
    for line in text[4:end].split('\n'):
        match = re.fullmatch(r'([a-z]+): (.+)', line)
        if not match:
            return None, 'línea de encabezado no válida: %r' % line
        key, value = match.groups()
        if key in fields:
            return None, 'clave repetida en el encabezado: %s' % key
        if value.startswith('"'):
            try:
                value = json.loads(value)
            except ValueError:
                return None, 'comillas JSON no válidas en %s' % key
        elif ': ' in value or ' #' in value or re.fullmatch(r'(true|false|null|yes|no|~|[-+]?[\d.]+|\d{4}-\d\d-\d\d.*|[\[{].*)', value, re.I):
            return None, '%s necesita comillas JSON' % key
        fields[key] = value
    if not text[end + 5:].strip():
        return None, 'la skill no tiene instrucciones después del encabezado'
    return fields, None


def strip_js(source):
    """Quita comentarios y el contenido de cadenas para buscar exportaciones reales."""
    out, i, n = [], 0, len(source)
    while i < n:
        c = source[i]
        if source.startswith('//', i):
            j = source.find('\n', i)
            i = n if j < 0 else j
        elif source.startswith('/*', i):
            j = source.find('*/', i + 2)
            i = n if j < 0 else j + 2
            out.append(' ')
        elif c in '\'"`':
            j = i + 1
            while j < n and source[j] != c:
                j += 2 if source[j] == '\\' else 1
            out.append(c + c)
            i = j + 1
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def js_named_exports(source):
    """Nombres exportados con nombre (export function/const/class y export { ... })."""
    code = strip_js(source)
    names = set(re.findall(r'\bexport\s+(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)', code))
    names |= set(re.findall(r'\bexport\s+(?:const|let|var|class)\s+([A-Za-z_$][\w$]*)', code))
    for block in re.findall(r'\bexport\s*\{([^}]*)\}', code):
        for part in block.split(','):
            bits = part.split()
            if not bits:
                continue
            name = bits[-1] if len(bits) == 3 and bits[1] == 'as' else bits[0]
            names.add(name)
    names.discard('default')
    has_default = bool(re.search(r'\bexport\s+default\b|\bas\s+default\b', code))
    return names, has_default


def check_export(files, path, name, err):
    """IRIS carga ui/<entry> e importa una función con nombre: { createApp } o { createWidget }."""
    data = files.get(path)
    if data is None:
        return
    names, has_default = js_named_exports(data.decode('utf-8', 'replace'))
    if name not in names:
        extra = ' (solo tiene export default, que IRIS no usa)' if has_default else ''
        err('%s: falta el módulo o no exporta %s()%s' % (path, name, extra))


def check_audience(ops, err):
    """`audience` es opcional (por defecto `all`) y solo admite all, ui o iris."""
    for op in ops:
        if not isinstance(op, dict):
            continue
        action = op.get('action')
        extra = set(op) - OP_KEYS
        if extra:
            err('%s: claves no documentadas en la operación: %s' % (action, ', '.join(sorted(extra))))
        if 'audience' in op and not (isinstance(op['audience'], str) and op['audience'] in AUDIENCES):
            err('%s: audience debe ser all, ui o iris (no %r)' % (action, op['audience']))


# Reglas de la ficha que aplica el validador oficial de IRIS (rechazo real de
# Huerto de Iris 0.1.0, 29-10-2026): descripción de hasta 80 caracteres y un
# acento de la paleta del sistema.
MAX_DESCRIPTION = 80
ACCENTS = {'cyan', 'magenta', 'amber'}


def check_manifest_fields(manifest, err):
    desc = manifest.get('description')
    if 'description' in manifest and not isinstance(desc, str):
        err('description debe ser texto')
    elif isinstance(desc, str) and len(desc) > MAX_DESCRIPTION:
        err('description tiene %d caracteres (máximo %d)' % (len(desc), MAX_DESCRIPTION))
    if 'accent' in manifest and manifest['accent'] not in ACCENTS:
        err('accent %r no válido: usa cyan, magenta o amber' % (manifest['accent'],))


def check(target):
    errors = []
    err = errors.append
    files = read_package(target)
    if '__MACOSX' in ''.join(files) or any('__pycache__' in n or n.endswith('.pyc') for n in files):
        err('el paquete incluye cachés (__pycache__, .pyc o __MACOSX)')
    if len(files) > 400:
        err('más de 400 archivos (%d)' % len(files))
    if sum(map(len, files.values())) > 6 * MIB:
        err('el paquete supera 6 MiB')
    try:
        manifest = json.loads(files['app.json'].decode('utf-8'))
    except (KeyError, ValueError) as error:
        return ['app.json falta o no es JSON: %s' % error], files
    check_manifest_fields(manifest, err)
    app_id = manifest.get('id', '')
    if manifest.get('schema') != 'iris.app-manifest/v1':
        err('schema de la ficha distinto de iris.app-manifest/v1')
    if manifest.get('sdkVersion') != 2:
        err('sdkVersion debe ser 2')
    if 'services' in manifest:
        err('la ficha no debe usar services')
    if not re.fullmatch(r'[a-z0-9-]+', app_id or ''):
        err('id de la app no válido')
    ui = manifest.get('ui', {})
    for key in ('entry', 'style'):
        if ui.get(key) and 'ui/' + ui[key] not in files:
            err('falta ui/%s' % ui[key])
    # Contrato del host (face/js/os_app_host.js y os_widgets.js, según la revisión de Codex).
    check_export(files, 'ui/' + (ui.get('entry') or 'main.js'), 'createApp', err)
    for widget in manifest.get('widgets', []):
        check_export(files, 'ui/' + (widget.get('entry') or 'widget.js'), 'createWidget', err)
    for widget in manifest.get('widgets', []):
        if not str(widget.get('id', '')).startswith(app_id + '.'):
            err('el id del widget debe empezar por %s.' % app_id)
        for key in ('entry', 'style'):
            if widget.get(key) and 'ui/' + widget[key] not in files:
                err('falta ui/%s del widget' % widget[key])

    ext = manifest.get('extension')
    if not isinstance(ext, dict):
        return errors + ['falta el bloque extension'], files
    if ext.get('schema') != 'iris.app-extension/v1':
        err('extension.schema debe ser iris.app-extension/v1')
    python = ext.get('python')
    if python is not None:
        if not isinstance(python, str) or '/' in python or '\\' in python or not python.endswith('.py'):
            err('extension.python debe nombrar un .py de backend/ sin rutas')
        elif 'backend/' + python not in files:
            err('falta backend/%s' % python)
    ops = ext.get('operations', [])
    if not isinstance(ops, list) or len(ops) > 16:
        err('hasta 16 operaciones')
        ops = []
    check_audience(ops, err)
    seen = set()
    for op in ops:
        action = op.get('action')
        if not isinstance(action, str) or not re.fullmatch(NAME_PATTERN, action):
            err('acción no válida: %r' % action)
        if action in seen:
            err('acción repetida: %s' % action)
        seen.add(action)
        if not isinstance(op.get('label'), str) or not op['label'].strip():
            err('%s: falta label' % action)
        if op.get('effect') not in EFFECTS:
            err('%s: effect debe ser read, local o external' % action)
        args = op.get('arguments')
        if not isinstance(args, dict) or len(args) > 16:
            err('%s: arguments debe ser un objeto con hasta 16 claves' % action)
            continue
        for name, kind in args.items():
            if not isinstance(name, str) or not re.fullmatch(NAME_PATTERN, name):
                err('%s: nombre de argumento no válido %r (usa [a-z][a-z0-9_]{0,47})' % (action, name))
            if kind not in TYPES:
                err('%s.%s: tipo no admitido %r' % (action, name, kind))

    # Backend: nombres, tipos de archivo, tamaños e importaciones.
    py_total = 0
    own = {pathlib.PurePosixPath(n).parts[1].removesuffix('.py') for n in files if n.startswith('backend/')}
    for name, data in files.items():
        if name.startswith('backend/') or name.startswith('skill/'):
            py_total += len(data)
            if len(data) > 256 * KIB:
                err('%s supera 256 KiB' % name)
        if name.startswith('backend/'):
            rel = name[len('backend/'):]
            if rel.count('/') > 2:
                err('%s: más de dos niveles de carpetas' % name)
            if rel != rel.lower():
                err('%s: los nombres de backend/ van en minúsculas' % name)
            if pathlib.PurePosixPath(rel).name in FORBIDDEN_BACKEND:
                err('%s: no se admiten dependencias ni instaladores' % name)
            if pathlib.PurePosixPath(rel).suffix not in ('.py', '.json', '.txt'):
                err('%s: backend/ solo admite .py, .json y .txt' % name)
            if rel.endswith('.py'):
                err_imports(name, data, err, own)
        if name.startswith('skill/') and not name.endswith('.md'):
            err('%s: la skill solo admite referencias .md' % name)
    if py_total > MIB:
        err('Python y skill superan 1 MiB')
    ui_total = sum(len(d) for n, d in files.items() if n.startswith('ui/'))
    if ui_total > 2 * MIB:
        err('la interfaz supera 2 MiB')

    if ext.get('skill') is True:
        text = files.get('skill/SKILL.md')
        if text is None:
            err('skill: true pero falta skill/SKILL.md')
        else:
            fields, problem = parse_skill_header(text.decode('utf-8'))
            if problem:
                err('skill: ' + problem)
            else:
                if set(fields) - {'name', 'description', 'license'}:
                    err('skill: el encabezado solo admite name, description y license')
                if fields.get('name') != 'iris-app-%s' % app_id:
                    err('skill: name debe ser iris-app-%s' % app_id)
                if not fields.get('description'):
                    err('skill: falta description')
                # Las operaciones solo de ventana (audience: ui) no están en el catálogo de Iris:
                # la skill no debe pedírselas (comprobación local, no del validador oficial).
                body = text.decode('utf-8')
                for op in ops:
                    if isinstance(op, dict) and op.get('audience') == 'ui' and ('`%s`' % op.get('action')) in body:
                        err('skill: menciona `%s`, que es audience: ui (Iris no puede llamarla)' % op.get('action'))
    elif any(n.startswith('skill/') for n in files):
        err('hay carpeta skill/ pero extension.skill no es true')
    return errors, files


STDLIB = set(getattr(sys, 'stdlib_module_names', ()))


def err_imports(name, data, err, own=()):
    try:
        tree = ast.parse(data.decode('utf-8'), filename=name)
    except (SyntaxError, UnicodeDecodeError) as error:
        err('%s: no se puede analizar (%s)' % (name, type(error).__name__))
        return
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            modules = [node.module or '']
        for module in modules:
            top = module.split('.')[0]
            if top == 'core' or (STDLIB and top not in STDLIB and top not in own):
                err('%s: importa %s (solo biblioteca estándar y módulos propios)' % (name, module))


def check_backend_matches(files):
    """Las acciones del backend coinciden con las declaradas (mismos argumentos)."""
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    from core_emulator import load_backend  # noqa: E402
    manifest = json.loads(files['app.json'])
    backend = load_backend()
    declared = {op['action']: set(op['arguments']) for op in manifest['extension']['operations']}
    actual = {name: set(spec) for name, (spec, _fn, _writes) in backend.ACTIONS.items()}
    problems = []
    for action in sorted(set(declared) | set(actual)):
        if declared.get(action) != actual.get(action):
            problems.append('%s: app.json y backend declaran acciones o argumentos distintos' % action)
    for op in manifest['extension']['operations']:
        spec = backend.ACTIONS.get(op['action'], ({}, None, None))[0]
        for arg, kind in op['arguments'].items():
            if spec.get(arg) != kind:
                problems.append('%s.%s: app.json dice %s y el backend %s' % (op['action'], arg, kind, spec.get(arg)))
        writes = backend.ACTIONS.get(op['action'], (None, None, None))[2]
        if (op['effect'] == 'read') == bool(writes):
            problems.append('%s: effect %s no coincide con lo que hace el backend' % (op['action'], op['effect']))
    return problems


def warnings(files):
    """Riesgos que no son errores seguros del validador (se imprimen como AVISO)."""
    out = []
    for name, data in sorted(files.items()):
        # La guía dice «un archivo de componente ocupa como máximo 256 KiB» junto a
        # Python y la skill; no está claro si alcanza a ui/. Aquí ningún archivo se acerca.
        if name.startswith('ui/') and len(data) > 256 * KIB:
            out.append('%s ocupa %d KiB (> 256 KiB): verificar que IRIS no aplica a ui/ el límite '
                       'por archivo de componente' % (name, len(data) // KIB))
        if name.startswith('skill/') and b'\r\n' in data:
            out.append('%s tiene saltos CRLF; la skill debe ir en LF' % name)
    return out


def main(argv):
    target = argv[1] if len(argv) > 1 else pathlib.Path(__file__).resolve().parents[1]
    errors, files = check(target)
    if not errors and pathlib.Path(target).is_dir():
        errors += check_backend_matches(files)
    for line in warnings(files):
        print('AVISO', line)
    for line in errors:
        print('ERROR', line)
    print('%s: %d archivos, %d errores' % (target, len(files), len(errors)))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
