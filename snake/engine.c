/*
 * C port of the move search (snake/search.py + snake/evaluate.py + game.step).
 *
 * It mirrors the Python code exactly (same move order, same evaluation, same
 * pruning) so that at a fixed depth both return identical root scores; it is
 * just ~30-50x faster, so the search reaches more plies within the budget.
 * Boards up to 128 cells and 8 snakes; brain.py falls back to Python otherwise.
 *
 * Build: cc -O2 -shared -fPIC -o _engine.so engine.c  (done by cengine.py)
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef unsigned __int128 u128;

#define MAXS 8
#define MAXB 132
#define MAXN 128

enum { UP = 0, DOWN = 1, LEFT = 2, RIGHT = 3 };
static const int DX[4] = {0, 0, -1, 1};
static const int DY[4] = {1, -1, 0, 0};

/* Weight vector layout (must match WEIGHT_NAMES in cengine.py). */
enum {
    W_SPACE, W_TRAPPED, W_TAIL_UNREACHABLE, W_OPP_SPACE, W_OPP_TRAPPED, W_OPP_ALIVE,
    W_TEAMMATE_ALIVE, W_LENGTH_LEAD, W_LENGTH_LEAD_CAP, W_LENGTH_BEHIND_CAP,
    W_DUEL_LENGTH_BEHIND_CAP, W_FOOD_HUNGRY, W_FOOD_NORMAL, W_STARVING, W_HEALTH,
    W_H2H_DANGER, W_H2H_THREAT, W_HUNGRY_THRESHOLD, W_DUEL_OPP_SPACE, W_DUEL_OPP_TRAPPED,
    W_DUEL_EDGE, W_DUEL_EDGE_OPP, W_GROW_TARGET, W_FOOD_GROW, W_SIZE,
    W_CONTESTED_FOOD, W_ADVERSARY_RADIUS,
    W_BG_FOOD_HEALTH, W_GROW_ABS, W_GROW_ABS_CAP, W_JOINT_RADIUS, W_EAT_NOW, W_EAT_DECAY, W_FOOD_DENY, W_FOOD_DENY_CAP, W_NO_TRADE, W_SQUEEZE, W_CENTER_PULL, W_EDGE_MULTI, W_CENTER_NOFOOD, W_SELF_SQUEEZE, W_FOOD_ALWAYS, W_TT,
    W_COUNT
};

#define WIN 10000000.0
#define LOSS (-10000000.0)
#define DRAW (-5000000.0)
#define PLY_BONUS 1000.0

typedef struct {
    int id;      /* index in the root snake list */
    int len;
    int health;
    short body[MAXB];
} Snake;

typedef struct {
    int n;
    Snake s[MAXS];
    u128 food;
} State;

/* ------------------------------------------------------------------ globals */
/* Search context. Not thread-safe: cengine.py loads one copy of the library
   per thread, so every thread has its own globals. */
static int W, H, N;
static int NB_CNT[MAXN];
static int NB_DIR[MAXN][4];
static int NB_CELL[MAXN][4];
static u128 FULL, NOT_LEFT, NOT_RIGHT;
static double WT[W_COUNT];
static int ME;               /* root id of our snake */
static unsigned TEAM;        /* bitmask of teammate root ids */
static int ROOT_OPP_COUNT;
static unsigned ADV;         /* bitmask of adversary root ids */
static long NODES;
static double DEADLINE;
static int TIMED_OUT;

/* Zobrist keys (filled once). */
static uint64_t ZB[MAXS][MAXB][MAXN];
static uint64_t ZF[MAXN];
static int ZB_READY = 0;

/* Best-reply table for move ordering (heap allocated on first use). */
#define HT_BITS 18
#define HT_SIZE (1u << HT_BITS)
typedef struct { uint64_t key; uint32_t gen; uint8_t move; } HtEntry;
static HtEntry *HT = 0;
static uint32_t GEN = 0;

/* Value table (transpositions): key includes healths and ply; entries are valid
 * only for the same remaining depth within one search (GEN). */
#define TT_BITS 18
#define TT_SIZE (1u << TT_BITS)
enum { TT_EXACT = 0, TT_LOWER = 1, TT_UPPER = 2 };
typedef struct { uint64_t key; double value; uint32_t gen; uint8_t depth, flag; } TtEntry;
static TtEntry *TT = 0, *TT_BUF = 0;
static uint64_t ZH[MAXS][128];
static uint64_t ZPLY[64];

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec * 1e-9;
}

