// Estados reales del backend (vía el emulador de Core) para las pruebas de JS.
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const TESTS = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const PY = process.env.PYTHON || 'python3';

/** steps: [[accion, args, caller?] | ['advance', segundos]] → get_state final. */
export function backendState(steps = []) {
  const code = `
import json, sys
sys.path.insert(0, ${JSON.stringify(TESTS)})
from helpers import make_core
core = make_core()
for st in json.loads(sys.argv[1]):
    if st[0] == 'advance':
        core.advance(st[1])
    else:
        core.call(st[0], st[1], caller=(st[2] if len(st) > 2 else 'ui'))
print(json.dumps(core.call('get_state', {})))
`;
  return JSON.parse(execFileSync(PY, ['-B', '-c', code, JSON.stringify(steps)]).toString());
}
