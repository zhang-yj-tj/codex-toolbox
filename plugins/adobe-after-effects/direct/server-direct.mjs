import { readdir, readFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { randomUUID } from 'node:crypto';

const MAX_BYTES = 262144;

function failure(code, message, unknown = false) {
  return { ok: false, code, execution: unknown ? 'unknown' : 'not_dispatched', message };
}

function output(value) {
  return { ...(value.ok ? {} : { isError: true }), content: [{ type: 'text', text: JSON.stringify(value) }] };
}

async function fetchJSON(url, opts) {
  const res = await fetch(url, opts);
  const reader = res.body.getReader();
  const chunks = [];
  let size = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > MAX_BYTES) throw Error('Oversized direct response');
      chunks.push(value);
    }
    return JSON.parse(Buffer.concat(chunks).toString('utf8'));
  } finally {
    await reader.cancel().catch(() => {});
  }
}

async function trustedRecord(file, port) {
  try {
    const record = JSON.parse((await readFile(join(dirname(file), 'instances', `${port}.json`), 'utf8')).replace(/^\uFEFF/, ''));
    if (!record || record.listening !== true || record.port !== port || !Number.isInteger(record.pid) || record.pid < 1 ||
        typeof record.version !== 'string' || !record.version || typeof record.startedAt !== 'string' || !Number.isFinite(Date.parse(record.startedAt)) ||
        !['AEFT','After Effects','Adobe After Effects'].includes(record.host?.appName)) return null;
    process.kill(record.pid, 0);
    return {port: record.port, pid: record.pid, version: record.version, startedAt: record.startedAt};
  } catch (_) { return null; }
}

function sameRecord(a,b) {
  return a && b && a.port === b.port && a.pid === b.pid && a.version === b.version && a.startedAt === b.startedAt;
}

function matchesHealth(health,record) {
  return health?.name === 'aemcp-bridge' && health.ok === true && sameRecord(health,record) && ['AEFT','After Effects','Adobe After Effects'].includes(health.host?.appName);
}

async function discoverTrustedInstances(file, requestedPort) {
  const dir = join(dirname(file),'instances');
  const names = requestedPort === undefined ? await readdir(dir) : [`${requestedPort}.json`];
  const ports = names.filter(name => /^[1-9]\d{0,4}\.json$/.test(name)).map(name => Number(name.split('.')[0])).filter(port => port <= 65535);
  if (ports.length > 128) throw Error('Too many Surehand instance records');
  const result = await Promise.all(ports.map(async port => {
    const record = await trustedRecord(file, port);
    if (!record) return null;
    try {
      const health = await fetchJSON(`http://127.0.0.1:${port}/health`, {signal: AbortSignal.timeout(1000), redirect: 'error'});
      return matchesHealth(health, record) ? record : null;
    } catch (_) { return null; }
  }));
  return result.filter(Boolean);
}

async function currentConfig(configPath,loadConfig) {
  const file = configPath();
  const disk = JSON.parse((await readFile(file,'utf8')).replace(/^\uFEFF/,''));
  const upstream = loadConfig();
  if (!disk || typeof disk.token !== 'string' || !disk.token || disk.token !== upstream.token || upstream.unreadable) throw Error('Surehand config unavailable');
  return {file, cfg: disk};
}

function sameConfig(a,b) { return a.file === b.file && a.cfg.token === b.cfg.token; }

