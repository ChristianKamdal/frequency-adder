/* Fast core of fmtrain: (1 + lambda) CGP evolution with the frequency-matrix FA arithmetic.
 * Same genome, arithmetic and selection keys as train.py (Problem.run / Problem.score / train key);
 * tests/test_frequency_matrix.py checks that both give identical outputs.
 * Built on demand by train.py:  gcc -O3 -shared -fPIC fmevo.c -o fmevo.so (or .dll)
 */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <time.h>

typedef struct {
    int n_fixed, n_cases, n_out, n_nodes, arity, max_mult, classify, objective, lam;
    const int64_t *val0;      /* n_fixed * n_cases */
    const uint8_t *lvl0;      /* n_fixed * n_cases */
    const double *tgt, *tol;  /* n_out * n_cases */
    int64_t K;
    double step_hz, err_scale, p_empty, target_acc;
    const int *data_fixed; int n_data;
    const int *level_fixed; int n_level;
} prob_t;

typedef struct { double acc, err; int fas, entries; } score_t;

static uint64_t rs;
static inline uint64_t rnd(void) { rs ^= rs << 13; rs ^= rs >> 7; rs ^= rs << 17; return rs; }
static inline int rint_(int n) { return (int)(rnd() % (uint64_t)n); }
static inline double runif(void) { return (rnd() >> 11) * (1.0 / 9007199254740992.0); }

static double now_s(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec * 1e-9; }

/* active nodes: mark from outputs */
static int active(const prob_t *p, const int *iref, const int *imul, const int *sub, const int *outs, uint8_t *act) {
    int N = p->n_nodes, A = p->arity, nf = p->n_fixed, cnt = 0;
    memset(act, 0, N);
    for (int o = 0; o < p->n_out; o++) if (outs[o] >= nf) act[outs[o] - nf] = 1;
    for (int j = N - 1; j >= 0; j--) {
        if (!act[j]) continue;
        cnt++;
        for (int k = 0; k < A; k++) if (imul[j * A + k] && iref[j * A + k] >= nf) act[iref[j * A + k] - nf] = 1;
        if (sub[j] >= nf) act[sub[j] - nf] = 1;
    }
    return cnt;
}

static void run(const prob_t *p, const int *iref, const int *imul, const int *sub, const int *outs,
                const uint8_t *act, int64_t *vals, int64_t *out) {
    int N = p->n_nodes, A = p->arity, nf = p->n_fixed, C = p->n_cases;
    int64_t K = p->K;
    for (int j = 0; j < N; j++) {
        if (!act[j]) continue;
        int64_t *v = vals + (size_t)j * C;
        for (int c = 0; c < C; c++) v[c] = 0;
        for (int k = 0; k < A; k++) {
            int m = imul[j * A + k];
            if (!m) continue;
            int r = iref[j * A + k];
            const int64_t *s = r < nf ? p->val0 + (size_t)r * C : vals + (size_t)(r - nf) * C;
            for (int c = 0; c < C; c++) v[c] += s[c] * m;
        }
        int sr = sub[j];
        for (int c = 0; c < C; c++) {
            int lv = sr < nf ? p->lvl0[(size_t)sr * C + c] : (vals[(size_t)(sr - nf) * C + c] != 0);
            int64_t a = v[c];
            v[c] = lv ? (a >= K ? 0 : K - a) : (a >= K ? K : a);
        }
    }
    for (int o = 0; o < p->n_out; o++) {
        int r = outs[o];
        const int64_t *s = r < nf ? p->val0 + (size_t)r * C : vals + (size_t)(r - nf) * C;
        memcpy(out + (size_t)o * C, s, sizeof(int64_t) * C);
    }
}

