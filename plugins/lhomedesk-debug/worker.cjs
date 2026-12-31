'use strict';

// The integration never opts into Playwright Inspector or inherited debug logs.
process.env.PWDEBUG = '0';
delete process.env.DEBUG;

// A private stdio worker. Python owns approvals, the runtime and the worker lifetime.
const readline = require('node:readline');
const { createHash, randomBytes } = require('node:crypto');

const DEFAULT_ORIGIN = 'http://127.0.0.1:19192';
const TEST_MODE = process.argv.length === 3 && process.argv[2] === '--test-mode';
const TEST_ORIGIN = process.env.LHOME_DEBUG_TEST_ORIGIN;
const validTestOrigin = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})$/.exec(TEST_ORIGIN || '');
// A misconfigured test must never contact the actual installed client.
if (TEST_MODE && (!validTestOrigin || Number(validTestOrigin[1]) > 65535 || TEST_ORIGIN === DEFAULT_ORIGIN)) process.exit(2);
const ORIGIN = TEST_MODE ? TEST_ORIGIN : DEFAULT_ORIGIN;
const CONNECT_TIMEOUT = 30_000;
const ACK_TIMEOUT = 5_000;
const DESKTOP_TIMEOUT = TEST_MODE ? 1_000 : 20_000;
const OUTPUT_LIMIT = 1024 * 1024;
const MAX_INPUT = 32 * 1024;
const MAX_RECEIPTS = 4096;
const MAX_SESSIONS = 4;
const MAX_RETIRED = 16384;
const TOKEN = /^[A-Za-z0-9_-]{1,128}$/;
const TARGET = /^[0-9]{9}$/;

class WorkerError extends Error {
  constructor(code) { super(code); this.code = code; }
}
function requireCondition(condition, code) {
  if (!condition) throw new WorkerError(code);
}
function errorCode(error, fallback = 'WORKER_OPERATION_FAILED') {
  return error instanceof WorkerError ? error.code : fallback;
}
function deadline(promise, time, code) {
  let timer;
  return Promise.race([
    promise,
    new Promise((_, reject) => { timer = setTimeout(() => reject(new WorkerError(code)), time); }),
  ]).finally(() => clearTimeout(timer));
}

function validateBinding(args) {
  requireCondition(typeof args.expected_signal === 'string' && args.expected_signal.length <= 2048 &&
    /^wss?:\/\//.test(args.expected_signal) && typeof args.expected_controller === 'string' &&
    /^[a-f0-9]{64}$/.test(args.expected_controller) && args.expected_passwordless === true, 'SERVICE_BINDING_CHANGED');
}
function checkConfig(raw, args) {
  validateBinding(args);
  requireCondition(raw.length <= 65536, 'SERVICE_BINDING_CHANGED');
  const prefix = 'window.CROSSDESK_CONFIG=';
  const text = Buffer.from(raw).toString('utf8');
  requireCondition(text.startsWith(prefix) && text.endsWith(';'), 'SERVICE_BINDING_CHANGED');
  let config;
  try { config = JSON.parse(text.slice(prefix.length, -1)); }
  catch { throw new WorkerError('SERVICE_BINDING_CHANGED'); }
  requireCondition(typeof config?.localDeviceId === 'string' && TARGET.test(config.localDeviceId) &&
    createHash('sha256').update(config.localDeviceId, 'utf8').digest('hex') === args.expected_controller &&
    config.signalingUrl === args.expected_signal && config.passwordless === args.expected_passwordless, 'SERVICE_BINDING_CHANGED');
  return config.localDeviceId;
}
async function verifyService(args, timeout = 5000) {
  validateBinding(args);
  try {
    const response = await fetch(`${ORIGIN}/web/lhome-config.js`, { redirect: 'error', cache: 'no-store', signal: AbortSignal.timeout(timeout) });
    requireCondition(response.ok && /^text\/javascript\b/.test(response.headers.get('content-type') || ''), 'SERVICE_BINDING_CHANGED');
    const chunks = [];
    let size = 0;
    for await (const chunk of response.body) {
      size += chunk.length;
      requireCondition(size <= 65536, 'SERVICE_BINDING_CHANGED');
      chunks.push(chunk);
    }
    return checkConfig(Buffer.concat(chunks), args);
  } catch { throw new WorkerError('SERVICE_BINDING_CHANGED'); }
}

const sessions = new Map();
const retired = new Map();
let browserPromise;
let terminating = false;
let directoryPending = false;
let retirementSaturated = false;

async function browser() {
  requireCondition(!terminating, 'WORKER_CLOSED');
  if (!browserPromise) browserPromise = (async () => {
    const modulePath = process.env.LHOME_DEBUG_PLAYWRIGHT;
    const executablePath = process.env.LHOME_DEBUG_BROWSER;
    requireCondition(modulePath && executablePath, 'RUNTIME_UNAVAILABLE');
    try {
      const { chromium } = require(modulePath);
      const instance = await chromium.launch({
        executablePath, headless: true, chromiumSandbox: true, timeout: 15_000,
        args: ['--mute-audio'],
      });
      instance.on('disconnected', () => {
        for (const session of sessions.values()) void failSession(session, 'BROWSER_DISCONNECTED');
      });
      return instance;
    } catch { throw new WorkerError('BROWSER_UNAVAILABLE'); }
  })();
  const instance = await browserPromise;
  requireCondition(instance.isConnected(), 'BROWSER_DISCONNECTED');
  return instance;
}

