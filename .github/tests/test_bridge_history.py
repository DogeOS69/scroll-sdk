import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CHART = ROOT / 'charts/dogeos-bridge-history'


def render(*args):
    return subprocess.run(['helm', 'template', 'dogeos-bridge-history', str(CHART), *args], capture_output=True, text=True)


class BridgeHistoryTests(unittest.TestCase):
    def test_the_operator_must_choose_the_opening_kind(self):
        example = ('--values', str(ROOT / 'examples/values/dogeos-bridge-history-production.yaml'))
        for values in [(), example, ('--set', 'config.opening_kind=other')]:
            refused = render(*values)
            self.assertNotEqual(refused.returncode, 0)
            self.assertIn('config.opening_kind is required', refused.stderr)
        for kind in ['fresh_genesis', 'upgrade_genesis']:
            rendered = render(*example, '--set', f'config.opening_kind={kind}')
            self.assertEqual(rendered.returncode, 0, rendered.stderr)
            self.assertIn(f'opening_kind = "{kind}"', rendered.stdout)


if __name__ == '__main__':
    unittest.main()
