/*
 * Cartesian Genetic Programming for the frequency matrix chip.
 *
 * Nodes are unchanged frequency adders (FAs): one ADD/SUB source (its level picks
 * the mode) and up to A weighted connections (source, multiplicity 0..63, total
 * <= 63 entries as in a 63-input list). Exact 48-bit arithmetic as in the sum
 * engines: ADD -> min(sum, K), SUB -> max(0, K - sum). Sources: constant low,
 * constant high, the problem's primary inputs (inputs, C constants), then earlier
 * nodes (feed-forward, so FA ids are in calculation order).
 *
 * (1 + LAMBDA) evolution strategy with neutral drift. Phase 1 minimises the
 * error over all test cases; once all cases are exact, phase 2 minimises the
 * number of active FAs while keeping all cases exact.
 *
 *   ./cgp <problem: enc3 | band | band2> <seed> <generations> [nodes]
 * Prints the best netlist (active nodes only) and statistics; check it on unseen
 * cases with verify.py.
 */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

#define A 4            /* connection slots per node */
#define MAXN 64        /* max nodes */
#define MAXP 8         /* max primary inputs */
#define MAXC 160        /* max test cases */
#define LAMBDA 4

typedef uint64_t u64;
static const u64 K = 2814749767106ULL;          /* floor(2^48 / 100) */
static const double FCLK = 200e6;

typedef struct { int src[A]; int mult[A]; int as; } node_t;
typedef struct { node_t n[MAXN]; int out; } geno_t;

static int NN = 40, P = 0, NC = 0;
static u64 pval[MAXC][MAXP]; static int plvl[MAXC][MAXP];
static u64 target[MAXC];
static const char *pname[MAXP];

static u64 rng_s = 88172645463325252ULL;
static u64 rnd(void) { rng_s ^= rng_s << 13; rng_s ^= rng_s >> 7; rng_s ^= rng_s << 17; return rng_s; }
static int rint_(int n) { return (int)(rnd() % (u64)n); }

static u64 step_round(double f) { return (u64)llround(f * 281474976710656.0 / FCLK); }
static u64 step_floor(double f) { return (u64)floor(f * 281474976710656.0 / FCLK); }

/* source index space: 0 const lo, 1 const hi, 2..2+P-1 primaries, 2+P+j node j */
static int nsrc_for(int j) { return 2 + P + j; }

static void random_node(geno_t *g, int j) {
  node_t *n = &g->n[j];
  n->as = rint_(nsrc_for(j));
  for (int k = 0; k < A; k++) { n->src[k] = rint_(nsrc_for(j)); n->mult[k] = rint_(3) ? 1 + rint_(4) : 0; }
}
static void random_geno(geno_t *g) {
  for (int j = 0; j < NN; j++) random_node(g, j);
  g->out = 2 + P + rint_(NN);
}

static void mutate(geno_t *g) {
  int m = 1 + rint_(3);
  for (int t = 0; t < m; t++) {
    int what = rint_(100);
    if (what < 3) { g->out = 2 + P + rint_(NN); continue; }
    int j = rint_(NN); node_t *n = &g->n[j];
    int r = rint_(10);
    if (r < 2) n->as = rint_(nsrc_for(j));
    else if (r < 6) n->src[rint_(A)] = rint_(nsrc_for(j));
    else {
      int k = rint_(A);
      int c = rint_(4);
      if (c == 0) n->mult[k] = 0;
      else if (c == 1) n->mult[k] = 1 + rint_(63);
      else { n->mult[k] += rint_(2) ? 1 : -1; if (n->mult[k] < 0) n->mult[k] = 0; if (n->mult[k] > 63) n->mult[k] = 63; }
    }
  }
}

