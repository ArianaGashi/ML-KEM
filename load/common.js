// Shared helpers for the k6 experiments (loaded by e2e-sequential.js and concurrency.js).
import http from 'k6/http';
import exec from 'k6/execution';
import { Trend, Counter } from 'k6/metrics';

export const BASE_URL = __ENV.BASE_URL || 'https://127.0.0.1:7123';
export const API = `${BASE_URL}/api/PostQuantumCrypto`;
export const LEVEL = __ENV.LEVEL || 'MLKem768';
// Same short plaintext for every request so payload size depends only on the ML-KEM parameter set.
export const MESSAGE = 'Post-quantum readiness benchmark message (ML-KEM + AES-GCM).';

// Server-side decomposition (milliseconds), parsed from the W3C Server-Timing header.
export const srvTotal = new Trend('srv_total', true);
export const srvSvc = new Trend('srv_svc', true);
export const srvKem = new Trend('srv_kem', true);
export const kemShare = new Trend('kem_share_pct');
export const missingTiming = new Counter('server_timing_missing');

export function fetchPublicKey() {
  const res = http.get(`${API}/keys/${LEVEL}`, { responseType: 'text', tags: { phase: 'setup' } });
  if (res.status !== 200) throw new Error(`key generation failed: ${res.status} ${res.body}`);
  return res.json('publicKeyBase64');
}

export function encrypt(publicKey, phase) {
  // Per-request identifier in metadata (high-cardinality safe) so raw samples can be joined per request.
  exec.vu.metrics.metadata.req = `${exec.vu.idInTest}-${exec.vu.iterationInScenario}`;
  const res = http.post(
    `${API}/encrypt`,
    JSON.stringify({ text: MESSAGE, receiverPublicKeyBase64: publicKey, level: LEVEL }),
    { headers: { 'Content-Type': 'application/json' }, tags: { phase, level: LEVEL } },
  );
  recordServerTiming(res, phase);
  return res;
}

function recordServerTiming(res, phase) {
  const header = res.headers['Server-Timing'];
  if (!header) {
    if (res.status === 200) missingTiming.add(1, { phase });
    return;
  }
  const m = {};
  for (const part of header.split(',')) {
    const [name, dur] = part.trim().split(';dur=');
    m[name] = parseFloat(dur);
  }
  const tags = { phase, level: LEVEL };
  if (m.total !== undefined) srvTotal.add(m.total, tags);
  if (m.svc !== undefined) srvSvc.add(m.svc, tags);
  if (m.kem !== undefined) {
    srvKem.add(m.kem, tags);
    if (res.timings.duration > 0) kemShare.add((m.kem / res.timings.duration) * 100, tags);
  }
}

export function summaryWithContext(data, extra) {
  return JSON.stringify({ schema: 'mlkem-k6-summary/1', context: extra, k6: data }, null, 1);
}
