// Run through init-keys.sh. No npm packages; secp256k1 is implemented by the
// container's OpenSSL-backed node:crypto, not by this script. The transport key
// and its public identity come from the signer image (transport-identity.sh):
// only the signer implements ML-DSA-65.
import {createECDH, createHash, createPublicKey, ECDH, timingSafeEqual} from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import {parseArgs} from 'node:util'

const alphabet = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
const versions = {mainnet: 0x9e, testnet: 0xf1, regtest: 0xef}
const files = ['attestation-signer.env', 'transport.key', 'public-identity.json']
const descriptorSchema = 'dogeos/attestation-signer-descriptor/v2'
const transportSuite = 'dogeos-signer-auth-v1-secp256k1-ml-dsa-65'
const sha256 = value => createHash('sha256').update(value).digest()
const checksum = value => sha256(sha256(value)).subarray(0, 4)
const requireValid = condition => { if (!condition) throw new Error('Invalid identity material') }

function encodeWif(secret, network) {
  const payload = Buffer.concat([Buffer.from([versions[network]]), secret, Buffer.from([1])])
  let number = BigInt(`0x${Buffer.concat([payload, checksum(payload)]).toString('hex')}`)
  let result = ''
  while (number > 0n) {
    result = alphabet[Number(number % 58n)] + result
    number /= 58n
  }
  return result // These network prefixes are nonzero; no leading-zero padding.
}

function decodeWif(wif, network) {
  requireValid(typeof wif === 'string' && wif.length === 52)
  let number = 0n
  for (const char of wif) {
    const digit = alphabet.indexOf(char)
    requireValid(digit >= 0)
    number = number * 58n + BigInt(digit)
  }
  let hex = number.toString(16)
  if (hex.length % 2) hex = `0${hex}`
  const bytes = Buffer.from(hex, 'hex')
  requireValid(bytes.length === 38 && bytes[0] === versions[network] && bytes[33] === 1)
  requireValid(timingSafeEqual(bytes.subarray(34), checksum(bytes.subarray(0, 34))))
  return bytes.subarray(1, 33)
}

function publicKey(secret) {
  const key = createECDH('secp256k1')
  key.setPrivateKey(secret)
  return key.getPublicKey('hex', 'compressed')
}

function newKey() {
  const key = createECDH('secp256k1')
  key.generateKeys()
  return Buffer.from(key.getPrivateKey('hex').padStart(64, '0'), 'hex')
}

function readRegularFile(filename, secret = false) {
  const fd = fs.openSync(filename, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW)
  try {
    const stat = fs.fstatSync(fd)
    requireValid(stat.isFile() && stat.size < 65536)
    if (secret) requireValid((stat.mode & 0o777) === 0o600 && stat.nlink === 1)
    return fs.readFileSync(fd, 'utf8')
  } finally { fs.closeSync(fd) }
}

/** The public transport fields of the signer's --print-identity line. */
function parseTransport(raw, network) {
  const line = JSON.parse(raw)
  requireValid(line.schema === descriptorSchema && line.network === network && line.transportAuthSuite === transportSuite)
  requireValid(/^0[23][0-9a-f]{64}$/.test(line.transportPubkey) && /^[0-9a-f]{3904}$/.test(line.transportMldsaPubkey))
  return {transportPubkey: line.transportPubkey, transportMldsaPubkey: line.transportMldsaPubkey, transportAuthSuite: transportSuite}
}

/** The signer reported `transport` for this key file; confirm the part Node can derive. */
function checkTransportKey(filename, transport) {
  const key = JSON.parse(readRegularFile(filename, true))
  requireValid(key.schema === 'dogeos/signer-transport-key/v1' && key.suite === transportSuite)
  requireValid(/^[0-9a-f]{64}$/.test(key.secp256k1_secret) && /^[0-9a-f]{64}$/.test(key.mldsa65_seed))
  requireValid(publicKey(Buffer.from(key.secp256k1_secret, 'hex')) === transport.transportPubkey)
}

function readEnv(out) {
  const env = new Map()
  for (const line of readRegularFile(path.join(out, files[0]), true).split('\n')) {
    if (!line.trim() || line.trimStart().startsWith('#')) continue
    const match = line.match(/^([A-Z][A-Z0-9_]*)=(.*)$/)
    requireValid(match && !env.has(match[1]))
    env.set(match[1], match[2])
  }
  return env
}

/** Core's public descriptor format, suitable for Governance file upload where supported. */
const coreDescriptor = ({network, attestationPubkey, ...transport}) =>
  ({schema: descriptorSchema, network, publicKey: attestationPubkey, transportPubkey: transport.transportPubkey,
    transportMldsaPubkey: transport.transportMldsaPubkey, transportAuthSuite: transport.transportAuthSuite})
const json = value => `${JSON.stringify(value, null, 2)}\n`

