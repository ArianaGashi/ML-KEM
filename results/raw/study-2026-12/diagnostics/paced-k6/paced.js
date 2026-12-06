import { sleep } from 'k6';
import exec from 'k6/execution';
import { encrypt, fetchPublicKey } from './common.js';
const N = parseInt(__ENV.N || '3000', 10), PACE = parseFloat(__ENV.PACE_MS || '0') / 1000;
export const options = { insecureSkipTLSVerify: true, discardResponseBodies: true,
  scenarios: { s: { executor: 'per-vu-iterations', vus: 1, iterations: N, maxDuration: '10m' } },
  thresholds: { 'srv_total{phase:measure}': ['max>=0'], 'srv_kem{phase:measure}': ['max>=0'] },
  summaryTrendStats: ['avg', 'med', 'p(95)'] };
export function setup() { return { pk: fetchPublicKey() }; }
export default function (d) { encrypt(d.pk, exec.scenario.iterationInTest < N / 3 ? 'warmup' : 'measure'); if (PACE > 0) sleep(PACE); }
export function handleSummary(data) { const m = data.metrics;
  return { stdout: `pace=${__ENV.PACE_MS}ms srv_total med=${(m['srv_total{phase:measure}'].values.med*1000).toFixed(1)}us kem med=${(m['srv_kem{phase:measure}'].values.med*1000).toFixed(1)}us http med=${(m['http_req_duration'].values.med).toFixed(3)}ms\n` }; }
