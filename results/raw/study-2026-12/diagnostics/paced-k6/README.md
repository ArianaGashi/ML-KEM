# Diagnostic: server-side time at full speed vs. paced sequential requests (2026-12-06 ~19:20)

Why: browser sessions 2 (net10.0) and 3 (net11.0) showed server-side Server-Timing totals 2.6-5x the k6 sequential
values, although nothing else ran. Browser requests arrive with ~0.5-0.6 ms idle gaps; k6 sends back-to-back.
Method: run.sh <tfm> starts a fresh API, pre-warms with 3 x 1,500 k6 requests (ML-KEM-768), idles 3 s, then alternates
3,000 back-to-back requests (pace 0) and 3,000 requests with 0.6 ms sleep between them (pace 0.6), twice. Medians of the
measured 2,000 requests. Same machine, AC power, otherwise idle.

Output (verbatim):
net9.0 pace=0ms srv_total med=42.8us kem med=32.6us http med=0.105ms
net9.0 pace=0.6ms srv_total med=113.9us kem med=85.6us http med=0.271ms
net9.0 pace=0ms srv_total med=41.9us kem med=31.8us http med=0.104ms
net9.0 pace=0.6ms srv_total med=111.5us kem med=83.5us http med=0.270ms
net10.0 pace=0ms srv_total med=41.8us kem med=31.5us http med=0.098ms
net10.0 pace=0.6ms srv_total med=175.7us kem med=119.0us http med=0.328ms
net10.0 pace=0ms srv_total med=41.4us kem med=31.5us http med=0.095ms
net10.0 pace=0.6ms srv_total med=151.5us kem med=106.8us http med=0.301ms
net11.0 pace=0ms srv_total med=43.1us kem med=32.7us http med=0.107ms
net11.0 pace=0.6ms srv_total med=154.0us kem med=108.5us http med=0.310ms
net11.0 pace=0ms srv_total med=42.3us kem med=32.7us http med=0.103ms
net11.0 pace=0.6ms srv_total med=168.8us kem med=116.7us http med=0.345ms

Conclusion: with idle gaps between requests even the pure-CPU encapsulation is 2.6-3.7x slower on every runtime
(platform power management / core scheduling; not controllable without root). The browser sessions therefore measure a
real low-request-rate effect. The "disturbed if > 2x k6" rule introduced after session 2 was withdrawn; session 2
(net10.0 run 1) was restored to browser/ unchanged.
