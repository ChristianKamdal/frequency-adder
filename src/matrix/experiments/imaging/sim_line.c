/*
 * Streams an image through the version-2 dot counter (one self-clocked input line) with exact
 * 48-bit FA arithmetic (imaging experiment). Netlist format and pass rules as sim_netlist.c:
 * FAs grouped by dependency level, level by level; a read of the same or a higher id sees the
 * previous pass unless that FA was already computed earlier in this pass. One pass after every
 * new measured value.
 *
 * Line protocol (sensor): f_clk for a while (lead-in), then per pixel in raster order
 *   pixel f = f_clk + (g + 2) * D, then f_clk      g = max(R, G, B), D = 3 906.25 Hz
 * then 2 white rows. Every frequency the sensor makes is scaled by (1 + drift) (its own clock error).
 *
 * Measurement model per symbol (each time the line changes frequency):
 *   - optionally one measurement taken across the change: a random mix of the old and new frequency
 *   - then `reps` measurements of the new frequency
 *   - every measurement has a random error of up to +-ppm (gate quantisation)
 *
 *   ./sim_line netlist_line.txt image.rgb [W H f_clk_Hz ppm reps mix drift_ppm seed probes.txt]
 * Prints the count (output / U), the f_clk the chip learned, passes and levels.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

typedef uint64_t u64;
static const u64 K = 2814749767106ULL;             /* floor(2^48 / 100): 2 MHz at 200 MHz */
static const double FCORE = 2e8, STEP = 3906.25, UHZ = 7812.5;
static u64 U;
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
    int i = ord[k];
    u64 s = 0;
    for (int j = 0; j < cnt[i]; j++) s += val[src[start[i] + j]];
    val[FA_BASE + i] = lvl(mode[i]) ? (s >= K ? 0 : K - s) : (s >= K ? K : s);
  }
}
static double ppm = 0, drift = 0;
static int reps = 1, mix = 1;
static long npass = 0;
static double last_hz = 0;
static void measure(double hz) {
  double e = (2 * urand() - 1) * ppm * 1e-6;
  val[LINE] = hz2v(hz * (1 + e));
  pass(); npass++;
}
static void symbol(double hz) {               /* the sensor switches the line to hz */
  hz *= 1 + drift * 1e-6;
  if (mix && last_hz > 0 && hz != last_hz) {
    double u = urand();
    measure(last_hz + (hz - last_hz) * u);     /* gate straddled the change */
  }
  for (int r = 0; r < reps; r++) measure(hz);
  last_hz = hz;
}

int main(int argc, char **argv) {
  if (argc < 3) {
    fprintf(stderr, "usage: sim_line netlist_line.txt image.rgb [W H f_clk ppm reps mix drift_ppm seed probes]\n");
    return 1;
  }
  int W = argc > 3 ? atoi(argv[3]) : 200, H = argc > 4 ? atoi(argv[4]) : 200;
  double fclk = argc > 5 ? atof(argv[5]) : 990000.0;
  ppm = argc > 6 ? atof(argv[6]) : 0;
  reps = argc > 7 ? atoi(argv[7]) : 1;
  mix = argc > 8 ? atoi(argv[8]) : 1;
  drift = argc > 9 ? atof(argv[9]) : 0;
  if (argc > 10) { rs ^= (u64)atoll(argv[10]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd(); }
  int p_fclk = -1, p_pos0 = -1;
  if (argc > 11) {
    FILE *pf = fopen(argv[11], "r"); char name[64]; int id;
    while (pf && fscanf(pf, "%63s %d", name, &id) == 2) {
      if (!strcmp(name, "fclk")) p_fclk = id;
      if (!strcmp(name, "pos0")) p_pos0 = id;
    }
    if (pf) fclose(pf);
  }
  U = (u64)((double)(1ULL << 48) * UHZ / FCORE + 0.5);
  FILE *f = fopen(argv[1], "r");
  if (!f || fscanf(f, "%d %d", &N, &OUT) != 2) return 1;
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
  val = calloc(FA_BASE + N, sizeof(u64));
  val[2] = U; val[3] = U / 2; val[4] = 32 * U; val[5] = U / 4;
  unsigned char *img = malloc(W * H * 3);
  f = fopen(argv[2], "rb");
  if (!f || fread(img, 1, W * H * 3, f) != (size_t)(W * H * 3)) return 1;
  fclose(f);
  if (fclk + 257 * STEP > 2e6) fprintf(stderr, "warning: f_clk + 257 steps is above 2 MHz (K)\n");

  pass();                                                 /* power-up pass, line silent */
  symbol(fclk); symbol(fclk);                             /* lead-in: f_clk */
  for (int y = 0; y < H + 2; y++) {
    for (int x = 0; x < W; x++) {
      int g = 255;
      if (y < H) {
        unsigned char *p = img + (y * W + x) * 3;
        g = p[0]; if (p[1] > g) g = p[1]; if (p[2] > g) g = p[2];
      }
      if (!(y == 0 && x == 0)) symbol(fclk);              /* tick: next pixel */
      symbol(fclk + (g + 2) * STEP);
    }
    if (y % 50 == 49 || y >= H) {
      double c = (double)val[OUT] / U;
      fprintf(stderr, "row %d: output %.4f U\n", y, c);
    }
  }
  symbol(fclk);
  double c = (double)val[OUT] / U;
  printf("count %.4f (output %.1f Hz)", c, c * UHZ);
  if (p_fclk >= 0) printf(", learned f_clk %.1f Hz (sent %.1f)", v2hz(val[p_fclk]), fclk * (1 + drift * 1e-6));
  if (p_pos0 >= 0) printf(", column ring at %s", val[p_pos0] ? "position 0" : "?");
  printf(", passes %ld, levels %d\n", npass, maxl + 1);
  return 0;
}
