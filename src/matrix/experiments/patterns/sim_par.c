/*
 * Experiment 3b: streams an image as bands of N parallel rows, with a detector clock (CK) and a row-done
 * line (RD), through the netlist of gen_netlist_par.py with exact 48-bit FA arithmetic.
 *
 * Netlist: "Nfa out nconst nin", nconst lines "idx value" (-1 = F0, written as over SPI from F0_config),
 * then per FA "mode n src..". Sources: 0 lo, 1 hi, 2..9 C1..C8, 10.. inputs (data 0..N-1, CK, RD),
 * FAs after the inputs. Pass rules as sim_netlist.c (level order; a loop read sees the previous pass
 * unless that FA was already computed in this pass).
 *
 * Sensor: bands of rows r = -1 + k (N - 2) .. r + N - 1 (rows outside the image are white), k = 0 ..
 * ceil(H / (N - 2)) - 1. Per column: event A = all data lines to the new column and CK low; event B =
 * CK high. After the last column: CK low, RD high, RD low. Data: F0 + (g + 2) * 3 906.25 Hz, g =
 * max(R, G, B); CK and RD: 1.0 MHz low, 1.8 MHz high. Every frequency the sensor makes is scaled by
 * (1 + drift).
 *
 * Measurement model per event: every line that changes gives one measurement across the change (random mix
 * of old and new) and then a clean one; the measurements of all changed lines arrive in random interleaved
 * order (each line's in-between one before its clean one), with a pass after every measurement. Each
 * measurement has a random error up to +-ppm.
 *
 *   ./sim_par netlist image W H N F0_sent F0_config ppm drift_ppm seed probes [step]
 * step: rows between bands (default N - 2: bands overlap 2 rows, every window row is seen once; N: no overlap,
 * the 2 window rows across each seam are not seen).
 * image: W*H*3 RGB or W*H grey bytes. Prints the circle decision (OUT >= K/2), every count and the number of
 * passes.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

typedef uint64_t u64;
static const u64 K = 2814749767106ULL;
static const double FCORE = 2e8, STEP = 3906.25, FLO = 1.0e6, FHI = 1.8e6;
static int NFA, OUT, NIN, FA0, *mode, *start, *cnt, *src, *ord;
static u64 *val;
static u64 rs = 88172645463325252ULL;
static u64 rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static double urand(void) { return (rnd() >> 11) * (1.0 / 9007199254740992.0); }
static u64 hz2v(double hz) { return (u64)(hz * 281474976710656.0 / FCORE); }
static int lvl(int s) { return s == 0 ? 0 : s == 1 ? 1 : val[s] != 0; }
static long npass = 0;
static void pass(void) {
  for (int k = 0; k < NFA; k++) {
    int i = ord[k]; u64 s = 0;
    for (int j = 0; j < cnt[i]; j++) s += val[src[start[i] + j]];
    val[FA0 + i] = lvl(mode[i]) ? (s >= K ? 0 : K - s) : (s >= K ? K : s);
  }
  npass++;
}
static double ppm = 0, drift = 0, *cur;              /* cur: frequency the sensor drives on each input */
static void measure(int in, double hz) {
  val[10 + in] = hz2v(hz * (1 + (2 * urand() - 1) * ppm * 1e-6));
  pass();
}
/* event: inputs in[0..n-1] go to hz[0..n-1] at the same time */
static void event(int n, const int *in, const double *hz) {
  int left[128], ch[128], m = 0;
  double old[128], nw[128];
  for (int i = 0; i < n; i++) {
    double f = hz[i] * (1 + drift * 1e-6);
    if (f == cur[in[i]]) continue;
    ch[m] = in[i]; old[m] = cur[in[i]]; nw[m] = f; left[m] = old[m] > 0 ? 2 : 1; cur[in[i]] = f; m++;
  }
  int total = 0; for (int i = 0; i < m; i++) total += left[i];
  while (total > 0) {
    int r = (int)(rnd() % (u64)total), i = 0;
    while (r >= left[i]) { r -= left[i]; i++; }
    if (left[i] == 2) measure(ch[i], old[i] + (nw[i] - old[i]) * urand());    /* across the change */
    else measure(ch[i], nw[i]);                                              /* clean */
    left[i]--; total--;
  }
}