static score_t score(const prob_t *p, const int *iref, const int *imul, const int *sub, const int *outs,
                     uint8_t *act, int64_t *vals, int64_t *out) {
    score_t s;
    int N = p->n_nodes, A = p->arity, C = p->n_cases;
    s.fas = active(p, iref, imul, sub, outs, act);
    run(p, iref, imul, sub, outs, act, vals, out);
    s.entries = 0;
    for (int j = 0; j < N; j++) if (act[j]) for (int k = 0; k < A; k++) s.entries += imul[j * A + k];
    double right = 0, err = 0;
    int n = p->n_out * C;
    for (int i = 0; i < n; i++) {
        double t = p->tgt[i];
        if (p->classify) {
            int pred = out[i] >= p->K / 2;
            int ok = pred == (t > 0.5);
            double margin = fabs((double)out[i] / (double)p->K - 0.5);
            right += ok; err += ok ? 0.0 : 1.0 - margin;
        } else {
            double hz = (double)out[i] * p->step_hz;
            double d = fabs(hz - t);
            right += d <= p->tol[i];
            double e = d / p->err_scale; err += e < 1.0 ? e : 1.0;
        }
    }
    s.acc = right / n; s.err = err / n;
    return s;
}

/* selection key, compared lexicographically (bigger is better); mirrors train.py */
static void key(const prob_t *p, score_t s, double k[5]) {
    if (p->objective == 1) {
        int reached = s.acc >= p->target_acc - 1e-12;
        k[0] = s.acc < p->target_acc ? s.acc : p->target_acc;
        k[1] = reached ? -s.fas : 0; k[2] = reached ? -s.entries : 0; k[3] = s.acc; k[4] = -s.err;
    } else if (p->classify) {
        k[0] = s.acc; k[1] = -s.err; k[2] = -s.fas; k[3] = -s.entries; k[4] = 0;
    } else {
        k[0] = -s.err; k[1] = s.acc; k[2] = -s.fas; k[3] = -s.entries; k[4] = 0;
    }
}
static int kcmp(const double *a, const double *b) {
    for (int i = 0; i < 5; i++) { if (a[i] > b[i]) return 1; if (a[i] < b[i]) return -1; }
    return 0;
}

static int rand_ref(const prob_t *p, int j) {
    int k = p->n_data + j, i = rint_(k);
    return i < p->n_data ? p->data_fixed[i] : p->n_fixed + (i - p->n_data);
}
static int rand_mult(const prob_t *p) { return runif() < 0.5 ? 1 : 1 + rint_(p->max_mult); }
static int rand_sub(const prob_t *p, int j) {
    int k = p->n_level + j, i = rint_(k);
    return i < p->n_level ? p->level_fixed[i] : p->n_fixed + (i - p->n_level);
}
static int rand_out(const prob_t *p) {
    if (runif() < 0.9) return p->n_fixed + rint_(p->n_nodes);
    int i = rint_(p->n_data + 2);
    return i < p->n_data ? p->data_fixed[i] : i - p->n_data;
}

static void mutate(const prob_t *p, int *iref, int *imul, int *sub, int *outs) {
    int N = p->n_nodes, A = p->arity;
    int n_genes = N * (A + 1) + p->n_out;
    int nm = 1 + rint_(3);
    for (int t = 0; t < nm; t++) {
        int i = rint_(n_genes);
        if (i < N * A) {
            int j = i / A, idx = i;
            int m = imul[idx]; double x = runif();
            if (m == 0 || x < 0.4) { iref[idx] = rand_ref(p, j); imul[idx] = rand_mult(p); }
            else if (x < 0.6) { iref[idx] = -1; imul[idx] = 0; }
            else if (x < 0.8) { int d = runif() < 0.5 ? -1 : 1; m += d; if (m < 1) m = 1; if (m > p->max_mult) m = p->max_mult; imul[idx] = m; }
            else imul[idx] = rand_mult(p);
            int tot = 0;
            for (int k = 0; k < A; k++) tot += imul[j * A + k];
            if (tot > 63) { imul[idx] -= tot - 63; if (imul[idx] < 0) imul[idx] = 0; }
        } else if (i < N * (A + 1)) {
            int j = i - N * A; sub[j] = rand_sub(p, j);
        } else {
            outs[i - N * (A + 1)] = rand_out(p);
        }
    }
}

/* Run up to `gens` generations from the parent genome (updated in place). Returns generations done.
 * stats out: acc, err, fas, entries of the final parent. */