function readIdentity(out, name, network, pins, kms, transport) {
  const env = readEnv(out)
  for (const [field, value] of Object.entries(pins)) requireValid(env.get(field) === value)
  requireValid(env.get('ATTESTATION_SIGNER_BACKEND') === (kms ? 'aws_kms' : 'local'))
  requireValid(env.get('ATTESTATION_SIGNER_NETWORK') === network)
  requireValid(env.get('ATTESTATION_SIGNER_TSO_DELIVERY') === 'pull')
  requireValid(env.get('ATTESTATION_SIGNER_TSO_TRANSPORT_KEY_FILE') === '/etc/dogeos-partner/transport.key')
  checkTransportKey(path.join(out, files[1]), transport)
  const attestationPubkey = kms ? kms.publicKey : publicKey(decodeWif(env.get('ATTESTATION_SIGNER_WIF'), network))
  if (kms) {
    requireValid(!env.has('ATTESTATION_SIGNER_WIF'))
    requireValid(env.get('ATTESTATION_SIGNER_KMS_KEY_ID') === kms.keyId)
    requireValid(env.get('ATTESTATION_SIGNER_KMS_REGION') === kms.region)
    requireValid(env.get('ATTESTATION_SIGNER_KMS_EXPECTED_SIGNER_ID') === kms.publicKey)
  }
  requireValid(attestationPubkey !== transport.transportPubkey)
  // Return only the defined public fields, never arbitrary file contents.
  const identity = {name, network, attestationPubkey, ...transport}
  requireValid(JSON.stringify(JSON.parse(readRegularFile(path.join(out, files[2])))) === JSON.stringify(identity))
  return identity
}

function writePrivate(filename, contents) {
  const fd = fs.openSync(filename, 'wx', 0o600)
  try { fs.writeFileSync(fd, contents); fs.fsyncSync(fd) } finally { fs.closeSync(fd) }
}

/** `newTransportKey` is the key init-keys.sh just generated; absent when one already exists. */
function initialize(out, name, network, pins, kms, transport, newTransportKey) {
  const stat = fs.lstatSync(out)
  requireValid(stat.isDirectory() && !stat.isSymbolicLink())
  const entries = fs.readdirSync(out)
  const existing = files.filter(file => entries.includes(file))
  if (existing.length) {
    requireValid(existing.length === files.length && !newTransportKey)
    return readIdentity(out, name, network, pins, kms, transport)
  }
  // Never initialize over an older deployment or interrupted write. A fresh
  // directory (or the kit's public Compose templates) is the only valid target.
  requireValid(newTransportKey && !entries.some(file => file.endsWith('.key') || file.endsWith('.new')
    || ['identity.json', 'descriptor.json', 'signer-data', 'data', 'transport-next'].includes(file)))
  checkTransportKey(newTransportKey, transport)
  const attestation = kms ? null : newKey()
  const identity = {name, network, attestationPubkey: kms ? kms.publicKey : publicKey(attestation), ...transport}
  const env = [
    '# PRIVATE operator identity configuration. Never upload with transport.key.',
    `ATTESTATION_SIGNER_BACKEND=${kms ? 'aws_kms' : 'local'}`,
    `ATTESTATION_SIGNER_NETWORK=${network}`,
    ...(kms ? [
      `ATTESTATION_SIGNER_KMS_KEY_ID=${kms.keyId}`,
      `ATTESTATION_SIGNER_KMS_REGION=${kms.region}`,
      `ATTESTATION_SIGNER_KMS_EXPECTED_SIGNER_ID=${kms.publicKey}`,
    ] : [`ATTESTATION_SIGNER_WIF=${encodeWif(attestation, network)}`]),
    'ATTESTATION_SIGNER_TSO_DELIVERY=pull',
    'ATTESTATION_SIGNER_TSO_TRANSPORT_KEY_FILE=/etc/dogeos-partner/transport.key',
    '# Approved signer binary. Review these pins together with the runtime image.',
    ...Object.entries(pins).map(([field, value]) => `${field}=${value}`),
    '',
  ].join('\n')
  // Exclusive, fsynced writes. A partial write blocks retries instead of
  // silently generating a replacement for an identity that may be registered.
  writePrivate(path.join(out, files[0]), env)
  fs.renameSync(newTransportKey, path.join(out, files[1]))
  writePrivate(path.join(out, files[2]), json(identity))
  return readIdentity(out, name, network, pins, kms, transport)
}

/**
 * Describe a new transport key in `stage` for the identity in `out`, whose
 * attestation key stays. Nothing in `out` changes, so the signer keeps running.
 */
