/*
 * Experiment 3: streams a grey image on the one-line protocol through the pattern-bank netlist with
 * exact 48-bit FA arithmetic and prints the circle decision and every pattern count.
 *
 * Netlist (gen_netlist_pat.py): "N out nconst", nconst lines "idx value" (value -1 = f_clk constant,
 * written as over SPI from the configured f_clk), then per FA "mode n src..". Sources: 0 lo, 1 hi,
 * 2..9 C1..C8, 10 the line, FAs from 16. Pass rules as sim_line.c (level order, loop reads see the
 * previous pass unless already computed in this pass, one pass per measured value).
 *
 * Line: f_clk lead-in, then per pixel (raster order) f_clk (tick) and f_clk + (g + 2) * 3 906.25 Hz,
 * 2 white rows, a final f_clk. The sensor scales everything it sends by (1 + drift). Each change gives
 * one measurement across the change (if mix) and `reps` clean ones, each with an error up to +-ppm.
 *
 *   ./sim_pat netlist_pat.txt image.grey W H f_clk_sent f_clk_config ppm reps mix drift_ppm seed probes
 * image: W*H grey bytes (dark < 64) or W*H*3 RGB bytes (grey = max(R, G, B)).
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

typedef uint64_t u64;
static const u64 K = 2814749767106ULL;
static const double FCORE = 2e8, STEP = 3906.25;
static int N, OUT, *mode, *start, *cnt, *src, *ord;
static u64 *val;
#define FA_BASE 16
#define LINE 10
static u64 rs = 88172645463325252ULL;
static u64 rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static double urand(void) { return (rnd() >> 11) * (1.0 / 9007199254740992.0); }
static u64 hz2v(double hz) { return (u64)(hz * 281474976710656.0 / FCORE); }
static double v2hz(u64 v) { return (double)v * FCORE / 281474976710656.0; }
static int lvl(int s) { return s == 0 ? 0 : s == 1 ? 1 : val[s] != 0; }
static void pass(void) {
  for (int k = 0; k < N; k++) {
    int i = ord[k]; u64 s = 0;
    for (int j = 0; j < cnt[i]; j++) s += val[src[start[i] + j]];
    val[FA_BASE + i] = lvl(mode[i]) ? (s >= K ? 0 : K - s) : (s >= K ? K : s);
  }
}
static double ppm = 0, drift = 0, last_hz = 0;
static int reps = 1, mix = 1;
static long npass = 0;
static void measure(double hz) {
  val[LINE] = hz2v(hz * (1 + (2 * urand() - 1) * ppm * 1e-6));
  pass(); npass++;
}
static void symbol(double hz) {
  hz *= 1 + drift * 1e-6;
  if (mix && last_hz > 0 && hz != last_hz) measure(last_hz + (hz - last_hz) * urand());
  for (int r = 0; r < reps; r++) measure(hz);
  last_hz = hz;
}

int main(int argc, char **argv) {
  if (argc < 13) {
    fprintf(stderr, "usage: sim_pat netlist image.grey W H f_clk_sent f_clk_config ppm reps mix drift_ppm seed probes\n");
    return 1;
  }
  int W = atoi(argv[3]), H = atoi(argv[4]);
  double fsent = atof(argv[5]), fconf = atof(argv[6]);
  ppm = atof(argv[7]); reps = atoi(argv[8]); mix = atoi(argv[9]); drift = atof(argv[10]);
  rs ^= (u64)atoll(argv[11]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd();
  FILE *f = fopen(argv[1], "r"); int nc;
  if (!f || fscanf(f, "%d %d %d", &N, &OUT, &nc) != 3) return 1;
  val = calloc(FA_BASE + N, sizeof(u64));
  for (int i = 0; i < nc; i++) {
    int idx; long long v;
    if (fscanf(f, "%d %lld", &idx, &v) != 2) return 1;
    val[idx] = v < 0 ? hz2v(fconf) : (u64)v;
  }
  mode = malloc(sizeof(int) * N); start = malloc(sizeof(int) * N); cnt = malloc(sizeof(int) * N);
  int cap = N * 8, used = 0; src = malloc(sizeof(int) * cap);
  for (int i = 0; i < N; i++) {
    if (fscanf(f, "%d %d", &mode[i], &cnt[i]) != 2) return 1;
    start[i] = used;
    for (int j = 0; j < cnt[i]; j++) {
      if (used >= cap) { cap *= 2; src = realloc(src, sizeof(int) * cap); }
      if (fscanf(f, "%d", &src[used++]) != 1) return 1;
    }
  }
  fclose(f);
  int *lev = calloc(N, sizeof(int)), maxl = 0;
  for (int i = 0; i < N; i++) {
    int l = 0, id = FA_BASE + i;
    for (int j = 0; j <= cnt[i]; j++) {
      int s = j < cnt[i] ? src[start[i] + j] : mode[i];
      if (s >= FA_BASE && s < id && lev[s - FA_BASE] + 1 > l) l = lev[s - FA_BASE] + 1;
    }
    lev[i] = l; if (l > maxl) maxl = l;
  }
  ord = malloc(sizeof(int) * N);
  { int k = 0; for (int l = 0; l <= maxl; l++) for (int i = 0; i < N; i++) if (lev[i] == l) ord[k++] = i; }
  /* image: W*H grey bytes, or W*H*3 RGB bytes (grey = max(R, G, B), as the imaging experiment) */
  unsigned char *img = malloc(W * H), *raw = malloc(W * H * 3);
  f = fopen(argv[2], "rb");
  if (!f) return 1;
  size_t got = fread(raw, 1, W * H * 3, f);
  fclose(f);
  if (got == (size_t)(W * H * 3)) {
    for (int i = 0; i < W * H; i++) {
      unsigned char g = raw[3 * i]; if (raw[3 * i + 1] > g) g = raw[3 * i + 1]; if (raw[3 * i + 2] > g) g = raw[3 * i + 2];
      img[i] = g;
    }
  } else if (got == (size_t)(W * H)) memcpy(img, raw, W * H);
  else { fprintf(stderr, "image size is neither W*H nor W*H*3\n"); return 1; }
  pass();
  symbol(fsent); symbol(fsent);
  for (int y = 0; y < H + 2; y++)
    for (int x = 0; x < W; x++) {
      int g = y < H ? img[y * W + x] : 255;
      if (!(y == 0 && x == 0)) symbol(fsent);
      symbol(fsent + (g + 2) * STEP);
    }
  symbol(fsent);
  u64 uc = K / 262144;
  printf("circle %d", val[OUT] == K ? 1 : val[OUT] == 0 ? 0 : -1);
  FILE *pf = fopen(argv[12], "r"); char name[64]; int id;
  while (pf && fscanf(pf, "%63s %d", name, &id) == 2) {
    if (!strcmp(name, "fclk")) printf(" fclk=%.1f", id >= FA_BASE ? v2hz(val[id]) : v2hz(val[id]));
    else printf(" %s=%llu%s", name, (unsigned long long)(val[id] / uc), val[id] % uc ? "?" : "");
  }
  if (pf) fclose(pf);
  printf(" passes=%ld levels=%d\n", npass, maxl + 1);
  return 0;
}
