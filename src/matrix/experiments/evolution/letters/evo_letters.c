/*
 * Evolution of the spoken-letter classifier netlist (frequency matrix chip).
 *
 * The netlist structure is the one of speech/classify.py: per letter a group of FAs
 * computes score_j = sum_i W[j][i] * x_i + b_j from the 64 band inputs (W[j][i] = how many
 * times input i is connected to the + side (W > 0) or the - side (W < 0) of letter j,
 * |W| <= WMAX); a fixed max chain and gates turn the highest score into the output code.
 * Evolution changes the connection counts W and the offsets b; the chip computes the
 * scores exactly (integers), so the fitness below is what the chip does.
 *
 * Fitness (training clips only): sum over clips of min(margin, MCAP), margin = own score
 * minus the best other score (a tie counts as wrong, as on the chip). Mutations: one or a
 * few counts +-1, a count set to 0, an offset +-1..20. (1+1) strategy, a child is kept if
 * its fitness is not worse (neutral drift).
 *
 *   ./evo_letters <pure|guided> <seed> <iterations> [log_every] [budget] > run.txt
 *   budget : upper limit for the sum of all connection counts (0 = none). A bigger score
 *            gives a bigger margin, so without a limit evolution inflates the counts (more
 *            FAs) instead of separating the letters better; with a limit, margin is
 *            comparable and the FA cost is fixed.
 *   pure   : start from all counts 0 (no machine-learning information)
 *   guided : start from the trained (logistic-regression) whole-number templates
 * Writes the final counts to W_<mode>_<seed>[_b<budget>].txt.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#define D 64
#define C 26
#define WMAX 15
#define BMAX 2000
#define MCAP 400

static int N, *X, *Y, *TR;
static int W[C][D], Bv[C];
static int64_t *S;                 /* scores, N x C */

static uint64_t rs = 88172645463325252ULL;
static uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static int ri(int n) { return (int)(rnd() % (uint64_t)n); }

static int64_t margin(int n) {
  int64_t own = S[n * C + Y[n]], best = INT64_MIN;
  for (int j = 0; j < C; j++) if (j != Y[n] && S[n * C + j] > best) best = S[n * C + j];
  return own - best;
}
static int64_t fitness(int *correct) {
  int64_t f = 0; int c = 0;
  for (int n = 0; n < N; n++) {
    if (!TR[n]) continue;
    int64_t m = margin(n);
    if (m > 0) c++;
    if (m > MCAP) m = MCAP;
    if (m < -4 * MCAP) m = -4 * MCAP;
    f += m;
  }
  *correct = c;
  return f;
}
static void acc(double *atr, double *ate) {
  int ctr = 0, ntr = 0, cte = 0, nte = 0;
  for (int n = 0; n < N; n++) {
    int ok = margin(n) > 0;
    if (TR[n]) { ntr++; ctr += ok; } else { nte++; cte += ok; }
  }
  *atr = (double)ctr / ntr; *ate = (double)cte / nte;
}
static void recompute(void) {
  for (int n = 0; n < N; n++) for (int j = 0; j < C; j++) {
    int64_t s = Bv[j];
    for (int i = 0; i < D; i++) s += (int64_t)W[j][i] * X[n * D + i];
    S[n * C + j] = s;
  }
}
static long sumabs(void) { long s = 0; for (int j = 0; j < C; j++) for (int i = 0; i < D; i++) s += abs(W[j][i]); return s; }

/* apply a change of count (j,i) by dw, or of offset j by db, to all scores */
static void apply(int j, int i, int dw, int db) {
  if (dw) { W[j][i] += dw; for (int n = 0; n < N; n++) S[n * C + j] += (int64_t)dw * X[n * D + i]; }
  if (db) { Bv[j] += db; for (int n = 0; n < N; n++) S[n * C + j] += db; }
}

int main(int argc, char **argv) {
  if (argc < 4) { fprintf(stderr, "usage: evo_letters pure|guided seed iterations [log_every]\n"); return 1; }
  int guided = !strcmp(argv[1], "guided");
  rs ^= (uint64_t)atoll(argv[2]) * 0x9E3779B97F4A7C15ULL; for (int k = 0; k < 20; k++) rnd();
  long iters = atol(argv[3]);
  long logev = argc > 4 ? atol(argv[4]) : iters / 50;
  long budget = argc > 5 ? atol(argv[5]) : 0;
  FILE *f = fopen("data.bin", "rb");
  int hdr[3]; if (fread(hdr, 4, 3, f) != 3) return 1;
  N = hdr[0];
  X = malloc(sizeof(int) * N * D); Y = malloc(sizeof(int) * N); TR = malloc(sizeof(int) * N);
  int W0[C][D], B0[C];
  if (fread(X, 4, N * D, f) != (size_t)(N * D) || fread(Y, 4, N, f) != (size_t)N || fread(TR, 4, N, f) != (size_t)N
      || fread(W0, 4, C * D, f) != C * D || fread(B0, 4, C, f) != C) return 1;
  fclose(f);
  S = malloc(sizeof(int64_t) * N * C);
  if (guided) { memcpy(W, W0, sizeof W); memcpy(Bv, B0, sizeof Bv); }
  else { memset(W, 0, sizeof W); memset(Bv, 0, sizeof Bv); }
  recompute();
  int corr; int64_t F = fitness(&corr);
  double atr, ate; acc(&atr, &ate);
  printf("# %s seed %s: start train %.4f test %.4f sum|w| %ld\n", argv[1], argv[2], atr, ate, sumabs());
  printf("# iter train_acc test_acc fitness sum_abs_w\n");
  for (long it = 1; it <= iters; it++) {
    int nm = 1 + ri(3), js[3], is_[3], dws[3], dbs[3];
    for (int k = 0; k < nm; k++) {
      int j = ri(C), i = ri(D), dw = 0, db = 0, r = ri(100);
      if (r < 5) { db = (1 + ri(20)) * (ri(2) ? 1 : -1); if (abs(Bv[j] + db) > BMAX) db = 0; }
      else if (r < 15) { dw = -W[j][i]; }
      else { dw = ri(2) ? 1 : -1; if (abs(W[j][i] + dw) > WMAX) dw = 0; }
      js[k] = j; is_[k] = i; dws[k] = dw; dbs[k] = db;
      apply(j, i, dw, db);
    }
    int c2; int64_t F2 = (budget > 0 && sumabs() > budget) ? INT64_MIN : fitness(&c2);
    if (F2 >= F) { F = F2; corr = c2; }
    else for (int k = nm - 1; k >= 0; k--) apply(js[k], is_[k], -dws[k], -dbs[k]);
    if (it % logev == 0) { acc(&atr, &ate); printf("%ld %.4f %.4f %lld %ld\n", it, atr, ate, (long long)F, sumabs()); fflush(stdout); }
  }
  char fn[64];
  if (budget > 0) snprintf(fn, sizeof fn, "W_%s_%s_b%ld.txt", argv[1], argv[2], budget);
  else snprintf(fn, sizeof fn, "W_%s_%s.txt", argv[1], argv[2]);
  FILE *o = fopen(fn, "w");
  for (int j = 0; j < C; j++) { for (int i = 0; i < D; i++) fprintf(o, "%d ", W[j][i]); fprintf(o, "%d\n", Bv[j]); }
  fclose(o);
  acc(&atr, &ate);
  printf("# final train %.4f test %.4f sum|w| %ld\n", atr, ate, sumabs());
  return 0;
}
