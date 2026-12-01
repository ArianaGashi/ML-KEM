// Sequential end-to-end HTTPS benchmark: one client, one request at a time, keep-alive connection
// (extends the original study's 500 browser-initiated requests to WARMUP + REQUESTS requests per run).
//
//   k6 run -e LEVEL=MLKem768 -e WARMUP=1000 -e REQUESTS=5000 -e OUT=summary.json \
//          --out csv=raw.csv.gz load/e2e-sequential.js
import { check } from 'k6';
import exec from 'k6/execution';
import { encrypt, fetchPublicKey, summaryWithContext, LEVEL, BASE_URL } from './common.js';

const WARMUP = parseInt(__ENV.WARMUP || '1000', 10);
const REQUESTS = parseInt(__ENV.REQUESTS || '5000', 10);

export const options = {
  insecureSkipTLSVerify: true, // local ASP.NET Core development certificate; TLS is still negotiated
  discardResponseBodies: true,
  scenarios: {
    sequential: { executor: 'per-vu-iterations', vus: 1, iterations: WARMUP + REQUESTS, maxDuration: '2h' },
  },
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(95)', 'p(99)', 'p(99.9)', 'count'],
  thresholds: {
    // Not pass/fail criteria; they force k6 to report the measured phase separately in the summary.
    'http_req_duration{phase:measure}': ['max>=0'],
    'srv_kem{phase:measure}': ['max>=0'],
    'srv_svc{phase:measure}': ['max>=0'],
    'srv_total{phase:measure}': ['max>=0'],
    'kem_share_pct{phase:measure}': ['max>=0'],
    'http_req_failed{phase:measure}': ['rate>=0'],
  },
};

export function setup() {
  return { publicKey: fetchPublicKey() };
}

export default function (data) {
  const phase = exec.scenario.iterationInTest < WARMUP ? 'warmup' : 'measure';
  const res = encrypt(data.publicKey, phase);
  check(res, { 'status 200': (r) => r.status === 200 });
}

export function handleSummary(data) {
  return {
    [__ENV.OUT || 'e2e-summary.json']: summaryWithContext(data, {
      experiment: 'e2e-sequential', level: LEVEL, baseUrl: BASE_URL, warmup: WARMUP, requests: REQUESTS,
      runtime: __ENV.RUNTIME || 'unknown', run: __ENV.RUN || 'unknown',
    }),
  };
}
