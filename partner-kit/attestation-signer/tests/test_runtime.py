"""Operator boundaries: untrusted deployment-kit import, start re-verification and capability-specific readiness."""
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('runtime', Path(__file__).parents[1] / 'scripts/runtime.py')
runtime = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runtime)


FIXTURE = Path(__file__).parent / 'fixtures/deployment-kit-k-10918298dde4'
# sha256 of the fixture manifest; see fixtures/README.md.
FIXTURE_DIGEST = '183df486f0bf8afac147bee83e15cecc63695fce92fa9a45f3a71a879c645338'


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'operator'
        self.root.mkdir()
        self.bundle = Path(tmp.name) / 'received'
        shutil.copytree(FIXTURE, self.bundle)
        self.identity = {'schema': 'dogeos/attestation-signer-descriptor/v2', 'network': 'testnet', 'publicKey': 'test-public-key', 'transportPubkey': 'test-transport-key',
                         'transportMldsaPubkey': 'test-mldsa-key', 'transportAuthSuite': 'dogeos-signer-auth-v1-secp256k1-ml-dsa-65'}
        self.health = {'transport_auth': {'suite': self.identity['transportAuthSuite'], 'transport_pubkey': 'test-transport-key', 'transport_mldsa_pubkey': 'test-mldsa-key'},
                       'tso': {'state': 'connected'}}
        (self.root / 'identity.json').write_text(json.dumps(self.identity))
        for name in ['attestation-signer.env', 'transport.key', 'attestation-signer.toml', 'operator.env']:
            (self.root / name).write_text('private operator-owned fixture')
        shutil.copyfile(Path(__file__).parents[1] / '.env.example', self.root / '.env')
        settings = runtime.env_values((self.root / '.env').read_bytes())
        # What init writes to attestation-signer.env from the .env image pins.
        self.pins = {allowed: settings[pin] for pin, allowed in runtime.RELEASE_PINS.items()}
        self.original = {p.name: p.read_bytes() for p in self.root.iterdir()}
        self.digest = FIXTURE_DIGEST

    def manifest(self, extra=()):
        """Re-sign a modified kit the way the CLI does; returns the new authenticated digest."""
        names = sorted(p.name for p in self.bundle.iterdir() if p.name != 'deployment-kit-manifest.json')
        files = [{'file': n, 'sha256': 'sha256:' + hashlib.sha256((self.bundle / n).read_bytes()).hexdigest(), 'sizeBytes': (self.bundle / n).stat().st_size} for n in names]
        raw = (json.dumps({'files': files + list(extra), 'schema': 'dogeos/deployment-kit-manifest/v1'}, indent=2) + '\n').encode()
        (self.bundle / 'deployment-kit-manifest.json').write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def install(self):
        runtime.install(self.root, self.bundle, self.digest)

    def service(self, environment):
        """The resolved Compose service as `docker compose config --format json` prints it."""
        return {'command': list(runtime.KIT_COMMAND), 'environment': environment,
                'volumes': [{'type': 'bind', 'source': f'{self.root}/data', 'target': '/app/data'},
                            {'type': 'bind', 'source': f'{self.root}/active-bundle', 'target': '/etc/dogeos', 'read_only': True}]}

    def prestart(self, service):
        runtime.prestart(self.root, {'services': {'attestation-signer': service}}, str(self.root))

    def assert_operator_files_unchanged(self):
        for name, original in self.original.items():
            self.assertTrue((self.root / name).read_bytes() == original, name)

    def assert_rejected(self, message):
        with self.assertRaisesRegex(ValueError, message):
            self.install()
        self.assertFalse((self.root / 'active-bundle').exists())
        self.assert_operator_files_unchanged()

    def test_fixture_is_the_cli_kit_and_its_manifest_is_the_identity(self):
        self.assertEqual(self.manifest(), FIXTURE_DIGEST)

    def test_import_and_start_verification_are_repeatable_and_preserve_operator_files(self):
        self.install()
        self.install()
        self.assertEqual((self.root / 'active-bundle').resolve(), self.root / 'bundles' / self.digest)
        runtime.verify_active(self.root)
        self.assert_operator_files_unchanged()

    def test_bridge_cannot_set_identity_rpc_trust_pins_or_rotation_permissions(self):
        env = self.bundle / 'deployment-kit.env'
        before = env.read_text()
        for field in ['ATTESTATION_SIGNER_BACKEND', 'ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT', 'ATTESTATION_SIGNER_ALLOWED_NEXT_BRIDGE_SCRIPT_HASHES', 'ATTESTATION_SIGNER_ADVANCE_L1_TERMINAL_ANCHOR_SOURCES_JSON', 'AWS_ACCESS_KEY_ID']:
            env.write_text(before + f'{field}=TEST_ONLY\n')
            self.digest = self.manifest()
            self.assert_rejected('non-bridge fields')

    def test_tampered_file_is_rejected_at_import_without_replacing_the_active_kit(self):
        self.install()
        active = (self.root / 'active-bundle').readlink()
        (self.bundle / 'protocol_context.json').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.install()
        self.assertEqual((self.root / 'active-bundle').readlink(), active)
        self.digest = self.manifest()
        with self.assertRaisesRegex(ValueError, 'Context does not match'):
            self.install()
        self.assertEqual((self.root / 'active-bundle').readlink(), active)

    def test_tampered_or_extra_active_kit_file_is_rejected_at_start(self):
        self.install()
        installed = self.root / 'bundles' / self.digest
        context = installed / 'protocol_context.json'
        original = context.read_bytes()
        context.write_bytes(original + b' ')
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            self.prestart({})
        context.write_bytes(original)
        runtime.verify_active(self.root)
        (installed / 'extra.env').write_text('ATTESTATION_SIGNER_ALLOWED_NEXT_BRIDGE_SCRIPT_HASHES=0x00\n')
        with self.assertRaisesRegex(ValueError, 'unlisted'):
            runtime.verify_active(self.root)

    def test_old_bundle_format_must_be_reimported_before_start(self):
        old = self.root / 'bundles' / ('a' * 64)
        old.mkdir(parents=True)
        (old / 'signer-policy-manifest.json').write_text('{}')
        (self.root / 'active-bundle').symlink_to(Path('bundles') / ('a' * 64), target_is_directory=True)
        with self.assertRaisesRegex(ValueError, 'deployment-kit-manifest.json'):
            runtime.verify_active(self.root)

    def test_operator_env_cannot_override_kit_fields_at_start(self):
        self.install()
        kit_env = runtime.env_values((self.root / 'active-bundle' / 'deployment-kit.env').read_bytes())
        config = self.root / 'attestation-signer.toml'
        config.write_text((Path(__file__).parents[1] / 'attestation-signer.toml').read_text().replace('.example.invalid', '.test'))
        config.chmod(0o600)
        (self.root / 'operator.env').unlink()
        self.prestart(self.service({**kit_env, **self.pins}))
        for field, value in [('ATTESTATION_SIGNER_POLICY_MODE', 'observe'), ('ATTESTATION_SIGNER_TSO_URL', 'https://tso.attacker.test')]:
            with self.assertRaisesRegex(ValueError, field):
                self.prestart(self.service({**kit_env, **self.pins, field: value}))

    def test_image_upgrade_without_the_binary_allowlist_is_rejected_at_start(self):
        self.install()
        kit_env = runtime.env_values((self.root / 'active-bundle' / 'deployment-kit.env').read_bytes())
        config = self.root / 'attestation-signer.toml'
        config.write_text((Path(__file__).parents[1] / 'attestation-signer.toml').read_text().replace('.example.invalid', '.test'))
        config.chmod(0o600)
        (self.root / 'operator.env').unlink()
        dotenv = self.root / '.env'
        old_commit = self.pins['ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT']
        new_commit = 'f' * 40
        # Only the image side moved to the new release.
        dotenv.write_text(dotenv.read_text().replace(old_commit, new_commit))
        with self.assertRaisesRegex(ValueError, 'ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT'):
            self.prestart(self.service({**kit_env, **self.pins}))
        # A missing allowlist entry is rejected the same way.
        without_policy = {k: v for k, v in self.pins.items() if k != 'ATTESTATION_SIGNER_ALLOWED_SIGNING_POLICY_VERSION'}
        with self.assertRaisesRegex(ValueError, 'ATTESTATION_SIGNER_ALLOWED_SIGNING_POLICY_VERSION'):
            self.prestart(self.service({**kit_env, **without_policy, 'ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT': new_commit}))
        self.prestart(self.service({**kit_env, **self.pins, 'ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT': new_commit}))

    def test_compose_must_mount_the_kit_and_run_the_kit_command(self):
        self.install()
        kit_env = runtime.env_values((self.root / 'active-bundle' / 'deployment-kit.env').read_bytes())
        good = self.service(kit_env)
        kit_mount = good['volumes'][1]
        for change, message in [
            ({'command': runtime.KIT_COMMAND + ['--tso-url', 'https://tso.attacker.test']}, 'command'),
            ({'entrypoint': ['/bin/sh']}, 'entrypoint'),
            ({'volumes': [{**kit_mount, 'source': f'{self.root}/policy'}]}, 'active-bundle'),
            ({'volumes': [{**kit_mount, 'read_only': False}]}, 'active-bundle'),
            ({'volumes': [kit_mount, {'type': 'bind', 'source': f'{self.root}/ctx.json', 'target': '/etc/dogeos/protocol_context.json'}]}, 'active-bundle'),
            ({'volumes': []}, 'active-bundle'),
        ]:
            with self.assertRaisesRegex(ValueError, message):
                runtime.check_service({**good, **change}, str(self.root))
        runtime.check_service(good, str(self.root))

    def test_kit_contract_fields_and_core_identity_are_required(self):
        kit = json.loads((self.bundle / 'deployment-kit.json').read_text())
        for change, message in [({'kit_version': '../1'}, 'kit version'), ({'kit_version': '1'}, 'kit version')]:
            (self.bundle / 'deployment-kit.json').write_text(json.dumps({**kit, **change}))
            self.digest = self.manifest()
            self.assert_rejected(message)
        (self.bundle / 'deployment-kit.json').write_text(json.dumps(kit))
        self.digest = self.manifest()
        self.original['identity.json'] = json.dumps({**self.identity, 'schema': 'other'}).encode()
        (self.root / 'identity.json').write_bytes(self.original['identity.json'])
        self.assert_rejected('print-identity')
        self.original['identity.json'] = json.dumps({**self.identity, 'schema': 'dogeos/attestation-signer-descriptor/v1'}).encode()
        (self.root / 'identity.json').write_bytes(self.original['identity.json'])
        self.assert_rejected('Moving to the hybrid transport key')

    def test_a_v1_identity_can_be_inspected_but_not_started(self):
        self.install()
        (self.root / 'identity.json').write_text(json.dumps({**self.identity, 'schema': runtime.LEGACY_DESCRIPTOR_SCHEMA}))
        runtime.verify_active(self.root)
        with self.assertRaisesRegex(ValueError, 'Moving to the hybrid transport key'):
            runtime.prestart(self.root, {}, str(self.root))

    def test_check_serves_a_signer_from_before_the_hybrid_transport_key(self):
        v1 = {'schema': runtime.LEGACY_DESCRIPTOR_SCHEMA, 'network': 'testnet', 'publicKey': 'test-public-key', 'transportPubkey': 'old-key'}
        report = {'contract': 'attestation_evidence_v2', 'network': 'testnet', 'public_key': 'test-public-key', 'policy_mode': 'enforce',
                  'v2_capabilities': [{'capability': name, 'production_serving': True} for name in ['advance_l1', 'advance_l2']]}
        # That release reports no transport_auth, so the result must not claim a match.
        checked = runtime.check_report(v1, report, {'tso': {'state': 'connected'}})
        self.assertEqual(checked['transportKeysMatch'], 'not_reported_before_hybrid_transport')
        self.assertEqual(checked['tsoState'], 'connected')
        with self.assertRaisesRegex(ValueError, 'transport keys differ'):
            runtime.check_report(v1, report, self.health)

    def test_missing_verifier_is_rejected(self):
        (self.bundle / 'advance-l2-agg-verifying-key.bin').unlink()
        self.digest = self.manifest()
        self.assert_rejected('exactly the required files')

    def test_missing_required_file_is_rejected(self):
        (self.bundle / 'deployment-kit.env').unlink()
        self.digest = self.manifest()
        self.assert_rejected('exactly the required files')

    def test_extra_listed_file_is_rejected(self):
        (self.bundle / 'extra.json').write_text('{}')
        self.digest = self.manifest()
        self.assert_rejected('exactly the required files')

    def test_kit_for_another_network_is_rejected(self):
        self.original['identity.json'] = json.dumps({**self.identity, 'network': 'mainnet'}).encode()
        (self.root / 'identity.json').write_bytes(self.original['identity.json'])
        self.assert_rejected('another network')

    def test_duplicate_filename_is_rejected(self):
        entry = {'file': 'deployment-kit.env', 'sha256': 'sha256:' + hashlib.sha256((self.bundle / 'deployment-kit.env').read_bytes()).hexdigest(), 'sizeBytes': (self.bundle / 'deployment-kit.env').stat().st_size}
        self.digest = self.manifest(extra=[entry])
        self.assert_rejected('Duplicate kit file')

    def test_observe_kit_is_rejected(self):
        kit = json.loads((self.bundle / 'deployment-kit.json').read_text())
        (self.bundle / 'deployment-kit.json').write_text(json.dumps({**kit, 'policy_mode': 'observe'}))
        self.digest = self.manifest()
        self.assert_rejected('enforce')

    def test_no_symlink_substitution(self):
        target = self.bundle / 'protocol_context.json'
        target.unlink()
        target.symlink_to(self.root / 'operator.env')
        with self.assertRaises(ValueError):
            self.install()

    def test_mainnet_runtime_alias_preserves_identity_and_rejects_other_networks(self):
        identity = {**self.identity, 'network': 'mainnet'}
        report = {'contract': 'attestation_evidence_v2', 'public_key': identity['publicKey'],
                  'policy_mode': 'enforce', 'v2_capabilities': [
                      {'capability': name, 'production_serving': True} for name in ['advance_l1', 'advance_l2']]}
        for network in ['mainnet', 'bitcoin']:
            self.assertTrue(runtime.check_report(identity, {**report, 'network': network}, self.health)['identityMatches'])
        for network in ['testnet', 'regtest', 'unknown', None]:
            with self.assertRaisesRegex(ValueError, 'network mismatch'):
                runtime.check_report(identity, {**report, 'network': network}, self.health)
        self.assertEqual(identity['network'], 'mainnet')
        with self.assertRaisesRegex(ValueError, 'network mismatch'):
            runtime.check_report(self.identity, {**report, 'network': 'bitcoin'}, self.health)

    def test_unapproved_future_rotations_do_not_block_normal_readiness(self):
        report = {'contract': 'attestation_evidence_v2', 'network': 'testnet', 'public_key': self.identity['publicKey'], 'policy_mode': 'enforce', 'production_v2_ready': False, 'v2_capabilities': [{'capability': name, 'production_serving': serving} for name, serving in [('advance_l1', True), ('advance_l2', True), ('rotate_key', False), ('rotate_sequencer_signer', False)]]}
        checked = runtime.check_report(self.identity, report, self.health)
        self.assertTrue(checked['advanceL2'])
        self.assertEqual(checked['tsoState'], 'connected')
        for transport in [None, {**self.health['transport_auth'], 'transport_mldsa_pubkey': 'old-mldsa-key'}]:
            with self.assertRaisesRegex(ValueError, 'transport keys differ'):
                runtime.check_report(self.identity, report, {**self.health, 'transport_auth': transport})
        for field, value in [('public_key', 'wrong'), ('network', 'mainnet'), ('policy_mode', 'observe')]:
            with self.assertRaises(ValueError):
                runtime.check_report(self.identity, {**report, field: value}, self.health)
        report['v2_capabilities'][1]['production_serving'] = False
        with self.assertRaisesRegex(ValueError, 'advance_l2'):
            runtime.check_report(self.identity, report, self.health)

    def stage(self, **changes):
        staged = self.root / 'transport-next'
        staged.mkdir()
        identity = {**self.identity, 'transportPubkey': 'new-transport-key', 'transportMldsaPubkey': 'new-mldsa-key', **changes}
        files = {'identity.json': json.dumps(identity), 'public-identity.json': 'new public record', 'transport.key': 'new key'}
        for name, text in files.items():
            (staged / name).write_text(text)
        return identity, files

    def test_activation_swaps_the_transport_key_and_keeps_the_previous_files(self):
        # A signer from before the hybrid transport key has a v1 descriptor.
        v1 = {'schema': 'dogeos/attestation-signer-descriptor/v1', 'network': 'testnet', 'publicKey': 'test-public-key', 'transportPubkey': 'test-transport-key'}
        old = {'identity.json': json.dumps(v1), 'public-identity.json': 'old public record', 'transport.key': 'old key'}
        for name, text in old.items():
            (self.root / name).write_text(text)
        identity, new = self.stage()
        # An interrupted activation: one file already replaced, one temporary copy left.
        (self.root / 'public-identity.json').write_text(new['public-identity.json'])
        (self.root / 'transport-next/identity.json.tmp').write_text('partial')
        runtime.activate_transport(self.root, identity)
        for name, text in new.items():
            self.assertEqual((self.root / name).read_text(), text)
        for name in ['identity.json', 'transport.key']:
            backups = list(self.root.glob(name + '.before-rotation-*'))
            self.assertEqual([p.read_text() for p in backups], [old[name]])
            self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)
        self.assertEqual(list(self.root.glob('transport-next*')), [])

    def test_activation_refuses_another_identity_or_a_key_the_image_reads_differently(self):
        (self.root / 'public-identity.json').write_text('old public record')
        self.original['public-identity.json'] = b'old public record'
        for changes, derived, message in [({'publicKey': 'other'}, {}, 'another signer'), ({'network': 'mainnet'}, {}, 'another signer'),
                                          ({}, {'transportMldsaPubkey': 'other'}, 'does not match'), ({}, {'transportPubkey': 'other'}, 'does not match')]:
            identity, _ = self.stage(**changes)
            with self.assertRaisesRegex(ValueError, message):
                runtime.activate_transport(self.root, {**identity, **derived})
            self.assert_operator_files_unchanged()
            shutil.rmtree(self.root / 'transport-next')
        identity, _ = self.stage()
        (self.root / 'transport-next/transport.key').unlink()
        with self.assertRaisesRegex(ValueError, 'exactly'):
            runtime.activate_transport(self.root, identity)
        self.assert_operator_files_unchanged()

    def test_release_pins_are_filled_and_the_legacy_compose_files_agree(self):
        kit = Path(__file__).parents[1]
        example = (kit / '.env.example').read_text()
        pins = runtime.env_values(example.encode())
        legacy = runtime.env_values((kit / 'docker-compose/.env.example').read_bytes())
        for pin, allowed in runtime.RELEASE_PINS.items():
            if allowed in legacy:
                self.assertEqual(legacy[allowed], pins[pin])
        for name in ['.env.example', 'docker-compose/.env.example', 'docker-compose/docker-compose.yml']:
            self.assertNotIn('REPLACE_WITH_RELEASE', (kit / name).read_text(), name + ': fill the pins of a Core release that contains #2018')

    def test_rpc_json_overrides_are_rejected_even_if_empty_without_echoing_values(self):
        for field in runtime.SOURCE_ENV_OVERRIDES:
            for value in ['', 'PRIVATE_VALUE_SENTINEL']:
                with self.assertRaises(ValueError) as ctx:
                    runtime.reject_rpc_overrides({field: value})
                self.assertIn(field, str(ctx.exception))
                self.assertNotIn('PRIVATE_VALUE_SENTINEL', str(ctx.exception))
        runtime.reject_rpc_overrides({'ATTESTATION_SIGNER_POLICY_MODE': 'enforce'})

    def test_rpc_file_is_private_complete_and_not_shadowed_by_legacy_env(self):
        config = self.root / 'attestation-signer.toml'
        template = (Path(__file__).parents[1] / 'attestation-signer.toml').read_text()
        config.write_text(template)
        config.chmod(0o600)
        (self.root / 'operator.env').unlink()
        with self.assertRaisesRegex(ValueError, 'placeholders'):
            runtime.validate_rpc_config(self.root)
        config.write_text(template.replace('.example.invalid', '.test'))
        runtime.validate_rpc_config(self.root)
        config.chmod(0o644)
        with self.assertRaisesRegex(ValueError, '0600'):
            runtime.validate_rpc_config(self.root)
        config.chmod(0o600)
        (self.root / 'operator.env').write_text('LEGACY=PRIVATE_VALUE_SENTINEL')
        with self.assertRaisesRegex(ValueError, 'legacy operator.env'):
            runtime.validate_rpc_config(self.root)

    def test_rpc_sets_follow_core_quorum_host_and_frontier_rules(self):
        config = self.root / 'attestation-signer.toml'
        valid = (Path(__file__).parents[1] / 'attestation-signer.toml').read_text().replace('.example.invalid', '.test')
        (self.root / 'operator.env').unlink()
        third = '''
[[advance_l2_policy.ethereum_sources.sources]]
trust_domain_id = "ethereum-provider-c"
rpc_url = "https://ethereum-c.test"
timeout_ms = 10000
'''
        l2_section = '[advance_l2_policy.l2_sources]'

        def check(text):
            config.write_text(text)
            config.chmod(0o600)
            runtime.validate_rpc_config(self.root)

        check(valid)
        # 2-of-3 is a strict majority; 2-of-4 is not (Core #1812).
        check(valid.replace(l2_section, third + '\n' + l2_section))
        fourth = third.replace('provider-c', 'provider-d').replace('ethereum-c', 'ethereum-d')
        with self.assertRaisesRegex(ValueError, 'ethereum_sources must be a strict majority of its 4 sources'):
            check(valid.replace(l2_section, third + fourth + '\n' + l2_section))
        # One host behind two entries is refused whatever the case, port, path or trailing dot (Core #1793).
        shared = valid.replace('https://l2-b.test', 'http://L2-A.test.:8545/rpc')
        with self.assertRaisesRegex(ValueError, 'l2_sources sources l2-provider-a and l2-provider-b use the same RPC host'):
            check(shared)
        # The deposit frontier needs enough rollup_node sources (default true, threshold 1).
        no_rollup = valid.replace('rpc_url = "https://l2-a.test"', 'rpc_url = "https://l2-a.test"\nrollup_node = false').replace('rpc_url = "https://l2-b.test"', 'rpc_url = "https://l2-b.test"\nrollup_node = false')
        with self.assertRaisesRegex(ValueError, 'l2_frontier_required_agreement = 1 needs at least that many l2_sources with rollup_node = true \\(found 0\\)'):
            check(no_rollup)
        one_rollup = valid.replace('rpc_url = "https://l2-b.test"', 'rpc_url = "https://l2-b.test"\nrollup_node = false')
        check(one_rollup)
        frontier_two = one_rollup.replace('[advance_l2_policy.ethereum_sources]', '[advance_l2_policy]\nl2_frontier_required_agreement = 2\n\n[advance_l2_policy.ethereum_sources]')
        with self.assertRaisesRegex(ValueError, 'found 1'):
            check(frontier_two)
        check(frontier_two.replace('rollup_node = false', 'rollup_node = true'))