static void active_set(const geno_t *g, int *act) {
  memset(act, 0, sizeof(int) * MAXN);
  int stack[4 * MAXN * (A + 1)], sp = 0;
  stack[sp++] = g->out;
  while (sp) {
    int s = stack[--sp];
    if (s < 2 + P) continue;
    int j = s - 2 - P;
    if (act[j]) continue;
    act[j] = 1;
    stack[sp++] = g->n[j].as;
    int tot = 0;
    for (int k = 0; k < A; k++) if (g->n[j].mult[k] > 0 && tot < 63) { stack[sp++] = g->n[j].src[k]; tot += g->n[j].mult[k]; }
  }
}

/* evaluate one case; returns output value */
static u64 eval_case(const geno_t *g, int c, const int *act) {
  u64 v[2 + MAXP + MAXN]; int l[2 + MAXP + MAXN];
  v[0] = 0; l[0] = 0; v[1] = 0; l[1] = 1;
  for (int p = 0; p < P; p++) { v[2 + p] = pval[c][p]; l[2 + p] = plvl[c][p]; }
  for (int j = 0; j < NN; j++) {
    int s = 2 + P + j;
    if (!act[j]) { v[s] = 0; l[s] = 0; continue; }
    const node_t *n = &g->n[j];
    u64 sum = 0; int tot = 0;
    for (int k = 0; k < A; k++) {
      int m = n->mult[k];
      if (m <= 0) continue;
      if (tot + m > 63) m = 63 - tot;
      if (m <= 0) break;
      sum += (u64)m * v[n->src[k]]; tot += m;
    }
    int sub = l[n->as];
    u64 r = sub ? (sum >= K ? 0 : K - sum) : (sum >= K ? K : sum);
    v[s] = r; l[s] = r != 0;
  }
  return v[g->out];
}

typedef struct { double err; int exact; int nact; } fit_t;
static fit_t fitness(const geno_t *g) {
  int act[MAXN]; active_set(g, act);
  fit_t f = {0, 1, 0};
  for (int j = 0; j < NN; j++) f.nact += act[j];
  for (int c = 0; c < NC; c++) {
    u64 o = eval_case(g, c, act);
    double d = fabs((double)o - (double)target[c]) / (double)K;
    if (o != target[c]) f.exact = 0;
    f.err += d;
  }
  return f;
}
/* a <= b ? (better or equal) */
static int better_eq(fit_t a, fit_t b) {
  if (a.exact && b.exact) return a.nact <= b.nact;
  if (a.exact != b.exact) return a.exact;
  if (a.err != b.err) return a.err < b.err;
  return a.nact <= b.nact;
}

static void print_src(int s) {
  if (s == 0) printf("const_lo");
  else if (s == 1) printf("const_hi");
  else if (s < 2 + P) printf("%s", pname[s - 2]);
  else printf("FA%d", s - 2 - P);
}
static void print_geno(const geno_t *g) {
  int act[MAXN]; active_set(g, act);
  for (int j = 0; j < NN; j++) {
    if (!act[j]) continue;
    printf("  FA%-3d ADD/SUB=", j); print_src(g->n[j].as); printf("  inputs:");
    int tot = 0;
    for (int k = 0; k < A; k++) {
      int m = g->n[j].mult[k];
      if (m <= 0 || tot >= 63) continue;
      if (tot + m > 63) m = 63 - tot;
      printf(" %dx", m); print_src(g->n[j].src[k]); tot += m;
    }
    if (tot == 0) printf(" (none)");
    printf("\n");
  }
  printf("  output = "); print_src(g->out); printf("\n");
}