async function ownedPage() {
  const instance = await browser();
  const context = await instance.newContext({
    viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1,
    acceptDownloads: false, serviceWorkers: 'block', permissions: [],
  });
  try {
    // The official watch UI does not need the native clipboard socket.
    // Do not let this isolated context reach it even on an unexpected UI path.
    await context.routeWebSocket('**/clipboard-bridge', socket => socket.close());
    const page = await context.newPage();
    context.on('page', popup => { if (popup !== page) void popup.close().catch(() => {}); });
    page.on('dialog', dialog => { void dialog.dismiss().catch(() => {}); });
    return { context, page };
  } catch (error) {
    await context.close().catch(() => {});
    throw error;
  }
}

function publicState(session) {
  const result = { session: session.token, target: session.target, mode: session.mode, state: session.state };
  if (session.error) result.error = session.error;
  if (session.dimensions) Object.assign(result, session.dimensions);
  if (session.mode === 'watch' && ['closed', 'failed'].includes(session.state)) {
    result.watch_leave = session.watchLeaveSent ? 'sent_unconfirmed' : 'unverified';
  }
  return result;
}
function lookup(token) {
  requireCondition(typeof token === 'string' && TOKEN.test(token), 'INVALID_SESSION');
  const session = sessions.get(token);
  requireCondition(session, 'SESSION_NOT_FOUND');
  return session;
}
function finishPending(session, state) {
  const pending = session.pending;
  if (!pending) return;
  session.pending = null;
  pending.state = state;
  pending.resolve(state);
}
function finishDesktopPending(session, value) {
  const pending = session.desktopPending;
  if (!pending) return;
  session.desktopPending = null;
  pending.resolve(value);
}
async function releasePage(session) {
  if (session.monitor) clearInterval(session.monitor);
  if (session.opening) await session.opening.catch(() => {});
  if (!session.context) return;
  if (!session.release) session.release = (async () => {
    if (session.mode === 'watch') await closeWatch(session);
    await session.context.close().catch(() => {});
  })();
  await session.release;
}
async function failSession(session, code) {
  if (!['connecting', 'connected'].includes(session.state)) return;
  session.state = 'failed';
  session.error = code;
  finishPending(session, 'unknown');
  finishDesktopPending(session, {event:'desktop_error'});
  session.ready?.();
  await releasePage(session);
}
function retire(token, value = { session: token, state: 'closed' }) {
  // Never allow any token that has been explicitly closed to be resurrected
  // by a delayed connection request, even after many later sessions.
  if (retired.size >= MAX_RETIRED && !retired.has(token)) retirementSaturated = true;
  else retired.set(token, value);
  sessions.delete(token);
}
function monitorPage(session, expectedURL) {
  const { page } = session;
  page.on('close', () => { void failSession(session, 'PAGE_CLOSED'); });
  page.on('crash', () => { void failSession(session, 'PAGE_CRASHED'); });
  page.on('framenavigated', frame => {
    if (frame === page.mainFrame() && frame.url() !== expectedURL) void failSession(session, 'NAVIGATION_DENIED');
  });
}
async function visit(page, url, timeout = CONNECT_TIMEOUT) {
  try {
    const response = await page.goto(url, { waitUntil: 'domcontentloaded', timeout });
    requireCondition(response?.ok() && page.url() === url, 'LOCAL_UI_UNAVAILABLE');
    return response;
  } catch (error) { throw new WorkerError(errorCode(error, 'LOCAL_UI_UNAVAILABLE')); }
}

