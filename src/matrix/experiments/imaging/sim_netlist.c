/*
 * Simulates an FA netlist on the frequency matrix chip with exact 48-bit FA arithmetic and
 * streams an image through it (imaging experiment).
 *
 * Netlist (gen_netlist.py): first line "N out_id", then per FA "mode n src1 .. srcn".
 * Sources: 0 const lo, 1 const hi, 2 C1 = U, 3 C2 = U/2, 4 C3 = 32 U, 10..14 inputs
 * R, G, B, X, Y, FAs from 16. ADD -> min(sum, K), SUB -> max(0, K - sum); SUB when the
 * level of the mode source is high (constants: lo 0 / hi 1, others: value != 0).
 *
 * A pass is evaluated like the chip: FAs grouped by dependency level (reads of a lower
 * id), level by level; a read of the same or a higher id (a loop) sees the value of the
 * previous pass unless that FA was already computed earlier in this pass (as on the chip).
 * One pass runs after every input change (passes on change).
 *
 * Image stream: per pixel, raster order: Y (when the row changes), then X, then R, G, B,
 * each a new measured value followed by one pass. Measured values carry a random error
 * of up to +-PPM of the value (gate quantisation). After the image, 2 blank rows.
 * Optional extra passes per pixel with fresh measurement error (the chip re-measures).
 *
 *   ./sim_netlist netlist.txt image.rgb [width height ppm extra_passes seed]
 * Prints the count (output / U) and the number of passes.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

typedef uint64_t u64;
static const u64 K = 2814749767106ULL;            /* floor(2^48 / 100): 2 MHz at 200 MHz */
static u64 U;                                      /* 7 812.5 Hz */
static int N, OUT, *mode, *start, *cnt, *src, *ord;
static u64 *val;
#define FA_BASE 16
#define NSRC (FA_BASE + N)

static u64 rs = 88172645463325252ULL;
static u64 rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static double urand(void) { return (rnd() >> 11) * (1.0 / 9007199254740992.0); }

static int lvl(int s) {
  if (s == 0) return 0;
  if (s == 1) return 1;
  return val[s] != 0;
}
static void pass(void) {
  for (int k = 0; k < N; k++) {
    int i = ord[k];
    u64 s = 0;
    for (int j = 0; j < cnt[i]; j++) s += val[src[start[i] + j]];
    u64 r = lvl(mode[i]) ? (s >= K ? 0 : K - s) : (s >= K ? K : s);
    val[FA_BASE + i] = r;
  }
}
static double ppm = 0;
static u64 measured(u64 exact) {
  double e = (2 * urand() - 1) * ppm * 1e-6 * (double)exact;
  return (u64)((double)exact + e);
}
static long npass = 0;
static void set_in(int idx, u64 exact) { val[idx] = measured(exact); pass(); npass++; }

int main(int argc, char **argv) {
  if (argc < 3) { fprintf(stderr, "usage: sim_netlist netlist.txt image.rgb [w h ppm extra seed]\n"); return 1; }
  int W = argc > 3 ? atoi(argv[3]) : 200, H = argc > 4 ? atoi(argv[4]) : 200;
  ppm = argc > 5 ? atof(argv[5]) : 0;
  int extra = argc > 6 ? atoi(argv[6]) : 0;
  if (argc > 7) { rs ^= (u64)atoll(argv[7]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd(); }
  U = (u64)((double)(1ULL << 48) * 7812.5 / 2e8 + 0.5);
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
  /* dependency levels: reads of a lower id (incl. the ADD/SUB source); loops excluded */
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
  val[2] = U; val[3] = U / 2; val[4] = 32 * U;
  unsigned char *img = malloc(W * H * 3);
  f = fopen(argv[2], "rb");
  if (!f || fread(img, 1, W * H * 3, f) != (size_t)(W * H * 3)) return 1;
  fclose(f);
  pass();                                           /* power-up pass */
  for (int y = 0; y < H + 2; y++) {
    set_in(14, (u64)(y + 1) * U);
    for (int x = 0; x < W; x++) {
      set_in(13, (u64)(x + 1) * U);
      for (int c = 0; c < 3; c++) {
        int v = y < H ? img[(y * W + x) * 3 + c] : 255;     /* blank rows: white */
        if (v < 1) v = 1;
        set_in(10 + c, (u64)v * U);
      }
      for (int e = 0; e < extra; e++) {                     /* re-measurements of the same pixel */
        for (int c = 0; c < 5; c++) {
          int v = c < 3 ? (y < H ? img[(y * W + x) * 3 + c] : 255) : (c == 3 ? x + 1 : y + 1);
          if (v < 1) v = 1;
          set_in(10 + c, (u64)v * U);
        }
      }
    }
    if (y % 50 == 49 || y >= H) {
      double c = (double)val[OUT] / U;
      fprintf(stderr, "row %d: output %.4f U = %.1f Hz\n", y, c, c * 7812.5);
    }
  }
  double c = (double)val[OUT] / U;
  printf("count %.6f (output %.1f Hz), passes %ld, levels %d\n", c, c * 7812.5, npass, maxl + 1);
  return 0;
}