function stageTransport(out, stage, network, transport) {
  const env = readEnv(out)
  requireValid(env.get('ATTESTATION_SIGNER_NETWORK') === network)
  const current = JSON.parse(readRegularFile(path.join(out, files[2])))
  const attestationPubkey = env.get('ATTESTATION_SIGNER_BACKEND') === 'aws_kms'
    ? env.get('ATTESTATION_SIGNER_KMS_EXPECTED_SIGNER_ID') : publicKey(decodeWif(env.get('ATTESTATION_SIGNER_WIF'), network))
  requireValid(/^0[23][0-9a-f]{64}$/.test(attestationPubkey) && current.attestationPubkey === attestationPubkey)
  requireValid(validName(current.name) && current.network === network && current.transportPubkey !== transport.transportPubkey)
  checkTransportKey(path.join(stage, files[1]), transport)
  const identity = {name: current.name, network, attestationPubkey, ...transport}
  writePrivate(path.join(stage, files[2]), json(identity))
  writePrivate(path.join(stage, 'identity.json'), json(coreDescriptor(identity)))
  return identity
}

const validName = name => typeof name === 'string' && /^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$/.test(name) && name.length <= 63

function parsePins(values) {
  requireValid(/^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?$/.test(values['release-version']))
  requireValid(/^[0-9a-f]{40}$/.test(values['git-commit']))
  requireValid(/^[1-9][0-9]*$/.test(values['signing-policy-version']) && Number.isSafeInteger(Number(values['signing-policy-version'])))
  return {ATTESTATION_SIGNER_ALLOWED_RELEASE_VERSION: values['release-version'], ATTESTATION_SIGNER_ALLOWED_GIT_COMMIT: values['git-commit'], ATTESTATION_SIGNER_ALLOWED_SIGNING_POLICY_VERSION: values['signing-policy-version']}
}

function parseKms(values) {
  if (!values['kms-info'] && !values['kms-region']) return
  requireValid(typeof values['kms-info'] === 'string' && /^[a-z]{2}(?:-[a-z]+)+-[0-9]+$/.test(values['kms-region']))
  const info = JSON.parse(readRegularFile(values['kms-info']))
  requireValid(info.KeySpec === 'ECC_SECG_P256K1' && info.KeyUsage === 'SIGN_VERIFY')
  requireValid(info.SigningAlgorithms.includes('ECDSA_SHA_256'))
  requireValid(/^arn:[a-z0-9-]+:kms:[a-z0-9-]+:[0-9]{12}:key\/[a-zA-Z0-9-]+$/.test(info.KeyId))
  requireValid(info.KeyId.split(':')[3] === values['kms-region'])
  const key = createPublicKey({key: Buffer.from(info.PublicKey, 'base64'), format: 'der', type: 'spki'})
  const jwk = key.export({format: 'jwk'})
  requireValid(jwk.kty === 'EC' && jwk.crv === 'secp256k1')
  const raw = Buffer.concat([Buffer.from([4]), Buffer.from(jwk.x, 'base64url'), Buffer.from(jwk.y, 'base64url')])
  return {keyId: info.KeyId, region: values['kms-region'], publicKey: ECDH.convertKey(raw, 'secp256k1', undefined, 'hex', 'compressed')}
}

try {
  const {values} = parseArgs({options: {name: {type: 'string'}, network: {type: 'string'}, out: {type: 'string'}, 'release-version': {type: 'string'}, 'git-commit': {type: 'string'}, 'signing-policy-version': {type: 'string'}, 'kms-info': {type: 'string'}, 'kms-region': {type: 'string'},
    'transport-identity': {type: 'string'}, 'new-transport-key': {type: 'string'}, stage: {type: 'string'}, 'disposable-wif': {type: 'boolean'}}})
  requireValid(Object.hasOwn(versions, values.network))
  if (values['disposable-wif']) {
    // transport-identity.sh needs any valid signing backend to read a transport key's public half.
    console.log(encodeWif(newKey(), values.network))
  } else {
    requireValid(typeof values.out === 'string' && typeof values['transport-identity'] === 'string')
    const out = path.resolve(values.out)
    const transport = parseTransport(values['transport-identity'], values.network)
    let identity
    if (values.stage) identity = stageTransport(out, path.resolve(values.stage), values.network, transport)
    else {
      requireValid(validName(values.name))
      identity = initialize(out, values.name, values.network, parsePins(values), parseKms(values), transport, values['new-transport-key'])
      const coreFile = path.join(out, 'identity.json')
      const core = coreDescriptor(identity)
      if (fs.existsSync(coreFile)) requireValid(JSON.stringify(JSON.parse(readRegularFile(coreFile))) === JSON.stringify(core))
      else writePrivate(coreFile, json(core))
    }
    console.log('Public identity — copy the name and public keys into Governance, or upload identity.json:')
    console.log(JSON.stringify(identity, null, 2))
    console.log('Private files: attestation-signer.env and transport.key. Existing identities are reused without rewriting.')
  }
} catch {
  // Never echo crypto/JSON/parser exceptions: they may include private input.
  console.error('Key initialization failed. Check arguments, directory permissions and all three identity files. Existing files must be complete, match the requested name/network and binary pins, and have private-key permissions 0600. Restore incomplete or mismatched files; keys are never overwritten.')
  process.exitCode = 1
}