int fm_evolve(int n_fixed, int n_cases, int n_out, int n_nodes, int arity, int max_mult, int classify,
              int objective, int lam, const int64_t *val0, const uint8_t *lvl0, const double *tgt,
              const double *tol, int64_t K, double step_hz, double err_scale, double p_empty,
              double target_acc, const int *data_fixed, int n_data, const int *level_fixed, int n_level,
              int *iref, int *imul, int *sub, int *outs, long long gens, double time_limit,
              unsigned long long seed, double *stats) {
    prob_t p = {n_fixed, n_cases, n_out, n_nodes, arity, max_mult, classify, objective, lam, val0, lvl0, tgt, tol,
                K, step_hz, err_scale, p_empty, target_acc, data_fixed, n_data, level_fixed, n_level};
    (void)p_empty;
    rs = seed ? seed : 88172645463325252ULL;
    int NA = n_nodes * arity;
    size_t gs = sizeof(int) * (2 * NA + n_nodes + n_out);
    int *buf = malloc(gs * 2);
    int64_t *vals = malloc(sizeof(int64_t) * (size_t)n_nodes * n_cases);
    int64_t *out = malloc(sizeof(int64_t) * (size_t)n_out * n_cases);
    uint8_t *act = malloc(n_nodes);
    int *c_ref = buf, *c_mul = buf + NA, *c_sub = buf + 2 * NA, *c_out = buf + 2 * NA + n_nodes;
    int *b_ref = buf + gs / sizeof(int), *b_mul = b_ref + NA, *b_sub = b_ref + 2 * NA, *b_out = b_ref + 2 * NA + n_nodes;
    score_t ps = score(&p, iref, imul, sub, outs, act, vals, out);
    double pk[5], ck[5], bk[5];
    key(&p, ps, pk);
    double t0 = now_s();
    long long g;
    for (g = 0; g < gens; g++) {
        if ((g & 255) == 0 && time_limit > 0 && now_s() - t0 >= time_limit) break;
        int have = 0; score_t bs = ps;
        for (int l = 0; l < lam; l++) {
            memcpy(c_ref, iref, sizeof(int) * NA); memcpy(c_mul, imul, sizeof(int) * NA);
            memcpy(c_sub, sub, sizeof(int) * n_nodes); memcpy(c_out, outs, sizeof(int) * n_out);
            mutate(&p, c_ref, c_mul, c_sub, c_out);
            score_t cs = score(&p, c_ref, c_mul, c_sub, c_out, act, vals, out);
            key(&p, cs, ck);
            if (!have || kcmp(ck, bk) > 0) {
                have = 1; memcpy(bk, ck, sizeof bk); bs = cs;
                memcpy(b_ref, c_ref, sizeof(int) * NA); memcpy(b_mul, c_mul, sizeof(int) * NA);
                memcpy(b_sub, c_sub, sizeof(int) * n_nodes); memcpy(b_out, c_out, sizeof(int) * n_out);
            }
        }
        if (kcmp(bk, pk) >= 0) {
            memcpy(pk, bk, sizeof pk); ps = bs;
            memcpy(iref, b_ref, sizeof(int) * NA); memcpy(imul, b_mul, sizeof(int) * NA);
            memcpy(sub, b_sub, sizeof(int) * n_nodes); memcpy(outs, b_out, sizeof(int) * n_out);
        }
    }
    stats[0] = ps.acc; stats[1] = ps.err; stats[2] = ps.fas; stats[3] = ps.entries;
    free(buf); free(vals); free(out); free(act);
    return (int)g;
}

/* outputs of one genome (for the equivalence test with the Python evaluator) */
void fm_run(int n_fixed, int n_cases, int n_out, int n_nodes, int arity, const int64_t *val0, const uint8_t *lvl0,
            int64_t K, const int *iref, const int *imul, const int *sub, const int *outs, int64_t *out) {
    prob_t p; memset(&p, 0, sizeof p);
    p.n_fixed = n_fixed; p.n_cases = n_cases; p.n_out = n_out; p.n_nodes = n_nodes; p.arity = arity;
    p.val0 = val0; p.lvl0 = lvl0; p.K = K;
    int64_t *vals = malloc(sizeof(int64_t) * (size_t)n_nodes * n_cases);
    uint8_t *act = malloc(n_nodes);
    active(&p, iref, imul, sub, outs, act);
    run(&p, iref, imul, sub, outs, act, vals, out);
    free(vals); free(act);
}