async function bindNavigation(page, url, binding, onFailure) {
  // Chromium itself must fetch the document so its address space and native
  // WebSocket Origin are determined by the actual loopback network response.
  // This is a session on our own newly launched page, via Playwright's pipe.
  const inspector = await page.context().newCDPSession(page);
  const tree = await inspector.send('Page.getFrameTree');
  const frameId = tree.frameTree.frame.id;
  const configURL = `${ORIGIN}/web/lhome-config.js`;
  inspector.on('Fetch.requestPaused', async event => {
    const requestId = event.requestId;
    const isMainDocument = event.resourceType === 'Document' && event.frameId === frameId;
    const isLocalConfig = event.request.url === configURL;
    try {
      requireCondition(!isMainDocument || (event.request.url === url && !event.redirectedRequestId), 'NAVIGATION_DENIED');
      if (isLocalConfig && event.responseStatusCode !== undefined) {
        requireCondition(event.responseStatusCode === 200, 'SERVICE_BINDING_CHANGED');
        const body = await inspector.send('Fetch.getResponseBody', { requestId });
        checkConfig(Buffer.from(body.body, body.base64Encoded ? 'base64' : 'utf8'), binding);
        await inspector.send('Fetch.continueResponse', { requestId });
      } else {
        await inspector.send('Fetch.continueRequest', { requestId });
      }
    } catch (error) {
      onFailure(errorCode(error, isLocalConfig ? 'SERVICE_BINDING_CHANGED' : 'NAVIGATION_DENIED'));
      await inspector.send('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }).catch(() => {});
    }
  });
  await inspector.send('Fetch.enable', { patterns: [
    { urlPattern: '*', resourceType: 'Document', requestStage: 'Request' },
    { urlPattern: configURL, requestStage: 'Response' },
  ] });
}

// The directory may never join. A watch can negotiate up to three approved
// view-only joins during initial ICE/route fallback. Once a frame is verified,
// a subsequent join would be a reconnect and requires a new approved session.
async function bindJoinGuard(page, target, controllerId, binding, onFailure) {
  await page.exposeBinding('__lhomeDebugGuardFailure', (_source, code) => onFailure(code));
  await page.addInitScript(({ target, controllerId, signal }) => {
    const send = WebSocket.prototype.send;
    const joinedSockets = new WeakSet();
    let joined = 0;
    const block = code => {
      void globalThis.__lhomeDebugGuardFailure?.(code);
      throw new Error('Remote operation blocked');
    };
    WebSocket.prototype.send = function(data) {
      if (typeof data === 'string') {
        let command;
        try { command = JSON.parse(data); } catch { /* non-JSON is unrelated */ }
        if (command?.type === 'join_transmission') {
          const approved = target !== null && command.view_only === true &&
            command.transmission_id === `${target}@` && !command.takeover_token &&
            command.user_id === `C-${controllerId}` && this.url === new URL(signal).href &&
            window.LHomeDeskDevices?.localDeviceId === controllerId &&
            window.CROSSDESK_CONFIG?.localDeviceId === controllerId &&
            window.CROSSDESK_CONFIG?.signalingUrl === signal && window.CROSSDESK_CONFIG?.passwordless === true;
          if (!approved) block('UNAPPROVED_JOIN');
          if (joined >= 3 || globalThis.__lhomeDebugHasFrame || globalThis.__lhomeDebugClosing) block('WATCH_RETRY_DENIED');
          joined++;
          joinedSockets.add(this);
        }
        if (command?.type === 'user_leave_transmission') {
          // Only the same watch's own signaling socket may leave. The official
          // UI omits after_session during pre-frame route retries; for a viewer
          // restore is equally neutral and cannot affect a controller's policy.
          if (!joinedSockets.has(this) || command.transmission_id !== target ||
              command.user_id !== `C-${controllerId}` || Object.hasOwn(command, 'lock_after') ||
              (Object.hasOwn(command, 'after_session') && command.after_session !== 'restore')) block('UNAPPROVED_ACTION');
          joinedSockets.delete(this);
          if (!Object.hasOwn(command, 'after_session')) data = JSON.stringify({ ...command, after_session: 'restore' });
        }
        if (['device_action', 'device_policy', 'controller_disconnect_incoming'].includes(command?.type) ||
            (command?.type === 'lhome_ext_open' && command.protocol !== 'route-probe-v1')) block('UNAPPROVED_ACTION');
        if (command?.type === 'lhome_ext_data') {
          let payload;
          try { payload = JSON.parse(command.data); } catch { /* invalid extension */ }
          if (command.channel !== 'status' || payload?.Type !== 'route-probe-wire') block('UNAPPROVED_ACTION');
        }
      }
      return send.call(this, data);
    };
    if (typeof RTCDataChannel !== 'undefined') {
      const sendData = RTCDataChannel.prototype.send;
      RTCDataChannel.prototype.send = function(data) {
        if (['file', 'file_feedback', 'web-clipboard', 'crossdesk-input-v1'].includes(this.label)) block('UNAPPROVED_ACTION');
        return sendData.call(this, data);
      };
    }
  }, { target, controllerId, signal: binding.expected_signal });
}

async function devices(args) {
  requireCondition(!directoryPending, 'DIRECTORY_BUSY');
  directoryPending = true;
  let context, page;
  let denied;
  try {
    const controllerId = await verifyService(args);
    ({ context, page } = await ownedPage());
    const fail = code => { denied = code; void context.close().catch(() => {}); };
    const url = `${ORIGIN}/web/`;
    await bindJoinGuard(page, null, controllerId, args, fail);
    await bindNavigation(page, url, args, fail);
    await visit(page, url);
    // The directory's initial text is distinct from either a populated or
    // verified-empty device list. Require an identified local device too.
    await page.waitForFunction(() => {
      const status = document.getElementById('device-list-status');
      return /^\d{9}$/.test(window.LHomeDeskDevices?.localDeviceId || '') &&
        document.getElementById('transmission-id')?.tagName === 'SELECT' &&
        status && (status.textContent === '' || /^暂无(?:其他)?在线设备/.test(status.textContent));
    }, null, { timeout: CONNECT_TIMEOUT });
    requireCondition(!denied && page.url() === url, denied || 'NAVIGATION_DENIED');
    const entries = await page.evaluate(controllerId => {
      const directory = window.LHomeDeskDevices;
      if (directory.localDeviceId !== controllerId) return null;
      const picker = document.getElementById('transmission-id');
      const result = [], seen = new Set();
      for (const option of picker.options) {
        const target = option.value;
        if (!/^\d{9}$/.test(target) || target === directory.localDeviceId || directory.isSelf(target) || seen.has(target)) continue;
        const entry = directory.get(target);
        const name = directory.name(target);
        if (!entry || typeof name !== 'string') continue;
        seen.add(target);
        result.push({ target, name: [...name.replace(/[\x00-\x1f\x7f]/g, '')].slice(0, 256).join(''), active: entry.active > 0 });
        if (result.length >= 1000) break;
      }
      return result;
    }, controllerId);
    requireCondition(entries, 'SERVICE_BINDING_CHANGED');
    return { devices: entries };
  } catch (error) { throw new WorkerError(denied || errorCode(error, 'DEVICE_DIRECTORY_UNAVAILABLE')); }
  finally { await context?.close().catch(() => {}); directoryPending = false; }
}

function continuationByte(byte) { return (byte & 0xc0) === 0x80; }
function appendOutput(session, data) {
  if (typeof data !== 'string') return;
  const bytes = Buffer.from(data, 'utf8');
  session.end += bytes.length;
  let combined = Buffer.concat([session.output, bytes]);
  let cut = Math.max(0, combined.length - OUTPUT_LIMIT);
  while (cut < combined.length && continuationByte(combined[cut])) cut++;
  if (cut) {
    combined = Buffer.from(combined.subarray(cut));
    session.start += cut;
  }
  session.output = combined;
}
function handleSSHEvent(session, value) {
  if (!['connecting', 'connected'].includes(session.state) || !value || typeof value !== 'object') return;
  if (value.event === 'output') appendOutput(session, value.data);
  else if (value.event === 'status') {
    if (value.state === 'connected' && session.state === 'connecting') {
      session.state = 'connected';
      session.ready?.();
    } else if (value.state === 'closed') void failSession(session, 'SSH_DISCONNECTED');
  } else if (value.event === 'input_ack') {
    if (session.pending && value.bytes === session.pending.bytes) finishPending(session, 'acknowledged');
    else void failSession(session, 'INPUT_ACK_UNEXPECTED');
  } else if (value.event === 'desktop_frame' || value.event === 'desktop_clicked' || value.event === 'desktop_error') {
    if (session.desktopPending) finishDesktopPending(session, value);
  } else if (value.event === 'error') {
    // Never copy server messages or unchecked error text into a tool receipt.
    const known = ['invalid_command', 'input_too_large', 'input_queue_full', 'queue_full',
      'invalid_data', 'heartbeat_timeout', 'handshake_timeout', 'agent_replaced',
      'peer_disconnected', 'ssh_disconnected', 'gateway_unavailable', 'ssh_gateway_error',
      'server_busy', 'target_unavailable', 'source_unavailable', 'device_unavailable',
      'policy_disabled', 'authentication_required', 'connection_used', 'invalid_request',
      'host_key_changed', 'host_key_storage', 'invalid_host_key', 'invalid_connect',
      'gateway_login_failed', 'source_controlled', 'ssh_key_unavailable', 'ssh_setup_timeout',
      'ssh_handshake_failed', 'ssh_session_failed', 'ssh_session_rejected',
      'ssh_pty_rejected', 'ssh_shell_rejected'];
    void failSession(session, known.includes(value.code) ? value.code.toUpperCase() : 'SSH_SERVER_ERROR');
  }
}

async function connectSSH(session) {
  const url = `${ORIGIN}/web/ssh.css`;
  monitorPage(session, url);
  await bindNavigation(session.page, url, session.binding, code => { void failSession(session, code); });
  const response = await visit(session.page, url);
  requireCondition((await response.headerValue('content-type') || '').startsWith('text/css'), 'LOCAL_UI_UNAVAILABLE');
  await verifyService(session.binding);
  requireCondition(session.state === 'connecting', session.error || 'SESSION_CLOSED');
  await session.page.exposeBinding('__lhomeDebugSSHEvent', (source, value) => {
    if (source.page === session.page && source.frame === session.page.mainFrame()) handleSSHEvent(session, value);
  });
  const ready = new Promise(resolve => { session.ready = resolve; });
  await session.page.evaluate(({ target, origin }) => {
    if (location.origin !== origin) throw new Error('Origin mismatch');
    const socket = new WebSocket(origin.replace(/^http:/, 'ws:') + '/ssh-terminal');
    let timer;
    const event = value => { void globalThis.__lhomeDebugSSHEvent(value).catch(() => {}); };
    socket.onopen = () => {
      socket.send(JSON.stringify({ op: 'connect', target, cols: 120, rows: 35 }));
      timer = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ op: 'ping' }));
      }, 5000);
    };
    socket.onmessage = ({ data }) => {
      if (typeof data !== 'string') return;
      try { event(JSON.parse(data)); } catch { /* no raw frame logging */ }
    };
    socket.onerror = () => event({ event: 'status', state: 'closed' });
    socket.onclose = () => { clearInterval(timer); event({ event: 'status', state: 'closed' }); };
    globalThis.__lhomeDebugSSHSend = text => {
      if (socket.readyState !== WebSocket.OPEN) return false;
      socket.send(JSON.stringify({ op: 'input', data: text }));
      return true;
    };
    globalThis.__lhomeDebugDesktopSend = command => {
      if (socket.readyState !== WebSocket.OPEN) return false;
      socket.send(JSON.stringify(command));
      return true;
    };
    globalThis.__lhomeDebugSSHClose = () => {
      clearInterval(timer);
      if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ op: 'close' }));
      socket.close();
    };
  }, { target: session.target, origin: ORIGIN });
  await ready;
  requireCondition(session.state === 'connected', session.error || 'SSH_LOCAL_PAGE_FAILED');
}