int main(int argc, char **argv) {
  if (argc < 12) {
    fprintf(stderr, "usage: sim_par netlist image W H N F0_sent F0_config ppm drift_ppm seed probes\n");
    return 1;
  }
  int W = atoi(argv[3]), H = atoi(argv[4]), N = atoi(argv[5]);
  double f0 = atof(argv[6]), f0c = atof(argv[7]);
  ppm = atof(argv[8]); drift = atof(argv[9]);
  rs ^= (u64)atoll(argv[10]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd();
  FILE *f = fopen(argv[1], "r"); int nc;
  if (!f || fscanf(f, "%d %d %d %d", &NFA, &OUT, &nc, &NIN) != 4) return 1;
  if (NIN != N + 2) { fprintf(stderr, "netlist has %d inputs, expected N + 2 = %d\n", NIN, N + 2); return 1; }
  FA0 = 10 + NIN;
  val = calloc(FA0 + NFA, sizeof(u64)); cur = calloc(NIN, sizeof(double));
  for (int i = 0; i < nc; i++) {
    int idx; long long v;
    if (fscanf(f, "%d %lld", &idx, &v) != 2) return 1;
    val[idx] = v < 0 ? hz2v(f0c) : (u64)v;
  }
  mode = malloc(sizeof(int) * NFA); start = malloc(sizeof(int) * NFA); cnt = malloc(sizeof(int) * NFA);
  int cap = NFA * 8, used = 0; src = malloc(sizeof(int) * cap);
  for (int i = 0; i < NFA; i++) {
    if (fscanf(f, "%d %d", &mode[i], &cnt[i]) != 2) return 1;
    start[i] = used;
    for (int j = 0; j < cnt[i]; j++) {
      if (used >= cap) { cap *= 2; src = realloc(src, sizeof(int) * cap); }
      if (fscanf(f, "%d", &src[used++]) != 1) return 1;
    }
  }
  fclose(f);
  int *lev = calloc(NFA, sizeof(int)), maxl = 0;
  for (int i = 0; i < NFA; i++) {
    int l = 0, id = FA0 + i;
    for (int j = 0; j <= cnt[i]; j++) {
      int s = j < cnt[i] ? src[start[i] + j] : mode[i];
      if (s >= FA0 && s < id && lev[s - FA0] + 1 > l) l = lev[s - FA0] + 1;
    }
    lev[i] = l; if (l > maxl) maxl = l;
  }
  ord = malloc(sizeof(int) * NFA);
  { int k = 0; for (int l = 0; l <= maxl; l++) for (int i = 0; i < NFA; i++) if (lev[i] == l) ord[k++] = i; }
  unsigned char *img = malloc(W * H), *raw = malloc(W * H * 3);
  f = fopen(argv[2], "rb");
  if (!f) return 1;
  size_t got = fread(raw, 1, W * H * 3, f); fclose(f);
  if (got == (size_t)(W * H * 3))
    for (int i = 0; i < W * H; i++) {
      unsigned char g = raw[3 * i]; if (raw[3 * i + 1] > g) g = raw[3 * i + 1]; if (raw[3 * i + 2] > g) g = raw[3 * i + 2];
      img[i] = g;
    }
  else if (got == (size_t)(W * H)) memcpy(img, raw, W * H);
  else { fprintf(stderr, "image size\n"); return 1; }

  int CKI = N, RDI = N + 1, in[130]; double hz[130];
  pass();
  in[0] = CKI; hz[0] = FLO; in[1] = RDI; hz[1] = FLO; event(2, in, hz);   /* CK low, RD idle */
  int step = argc > 12 ? atoi(argv[12]) : N - 2;
  int first = step == N - 2 ? -1 : 0;                      /* overlap: start one row above the image */
  int bands = (H - first - 2 + step - 1) / step;
  if (step != N - 2) bands = (H + step - 1) / step;
  for (int k = 0; k < bands; k++) {
    int r0 = first + k * step;
    for (int c = 0; c < W; c++) {
      for (int i = 0; i < N; i++) {                                         /* event A: data + CK low */
        int y = r0 + i, g = (y >= 0 && y < H) ? img[y * W + c] : 255;
        in[i] = i; hz[i] = f0 + (g + 2) * STEP;
      }
      in[N] = CKI; hz[N] = FLO;
      event(N + 1, in, hz);
      in[0] = CKI; hz[0] = FHI; event(1, in, hz);                           /* event B: CK high (latch) */
    }
    in[0] = CKI; hz[0] = FLO; event(1, in, hz);
    in[0] = RDI; hz[0] = FHI; event(1, in, hz);                             /* row done */
    in[0] = RDI; hz[0] = FLO; event(1, in, hz);
  }
  u64 uc = K / 262144;
  printf("circle %d", val[OUT] >= K / 2 ? 1 : 0);                 /* read as: OUT >= K/2 */
  FILE *pf = fopen(argv[11], "r"); char name[64]; int id;
  while (pf && fscanf(pf, "%63s %d", name, &id) == 2)
    printf(" %s=%llu%s", name, (unsigned long long)(val[id] / uc), val[id] % uc ? "?" : "");
  if (pf) fclose(pf);
  printf(" passes=%ld levels=%d bands=%d step=%d\n", npass, maxl + 1, bands, step);
  return 0;
}