static uint64_t rng_state = 0x9E3779B97F4A7C15ull;  
static uint64_t rnd64(void) {
    uint64_t z = (rng_state += 0x9E3779B97F4A7C15ull);
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    return z ^ (z >> 31);
}

static inline u128 bit(int c) { return ((u128)1) << c; }

static inline int popcnt(u128 x) {
    return __builtin_popcountll((uint64_t)x) + __builtin_popcountll((uint64_t)(x >> 64));
}

/* Python semantics for % and // (needed when a cell is -1). */
static inline int pymod(int a, int b) { int r = a % b; return r < 0 ? r + b : r; }
static inline int pydiv(int a, int b) { int q = a / b; if ((a % b != 0) && ((a < 0) != (b < 0))) q--; return q; }
static inline int manhattan(int a, int b) {
    return abs(pymod(a, W) - pymod(b, W)) + abs(pydiv(a, W) - pydiv(b, W));
}

static void init_zobrist(void) {
    for (int i = 0; i < MAXS; i++)
        for (int j = 0; j < MAXB; j++)
            for (int c = 0; c < MAXN; c++) ZB[i][j][c] = rnd64();
    for (int c = 0; c < MAXN; c++) ZF[c] = rnd64();
    for (int i = 0; i < MAXS; i++)
        for (int j = 0; j < 128; j++) ZH[i][j] = rnd64();
    for (int i = 0; i < 64; i++) ZPLY[i] = rnd64();
}

static void setup_board(int w, int h) {
    W = w; H = h; N = w * h;
    FULL = 0; NOT_LEFT = 0; NOT_RIGHT = 0;
    for (int c = 0; c < N; c++) {
        int x = c % w, y = c / w;
        FULL |= bit(c);
        if (x > 0) NOT_LEFT |= bit(c);
        if (x < w - 1) NOT_RIGHT |= bit(c);
        int k = 0;
        for (int d = 0; d < 4; d++) {
            int nx = x + DX[d], ny = y + DY[d];
            if (nx >= 0 && nx < w && ny >= 0 && ny < h) {
                NB_DIR[c][k] = d;
                NB_CELL[c][k] = ny * w + nx;
                k++;
            }
        }
        NB_CNT[c] = k;
    }
    if (!ZB_READY) { init_zobrist(); ZB_READY = 1; }
}

static int find(const State *st, int id) {
    for (int k = 0; k < st->n; k++)
        if (st->s[k].id == id) return k;
    return -1;
}

/* ------------------------------------------------------------------- rules */
static u128 blocked_cells(const State *st) {
    u128 b = 0;
    for (int k = 0; k < st->n; k++) {
        const Snake *s = &st->s[k];
        int moves = s->len < 2 || s->body[s->len - 1] != s->body[s->len - 2];
        int upto = moves ? s->len - 1 : s->len;
        for (int i = 0; i < upto; i++) b |= bit(s->body[i]);
    }
    return b;
}

static void step(const State *st, const int *moves /* by slot */, State *out) {
    State m;
    m.n = st->n;
    u128 eaten = 0;
    for (int k = 0; k < st->n; k++) {
        const Snake *s = &st->s[k];
        Snake *t = &m.s[k];
        int d = moves[k];
        int h = s->body[0];
        int x = h % W + DX[d], y = h / W + DY[d];
        int nh = (x >= 0 && x < W && y >= 0 && y < H) ? y * W + x : -1;
        t->id = s->id;
        t->body[0] = (short)nh;
        memcpy(&t->body[1], &s->body[0], sizeof(short) * (s->len - 1));
        t->len = s->len;
        t->health = s->health - 1;
        if (nh >= 0 && (st->food >> nh) & 1) {
            t->health = 100;
            t->body[t->len] = t->body[t->len - 1];
            t->len++;
            eaten |= bit(nh);
        }
    }
    out->food = st->food & ~eaten;
    /* out of health / bounds */
    int alive[MAXS], na = 0;
    for (int k = 0; k < m.n; k++)
        if (m.s[k].health > 0 && m.s[k].body[0] >= 0) alive[na++] = k;
    u128 bodies = 0;
    for (int i = 0; i < na; i++) {
        Snake *s = &m.s[alive[i]];
        for (int j = 1; j < s->len; j++) bodies |= bit(s->body[j]);
    }
    out->n = 0;
    for (int i = 0; i < na; i++) {
        Snake *s = &m.s[alive[i]];
        int head = s->body[0];
        if ((bodies >> head) & 1) continue;
        int lost = 0;
        for (int j = 0; j < na; j++) {
            if (j == i) continue;
            Snake *o = &m.s[alive[j]];
            if (o->body[0] == head && o->len >= s->len) { lost = 1; break; }
        }
        if (!lost) out->s[out->n++] = *s;
    }
}