// Executed inside the specific owned watch page. A live MediaStream, rendered
// dimensions and an actual decoded frame are independently required.
function watchState(target) {
  const video = document.getElementById('video');
  const stream = video?.srcObject;
  const frames = video?.getVideoPlaybackQuality?.().totalVideoFrames || 0;
  const mode = document.body?.dataset.sessionMode;
  const selected = document.getElementById('transmission-id')?.value;
  const hasSession = window.CrossDeskSession?.hasSession?.() === true;
  const validStream = stream instanceof MediaStream && stream.active &&
    stream.getVideoTracks().some(track => track.readyState === 'live' && !track.muted);
  if (mode !== 'watch' || selected !== target || !hasSession || !validStream ||
      document.body.dataset.sessionLoading === 'true' || video.readyState < 2 ||
      video.videoWidth < 1 || video.videoHeight < 1 || frames < 1) return null;
  return { width: video.videoWidth, height: video.videoHeight };
}

async function connectWatch(session) {
  const { page } = session;
  const url = `${ORIGIN}/web/?remote-window=1&target=${session.target}&mode=watch`;
  session.watchURL = url;
  await bindJoinGuard(page, session.target, session.controllerId, session.binding, code => {
    const reason = ['WATCH_RETRY_DENIED', 'UNAPPROVED_ACTION'].includes(code) ? code : 'UNAPPROVED_JOIN';
    void failSession(session, reason);
  });
  await bindNavigation(page, url, session.binding, code => { void failSession(session, code); });
  monitorPage(session, url);
  page.on('websocket', socket => {
    if (new URL(socket.url()).pathname === '/clipboard-bridge') return;
    if (socket.url() === new URL(session.binding.expected_signal).href) {
      socket.on('framesent', ({ payload }) => {
        if (!session.watchClosing || typeof payload !== 'string') return;
        try {
          const command = JSON.parse(payload);
          if (command.type === 'user_leave_transmission' && command.transmission_id === session.target &&
              command.user_id === `C-${session.controllerId}` && command.after_session === 'restore' &&
              !Object.hasOwn(command, 'lock_after')) session.watchLeaveSent = true;
        } catch { /* unrelated frame */ }
      });
    }
    // The official signaling socket is essential to this session. A failure
    // must retire the session rather than allow its retry loop to rejoin.
    socket.on('close', () => { void failSession(session, 'WATCH_DISCONNECTED'); });
    socket.on('socketerror', () => { void failSession(session, 'WATCH_DISCONNECTED'); });
  });
  await visit(page, url);
  await page.waitForFunction(watchState, session.target, { timeout: CONNECT_TIMEOUT });
  session.dimensions = await page.evaluate(watchState, session.target);
  requireCondition(session.dimensions, 'WATCH_FRAME_UNAVAILABLE');
  await page.evaluate(() => { window.__lhomeDebugHasFrame = true; });
  requireCondition(session.state === 'connecting', session.error || 'WATCH_FAILED');
  session.state = 'connected';
  let monitoring = false;
  session.monitor = setInterval(async () => {
    if (monitoring || session.state !== 'connected') return;
    monitoring = true;
    try {
      const current = await deadline(page.evaluate(watchState, session.target), 2000, 'WATCH_DISCONNECTED');
      if (!current || page.url() !== url) await failSession(session, 'WATCH_DISCONNECTED');
      else session.dimensions = current;
    } catch { await failSession(session, 'WATCH_DISCONNECTED'); }
    finally { monitoring = false; }
  }, 500);
}

