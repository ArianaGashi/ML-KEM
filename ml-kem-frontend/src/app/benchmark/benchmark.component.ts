import { Component, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpClient, HttpResponse } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { KeyPairResponse, MlKemLevel } from '../services/crypto.service';

interface Sample {
  iteration: number;
  phase: 'warmup' | 'measure';
  clientMs: number;
  status: number;
  srvTotal: number | null;
  srvSvc: number | null;
  srvKem: number | null;
}

/**
 * Browser-based replication of the original study's end-to-end measurement: sequential HTTPS requests issued by the
 * Angular frontend (HttpClient) and timed with performance.now(). The server's Server-Timing header (total/svc/kem)
 * is recorded per request for latency decomposition. Results are downloaded as CSV (per request) and JSON (context).
 */
@Component({
  selector: 'app-benchmark',
  standalone: true,
  imports: [FormsModule],
  template: `
    <section class="tab-content animate-fade-in">
      <div class="card">
        <h2>End-to-end benchmark (browser)</h2>
        <p>Sequential <code>POST /encrypt</code> requests timed in the browser with <code>performance.now()</code>,
           as in the original study. Start the API with <code>scripts/run-experiments.sh serve &lt;runtime&gt;</code>.</p>
        <div class="form-group"><label>API base URL</label><input class="input" [(ngModel)]="apiUrl" [disabled]="running" /></div>
        <div class="form-group"><label>Runtime label</label>
          <select class="input" [(ngModel)]="runtime" [disabled]="running">
            <option value="net9.0">net9.0</option><option value="net10.0">net10.0</option><option value="net11.0">net11.0</option>
          </select></div>
        <div class="form-group"><label>Run number</label><input class="input" type="number" min="1" [(ngModel)]="run" [disabled]="running" /></div>
        <div class="form-group"><label>Levels (in this order)</label><input class="input" [(ngModel)]="levelsText" [disabled]="running" /></div>
        <div class="form-group"><label>Warm-up requests</label><input class="input" type="number" min="0" [(ngModel)]="warmup" [disabled]="running" /></div>
        <div class="form-group"><label>Pre-warm rounds (unrecorded bursts per level, then 5 s idle)</label><input class="input" type="number" min="0" [(ngModel)]="prewarmRounds" [disabled]="running" /></div>
        <div class="form-group"><label>Measured requests</label><input class="input" type="number" min="1" [(ngModel)]="requests" [disabled]="running" /></div>
        <button class="btn btn-primary" (click)="start()" [disabled]="running">Run</button>
        @if (running) { <button class="btn" (click)="cancel = true">Cancel</button> }
        <p>{{ status }}</p>
        @for (r of finished; track r.level) {
          <p><strong>{{ r.level }}</strong>: mean {{ r.mean.toFixed(3) }} ms, median {{ r.median.toFixed(3) }} ms,
             P95 {{ r.p95.toFixed(3) }} ms (n={{ r.n }}) — downloaded {{ r.file }}</p>
        }
      </div>
    </section>
  `,
})
export class BenchmarkComponent {
  private readonly http = inject(HttpClient);

  apiUrl = 'https://127.0.0.1:7123/api/PostQuantumCrypto';
  // Session links prefill the form: ?tab=benchmark&runtime=net9.0&run=1&levels=MLKem512,MLKem768,MLKem1024
  private readonly query = new URLSearchParams(globalThis.location?.search ?? '');
  runtime = this.query.get('runtime') ?? 'net11.0';
  run = Number(this.query.get('run') ?? 1);
  levelsText = this.query.get('levels') ?? 'MLKem512,MLKem768,MLKem1024';
  warmup = 1000;
  requests = 5000;
  // Same pre-warm as the k6 E2E: tiered JIT installs optimized code only after a quiet period, which one
  // continuous request stream may never provide. Bursts with pauses let it finish before measuring.
  prewarmRounds = 3;
  running = false;
  cancel = false;
  status = 'Idle.';
  finished: { level: string; mean: number; median: number; p95: number; n: number; file: string }[] = [];