static void setup(const char *prob) {
  if (!strcmp(prob, "enc3")) {
    /* 3 level inputs -> output = v x C1 (C1 = 1 Hz) */
    P = 4; pname[0] = "bit0"; pname[1] = "bit1"; pname[2] = "bit2"; pname[3] = "C1(1Hz)";
    u64 c1 = step_round(1.0);
    for (int v = 0; v < 8; v++) {
      for (int b = 0; b < 3; b++) { pval[NC][b] = 0; plvl[NC][b] = (v >> b) & 1; }
      pval[NC][3] = c1; plvl[NC][3] = 1;
      target[NC] = c1 * (u64)v; NC++;
    }
  } else if (!strcmp(prob, "band")) {
    /* measured input f -> K if 435 < f < 445 Hz, else 0; C1 = 435 Hz, C2 = 445 Hz.
       Each frequency is tested with the input's level both low and high (a toggling input
       has no fixed level), so solutions cannot rely on it. */
    P = 3; pname[0] = "f"; pname[1] = "C1(435Hz)"; pname[2] = "C2(445Hz)";
    double fs[] = {0, 1, 50, 200, 400, 430, 434, 434.8, 435.2, 436, 438, 440, 442, 444, 444.8,
                   445.2, 446, 450, 500, 870, 880, 1000, 5000, 50000, 1e6, 2e6};
    int nf = sizeof(fs) / sizeof(fs[0]);
    for (int i = 0; i < nf; i++) for (int lv = 0; lv < 2; lv++) {
      pval[NC][0] = step_floor(fs[i]); plvl[NC][0] = lv;
      pval[NC][1] = step_round(435.0); plvl[NC][1] = 1;
      pval[NC][2] = step_round(445.0); plvl[NC][2] = 1;
      target[NC] = (fs[i] > 435.0 && fs[i] < 445.0) ? K : 0; NC++;
    }
  } else if (!strcmp(prob, "band2")) {
    /* band with a stricter test set: never report in-band outside 435..445 Hz
       (points 0.05 and 0.1 Hz outside each edge), plus 40 log-spaced points up to 2 MHz.
       Inside the band, the first and last 0.2 Hz may still be in transition. */
    P = 3; pname[0] = "f"; pname[1] = "C1(435Hz)"; pname[2] = "C2(445Hz)";
    double fs[80]; int nf = 0;
    double edge[] = {0, 1, 50, 200, 400, 430, 434, 434.8, 434.9, 434.95, 435.2, 436, 438, 440, 442, 444,
                     444.8, 445.05, 445.1, 445.2, 446, 450, 500, 870, 880};
    for (unsigned i = 0; i < sizeof(edge) / sizeof(edge[0]); i++) fs[nf++] = edge[i];
    for (int i = 0; i < 40; i++) fs[nf++] = 1000.0 * pow(2000.0, i / 39.0);
    for (int i = 0; i < nf; i++) for (int lv = 0; lv < 2; lv++) {
      pval[NC][0] = step_floor(fs[i]); plvl[NC][0] = lv;
      pval[NC][1] = step_round(435.0); plvl[NC][1] = 1;
      pval[NC][2] = step_round(445.0); plvl[NC][2] = 1;
      target[NC] = (fs[i] > 435.0 && fs[i] < 445.0) ? K : 0; NC++;
    }
  } else { fprintf(stderr, "unknown problem\n"); exit(1); }
}

int main(int argc, char **argv) {
  if (argc < 4) { fprintf(stderr, "usage: cgp enc3|band|band2 seed generations [nodes]\n"); return 1; }
  setup(argv[1]);
  rng_s ^= (u64)atoll(argv[2]) * 0x9E3779B97F4A7C15ULL; for (int i = 0; i < 20; i++) rnd();
  long gens = atol(argv[3]);
  if (argc > 4) NN = atoi(argv[4]);
  geno_t parent, child, best; random_geno(&parent);
  fit_t fp = fitness(&parent); long first_exact = -1;
  for (long g = 0; g < gens; g++) {
    geno_t bestc; fit_t fb = {1e300, 0, 1 << 30}; int have = 0;
    for (int l = 0; l < LAMBDA; l++) {
      child = parent; mutate(&child);
      fit_t fc = fitness(&child);
      if (!have || better_eq(fc, fb)) { bestc = child; fb = fc; have = 1; }
    }
    if (better_eq(fb, fp)) { parent = bestc; fp = fb; }
    if (fp.exact && first_exact < 0) first_exact = g;
  }
  best = parent;
  printf("problem %s seed %s: exact=%d err=%.6g active FAs=%d first exact at generation %ld\n",
         argv[1], argv[2], fp.exact, fp.err, fp.nact, first_exact);
  print_geno(&best);

  return 0;
}