async function closeWatch(session) {
  session.watchClosing = true;
  const { page, target, controllerId, binding, watchURL } = session;
  if (!watchURL || !page || page.isClosed() || page.url() !== watchURL) return;
  try {
    await deadline(page.evaluate(watchURL => {
      if (location.href === watchURL) globalThis.__lhomeDebugClosing = true;
    }, watchURL), 500, 'CLOSE_TIMEOUT');
    await verifyService(binding, 1000);
    await deadline(page.evaluate(({ target, controllerId, signal, watchURL }) => {
      if (location.href !== watchURL) return;
      const session = window.CrossDeskSession;
      const config = window.CROSSDESK_CONFIG;
      if (document.body?.dataset.sessionMode !== 'watch' ||
          document.getElementById('transmission-id')?.value !== target ||
          session?.deviceId?.() !== target || session?.hasSession?.() !== true ||
          window.LHomeDeskDevices?.localDeviceId !== controllerId ||
          config?.localDeviceId !== controllerId || config?.signalingUrl !== signal || config?.passwordless !== true ||
          typeof window.disconnect !== 'function') return;
      // This is the same explicit neutral leave used by the official web UI.
      // Do not read or alter a controller's persisted preferences or device policy.
      return window.disconnect(false, { after: 'restore', lockRequest: '', closeChild: false });
    }, { target, controllerId, signal: binding.expected_signal, watchURL }), 1000, 'CLOSE_TIMEOUT');
  } catch { /* Local transport teardown still proceeds; no remote ACK is available. */ }
}

