import base64
import gzip
import hashlib
import json
from pathlib import Path
import re
import unittest

class WorkerPackagingTests(unittest.TestCase):
    def test_worker_fits_the_official_limit_without_changing_upstream_bytes(self):
        ui = Path(__file__).resolve().parents[1] / 'ui'
        loader = (ui / 'pdf.worker.min.js').read_bytes()
        self.assertLessEqual(len(loader), 512 * 1024)
        encoded = re.search(rb'const source = "([A-Za-z0-9+/=]+)";', loader).group(1)
        original = gzip.decompress(base64.b64decode(encoded))
        provenance = json.loads((ui / 'worker-provenance.json').read_text('utf-8'))
        self.assertEqual(len(original), provenance['uncompressedBytes'])
        self.assertEqual(hashlib.sha256(original).hexdigest(), provenance['uncompressedSha256'])
        self.assertIn(b'WorkerMessageHandler', original)
        self.assertFalse(provenance['upstreamCodeModified'])
        self.assertNotIn(b'eval(', loader)