/* -------------------------------------------------------------- evaluation */
static void territory(const State *st, int *counts, u128 *owned, int *food_at) {
    int n = st->n;
    u128 release[MAXB + 2];
    int last_release = 0;
    memset(release, 0, sizeof(release));
    u128 heads = 0, blocked = 0;
    /* free_at[c] = max over snakes/segments of t; segments nearer the head
       have larger t, and different snakes never share a cell. */
    int free_at[MAXN];
    for (int c = 0; c < N; c++) free_at[c] = 0;
    for (int k = 0; k < n; k++) {
        const Snake *s = &st->s[k];
        int t = s->len;
        heads |= bit(s->body[0]);
        for (int i = 0; i < s->len; i++, t--) {
            int c = s->body[i];
            if (t > free_at[c]) free_at[c] = t;
        }
    }
    for (int c = 0; c < N; c++) {
        int t = free_at[c];
        if (t) {
            release[t] |= bit(c);
            blocked |= bit(c);
            if (t > last_release) last_release = t;
        }
    }
    u128 food_mask = st->food;
    int order[MAXS], lengths[MAXS];
    for (int k = 0; k < n; k++) { order[k] = k; lengths[k] = st->s[k].len; }
    /* stable sort by -length */
    for (int i = 1; i < n; i++) {
        int v = order[i], j = i - 1;
        while (j >= 0 && lengths[order[j]] < lengths[v]) { order[j + 1] = order[j]; j--; }
        order[j + 1] = v;
    }
    u128 frontier[MAXS], nw[MAXS];
    for (int k = 0; k < n; k++) {
        owned[k] = bit(st->s[k].body[0]);
        frontier[k] = owned[k];
        counts[k] = 1;
    }
    u128 visited = heads;
    for (int k = 0; k < n; k++) food_at[k] = -1;
    int d = 0;
    for (;;) {
        d++;
        if (d <= MAXB) blocked &= ~release[d];
        u128 avail = FULL & ~visited & ~blocked;
        u128 taken = 0;
        for (int k = 0; k < n; k++) nw[k] = 0;
        int i = 0;
        while (i < n) {
            int j = i, ln = lengths[order[i]];
            while (j < n && lengths[order[j]] == ln) j++;
            u128 seen = 0, dup = 0;
            for (int q = i; q < j; q++) {
                int k = order[q];
                u128 src = frontier[k];
                if (counts[k] >= d) src |= owned[k];
                if (!src) continue;
                u128 e = ((src & NOT_RIGHT) << 1) | ((src & NOT_LEFT) >> 1) | (src << W) | (src >> W);
                u128 g = e & avail & ~taken;
                nw[k] = g;
                dup |= seen & g;
                seen |= g;
            }
            if (dup)
                for (int q = i; q < j; q++) nw[order[q]] &= ~dup;
            taken |= seen;
            i = j;
        }
        int any_new = taken != 0;
        if (any_new) visited |= taken;
        for (int k = 0; k < n; k++) {
            u128 g = nw[k];
            frontier[k] = g;
            if (g) { owned[k] |= g; counts[k] += popcnt(g); }
            if (food_at[k] < 0 && (g & food_mask)) food_at[k] = d;
        }
        if (!any_new && d >= last_release) break;
    }
}