async function connect(args) {
  const { session: token, target, mode } = args;
  requireCondition(typeof token === 'string' && TOKEN.test(token), 'INVALID_SESSION');
  requireCondition(typeof target === 'string' && TARGET.test(target), 'INVALID_TARGET');
  requireCondition(mode === 'ssh' || mode === 'watch', 'INVALID_MODE');
  validateBinding(args);
  requireCondition(createHash('sha256').update(target, 'utf8').digest('hex') !== args.expected_controller, 'SELF_CONNECTION');
  const existing = sessions.get(token);
  if (existing) {
    requireCondition(existing.target === target && existing.mode === mode, 'SESSION_CONFLICT');
    requireCondition(existing.state === 'connected', existing.error || 'SESSION_NOT_CONNECTED');
    return publicState(existing);
  }
  requireCondition(!retired.has(token), 'SESSION_CLOSED');
  requireCondition(!retirementSaturated && sessions.size < MAX_SESSIONS, 'SESSION_LIMIT');
  const binding = { expected_signal: args.expected_signal, expected_controller: args.expected_controller, expected_passwordless: args.expected_passwordless };
  const session = { token, target, mode, state: 'connecting', binding, output: Buffer.alloc(0), start: 0, end: 0, receipts: new Map(), desktopReceipts: new Map() };
  sessions.set(token, session);
  try {
    session.opening = (async () => {
      session.controllerId = await verifyService(binding);
      requireCondition(session.state === 'connecting', 'SESSION_CLOSED');
      Object.assign(session, await ownedPage());
    })();
    await deadline((async () => {
      await session.opening;
      requireCondition(session.state === 'connecting', 'SESSION_CLOSED');
      await (mode === 'ssh' ? connectSSH(session) : connectWatch(session));
    })(), CONNECT_TIMEOUT, 'CONNECT_TIMEOUT');
    requireCondition(session.state === 'connected', session.error || 'SESSION_NOT_CONNECTED');
    return publicState(session);
  } catch (error) {
    const sshFallback = session.page ? 'SSH_LOCAL_PAGE_FAILED' : 'SSH_LOCAL_SETUP_FAILED';
    const code = session.state === 'closed' ? 'SESSION_CLOSED' : session.error || errorCode(error, mode === 'ssh' ? sshFallback : 'WATCH_FAILED');
    await failSession(session, code);
    throw new WorkerError(code);
  }
}

function read(args) {
  const session = lookup(args.session);
  requireCondition(session.mode === 'ssh', 'INVALID_MODE');
  const offset = args.offset === undefined ? session.start : args.offset;
  const limit = args.limit === undefined ? 65536 : args.limit;
  requireCondition(Number.isSafeInteger(offset) && offset >= 0 && offset <= session.end, 'INVALID_OFFSET');
  requireCondition(Number.isSafeInteger(limit) && limit >= 4 && limit <= 65536, 'INVALID_LIMIT');
  let start = Math.max(offset, session.start) - session.start;
  while (start < session.output.length && continuationByte(session.output[start])) start++;
  let end = Math.min(start + limit, session.output.length);
  while (end > start && end < session.output.length && continuationByte(session.output[end])) end--;
  const actualOffset = session.start + start;
  return { ...publicState(session), offset: actualOffset, next_offset: session.start + end,
    end_offset: session.end, dropped: actualOffset - offset, text: session.output.subarray(start, end).toString('utf8') };
}

async function write(args) {
  const session = lookup(args.session);
  requireCondition(session.mode === 'ssh', 'INVALID_MODE');
  const { text, request_id: request } = args;
  requireCondition(typeof request === 'string' && TOKEN.test(request), 'INVALID_REQUEST_ID');
  requireCondition(typeof text === 'string', 'INVALID_INPUT');
  const bytes = Buffer.byteLength(text, 'utf8');
  requireCondition(bytes > 0 && bytes <= MAX_INPUT && Buffer.from(text, 'utf8').toString('utf8') === text, 'INVALID_INPUT');
  const digest = createHash('sha256').update(text, 'utf8').digest('hex');
  const existing = session.receipts.get(request);
  const receipt = (record, duplicate) => ({ session: session.token, request_id: request,
    state: record.state, bytes: record.bytes, duplicate });
  if (existing) {
    requireCondition(existing.digest === digest, 'REQUEST_CONFLICT');
    await existing.completion;
    return receipt(existing, true);
  }
  requireCondition(session.state === 'connected' && !session.pending, 'SESSION_NOT_CONNECTED');
  requireCondition(session.receipts.size < MAX_RECEIPTS, 'REQUEST_LIMIT');
  const record = { digest, bytes, state: 'unknown' };
  session.receipts.set(request, record);
  const ack = new Promise(resolve => { session.pending = { bytes, resolve }; });
  record.completion = (async () => {
    try {
      const didSend = await deadline(session.page.evaluate(text => globalThis.__lhomeDebugSSHSend(text), text), ACK_TIMEOUT, 'INPUT_ACK_UNKNOWN');
      requireCondition(didSend, 'INPUT_ACK_UNKNOWN');
      record.state = await deadline(ack, ACK_TIMEOUT, 'INPUT_ACK_UNKNOWN');
    } catch { finishPending(session, 'unknown'); }
    if (record.state !== 'acknowledged') await failSession(session, 'INPUT_ACK_UNKNOWN');
  })();
  await record.completion;
  return receipt(record, false);
}

