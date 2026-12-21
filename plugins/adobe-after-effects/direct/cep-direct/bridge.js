/* This application-scoped CEP peer uses Adobe's CSEvent APIs, with no JSX. */
(function (root) {
  'use strict';
  var ID = 'org.codextoolbox.ae.direct.bridge';
  var HELLO = 'com.surehand.ae.hello';
  var WELCOME = 'com.surehand.ae.welcome';
  var BRIDGE_ID = 'com.aemcp.bridge';
  var MAX_BYTES = 262144;
  var EVENT_NAME = /^[A-Za-z][A-Za-z0-9_.-]{1,159}$/;
  var FIELD = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;

  function fail(code, message, dispatched) {
    return { ok: false, code: code, message: message, dispatched: !!dispatched,
      execution: dispatched ? 'unknown' : 'not_dispatched' };
  }

  function configPath(fs, path, os, env) {
    var fresh = path.join(os.homedir(), '.surehand', 'ae', 'config.json');
    var legacy = path.join(os.homedir(), '.aemcp', 'config.json');
    return env.SUREHAND_AE_CONFIG || env.AEMCP_CONFIG || (!fs.existsSync(fresh) && fs.existsSync(legacy) ? legacy : fresh);
  }

  function readConfig(fs, file) {
    try {
      var cfg = JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
      if (!cfg || typeof cfg !== 'object' || Array.isArray(cfg) || typeof cfg.token !== 'string' || !cfg.token) throw Error();
      return cfg;
    } catch (_) { return null; }
  }

  function sameToken(crypto, got, expected) {
    if (typeof expected !== 'string' || !expected || typeof got !== 'string') return false;
    // Accept exactly one Bearer scheme, one separating space and the RFC 6750 token68 alphabet.
    var match = /^Bearer ([A-Za-z0-9._~+\/-]+=*)$/.exec(got);
    if (!match || match[0] !== got) return false;
    var a = Buffer.from(match[1], 'ascii'), b = Buffer.from(expected, 'utf8');
    return a.length === b.length && crypto.timingSafeEqual(a, b);
  }

  function getHealth(http, port, token) {
    return new Promise(function (resolve) {
      var timer, settled = false;
      function finish(value) { if (settled) return; settled = true; clearTimeout(timer); resolve(value); }
      var headers = token ? {authorization: `Bearer ${token}`} : {};
      var request = http.get({hostname: '127.0.0.1', port: port, path: '/health', headers: headers}, function (res) {
        var chunks = [], size = 0;
        res.on('data', function (chunk) {
          size += chunk.length;
          if (size > MAX_BYTES) request.destroy();
          else chunks.push(chunk);
        });
        res.on('end', function () {
          try { finish(res.statusCode === 200 ? JSON.parse(Buffer.concat(chunks).toString('utf8')) : null); } catch (_) { finish(null); }
        });
        res.on('error', function () { finish(null); });
      });
      timer = setTimeout(function () { request.destroy(); finish(null); }, 700);
      request.on('error', function () { finish(null); });
    });
  }

  function checkMode(cfg, health, write) {
    if (!cfg || !health || health.ok !== true || health.name !== 'aemcp-bridge' || health.authorized !== true || health.configProblem ||
        !Object.prototype.hasOwnProperty.call(health, 'paused') || !health.host || ['AEFT','After Effects','Adobe After Effects'].indexOf(health.host.appName) < 0) {
      return fail('MODE_UNAVAILABLE', 'Live Surehand permissions could not be verified.');
    }
    var mode = (cfg.permissions || {}).mode || 'full';
    if (health.paused || cfg.paused) return fail('PAUSED', 'Paused in the Surehand panel.');
    if (['full', 'ask', 'read-only'].indexOf(mode) < 0 || health.permissionMode !== mode) {
      return fail('MODE_UNAVAILABLE', 'Surehand settings and live mode disagree.');
    }
    if (write && mode !== 'full') return fail(mode === 'ask' ? 'ASK_UNSUPPORTED' : 'READ_ONLY',
      'This direct operation can modify AE or invoke opaque extension behavior. Surehand ' + mode + ' mode does not authorize it.');
    if (write && cfg.permissions && cfg.permissions.allowShell === false) {
      return fail('SHELL_RESTRICTED', 'Opaque extension calls cannot enforce Surehand’s disabled shell setting.');
    }
    return null;
  }

  function parseEvent(event) {
    try {
      if (typeof event.data !== 'string' || Buffer.byteLength(event.data) > MAX_BYTES) return null;
      return JSON.parse(event.data);
    } catch (_) { return null; }
  }

  function dispatch(cep, type, payload) {
    // CSEvent.extensionId identifies the sender. APPLICATION is a broadcast scope;
    // the receiving extension must filter the negotiated target field itself.
    cep.dispatchEvent({type: type, scope: 'APPLICATION', appId: 'AEFT', extensionId: ID, data: JSON.stringify(payload)});
  }

  function extensionList(cep) {
    var list = JSON.parse(cep.getExtensions());
    if (!Array.isArray(list)) throw Error('CEP returned an invalid extension list.');
    return list.map(function (e) { return { id: e.id, name: e.name, version: e.version || null }; });
  }

  function reserved(s) { return /^(com\.adobe\.|com\.surehand\.|com\.aemcp(?:\.|$)|org\.codextoolbox\.)/i.test(s); }
  function validField(s) { return typeof s === 'string' && FIELD.test(s) && ['__proto__', 'prototype', 'constructor'].indexOf(s) < 0; }

  function validateProtocol(p) {
    if (!p || typeof p !== 'object' || !EVENT_NAME.test(p.extensionId) || reserved(p.extensionId)) return false;
    var events = [p.readyRequestEvent, p.readyReplyEvent, p.requestEvent, p.replyEvent];
    var fields = [p.correlationField, p.targetField, p.readyField, p.successField];
    return events.every(function (v) { return typeof v === 'string' && EVENT_NAME.test(v) && !reserved(v); }) && new Set(events).size === events.length &&
      fields.every(validField) && new Set(fields).size === fields.length;
  }

  function requestEvent(cep, p, eventType, replyType, id, payload, timeoutMs) {
    var data = Object.assign(Object.create(null), payload);
    data[p.correlationField] = id;
    data[p.targetField] = p.extensionId;
    return new Promise(function (resolve) {
      var finished = false, sent = false, timer;
      function finish(result) {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        try { cep.removeEventListener(replyType, listener); } catch (_) {}
        resolve(result);
      }
      function listener(event) {
        var reply = parseEvent(event);
        if (event.extensionId !== p.extensionId || !reply || typeof reply !== 'object' || Array.isArray(reply) ||
            reply[p.correlationField] !== id || reply[p.targetField] !== ID) return;
        finish({ok: true, reply: reply});
      }
      try {
        cep.addEventListener(replyType, listener);
        timer = setTimeout(function () { finish(fail('TIMEOUT', 'No matching CEP response before the deadline.', sent)); }, timeoutMs);
        sent = true;
        dispatch(cep, eventType, data);
      } catch (_) { finish(fail('CEP_DISPATCH_FAILED', 'CEP event could not be verified as delivered.', sent)); }
    });
  }

  function createCompanion(opts) {
    var cep = opts.cep, fs = opts.fs, path = opts.path, os = opts.os, http = opts.http, crypto = opts.crypto, env = opts.env;
    var identity = crypto.randomBytes(16).toString('hex');
    var signed = null, registration = null, server = null, heartbeat = null, active = false, busy = false;
    var checking = false, discoveryInProgress = false, misses = 0;
    var seen = new Map();

    function currentConfig() {
      var file = configPath(fs, path, os, env);
      return {file: file, cfg: readConfig(fs, file)};
    }

    function signedRecord(file, candidate) {
      try {
        var registry = path.join(path.dirname(file), 'instances', String(candidate.port) + '.json');
        var record = JSON.parse(fs.readFileSync(registry, 'utf8').replace(/^\uFEFF/, ''));
        if (!record || record.listening !== true || record.port !== candidate.port || record.pid !== candidate.pid ||
            record.version !== candidate.version || (candidate.startedAt && record.startedAt !== candidate.startedAt) ||
            typeof record.startedAt !== 'string' || !Number.isFinite(Date.parse(record.startedAt)) ||
            !record.host || ['AEFT','After Effects','Adobe After Effects'].indexOf(record.host.appName) < 0) return null;
        opts.process.kill(record.pid, 0); // Reject stale process IDs before transmitting any credential.
        return {port: record.port, pid: record.pid, version: record.version, startedAt: record.startedAt};
      } catch (_) { return null; }
    }

    async function authenticatedProbe(info, bridge, knownPublicHealth) {
      var record = signedRecord(info.file, bridge);
      if (!record || !info.cfg) return null;
      // Upstream public /health reveals identity without a token. Bind it to the trusted local record first.
      var publicHealth = knownPublicHealth || await getHealth(http, bridge.port, null);
      var fresh = currentConfig();
      if (!identifiesBridge(publicHealth, record) || !fresh.cfg || fresh.file !== info.file || fresh.cfg.token !== info.cfg.token || !signedRecord(fresh.file, record)) return null;
      var authenticated = await getHealth(http, bridge.port, info.cfg.token);
      return identifiesBridge(authenticated, record) ? authenticated : null;
    }

    async function gate(write, expectedBridge) {
      var info = currentConfig();
      var bridge = signed;
      if (!bridge || !expectedBridge || bridge.port !== expectedBridge.port || bridge.pid !== expectedBridge.pid || bridge.version !== expectedBridge.version ||
          bridge.startedAt !== expectedBridge.startedAt) return fail('INSTANCE_UNAVAILABLE', 'Matching Surehand AE instance not confirmed.');
      if (!info.cfg) return fail('MODE_UNAVAILABLE', 'Surehand configuration unavailable.');
      var health = await authenticatedProbe(info, bridge);
      if (!health || health.pid !== bridge.pid || health.port !== bridge.port || signed !== bridge) return fail('INSTANCE_UNAVAILABLE', 'Matching Surehand AE instance could not be verified.');
      if (write && (health.busy || health.waitingForAE || health.pendingApprovals)) return fail('BUSY', 'Surehand AE is busy or waiting for approval.');
      var fresh = currentConfig();
      if (!fresh.cfg || fresh.file !== info.file || fresh.cfg.token !== info.cfg.token || !signedRecord(fresh.file, bridge)) return fail('MODE_UNAVAILABLE', 'Surehand configuration or live instance changed during permission verification.');
      return checkMode(fresh.cfg, health, write);
    }

    async function execute(body) {
      if (!body || body.identity !== identity || !/^[a-f0-9-]{36}$/.test(body.id) || !Number.isFinite(body.deadline) || body.deadline <= Date.now() || body.deadline > Date.now() + 35000) {
        return fail('INVALID_REQUEST', 'Invalid, stale or mismatched companion request.');
      }
      if (seen.has(body.id)) return fail('DUPLICATE', 'Request ID was already accepted; inspect its prior result.');
      seen.forEach(function (expires, id) { if (expires < Date.now()) seen.delete(id); });
      if (seen.size >= 4096) return fail('BUSY', 'Too many recent requests.');
      seen.set(body.id, body.deadline + 60000);
      if (busy) return fail('BUSY', 'Another direct operation is in progress.');
      busy = true;
      var write = body.action !== 'extensions' && body.action !== 'status';
      var expected = body.bridge;
      var dispatched = false;
      try {
        var refusal = await gate(write, expected);
        if (refusal) return refusal;
        if (Date.now() >= body.deadline) return fail('TIMEOUT', 'Request expired before dispatch.');
        if (body.action === 'status') return {ok: true, execution: 'completed', value: {transport: 'CEP APPLICATION CSEvent', bridgePort: expected.port, nativeAvailable: false}};
        if (body.action === 'extensions') return {ok: true, execution: 'completed', value: extensionList(cep)};
        if (body.action === 'open') {
          if (body.allowVisibleOpen !== true) return fail('INVALID_REQUEST', 'Opening a visible extension must be explicitly requested.');
          if (typeof body.extensionId !== 'string' || reserved(body.extensionId) || !extensionList(cep).some(function (e) { return e.id === body.extensionId; })) return fail('NOT_FOUND', 'Requested third-party CEP extension is not listed.');
          // Explicit tool only. Adobe may display/activate the target. No implicit opens.
          dispatched = true;
          try { cep.requestOpenExtension(body.extensionId, ''); } catch (_) { return fail('CEP_OPEN_FAILED', 'CEP open request failed with unknown outcome.', true); }
          return {ok: true, dispatched: true, execution: 'open_requested', value: {extensionId: body.extensionId, ready: false}};
        }
        if (body.action !== 'call' || !validateProtocol(body.protocol)) return fail('INVALID_PROTOCOL', 'Protocol must identify distinct vendor events and correlation/target/readiness/success fields.');
        var p = body.protocol;
        if (!extensionList(cep).some(function (e) { return e.id === p.extensionId; })) return fail('NOT_FOUND', 'Target extension is not listed by this AE instance.');
        var remaining = body.deadline - Date.now();
        if (remaining <= 0) return fail('TIMEOUT', 'Request expired before readiness probe.');
        var ready = await requestEvent(cep, p, p.readyRequestEvent, p.readyReplyEvent, body.id + '-ready', body.readyPayload || {}, Math.min(remaining, 3000));
        if (!ready.ok || ready.reply[p.readyField] !== true) return fail('NOT_READY', 'No positive correlated readiness acknowledgement. Operation event was not sent.');
        refusal = await gate(true, expected);
        if (refusal) return refusal;
        remaining = body.deadline - Date.now();
        if (remaining <= 0) return fail('TIMEOUT', 'Request expired before operation dispatch.');
        dispatched = true;
        var result = await requestEvent(cep, p, p.requestEvent, p.replyEvent, body.id, body.payload || {}, remaining);
        if (!result.ok) return result;
        if (result.reply[p.successField] === true) return {ok: true, dispatched: true, execution: 'acknowledged', verifiedHostMutation: false, valueTrust: 'extension_report_untrusted', value: result.reply};
        // Even an explicit error acknowledgment cannot prove the vendor made no partial changes.
        return {ok: false, code: 'VENDOR_ERROR', dispatched: true, execution: 'unknown', verifiedHostMutation: false, valueTrust: 'extension_report_untrusted', message: 'Target acknowledged an error; inspect for partial changes.', value: result.reply};
      } catch (_) { return fail('CEP_FAILED', 'CEP companion could not complete the request.', dispatched); }
      finally { busy = false; }
    }

    function writeRegistration() {
      if (!signed || !server || !server.address()) return;
      var file = path.join(path.dirname(currentConfig().file), 'codex-cep-direct', String(signed.port) + '.json');
      if (registration && registration !== file) clearRegistration();
      fs.mkdirSync(path.dirname(file), {recursive: true});
      var tmp = file + '.' + identity + '.tmp';
      fs.writeFileSync(tmp, JSON.stringify({version: 1, identity: identity, port: server.address().port, surehandPort: signed.port, surehandPid: signed.pid, surehandVersion: signed.version, surehandStartedAt: signed.startedAt}), {mode: 384});
      try { fs.renameSync(tmp, file); } catch (e) { try { fs.unlinkSync(tmp); } catch (_) {} throw e; }
      registration = file;
    }

    function clearRegistration() {
      if (!registration) return;
      try { if (JSON.parse(fs.readFileSync(registration, 'utf8')).identity === identity) fs.unlinkSync(registration); } catch (_) {}
      registration = null;
    }

    function identifiesBridge(health, bridge) {
      return health && health.ok === true && health.name === 'aemcp-bridge' && health.port === bridge.port && health.pid === bridge.pid &&
        health.version === bridge.version && health.startedAt === bridge.startedAt && health.host &&
        ['AEFT','After Effects','Adobe After Effects'].indexOf(health.host.appName) >= 0;
    }

    async function verifyWelcome(candidate) {
      if (!active || signed || discoveryInProgress) return;
      discoveryInProgress = true;
      try {
        var info = currentConfig();
        if (!info.cfg) return;
        var record = signedRecord(info.file, candidate);
        if (!record) return;
        var health = await authenticatedProbe(info, record);
        var fresh = currentConfig();
        if (!active || signed || !fresh.cfg || fresh.file !== info.file || fresh.cfg.token !== info.cfg.token ||
            !signedRecord(fresh.file, record) || !identifiesBridge(health, record) || health.authorized !== true) return;
        signed = record;
        misses = 0;
        try { writeRegistration(); } catch (_) {}
      } catch (_) {} finally { discoveryInProgress = false; }
    }

    function welcome(event) {
      // Surehand's existing APPLICATION welcome also contains its approval field. Retain and verify
      // only the routing metadata; do not persist, return, use or forward that approval field.
      if (!active || signed || discoveryInProgress || event.extensionId !== BRIDGE_ID) return;
      var value = parseEvent(event);
      if (!value || !Number.isInteger(value.port) || value.port < 1 || value.port > 65535 || !Number.isInteger(value.pid) || value.pid < 1 || typeof value.version !== 'string' || !value.version) return;
      var candidate = {port: value.port, pid: value.pid, version: value.version};
      if (!signedRecord(currentConfig().file,candidate)) return;
      void verifyWelcome(candidate);
    }

    function discover() {
      if (active && !signed && !discoveryInProgress && currentConfig().cfg) {
        try { dispatch(cep, HELLO, {}); } catch (_) {}
      }
    }

    async function checkConnection() {
      if (!active || checking) return;
      if (!signed) { discover(); return; }
      var bridge = signed, info = currentConfig();
      // Configuration problems are a permission refusal, not evidence that the running instance disappeared.
      if (!info.cfg) return;
      checking = true;
      try {
        // Poll the known identity without credentials even if its registry is momentarily unreadable.
        var publicHealth = await getHealth(http, bridge.port, null);
        if (!active || bridge !== signed) return;
        if (identifiesBridge(publicHealth, bridge)) {
          misses = 0;
          var health = await authenticatedProbe(info, bridge, publicHealth);
          if (!active || bridge !== signed || !health) return;
          if (health.authorized === true && (!registration || !fs.existsSync(registration) || path.dirname(currentConfig().file) !== path.dirname(path.dirname(registration)))) {
            try { writeRegistration(); } catch (_) {}
          }
          return;
        }
        // Two bounded, non-overlapping failed health probes establish a lost binding. Re-discover via CEP,
        // never as part of executing or retrying an outstanding vendor operation.
        if (++misses < 2) return;
        clearRegistration();
        signed = null;
        misses = 0;
        discover();
      } catch (_) {} finally { checking = false; }
    }

    function start() {
      if (active) return;
      active = true;
      cep.addEventListener(WELCOME, welcome);
      server = http.createServer(function (req, res) {
        function send(result, status) { if (!res.destroyed) { res.writeHead(status || 200, {'content-type': 'application/json'}); res.end(JSON.stringify(result)); } }
        if (req.method === 'GET' && req.url === '/v1/identity') {
          req.resume();
          if (!signed || !registration) { send({ok: false}, 503); return; }
          send({ok: true, identity: identity, version: 1, surehandPort: signed.port, surehandPid: signed.pid, surehandVersion: signed.version, surehandStartedAt: signed.startedAt});
          return;
        }
        var cfg = currentConfig().cfg;
        if (req.method !== 'POST' || req.url !== '/v1' || !sameToken(crypto, req.headers.authorization, cfg && cfg.token)) {
          req.resume(); send(fail('AUTH', 'Companion request refused.'), 403); return;
        }
        var chunks = [], bytes = 0;
        req.setTimeout(1000, function () { req.destroy(); });
        req.on('error', function () {});
        req.on('data', function (chunk) { bytes += chunk.length; if (bytes <= MAX_BYTES) chunks.push(chunk); else req.destroy(); });
        req.on('end', async function () {
          req.setTimeout(0);
          var body;
          try { body = JSON.parse(Buffer.concat(chunks).toString('utf8')); } catch (_) { send(fail('INVALID_REQUEST', 'Invalid JSON.'), 400); return; }
          send(await execute(body));
        });
      });
      server.on('error', function () { stop(); });
      server.on('close', clearRegistration);
      server.listen(0, '127.0.0.1', discover);
      // The live binding is polled over authenticated loopback health; do not stimulate further CEP welcome broadcasts while healthy.
      heartbeat = setInterval(function () { void checkConnection(); }, 3000);
    }

    function stop() {
      active = false; clearInterval(heartbeat); clearRegistration(); signed = null; cep.removeEventListener(WELCOME, welcome);
      if (server && server.listening) server.close();
    }
    return {start: start, stop: stop};
  }

  function start(window) {
    var req = window.cep_node && window.cep_node.require || window.require;
    var host = JSON.parse(window.__adobe_cep__.getHostEnvironment());
    if ((host.appId || host.appName) !== 'AEFT') return;
    var companion = createCompanion({cep: window.__adobe_cep__, fs: req('fs'), os: req('os'), path: req('path'), http: req('http'), crypto: req('crypto'), env: req('process').env, process: req('process')});
    companion.start();
    window.addEventListener('unload', companion.stop);
  }

  var api = {start: start, createCompanion: createCompanion};
  if (typeof module !== 'undefined' && module.exports) module.exports = Object.assign({sameToken: sameToken}, api);
  if (root) root.AeDirect = api;
})(typeof window === 'undefined' ? null : window);