static double evaluate(const State *st, int mk) {
    const double *w = WT;
    int n = st->n;
    const Snake *me = &st->s[mk];
    int my_len = me->len;
    int counts[MAXS];
    u128 owned[MAXS];
    int food_at[MAXS];
    territory(st, counts, owned, food_at);
    int food_dist = food_at[mk];
    double score = 0.0;

    int my_space = counts[mk];
    score += my_space * w[W_SPACE];
    if (my_space < my_len) score -= (my_len - my_space) * w[W_TRAPPED];
    int tail = me->body[me->len - 1];
    if (!((owned[mk] >> tail) & 1) && my_space < my_len * 2) score -= w[W_TAIL_UNREACHABLE];

    int duel = n == 2 && !((TEAM >> st->s[1 - mk].id) & 1);
    double opp_space_w = duel ? w[W_DUEL_OPP_SPACE] : w[W_OPP_SPACE];
    double opp_trapped_w = duel ? w[W_DUEL_OPP_TRAPPED] : w[W_OPP_TRAPPED];
    int max_opp_len = 0;
    int my_head = me->body[0];
    int hx = my_head % W, hy = my_head / W;
    if (!duel && n > 2) {
        double cp = food_dist >= 0 ? w[W_CENTER_PULL] : w[W_CENTER_PULL] + w[W_CENTER_NOFOOD];
        if (cp != 0.0)
            score -= cp * 0.5 * (abs(2 * hx - (W - 1)) + abs(2 * hy - (H - 1)));
        if (w[W_EDGE_MULTI] != 0.0 && (hx == 0 || hy == 0 || hx == W - 1 || hy == H - 1))
            score -= w[W_EDGE_MULTI];
    }
    if (w[W_SELF_SQUEEZE] != 0.0) {
        int exits = 0;
        for (int i = 0; i < NB_CNT[my_head]; i++)
            if ((owned[mk] >> NB_CELL[my_head][i]) & 1) exits++;
        if (exits < 3) score -= w[W_SELF_SQUEEZE] * (3 - exits);
    }
    for (int k = 0; k < n; k++) {
        if (k == mk) continue;
        const Snake *s = &st->s[k];
        if ((TEAM >> s->id) & 1) { score += w[W_TEAMMATE_ALIVE]; continue; }
        int olen = s->len;
        score -= w[W_OPP_ALIVE];
        score -= counts[k] * opp_space_w;
        if (counts[k] < olen) {
            double r = (double)(olen - counts[k]) / (double)(olen > 1 ? olen : 1);
            score += opp_trapped_w * (r < 1.0 ? r : 1.0);
        }
        if (olen > max_opp_len) max_opp_len = olen;
        if (w[W_FOOD_DENY] != 0.0 && !duel && n > 2) {
            double fa = food_at[k] < 0 ? w[W_FOOD_DENY_CAP]
                      : (food_at[k] < w[W_FOOD_DENY_CAP] ? food_at[k] : w[W_FOOD_DENY_CAP]);
            score += w[W_FOOD_DENY] * fa;
        }
        int oh = s->body[0];
        if (w[W_SQUEEZE] != 0.0) {
            int exits = 0;
            for (int i = 0; i < NB_CNT[oh]; i++)
                if ((owned[k] >> NB_CELL[oh][i]) & 1) exits++;
            if (exits < 3) score += w[W_SQUEEZE] * (3 - exits);
        }
        int man = abs(oh % W - hx) + abs(oh / W - hy);
        if (man == 2) {
            if (olen >= my_len) score -= w[W_H2H_DANGER];
            else score += w[W_H2H_THREAT];
        }
    }

    if (duel && w[W_DUEL_EDGE] != 0.0) {
        if (hx == 0 || hy == 0 || hx == W - 1 || hy == H - 1) score -= w[W_DUEL_EDGE];
        for (int k = 0; k < n; k++) {
            if (k == mk) continue;
            int ox = st->s[k].body[0] % W, oy = st->s[k].body[0] / W;
            if (ox == 0 || oy == 0 || ox == W - 1 || oy == H - 1)
                score += w[W_DUEL_EDGE] * w[W_DUEL_EDGE_OPP];
        }
    }

    double lead = max_opp_len ? (double)(my_len - max_opp_len) : w[W_LENGTH_LEAD_CAP];
    double behind_cap = duel ? w[W_DUEL_LENGTH_BEHIND_CAP] : w[W_LENGTH_BEHIND_CAP];
    if (lead > w[W_LENGTH_LEAD_CAP]) lead = w[W_LENGTH_LEAD_CAP];
    if (lead < -behind_cap) lead = -behind_cap;
    score += lead * w[W_LENGTH_LEAD];

    int health = me->health;
    if (food_dist < 0) {
        if (health < 20) score -= w[W_STARVING] * (20 - health) / 20;
    } else {
        if (food_dist > health) score -= w[W_STARVING];
        if (health < w[W_HUNGRY_THRESHOLD]) score -= food_dist * w[W_FOOD_HUNGRY];
        else if (max_opp_len && my_len - max_opp_len < 2) score -= food_dist * w[W_FOOD_NORMAL];
    }
    score += health < w[W_HUNGRY_THRESHOLD] ? health * w[W_HEALTH] : w[W_HUNGRY_THRESHOLD] * w[W_HEALTH];
    if (w[W_FOOD_ALWAYS] != 0.0 && food_dist >= 0) score -= food_dist * w[W_FOOD_ALWAYS];

    if (!duel && n > 2) {
        if (w[W_GROW_ABS] != 0.0)
            score += (my_len < w[W_GROW_ABS_CAP] ? my_len : w[W_GROW_ABS_CAP]) * w[W_GROW_ABS];
        double short_ = w[W_GROW_TARGET] - my_len;
        if (short_ > 0) {
            score -= short_ * w[W_SIZE];
            if (food_dist >= 0) score -= food_dist * w[W_FOOD_GROW];
            else if (st->food) {
                int near = 1 << 30;
                for (int c = 0; c < N; c++)
                    if ((st->food >> c) & 1) {
                        int dd = abs(c % W - hx) + abs(c / W - hy);
                        if (dd < near) near = dd;
                    }
                score -= near * w[W_FOOD_GROW] * w[W_CONTESTED_FOOD];
            }
        }
    }
    return score;
}