async function screenshot(args) {
  const session = lookup(args.session);
  requireCondition(session.mode === 'watch', 'INVALID_MODE');
  requireCondition(session.state === 'connected', 'SESSION_NOT_CONNECTED');
  try {
    requireCondition(await deadline(session.page.evaluate(watchState, session.target), 2000, 'WATCH_DISCONNECTED'), 'WATCH_FRAME_UNAVAILABLE');
    const png = await session.page.locator('#video-container').screenshot({ type: 'png', timeout: 5000 });
    requireCondition(await deadline(session.page.evaluate(watchState, session.target), 2000, 'WATCH_DISCONNECTED') && session.state === 'connected', 'WATCH_FRAME_UNAVAILABLE');
    return { session: session.token, mime_type: 'image/png', data: png.toString('base64'), width: png.readUInt32BE(16), height: png.readUInt32BE(20) };
  } catch (error) {
    await failSession(session, 'WATCH_FRAME_UNAVAILABLE');
    throw new WorkerError(errorCode(error, 'WATCH_FRAME_UNAVAILABLE'));
  }
}

function jpegDimensions(data) {
  requireCondition(data.length >= 4 && data[0] === 0xff && data[1] === 0xd8, 'SSH_FRAME_INVALID');
  let i = 2;
  while (i + 3 < data.length) {
    requireCondition(data[i++] === 0xff, 'SSH_FRAME_INVALID');
    while (data[i] === 0xff) i++;
    const marker = data[i++];
    if (marker === 0xd9 || marker === 0xda) break;
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd7)) continue;
    requireCondition(i + 2 <= data.length, 'SSH_FRAME_INVALID');
    const length = data.readUInt16BE(i);
    requireCondition(length >= 2 && i + length <= data.length, 'SSH_FRAME_INVALID');
    if ([0xc0,0xc1,0xc2,0xc3,0xc5,0xc6,0xc7,0xc9,0xca,0xcb,0xcd,0xce,0xcf].includes(marker)) {
      requireCondition(length >= 8, 'SSH_FRAME_INVALID');
      const height = data.readUInt16BE(i+3), width = data.readUInt16BE(i+5);
      requireCondition(width > 0 && width <= 1920 && height > 0 && height <= 1200, 'SSH_FRAME_INVALID');
      return {width,height};
    }
    i += length;
  }
  throw new WorkerError('SSH_FRAME_INVALID');
}

async function desktopRequest(session, command) {
  requireCondition(session.mode === 'ssh', 'INVALID_MODE');
  requireCondition(session.state === 'connected' && !session.desktopPending, 'SSH_DESKTOP_BUSY');
  const response = new Promise(resolve => { session.desktopPending = { resolve }; });
  try {
    const sent = await deadline(session.page.evaluate(value => globalThis.__lhomeDebugDesktopSend(value), command), ACK_TIMEOUT, 'SSH_DESKTOP_UNKNOWN');
    requireCondition(sent, 'SSH_DESKTOP_UNKNOWN');
    return await deadline(response, DESKTOP_TIMEOUT, 'SSH_DESKTOP_UNKNOWN');
  } catch (error) {
    finishDesktopPending(session, {event:'desktop_error'});
    await failSession(session, 'SSH_DESKTOP_UNKNOWN');
    throw new WorkerError('SSH_DESKTOP_UNKNOWN');
  }
}

async function sshScreenshot(args) {
  const session = lookup(args.session);
  session.desktopFrame = null;
  const response = await desktopRequest(session, {op:'desktop_capture'});
  requireCondition(response.event === 'desktop_frame' && response.desktop, 'SSH_DESKTOP_UNAVAILABLE');
  const frame = response.desktop;
  requireCondition(Number.isSafeInteger(frame.x) && Number.isSafeInteger(frame.y) &&
    Number.isSafeInteger(frame.width) && Number.isSafeInteger(frame.height) &&
    frame.x >= -65536 && frame.x <= 65536 && frame.y >= -65536 && frame.y <= 65536 &&
    frame.width > 0 && frame.width <= 8192 && frame.height > 0 && frame.height <= 8192 &&
    typeof frame.jpeg === 'string' && frame.jpeg.length <= 160000 && /^[A-Za-z0-9+/]*={0,2}$/.test(frame.jpeg), 'SSH_FRAME_INVALID');
  const image = Buffer.from(frame.jpeg, 'base64');
  requireCondition(image.length > 0 && image.length <= 120000 && image.toString('base64') === frame.jpeg, 'SSH_FRAME_INVALID');
  const dimensions = jpegDimensions(image);
  const frameId = randomBytes(16).toString('hex');
  session.desktopFrame = {id:frameId,x:frame.x,y:frame.y,width:frame.width,height:frame.height,
    imageWidth:dimensions.width,imageHeight:dimensions.height};
  return {session:session.token,mime_type:'image/jpeg',data:frame.jpeg,frame_id:frameId,
    width:dimensions.width,height:dimensions.height,desktop_x:frame.x,desktop_y:frame.y,
    desktop_width:frame.width,desktop_height:frame.height};
}

