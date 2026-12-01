// Concurrent workload (closed model): VUS clients, each issuing requests back-to-back on its own keep-alive
// connection. A warm-up phase precedes the measured phase; only 'measure' samples are analysed.
//
//   k6 run -e LEVEL=MLKem768 -e VUS=100 -e WARMUP=15s -e DURATION=60s -e OUT=summary.json load/concurrency.js
//
// Per-request raw output is intentionally not written here: at high request rates the CSV writer would compete
// with the server for CPU on the same machine. Phase-tagged k6 summaries (incl. P99.9) are analysed instead.
import { check } from 'k6';
import { encrypt, fetchPublicKey, summaryWithContext, LEVEL, BASE_URL } from './common.js';

const VUS = parseInt(__ENV.VUS || '10', 10);
const WARMUP = __ENV.WARMUP || '15s';
const DURATION = __ENV.DURATION || '60s';
const GAP = '2s'; // idle gap between warm-up and measurement so in-flight warm-up requests drain

function seconds(d) {
  const m = /^(\d+)(s|m)$/.exec(d);
  if (!m) throw new Error(`duration must look like 15s or 2m: ${d}`);
  return parseInt(m[1], 10) * (m[2] === 'm' ? 60 : 1);
}

export const options = {
  insecureSkipTLSVerify: true,
  discardResponseBodies: true,
  scenarios: {
    warmup: { executor: 'constant-vus', vus: VUS, duration: WARMUP, env: { PHASE: 'warmup' }, gracefulStop: '5s' },
    measure: {
      executor: 'constant-vus', vus: VUS, duration: DURATION, env: { PHASE: 'measure' },
      startTime: `${seconds(WARMUP) + seconds(GAP) + 5}s`, gracefulStop: '10s',
    },
  },
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)', 'p(99.9)', 'count'],
  thresholds: {
    'http_req_duration{phase:measure}': ['max>=0'],
    'http_reqs{phase:measure}': ['count>=0'],
    'http_req_failed{phase:measure}': ['rate>=0'],
    'srv_kem{phase:measure}': ['max>=0'],
    'srv_svc{phase:measure}': ['max>=0'],
    'srv_total{phase:measure}': ['max>=0'],
    'kem_share_pct{phase:measure}': ['max>=0'],
    'checks{phase:measure}': ['rate>=0'],
  },
};

export function setup() {
  return { publicKey: fetchPublicKey() };
}

export default function (data) {
  const res = encrypt(data.publicKey, __ENV.PHASE);
  check(res, { 'status 200': (r) => r.status === 200 }, { phase: __ENV.PHASE });
}

export function handleSummary(data) {
  return {
    [__ENV.OUT || 'concurrency-summary.json']: summaryWithContext(data, {
      experiment: 'concurrency', level: LEVEL, baseUrl: BASE_URL, vus: VUS, warmup: WARMUP, duration: DURATION,
      measureSeconds: seconds(DURATION), runtime: __ENV.RUNTIME || 'unknown', run: __ENV.RUN || 'unknown',
    }),
  };
}