/* ------------------------------------------------------------------ search */
static int safe_moves(const State *st, int k, u128 blocked, int *dirs, int *cells) {
    int h = st->s[k].body[0], m = 0;
    for (int i = 0; i < NB_CNT[h]; i++) {
        int c = NB_CELL[h][i];
        if (!((blocked >> c) & 1)) { dirs[m] = NB_DIR[h][i]; cells[m] = c; m++; }
    }
    return m;
}

static int moves_of(const State *st, int k, u128 blocked, int *dirs) {
    int cells[4];
    int m = safe_moves(st, k, blocked, dirs, cells);
    if (!m) {
        int h = st->s[k].body[0];
        dirs[0] = NB_CNT[h] ? NB_DIR[h][0] : UP;
        m = 1;
    }
    return m;
}

static int background_move(const State *st, int k, u128 blocked) {
    const Snake *s = &st->s[k];
    int dirs[4], cells[4];
    int m = safe_moves(st, k, blocked, dirs, cells);
    int best = -1, best_free = -1;
    for (int i = 0; i < m; i++) {
        int c = cells[i], fr = 0;
        for (int j = 0; j < NB_CNT[c]; j++)
            if (!((blocked >> NB_CELL[c][j]) & 1)) fr++;
        if (((st->food >> c) & 1) && s->health < WT[W_BG_FOOD_HEALTH]) fr += 2;
        if (fr > best_free) { best = dirs[i]; best_free = fr; }
    }
    if (best >= 0) return best;
    int d2[4];
    moves_of(st, k, blocked, d2);
    return d2[0];
}

static int terminal(const State *st, int ply, double *out) {
    int mk = find(st, ME);
    int opp_alive = 0;
    for (int k = 0; k < st->n; k++)
        if (st->s[k].id != ME && !((TEAM >> st->s[k].id) & 1)) opp_alive++;
    if (mk < 0) {
        if (st->n == 0) { *out = DRAW + ply * PLY_BONUS; return 1; }
        int dead = ROOT_OPP_COUNT - opp_alive;
        *out = LOSS + ply * PLY_BONUS + dead * 100 * PLY_BONUS;
        return 1;
    }
    if (st->n == 1) { *out = WIN - ply * PLY_BONUS; return 1; }
    return 0;
}

static uint64_t state_key(const State *st) {
    uint64_t h = 0;
    for (int k = 0; k < st->n; k++) {
        const Snake *s = &st->s[k];
        h ^= ZB[s->id][0][s->len < MAXN ? s->len : 0] * 0x100000001b3ull;
        for (int i = 0; i < s->len; i++) h ^= ZB[s->id][i][s->body[i]];
    }
    for (int c = 0; c < N; c++)
        if ((st->food >> c) & 1) h ^= ZF[c];
    return h;
}

static int ht_get(uint64_t key) {
    HtEntry *e = &HT[key & (HT_SIZE - 1)];
    if (e->gen == GEN && e->key == key) return e->move;
    return -1;
}
static void ht_put(uint64_t key, int mv) {
    HtEntry *e = &HT[key & (HT_SIZE - 1)];
    e->gen = GEN; e->key = key; e->move = (uint8_t)mv;
}

static double search_max(const State *st, int depth, int ply, double alpha, double beta);

static inline void check_time(void) {
    NODES++;
    if ((NODES & 15) == 0 && now_sec() > DEADLINE) TIMED_OUT = 1;
}

/* Opponent move sets for our move `my_move` (see Searcher._reply_sets). */
typedef struct { int n; int moves[64][MAXS]; } ReplySets;

