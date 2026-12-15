/*
 * Letter reader (gen_netlist_letters.py) on the 3b interface: streams a 64 x 64 grey frame as bands of N parallel
 * rows with column-ready (CK) and row-done (RD), exact 48-bit FA arithmetic. Based on sim_par.c (same pass rules
 * and measurement model: every changed line gives a measurement across the change and a clean one, in random
 * interleaved order, a pass after each, random error up to +-ppm).
 *
 *   ./sim_letters netlist image W H N F0_sent F0_config ppm drift_ppm seed probes scans zone_lines
 * scans 2: the sensor sends the frame twice (version a). zone_lines 1: inputs N+2..N+4 are ZT, ZB, XZ
 * (version b): the sensor computes the character's box (dark = grey < 64) and sends, per band, the first window
 * row in the middle / bottom third (F0 + (2 + 16 idx) x 3 906.25 Hz) and, per column, the x third of the window
 * centre column (1.0 / 1.4 / 1.8 MHz). Prints every probe as name=value (raw 48-bit values) and the passes.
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
  if (argc < 14) {
    fprintf(stderr, "usage: sim_letters netlist image W H N F0_sent F0_config ppm drift_ppm seed probes scans zone_lines\n");
    return 1;
  }
  int W = atoi(argv[3]), H = atoi(argv[4]), N = atoi(argv[5]);
  double f0 = atof(argv[6]), f0c = atof(argv[7]);
  ppm = atof(argv[8]); drift = atof(argv[9]);
  int scans = atoi(argv[12]), zl = atoi(argv[13]);
  rs ^= (u64)atoll(argv[10]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd();
  FILE *f = fopen(argv[1], "r"); int nc;
  if (!f || fscanf(f, "%d %d %d %d", &NFA, &OUT, &nc, &NIN) != 4) return 1;
  if (NIN != N + 2 + 3 * zl) { fprintf(stderr, "netlist has %d inputs, expected %d\n", NIN, N + 2 + 3 * zl); return 1; }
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
  unsigned char *img = malloc(W * H);
  f = fopen(argv[2], "rb");
  if (!f || fread(img, 1, W * H, f) != (size_t)(W * H)) { fprintf(stderr, "image\n"); return 1; }
  fclose(f);
  /* the sensor's view of the character's box (for the zone lines) */
  int top = H, bot = -1, left = W, right = -1;
  for (int y = 0; y < H; y++) for (int x = 0; x < W; x++) if (img[y * W + x] < 64) {
    if (y < top) top = y; if (y > bot) bot = y; if (x < left) left = x; if (x > right) right = x;
  }
  int hh = bot - top + 1, ww = right - left + 1;
  #define ZONE(v, lo, sz) ((3 * ((v) - (lo)) >= (sz)) + (3 * ((v) - (lo)) >= 2 * (sz)))
  int CKI = N, RDI = N + 1, ZTI = N + 2, ZBI = N + 3, XZI = N + 4, in[140]; double hz[140];
  int step = N - 2, first = -1;
  int bands = (H - first - 2 + step - 1) / step;
  pass();
  in[0] = CKI; hz[0] = FLO; in[1] = RDI; hz[1] = FLO; event(2, in, hz);
  for (int sc = 0; sc < scans; sc++)
  for (int k = 0; k < bands; k++) {
    int r0 = first + k * step;
    int zt = N - 2, zb = N - 2;
    for (int i = N - 3; i >= 0; i--) {                 /* window row i: centre row r0 + i + 1 */
      int z = ZONE(r0 + i + 1, top, hh);
      if (z >= 1) zt = i; if (z >= 2) zb = i;
    }
    for (int c = 0; c < W; c++) {
      int n = 0;
      for (int i = 0; i < N; i++) {
        int y = r0 + i, g = (y >= 0 && y < H) ? img[y * W + c] : 255;
        in[n] = i; hz[n++] = f0 + (g + 2) * STEP;
      }
      in[n] = CKI; hz[n++] = FLO;
      if (zl) {
        int zx = ZONE(c - 1, left, ww);
        in[n] = XZI; hz[n++] = zx == 0 ? 1.0e6 : zx == 1 ? 1.4e6 : 1.8e6;
        if (c == 0) { in[n] = ZTI; hz[n++] = f0 + (2 + 16 * zt) * STEP; in[n] = ZBI; hz[n++] = f0 + (2 + 16 * zb) * STEP; }
      }
      event(n, in, hz);
      in[0] = CKI; hz[0] = FHI; event(1, in, hz);
    }
    in[0] = CKI; hz[0] = FLO; event(1, in, hz);
    in[0] = RDI; hz[0] = FHI; event(1, in, hz);
    in[0] = RDI; hz[0] = FLO; event(1, in, hz);
  }
  FILE *pf = fopen(argv[11], "r"); char name[96]; int id;
  while (pf && fscanf(pf, "%95s %d", name, &id) == 2) printf("%s=%llu ", name, (unsigned long long)val[id]);
  if (pf) fclose(pf);
  printf("passes=%ld levels=%d\n", npass, maxl + 1);
  return 0;
}
