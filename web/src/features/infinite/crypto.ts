// Infinite: what this page seals. Two uses, both with the browser's own cryptography (nothing here ever leaves the page
// in clear):
// - a conversation being held: a key agreed with the protected process of the server (kokpit_infinite_worker.py; ECDH
//   P-256, HKDF, AES-256-GCM, one key per direction), that the Hub carrying the lines does not have;
// - a conversation saved: a random key, itself sealed by the person's passphrase (PBKDF2), kept only in this page.
export type Sealed = { n: string; ct: string }
export type Vault = Sealed & { salt: string; iterations: number }
export type Line = { id: number; n?: number; ct?: string; end?: boolean; error?: string }

const ITERATIONS = 600_000
const PAD = 512
type Bytes = Uint8Array<ArrayBuffer>

export function toB64(bytes: Uint8Array): string {
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}
export const fromB64 = (s: string): Bytes => Uint8Array.from(atob(s), (c) => c.charCodeAt(0))
const utf8 = (s: string): Bytes => new TextEncoder().encode(s) as Bytes
const random = (n: number): Bytes => crypto.getRandomValues(new Uint8Array(n))

/** JSON padded with spaces: its length says little of the words. */
function pack(data: unknown): Bytes {
  const raw = utf8(JSON.stringify(data))
  const out = new Uint8Array(Math.ceil(raw.length / PAD) * PAD).fill(32)
  out.set(raw)
  return out
}
const unpack = <T>(raw: ArrayBuffer): T => JSON.parse(new TextDecoder().decode(raw)) as T
const gcm = (iv: Bytes, about: string) => ({ name: 'AES-GCM', iv, additionalData: utf8(about) })

/** The number of a message as its nonce (12 bytes, big endian). */
function nonce(n: number): Bytes {
  const iv = new Uint8Array(12)
  new DataView(iv.buffer).setBigUint64(4, BigInt(n))
  return iv
}

export class Channel {
  private sent = 0
  private answers = 0
  private up: CryptoKey
  private down: CryptoKey
  constructor(up: CryptoKey, down: CryptoKey) {
    this.up = up
    this.down = down
  }

  async seal(op: 'ask' | 'file', data: unknown): Promise<{ n: number; ct: string }> {
    const n = ++this.sent
    return { n, ct: toB64(new Uint8Array(await crypto.subtle.encrypt(gcm(nonce(n), op), this.up, pack(data)))) }
  }

  /** Reads the lines of one answer; a line changed, repeated or from another answer throws. */
  reader<T>(): (line: Line) => Promise<T> {
    let id = 0
    let last = 0
    return async (line) => {
      if (!id) {
        if (line.id <= this.answers) throw new Error('replayed')
        id = this.answers = line.id
      }
      if (line.id !== id || !line.n || line.n <= last) throw new Error('replayed')
      last = line.n
      return unpack<T>(await crypto.subtle.decrypt(gcm(nonce(line.n), String(line.id)), this.down, fromB64(line.ct || '')))
    }
  }
}

/** The page's half of the key; `finish` with the process's half gives the channel. */
export async function handshake(): Promise<{ pub: string; finish: (theirs: string) => Promise<Channel> }> {
  const pair = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, false, ['deriveBits'])
  const mine = new Uint8Array(await crypto.subtle.exportKey('raw', pair.publicKey))
  return {
    pub: toB64(mine),
    finish: async (theirs) => {
      const other = fromB64(theirs)
      const pub = await crypto.subtle.importKey('raw', other, { name: 'ECDH', namedCurve: 'P-256' }, false, [])
      const bits = await crypto.subtle.deriveBits({ name: 'ECDH', public: pub }, pair.privateKey, 256)
      const shared = await crypto.subtle.importKey('raw', bits, 'HKDF', false, ['deriveKey'])
      const salt = new Uint8Array([...mine, ...other])
      const key = (way: 'up' | 'down', use: KeyUsage) =>
        crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt, info: utf8(`kokpit-infinite ${way}`) }, shared, { name: 'AES-GCM', length: 256 }, false, [use])
      return new Channel(await key('up', 'encrypt'), await key('down', 'decrypt'))
    },
  }
}

// ---- saved conversations -----------------------------------------------------------------------------------------------
async function fromPassphrase(passphrase: string, salt: Bytes, iterations: number): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey('raw', utf8(passphrase.normalize('NFC')), 'PBKDF2', false, ['deriveKey'])
  return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations }, base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt'])
}
const asKey = (raw: BufferSource) => crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['encrypt', 'decrypt'])

/** A new key for what will be saved; `vault` is what the server keeps of it (useless without the passphrase). */
export async function newVault(passphrase: string): Promise<{ vault: Vault; key: CryptoKey }> {
  const [raw, salt, iv] = [random(32), random(16), random(12)]
  const ct = await crypto.subtle.encrypt(gcm(iv, 'vault'), await fromPassphrase(passphrase, salt, ITERATIONS), raw)
  const key = await asKey(raw)
  raw.fill(0)
  return { key, vault: { salt: toB64(salt), iterations: ITERATIONS, n: toB64(iv), ct: toB64(new Uint8Array(ct)) } }
}

/** Throws when the passphrase is not the right one. */
export async function openVault(passphrase: string, vault: Vault): Promise<CryptoKey> {
  const kek = await fromPassphrase(passphrase, fromB64(vault.salt), vault.iterations)
  const raw = new Uint8Array(await crypto.subtle.decrypt(gcm(fromB64(vault.n), 'vault'), kek, fromB64(vault.ct)))
  const key = await asKey(raw)
  raw.fill(0)
  return key
}

/** `about` ties the data to its conversation: the server cannot swap two of them. */
export async function sealSaved(key: CryptoKey, about: string, data: unknown): Promise<Sealed> {
  const iv = random(12)
  return { n: toB64(iv), ct: toB64(new Uint8Array(await crypto.subtle.encrypt(gcm(iv, about), key, pack(data)))) }
}
export const openSaved = async <T>(key: CryptoKey, about: string, s: Sealed): Promise<T> =>
  unpack<T>(await crypto.subtle.decrypt(gcm(fromB64(s.n), about), key, fromB64(s.ct)))

export const newId = (): string => [...random(16)].map((b) => b.toString(16).padStart(2, '0')).join('')