static void reply_sets(const State *st, u128 blocked, int mk, int my_move, ReplySets *rs) {
    const Snake *me = &st->s[mk];
    int h = me->body[0];
    int my_target = -1;
    for (int i = 0; i < NB_CNT[h]; i++)
        if (NB_DIR[h][i] == my_move) my_target = NB_CELL[h][i];
    int defaults[MAXS];
    int sk[MAXS], sdist[MAXS], sn = 0;
    int sopts[MAXS][4], scnt[MAXS];
    for (int k = 0; k < st->n; k++) {
        if (k == mk) { defaults[k] = my_move; continue; }
        defaults[k] = background_move(st, k, blocked);
        if ((ADV >> st->s[k].id) & 1) {
            int dirs[4];
            int m = moves_of(st, k, blocked, dirs);
            /* stable sort by distance from the new cell to my_target */
            int dist[4];
            int oh = st->s[k].body[0];
            for (int i = 0; i < m; i++) {
                dist[i] = 999;
                for (int j = 0; j < NB_CNT[oh]; j++)
                    if (NB_DIR[oh][j] == dirs[i]) { dist[i] = manhattan(NB_CELL[oh][j], my_target); break; }
            }
            for (int i = 1; i < m; i++) {
                int dv = dirs[i], ds = dist[i], j = i - 1;
                while (j >= 0 && dist[j] > ds) { dirs[j + 1] = dirs[j]; dist[j + 1] = dist[j]; j--; }
                dirs[j + 1] = dv; dist[j + 1] = ds;
            }
            if (WT[W_NO_TRADE] != 0.0 && m > 1 && st->n > 2 && my_target >= 0 && ((st->food >> my_target) & 1) && st->s[k].len == me->len && dist[0] == 0) {
                for (int i = 1; i < m; i++) dirs[i - 1] = dirs[i];
                m--;
            }
            sk[sn] = k; sdist[sn] = manhattan(oh, h); scnt[sn] = m;
            memcpy(sopts[sn], dirs, sizeof(int) * m);
            sn++;
        }
    }
    /* stable sort searched by distance */
    for (int i = 1; i < sn; i++) {
        int a = sk[i], b = sdist[i], c = scnt[i], o[4];
        memcpy(o, sopts[i], sizeof(o));
        int j = i - 1;
        while (j >= 0 && sdist[j] > b) {
            sk[j + 1] = sk[j]; sdist[j + 1] = sdist[j]; scnt[j + 1] = scnt[j];
            memcpy(sopts[j + 1], sopts[j], sizeof(o));
            j--;
        }
        sk[j + 1] = a; sdist[j + 1] = b; scnt[j + 1] = c; memcpy(sopts[j + 1], o, sizeof(o));
    }
    rs->n = 0;
    if (!sn) {
        memcpy(rs->moves[rs->n++], defaults, sizeof(defaults));
        return;
    }
    int nclose = 0;
    for (int i = 0; i < sn; i++)
        if (sdist[i] <= WT[W_JOINT_RADIUS]) nclose++;
    int start = 0;
    int skip_a = -1, skip_b = -1;
    if (nclose >= 2) {
        /* the two closest are the first two entries with dist <= 3 */
        int ia = -1, ib = -1;
        for (int i = 0; i < sn; i++)
            if (sdist[i] <= WT[W_JOINT_RADIUS]) { if (ia < 0) ia = i; else if (ib < 0) ib = i; }
        for (int x = 0; x < scnt[ia]; x++)
            for (int y = 0; y < scnt[ib]; y++) {
                int *mv = rs->moves[rs->n++];
                memcpy(mv, defaults, sizeof(defaults));
                mv[sk[ia]] = sopts[ia][x];
                mv[sk[ib]] = sopts[ib][y];
            }
        skip_a = ia; skip_b = ib;
    }
    for (int i = start; i < sn; i++) {
        if (i == skip_a || i == skip_b) continue;
        for (int x = 0; x < scnt[i]; x++) {
            int *mv = rs->moves[rs->n++];
            memcpy(mv, defaults, sizeof(defaults));
            mv[sk[i]] = sopts[i][x];
        }
    }
}

