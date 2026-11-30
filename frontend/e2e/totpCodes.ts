import { createHash, createHmac } from 'node:crypto';
import { mkdir, open } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { setTimeout } from 'node:timers/promises';

const BASE32 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ234567';
const PERIOD_MS = 30_000;
const DEMO_KEY = Buffer.from('BracketCraftDevTOTP!', 'ascii');
const directory = new URL('../.auth/totp-steps/', import.meta.url);

function codeForStep(key: Buffer, step: number): string {
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(step));
  const digest = createHmac('sha1', key).update(counter).digest();
  const offset = digest[digest.length - 1]! & 0xf;
  return String((digest.readUInt32BE(offset) & 0x7fffffff) % 1_000_000).padStart(6, '0');
}

export function authenticatorCode(base32: string): string {
  const bytes: number[] = [];
  let bits = 0;
  let buffer = 0;
  for (const character of base32.replace(/=+$/, '').toUpperCase()) {
    const digit = BASE32.indexOf(character);
    if (digit < 0) throw new Error('Invalid authenticator key format');
    buffer = (buffer << 5) | digit;
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes.push((buffer >>> bits) & 0xff);
    }
  }
  return codeForStep(Buffer.from(bytes), Math.floor(Date.now() / PERIOD_MS));
}

export async function nextDemoCode(email: string, earliestStep = Math.floor(Date.now() / PERIOD_MS) + 1): Promise<string> {
  const env = (process.env.APP_ENV ?? 'development').trim().toLowerCase();
  if (!['development', 'dev', 'local'].includes(env)) throw new Error('Demo TOTP is only available in development');
  const identity = email.toLowerCase();
  if (!/^(?:demo\.(?:owner|approver)|f8-(?:owner|reader)-[0-9a-f]{32})@bracketcraft\.dev$/.test(identity)) {
    throw new Error('No development TOTP fixture for this account');
  }
  const account = createHash('sha256').update(identity).digest('hex');
  await mkdir(directory, { recursive: true });
  let step = Math.max(earliestStep, Math.floor(Date.now() / PERIOD_MS));
  for (;;) {
    await setTimeout(Math.max(0, step * PERIOD_MS + 500 - Date.now()));
    step = Math.floor(Date.now() / PERIOD_MS);
    try {
      const handle = await open(fileURLToPath(new URL(`${account}-${step}`, directory)), 'wx', 0o600);
      await handle.close();
      return codeForStep(DEMO_KEY, step);
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== 'EEXIST') throw error;
      step++;
    }
  }
}