export function registerDirectTools(server, { z, configPath, loadConfig }) {
  const port = z.number().int().min(1).max(65535).optional().describe('Surehand AE bridge port. Required when more than one live AE instance is present.');
  const opaque = {readOnlyHint: false, destructiveHint: true, idempotentHint: false, openWorldHint: false};
  const read = {readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false};
  const field = z.string().regex(/^[A-Za-z_][A-Za-z0-9_]{0,63}$/);
  const event = z.string().regex(/^[A-Za-z][A-Za-z0-9_.-]{1,159}$/);
  const body = z.record(z.string(), z.unknown());
  const peer = z.object({
    extensionId: event,
    readyRequestEvent: event, readyReplyEvent: event, requestEvent: event, replyEvent: event,
    correlationField: field, targetField: field, readyField: field, successField: field,
  }).describe('Exact published vendor protocol. Response must echo correlation, identify the bridge as target, and come from the selected extension; readiness/success are boolean true.');

  async function call(action, args, extra) {
    let sent = false;
    let id;
    try {
      const info = await currentConfig(configPath,loadConfig);
      const cfg = info.cfg;
      const currentFile = info.file;
      const instances = await discoverTrustedInstances(currentFile,args.surehandPort);
      const chosen = args.surehandPort === undefined ? (instances.length === 1 ? instances[0] : null) : instances.find(i => i.port === args.surehandPort);
      if (!chosen) return output(failure(instances.length > 1 ? 'INSTANCE_AMBIGUOUS' : 'INSTANCE_UNAVAILABLE',
        'Select a verified live AE instance by Surehand port. Available ports: ' + instances.map(i => i.port).join(', ')));
      if (!sameConfig(info,await currentConfig(configPath,loadConfig)) || !sameRecord(chosen,await trustedRecord(currentFile,chosen.port))) {
        return output(failure('INSTANCE_UNAVAILABLE','Surehand instance registration or authentication changed before credential transmission.'));
      }
      const headers = {authorization: `Bearer ${cfg.token}`};
      const health = await fetchJSON(`http://127.0.0.1:${chosen.port}/health`, {headers, signal: AbortSignal.timeout(1000), redirect: 'error'});
      if (!matchesHealth(health,chosen) || health.authorized !== true || health.configProblem ||
          !Object.hasOwn(health, 'paused') || !['full','ask','read-only'].includes(health.permissionMode)) {
        return output(failure('MODE_UNAVAILABLE', 'Matching live Surehand mode, pause and authentication could not be verified.'));
      }
      if (health.paused) return output(failure('PAUSED', 'Paused in the Surehand panel.'));
      const modifying = action === 'call' || action === 'open';
      if (modifying && health.permissionMode !== 'full') return output(failure(health.permissionMode === 'ask' ? 'ASK_UNSUPPORTED' : 'READ_ONLY', 'Opaque CEP operations are unavailable under this Surehand mode.'));
      if (modifying && cfg.permissions?.allowShell === false) return output(failure('SHELL_RESTRICTED', 'Opaque CEP operations cannot enforce the disabled Surehand shell setting.'));
      const record = JSON.parse(await readFile(join(dirname(currentFile), 'codex-cep-direct', `${chosen.port}.json`), 'utf8'));
      if (record.version !== 1 || !/^[a-f0-9]{32}$/.test(record.identity) || !Number.isInteger(record.port) || record.port < 1 || record.port > 65535 ||
          record.surehandPort !== chosen.port || record.surehandPid !== health.pid || record.surehandVersion !== chosen.version || record.surehandStartedAt !== chosen.startedAt) {
        return output(failure('COMPANION_UNAVAILABLE', 'Companion registration does not match the selected Surehand instance.'));
      }
      const identity = await fetchJSON(`http://127.0.0.1:${record.port}/v1/identity`, {signal: AbortSignal.timeout(1000), redirect: 'error'});
      if (identity?.ok !== true || identity.version !== 1 || identity.identity !== record.identity || identity.surehandPort !== chosen.port ||
          identity.surehandPid !== chosen.pid || identity.surehandVersion !== chosen.version || identity.surehandStartedAt !== chosen.startedAt ||
          !sameConfig(info,await currentConfig(configPath,loadConfig)) || !sameRecord(chosen,await trustedRecord(currentFile,chosen.port))) {
        return output(failure('COMPANION_UNAVAILABLE', 'Companion identity or Surehand registration changed before credential transmission.'));
      }
      const timeoutMs = action === 'call' ? (args.timeoutSeconds ?? 10) * 1000 : 4000;
      id = randomUUID();
      const payload = JSON.stringify({...args, action, id, identity: record.identity, bridge: chosen, deadline: Date.now() + timeoutMs});
      if (Buffer.byteLength(payload) > MAX_BYTES) return output(failure('REQUEST_TOO_LARGE', 'CEP request exceeds 256 KiB.'));
      if (extra?.signal?.aborted) return output(failure('CANCELLED', 'Cancelled before direct dispatch.'));
      const timeoutSignal = AbortSignal.timeout(timeoutMs + 500);
      const signal = extra?.signal ? AbortSignal.any([timeoutSignal, extra.signal]) : timeoutSignal;
      sent = true;
      const response = await fetchJSON(`http://127.0.0.1:${record.port}/v1`, {method: 'POST', headers: {...headers, 'content-type': 'application/json'}, body: payload, signal, redirect: 'error'});
      if (!response || typeof response.ok !== 'boolean' || typeof response.execution !== 'string') throw Error('Invalid direct response');
      return output({...response, requestId: id, surehandPort: chosen.port});
    } catch (_) {
      if (sent) return output({...failure('DIRECT_RESULT_UNKNOWN', 'Companion response lost or unreadable. Check actual target state before another operation; never replay or fall back automatically.', true), requestId: id});
      return output(failure('COMPANION_UNAVAILABLE', 'The matching CEP companion or live Surehand bridge is unavailable. No operation event sent.'));
    }
  }

  server.registerTool('ae_cep_status', {title: 'AE CEP direct status', description: 'Verify the independent CEP companion against the live Surehand instance and permissions. No ExtendScript.', inputSchema: {surehandPort: port}, annotations: read}, (args, extra) => call('status', args, extra));
  server.registerTool('ae_cep_extensions', {title: 'List AE CEP extensions', description: 'Read extension IDs and names from Adobe CEP getExtensions for a verified AE instance; the listing alone does not prove a vendor extension is ready to receive commands.', inputSchema: {surehandPort: port}, annotations: read}, (args, extra) => call('extensions', args, extra));
  server.registerTool('ae_cep_open_extension', {title: 'Explicitly open third-party AE CEP extension', description: 'Ask Adobe CEP to open the explicitly selected extension. May activate its visible window, so only use when the user requested its visible opening. No automatic opening. Successful response means opening was requested, not that the extension is ready.', inputSchema: {surehandPort: port, extensionId: event, allowVisibleOpen: z.literal(true)}, annotations: opaque}, (args, extra) => call('open', args, extra));
  server.registerTool('ae_cep_call', {title: 'Invoke a third-party AE CEP event protocol', description: 'No JSX. Uses the documented vendor event names and JSON contract in the selected AE instance. Performs a correlated readiness exchange, rechecks live Surehand permissions, then dispatches one APPLICATION-scoped operation event and waits for matching acknowledgement. Unknown outcome or denied mode must not be replayed or switched to another edit backend. Never put credentials into broadcast payloads.', inputSchema: {surehandPort: port, protocol: peer, readyPayload: body.optional(), payload: body.optional(), timeoutSeconds: z.number().int().min(4).max(30).optional()}, annotations: opaque}, (args, extra) => call('call', args, extra));
  server.registerTool('ae_native_effects_status', {title: 'AE native effect bridge availability', description: 'Check whether an independently built native AEGP effects backend is shipped. A source-only candidate is not an available backend.', inputSchema: {}, annotations: read}, async () => output({ok: true, available: false, execution: 'not_dispatched', reason: 'The Adobe C++ SDK was unavailable at build time; no AEGP effects binary is shipped. Use an explicit supported Surehand ae_apply_effect/ae_get_effect_params or ae_call fallback if permitted and no prior operation may have changed the project.'}));
}