static double search_min(const State *st, u128 blocked, int my_move, int depth, int ply, double alpha, double beta) {
    int mk = find(st, ME);
    ReplySets rs;
    reply_sets(st, blocked, mk, my_move, &rs);
    double worst = INFINITY;
    int bonus_on = WT[W_EAT_NOW] != 0.0 && st->n > 2;
    int my_len = st->s[mk].len;
    /* Refutation table (tt only): try the reply that was best here last time first. */
    uint64_t rkey = 0;
    int first = 0, best_r = 0;
    if (TT && rs.n > 1) {
        rkey = (state_key(st) ^ ZPLY[my_move] * 0x9E3779B97F4A7C15ull) + 0x51ED27;
        int hint = ht_get(rkey);
        if (hint > 0 && hint < rs.n) first = hint;
    }
    for (int ri = 0; ri < rs.n; ri++) {
        int r = ri == 0 ? first : (ri <= first ? ri - 1 : ri);
        State child;
        step(st, rs.moves[r], &child);
        double bonus = 0.0;
        if (bonus_on) {
            int ck = find(&child, ME);
            if (ck >= 0 && child.s[ck].len > my_len) bonus = WT[W_EAT_NOW] * pow(WT[W_EAT_DECAY], ply);
        }
        double v = bonus != 0.0
            ? search_max(&child, depth - 1, ply + 1, alpha - bonus, beta - bonus) + bonus
            : search_max(&child, depth - 1, ply + 1, alpha, beta);
        if (TIMED_OUT) return 0;
        if (v < worst) { worst = v; best_r = r; }
        if (worst < beta) beta = worst;
        if (alpha >= beta) break;
    }
    if (TT && rs.n > 1) ht_put(rkey, best_r);
    return worst;
}

static double search_max(const State *st, int depth, int ply, double alpha, double beta) {
    check_time();
    if (TIMED_OUT) return 0;
    double t;
    if (terminal(st, ply, &t)) return t;
    int mk = find(st, ME);
    if (depth == 0) return evaluate(st, mk);
    u128 blocked = blocked_cells(st);
    int moves[4];
    int m = moves_of(st, mk, blocked, moves);
    uint64_t key = 0;
    int use_key = m > 1;
    if (use_key) {
        key = state_key(st);
        int hint = ht_get(key);
        if (hint >= 0 && moves[0] != hint) {
            int pos = -1;
            for (int i = 0; i < m; i++) if (moves[i] == hint) pos = i;
            if (pos > 0) {
                for (int i = pos; i > 0; i--) moves[i] = moves[i - 1];
                moves[0] = hint;
            }
        }
    }
    TtEntry *te = 0;
    uint64_t vkey = 0;
    double alpha0 = alpha;
    if (TT && ply < 64) {
        vkey = (use_key ? key : state_key(st)) ^ ZPLY[ply];
        for (int k = 0; k < st->n; k++) {
            int hp = st->s[k].health;
            vkey ^= ZH[st->s[k].id][hp < 0 ? 0 : hp > 127 ? 127 : hp];
        }
        te = &TT[vkey & (TT_SIZE - 1)];
        if (te->gen == GEN && te->key == vkey && te->depth == depth) {
            if (te->flag == TT_EXACT) return te->value;
            if (te->flag == TT_LOWER && te->value >= beta) return te->value;
            if (te->flag == TT_UPPER && te->value <= alpha) return te->value;
        }
    }
    double best = -INFINITY;
    int best_move = moves[0];
    for (int i = 0; i < m; i++) {
        double v = search_min(st, blocked, moves[i], depth, ply, alpha, beta);
        if (TIMED_OUT) return 0;
        if (v > best) { best = v; best_move = moves[i]; }
        if (best > alpha) alpha = best;
        if (alpha >= beta) break;
    }
    if (use_key) ht_put(key, best_move);
    if (te) {
        te->key = vkey; te->gen = GEN; te->depth = (uint8_t)depth; te->value = best;
        te->flag = best >= beta ? TT_LOWER : best <= alpha0 ? TT_UPPER : TT_EXACT;
    }
    return best;
}

/*
 * Returns the chosen direction (0=up 1=down 2=left 3=right).
 * bodies: concatenated bodies (cell indices), lens[k] each.
 * out_scores[4]: root scores of the last completed depth (NAN if not a candidate).
 */