async function sshClick(args) {
  const session = lookup(args.session);
  requireCondition(session.mode === 'ssh', 'INVALID_MODE');
  const {request_id: request, frame_id: frameId, x, y} = args;
  requireCondition(typeof request === 'string' && TOKEN.test(request) && typeof frameId === 'string' &&
    /^[a-f0-9]{32}$/.test(frameId) && Number.isSafeInteger(x) && Number.isSafeInteger(y), 'INVALID_ARGUMENTS');
  const digest = JSON.stringify([frameId,x,y]);
  const existing = session.desktopReceipts.get(request);
  if (existing) {
    requireCondition(existing.digest === digest, 'REQUEST_CONFLICT');
    await existing.completion;
    return {session:session.token,request_id:request,state:existing.state,duplicate:true};
  }
  const frame = session.desktopFrame;
  requireCondition(frame && frame.id === frameId && x >= 0 && x < frame.imageWidth && y >= 0 && y < frame.imageHeight, 'SSH_FRAME_STALE');
  requireCondition(session.desktopReceipts.size < MAX_RECEIPTS, 'REQUEST_LIMIT');
  const point = {x:frame.x + Math.floor(x * frame.width / frame.imageWidth),
    y:frame.y + Math.floor(y * frame.height / frame.imageHeight),origin_x:frame.x,origin_y:frame.y,
    width:frame.width,height:frame.height};
  const record = {digest,state:'unknown'};
  session.desktopReceipts.set(request,record);
  session.desktopFrame = null;
  record.completion = (async () => {
    try { const reply = await desktopRequest(session,{op:'desktop_click',point}); if (reply.event === 'desktop_clicked') record.state='acknowledged'; }
    catch { /* outcome unknown: never replay */ }
    if (record.state !== 'acknowledged') await failSession(session, 'SSH_DESKTOP_UNKNOWN');
  })();
  await record.completion;
  return {session:session.token,request_id:request,state:record.state,duplicate:false};
}

async function close(args) {
  const { session: token } = args;
  requireCondition(typeof token === 'string' && TOKEN.test(token), 'INVALID_SESSION');
  const session = sessions.get(token);
  if (session) {
    session.state = 'closed';
    finishPending(session, 'unknown');
    finishDesktopPending(session, {event:'desktop_error'});
    session.ready?.();
    if (session.mode === 'ssh' && session.page && !session.page.isClosed()) {
      await deadline(session.page.evaluate(() => window.__lhomeDebugSSHClose?.()), 1000, 'CLOSE_TIMEOUT').catch(() => {});
    }
    await releasePage(session);
    requireCondition(!session.page || session.page.isClosed(), 'CLOSE_FAILED');
    retire(token, { ...publicState(session), state: 'closed' });
  } else if (!retired.has(token)) {
    retire(token);
  }
  const result = { session: token, state: 'closed' };
  const reason = retired.get(token)?.error;
  if (['QUEUE_FULL', 'INPUT_QUEUE_FULL', 'PEER_DISCONNECTED', 'SSH_DISCONNECTED'].includes(reason)) {
    result.close_reason = reason;
  }
  const receipt = retired.get(token)?.watch_leave;
  if (receipt) result.watch_leave = receipt;
  return result;
}

async function shutdown() {
  terminating = true;
  let failure;
  try {
    for (const token of [...sessions.keys()]) {
      try { await close({ session: token }); }
      catch (error) { failure = error; }
    }
  } finally {
    if (browserPromise) {
      const instance = await browserPromise.catch(() => null);
      if (instance?.isConnected()) await instance.close();
    }
  }
  if (failure) throw new WorkerError('CLOSE_FAILED');
  return { state: 'closed' };
}

async function dispatch(op, args) {
  requireCondition(args && typeof args === 'object' && !Array.isArray(args), 'INVALID_ARGUMENTS');
  switch (op) {
    case 'status':
      if (args.session !== undefined) {
        requireCondition(typeof args.session === 'string' && TOKEN.test(args.session), 'INVALID_SESSION');
        return sessions.has(args.session) ? publicState(sessions.get(args.session)) : retired.get(args.session) || { session: args.session, state: 'closed' };
      }
      await browser();
      return { state: 'ready', sessions: [...sessions.values()].map(publicState) };
    case 'devices': return devices(args);
    case 'connect': return connect(args);
    case 'read': return read(args);
    case 'write': return write(args);
    case 'screenshot': return screenshot(args);
    case 'ssh_screenshot': return sshScreenshot(args);
    case 'ssh_click': return sshClick(args);
    case 'close': return close(args);
    case 'shutdown': return shutdown();
    default: throw new WorkerError('UNKNOWN_OPERATION');
  }
}

const input = readline.createInterface({ input: process.stdin, crlfDelay: Infinity, terminal: false });
async function main() {
  const jobs = new Set();
  const run = async request => {
    let response;
    try { response = { id: request.id, ok: true, result: await dispatch(request.op, request.args) }; }
    catch (error) { response = { id: request.id, ok: false, error: errorCode(error) }; }
    process.stdout.write(JSON.stringify(response) + '\n');
  };
  try {
    for await (const line of input) {
      let request;
      try { request = JSON.parse(line); } catch { continue; }
      if (!request || !['number', 'string'].includes(typeof request.id)) continue;
      if (terminating) break;
      const job = run(request);
      jobs.add(job);
      void job.finally(() => jobs.delete(job));
      if (request.op === 'shutdown') break;
    }
  } finally {
    input.close();
    if (!terminating) await shutdown().catch(() => {});
    await Promise.allSettled(jobs);
  }
}
process.once('SIGTERM', () => { void shutdown().finally(() => process.exit(0)); });
process.once('SIGINT', () => { void shutdown().finally(() => process.exit(0)); });
void main().catch(() => { process.exitCode = 1; });