  async start(): Promise<void> {
    this.running = true;
    this.cancel = false;
    this.finished = [];
    try {
      const levels = this.levelsText.split(',').map(l => l.trim()).filter(Boolean) as MlKemLevel[];
      for (let round = 1; round <= this.prewarmRounds && !this.cancel; round++) {
        for (const level of levels) {
          if (this.cancel) break;
          this.status = `Pre-warm round ${round}/${this.prewarmRounds}: ${level}`;
          await this.prewarm(level);
          await sleep(1000);
        }
      }
      if (this.prewarmRounds > 0 && !this.cancel) { this.status = 'Settling (5 s)...'; await sleep(5000); }
      for (const level of levels) {
        if (this.cancel) break;
        await this.runLevel(level);
      }
      this.status = this.cancel ? 'Cancelled.' : 'Done.';
    } catch (e) {
      this.status = `Error: ${e instanceof Error ? e.message : String(e)}`;
    } finally {
      this.running = false;
    }
  }

  private async prewarm(level: MlKemLevel): Promise<void> {
    const keys = await firstValueFrom(this.http.get<KeyPairResponse>(`${this.apiUrl}/keys/${level}`));
    const body = { text: 'Post-quantum readiness benchmark message (ML-KEM + AES-GCM).', receiverPublicKeyBase64: keys.publicKeyBase64, level };
    for (let i = 0; i < this.warmup && !this.cancel; i++) {
      await firstValueFrom(this.http.post(`${this.apiUrl}/encrypt`, body, { observe: 'response' }));
    }
  }

  private async runLevel(level: MlKemLevel): Promise<void> {
    const keys = await firstValueFrom(this.http.get<KeyPairResponse>(`${this.apiUrl}/keys/${level}`));
    const body = {
      text: 'Post-quantum readiness benchmark message (ML-KEM + AES-GCM).',
      receiverPublicKeyBase64: keys.publicKeyBase64,
      level,
    };
    const samples: Sample[] = [];
    const total = this.warmup + this.requests;
    const startedUtc = new Date().toISOString();

    for (let i = 0; i < total && !this.cancel; i++) {
      const t0 = performance.now();
      const res = await firstValueFrom(this.http.post(`${this.apiUrl}/encrypt`, body, { observe: 'response' }));
      const clientMs = performance.now() - t0;
      samples.push({ iteration: i + 1, phase: i < this.warmup ? 'warmup' : 'measure', clientMs, status: res.status, ...serverTiming(res) });
      if (i % 250 === 0) this.status = `${level}: ${i}/${total}`;
    }

    const measured = samples.filter(s => s.phase === 'measure').map(s => s.clientMs).sort((a, b) => a - b);
    const stem = `browser_${this.runtime}_run${this.run}_${level.replace('MLKem', 'ML-KEM-')}`;
    const csv = ['runtime,run,level,phase,iteration,client_ms,status,srv_total_ms,srv_svc_ms,srv_kem_ms',
      ...samples.map(s => [this.runtime, this.run, level.replace('MLKem', 'ML-KEM-'), s.phase, s.iteration,
        s.clientMs.toFixed(4), s.status, s.srvTotal ?? '', s.srvSvc ?? '', s.srvKem ?? ''].join(','))].join('\n');
    download(`${stem}.csv`, csv + '\n', 'text/csv');
    download(`${stem}.json`, JSON.stringify({
      schema: 'mlkem-browser-benchmark/1', runtime: this.runtime, run: this.run, level, warmup: this.warmup, prewarmRounds: this.prewarmRounds,
      requests: this.requests, apiUrl: this.apiUrl, userAgent: navigator.userAgent, startedUtc,
      finishedUtc: new Date().toISOString(), timerResolutionNote: 'performance.now() (browser may coarsen timer precision)',
    }, null, 1), 'application/json');

    const mean = measured.reduce((a, b) => a + b, 0) / Math.max(measured.length, 1);
    this.finished.push({ level, mean, median: pct(measured, 50), p95: pct(measured, 95), n: measured.length, file: `${stem}.csv` });
  }
}

function serverTiming(res: HttpResponse<unknown>): Pick<Sample, 'srvTotal' | 'srvSvc' | 'srvKem'> {
  const header = res.headers.get('Server-Timing');
  const m: Record<string, number> = {};
  for (const part of (header ?? '').split(',')) {
    const [name, dur] = part.trim().split(';dur=');
    if (name && dur) m[name] = parseFloat(dur);
  }
  return { srvTotal: m['total'] ?? null, srvSvc: m['svc'] ?? null, srvKem: m['kem'] ?? null };
}

function pct(sorted: number[], p: number): number {
  if (!sorted.length) return NaN;
  const rank = (p / 100) * (sorted.length - 1);
  const lo = Math.floor(rank), hi = Math.ceil(rank);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (rank - lo);
}

function download(name: string, content: string, type: string): void {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

function sleep(ms: number): Promise<void> {
  return new Promise(resolve => setTimeout(resolve, ms));
}