int choose(int w, int h, int n, const int *ids, const int *lens, const int *bodies, const int *healths,
           int nfood, const int *food, int me_id, unsigned team_mask, const double *weights,
           double budget_sec, int max_depth, int max_adversaries,
           int *out_depth, long *out_nodes, double *out_scores) {
    double start = now_sec();
    DEADLINE = start + budget_sec;
    TIMED_OUT = 0;
    NODES = 0;
    setup_board(w, h);
    memcpy(WT, weights, sizeof(double) * W_COUNT);
    ME = me_id;
    TEAM = team_mask;
    if (!HT) {
        HT = (HtEntry *)calloc(HT_SIZE, sizeof(HtEntry));
        if (!HT) return -1;
    }
    if (WT[W_TT] != 0.0 && !TT_BUF) TT_BUF = (TtEntry *)calloc(TT_SIZE, sizeof(TtEntry));
    TT = WT[W_TT] != 0.0 ? TT_BUF : 0;
    GEN++;
    if (GEN == 0) {
        memset(HT, 0, sizeof(HtEntry) * HT_SIZE);
        if (TT_BUF) memset(TT_BUF, 0, sizeof(TtEntry) * TT_SIZE);
        GEN = 1;
    }

    State root;
    root.n = n;
    root.food = 0;
    int off = 0;
    for (int k = 0; k < n; k++) {
        Snake *s = &root.s[k];
        s->id = ids[k];
        s->len = lens[k];
        s->health = healths[k];
        for (int i = 0; i < lens[k]; i++) s->body[i] = bodies[off + i];
        off += lens[k];
    }
    for (int i = 0; i < nfood; i++) root.food |= bit(food[i]);
    for (int i = 0; i < 4; i++) out_scores[i] = NAN;
    *out_depth = 0;

    int mk = find(&root, ME);
    /* adversaries: closest (then longest) others; radius filter unless only one */
    int others[MAXS], no = 0;
    ROOT_OPP_COUNT = 0;
    for (int k = 0; k < n; k++) {
        if (k == mk) continue;
        others[no++] = k;
        if (!((TEAM >> root.s[k].id) & 1)) ROOT_OPP_COUNT++;
    }
    int mh = root.s[mk].body[0];
    for (int i = 1; i < no; i++) {
        int v = others[i], j = i - 1;
        int dv = manhattan(root.s[v].body[0], mh), lv = root.s[v].len;
        while (j >= 0) {
            int u = others[j];
            int du = manhattan(root.s[u].body[0], mh), lu = root.s[u].len;
            if (du > dv || (du == dv && -lu > -lv)) { others[j + 1] = u; j--; }
            else break;
        }
        others[j + 1] = v;
    }
    ADV = 0;
    if (no == 1) ADV = 1u << root.s[others[0]].id;
    else {
        int radius = (int)WT[W_ADVERSARY_RADIUS], taken = 0;
        for (int i = 0; i < no && taken < max_adversaries; i++)
            if (manhattan(root.s[others[i]].body[0], mh) <= radius) { ADV |= 1u << root.s[others[i]].id; taken++; }
    }

    u128 blocked = blocked_cells(&root);
    int order[4];
    int m = moves_of(&root, mk, blocked, order);
    if (m == 1) {
        out_scores[order[0]] = 0;
        *out_nodes = NODES;
        return order[0];
    }
    int best = order[0];
    for (int depth = 1; depth <= max_depth; depth++) {
        double scores[4];
        double alpha = -INFINITY;
        for (int i = 0; i < m; i++) {
            double v = search_min(&root, blocked, order[i], depth, 0, alpha, INFINITY);
            if (TIMED_OUT) break;
            scores[i] = v;
            if (v > alpha) alpha = v;
        }
        if (TIMED_OUT) break;
        *out_depth = depth;
        for (int i = 0; i < 4; i++) out_scores[i] = NAN;
        for (int i = 0; i < m; i++) out_scores[order[i]] = scores[i];
        /* stable sort order by -score */
        for (int i = 1; i < m; i++) {
            int o = order[i]; double sv = scores[i]; int j = i - 1;
            while (j >= 0 && scores[j] < sv) { order[j + 1] = order[j]; scores[j + 1] = scores[j]; j--; }
            order[j + 1] = o; scores[j + 1] = sv;
        }
        best = order[0];
        double top = scores[0];
        if (top >= WIN / 2 || top <= LOSS / 2) break;
    }
    *out_nodes = NODES;
    return best;
}

/* Static evaluation only (for equivalence tests). */
double eval_only(int w, int h, int n, const int *ids, const int *lens, const int *bodies, const int *healths,
                 int nfood, const int *food, int me_id, unsigned team_mask, const double *weights) {
    setup_board(w, h);
    memcpy(WT, weights, sizeof(double) * W_COUNT);
    TEAM = team_mask;
    State st;
    st.n = n; st.food = 0;
    int off = 0;
    for (int k = 0; k < n; k++) {
        st.s[k].id = ids[k]; st.s[k].len = lens[k]; st.s[k].health = healths[k];
        for (int i = 0; i < lens[k]; i++) st.s[k].body[i] = bodies[off + i];
        off += lens[k];
    }
    for (int i = 0; i < nfood; i++) st.food |= bit(food[i]);
    return evaluate(&st, find(&st, me_id));
}
