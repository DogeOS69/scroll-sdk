"""Offline render checks for the manager Deployment arguments."""
import pathlib
import subprocess
import unittest

import yaml

CHART = pathlib.Path(__file__).resolve().parents[1]


def render(*sets):
    args = ['helm', 'template', 'capacity-manager', str(CHART), '-f', str(CHART / 'ci/render-values.yaml')]
    for value in sets:
        args.extend(['--set', value])
    return subprocess.run(args, capture_output=True, text=True)


def manager_args(result):
    deployment = next(d for d in yaml.safe_load_all(result.stdout) if d and d['kind'] == 'Deployment')
    return deployment['spec']['template']['spec']['containers'][0]['args']


class ProverGatewayTests(unittest.TestCase):
    def test_gateway_flag_is_absent_by_default(self):
        result = render()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('--prover-gateway-base-url', manager_args(result))

    def test_gateway_url_is_passed_when_set(self):
        result = render('manager.proverGatewayBaseUrl=http://proof-coordinator:7788')
        self.assertEqual(result.returncode, 0, result.stderr)
        args = manager_args(result)
        self.assertEqual(args[args.index('--prover-gateway-base-url') + 1], 'http://proof-coordinator:7788')
        self.assertIn('--worker-credential-master-file', args)

    def test_gateway_requires_the_worker_credential_master(self):
        result = render('manager.proverGatewayBaseUrl=http://proof-coordinator:7788',
                        'workerCredentialMaster=null', 'manager.workerTokenSecret=legacy-token')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('manager.proverGatewayBaseUrl requires workerCredentialMaster', result.stderr)


if __name__ == '__main__':
    unittest.main()
