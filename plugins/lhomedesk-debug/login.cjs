'use strict';

process.env.PWDEBUG = '0';
delete process.env.DEBUG;

// This helper is only used by the explicitly invoked local --login command.
// Its stdout pipe carries private data to that command's parent process.
const { performance } = require('node:perf_hooks');
const { isIP } = require('node:net');

const MAX_INPUT = 4096;
const MAX_BODY = 4096;
const MAX_OUTPUT = 1024 * 1024;
const LOGIN_TIMEOUT = 10 * 60 * 1000;

class LoginError extends Error {
  constructor(code) { super(code); this.code = code; }
}

function delay(ms) { return new Promise(resolve => setTimeout(resolve, ms)); }

async function readUrl() {
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > MAX_INPUT) throw new LoginError('SSO_LOGIN_FAILED');
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString('utf8');
  if (!raw.endsWith('\n') || raw.slice(0, -1).includes('\n')) throw new LoginError('SSO_LOGIN_FAILED');
  let url;
  try { url = new URL(raw.slice(0, -1)); }
  catch { throw new LoginError('SSO_LOGIN_FAILED'); }
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash ||
      url.pathname !== '/api/activation' || !url.hostname) throw new LoginError('SSO_LOGIN_FAILED');
  return url;
}

function eligibleCookies(rows, hostname) {
  const host = hostname.replace(/^\[|\]$/g, '').toLowerCase();
  const dnsName = /^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/;
  function domainMatches(domain) {
    if (typeof domain !== 'string' || !domain.length || /[^\x21-\x7e]/.test(domain)) return false;
    domain = domain.toLowerCase();
    if (!domain.startsWith('.')) return domain === host;
    const name = domain.slice(1);
    return name.includes('.') && dnsName.test(name) && !isIP(host) && !isIP(name) &&
      (host === name || host.endsWith('.' + name));
  }
  // Chromium already selected cookies for this API URL. Also verify the RFC
  // domain boundary and preserve host-only versus domain attributes.
  return rows.filter(cookie => domainMatches(cookie.domain) && cookie.partitionKey == null)
    .map(cookie => ({
      name: cookie.name, value: cookie.value, domain: cookie.domain, path: cookie.path,
      hostOnly: !cookie.domain.startsWith('.'), expires: cookie.expires, secure: cookie.secure,
      httpOnly: cookie.httpOnly, sameSite: cookie.sameSite,
    }));
}

async function readActivation({ url, origin, maximum, timeout }) {
  // This function is evaluated in the owned page. The origin check also
  // prevents a navigation race between the outer check and this execution.
  if (globalThis.location?.origin !== origin) return null;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout);
  let reader;
  try {
    const response = await fetch(url, {
      method: 'GET', credentials: 'same-origin', redirect: 'manual', cache: 'no-store',
      headers: { Accept: '*/*' }, signal: controller.signal,
    });
    if (response.status !== 200 ||
        (response.headers.get('content-type') || '').split(';', 1)[0].trim().toLowerCase() !== 'application/json') return null;
    const length = Number(response.headers.get('content-length'));
    if ((Number.isFinite(length) && length > maximum) || !response.body) return { error: 'INVALID_ACTIVATION' };
    reader = response.body.getReader();
    const output = new Uint8Array(maximum);
    let used = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (value.byteLength > maximum - used) {
        reader.cancel().catch(() => {});
        controller.abort();
        return { error: 'INVALID_ACTIVATION' };
      }
      output.set(value, used);
      used += value.byteLength;
    }
    if (used === 0) return { error: 'INVALID_ACTIVATION' };
    return { bytes: Array.from(output.subarray(0, used)) };
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
    controller.abort();
    if (reader) reader.releaseLock();
  }
}

async function fetchActivation(page, context, url, remaining) {
  try {
    // A redirect to an identity provider is allowed for the visible login
    // page, but the activation request runs only after returning to its origin.
    if (new URL(page.url()).origin !== url.origin) return null;
    const result = await page.evaluate(readActivation, {
      url: url.href, origin: url.origin, maximum: MAX_BODY, timeout: Math.min(5000, remaining),
    });
    if (!result) return null;
    if (result.error === 'INVALID_ACTIVATION') throw new LoginError('INVALID_ACTIVATION');
    if (!Array.isArray(result.bytes) || result.bytes.length < 1 || result.bytes.length > MAX_BODY ||
        !result.bytes.every(value => Number.isInteger(value) && value >= 0 && value <= 255)) throw new LoginError('INVALID_ACTIVATION');
    const cookies = eligibleCookies(await context.cookies(url.href), url.hostname);
    return { ok: true, activation: Buffer.from(result.bytes).toString('base64'), cookies };
  } catch (error) {
    if (error instanceof LoginError) throw error;
    return null;
  }
}

async function login(url) {
  const modulePath = process.env.LHOME_DEBUG_PLAYWRIGHT;
  const browserPath = process.env.LHOME_DEBUG_BROWSER;
  if (!modulePath || !browserPath) throw new LoginError('SSO_LOGIN_FAILED');
  const { chromium } = require(modulePath);
  let browser;
  let context;
  try {
    browser = await chromium.launch({ executablePath: browserPath, headless: false, chromiumSandbox: true, timeout: 30000 });
    context = await browser.newContext({ ignoreHTTPSErrors: false });
    const page = await context.newPage();
    const deadline = performance.now() + LOGIN_TIMEOUT;
    // The user sees the service's normal SSO flow and enters any credentials
    // themselves. This browser uses an isolated, ephemeral context.
    await page.goto(url.origin + '/', { waitUntil: 'domcontentloaded', timeout: 15000 }).catch(() => {});
    while (performance.now() < deadline) {
      if (!browser.isConnected() || page.isClosed()) throw new LoginError('SSO_LOGIN_CANCELLED');
      const remaining = Math.max(1, Math.floor(deadline - performance.now()));
      const result = await fetchActivation(page, context, url, remaining);
      if (result) return result;
      await delay(Math.min(1000, Math.max(0, deadline - performance.now())));
    }
    throw new LoginError('SSO_LOGIN_TIMEOUT');
  } finally {
    if (context) await context.close().catch(() => {});
    if (browser) await browser.close().catch(() => {});
  }
}

async function main() {
  // No direct terminal use or MCP worker invocation can trigger visible login.
  if (process.argv.length !== 3 || process.argv[2] !== '--interactive-login' ||
      process.env.LHOME_DEBUG_LOGIN_CHILD !== '1' || process.stdin.isTTY || process.stdout.isTTY) {
    process.exitCode = 2;
    return;
  }
  let result;
  try { result = await login(await readUrl()); }
  catch (error) { result = { ok: false, error: error instanceof LoginError ? error.code : 'SSO_LOGIN_FAILED' }; }
  let output = JSON.stringify(result) + '\n';
  if (Buffer.byteLength(output, 'utf8') > MAX_OUTPUT) output = '{"ok":false,"error":"SSO_LOGIN_FAILED"}\n';
  process.stdout.write(output);
}

if (require.main === module) main().catch(() => { process.exitCode = 2; });
module.exports = { eligibleCookies, readActivation };
