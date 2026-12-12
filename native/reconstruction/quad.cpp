// Independent implementation of numerical and topology contracts.
#include "quad.hpp"
#include "qmorph.hpp"
#include <cstring>
#include <map>
#include <numeric>
#include <queue>
#include <unordered_set>
namespace caelab::reconstruction {
namespace {
using Edge = std::array<int32_t, 2>;
Edge edge(int a, int b) { return {std::min(a, b), std::max(a, b)}; }
Vec3 normal(const QuadMesh &m, const int32_t *ids, int n) {
  Vec3 v;
  for (int i = 0; i < n; ++i)
    v += m.normals[ids[i]];
  return unit(v);
}
struct Element {
  Quad ids;
  int n;
};
std::vector<Element> elements(const QuadMesh &m) {
  std::vector<Element> r;
  r.reserve(m.triangles.size() + m.quads.size());
  for (auto t : m.triangles)
    r.push_back({{t[0], t[1], t[2], -1}, 3});
  for (auto q : m.quads)
    r.push_back({q, 4});
  return r;
}
using EdgeMap = std::map<Edge, std::vector<int>>;
EdgeMap tri_edges(const QuadMesh &m) {
  EdgeMap e;
  for (size_t i = 0; i < m.triangles.size(); ++i) {
    auto t = m.triangles[i];
    for (int j = 0; j < 3; ++j)
      e[edge(t[j], t[(j + 1) % 3])].push_back(int(i));
  }
  return e;
}
struct Pair {
  int a, b;
  Quad q;
  double score;
};
bool ordered_pair(const Tri &a, const Tri &b, Quad &q) {
  int s = -1, e = -1, k = -1;
  for (int j = 0; j < 3; ++j) {
    auto contains = [&](int v) {
      return std::find(b.begin(), b.end(), v) != b.end();
    };
    if (contains(a[j]) && contains(a[(j + 1) % 3])) {
      s = a[j];
      e = a[(j + 1) % 3];
      k = a[(j + 2) % 3];
    }
  }
  if (s < 0)
    return false;
  int l = -1;
  for (int v : b)
    if (v != s && v != e)
      l = v;
  if (l < 0 || l == k)
    return false;
  q = {s, l, e, k};
  return true;
}
std::vector<Pair> candidates(const QuadMesh &m, double lower, double upper) {
  std::vector<Pair> p;
  for (auto &[e, ts] : tri_edges(m)) {
    if (ts.size() != 2 || m.locked_edges.count(e))
      continue;
    Quad q;
    if (!ordered_pair(m.triangles[ts[0]], m.triangles[ts[1]], q))
      continue;
    auto g = quad_metrics(m, q);
    if (g.valid && g.min_angle >= lower && g.max_angle <= upper)
      p.push_back({ts[0], ts[1], q, g.min_angle});
  }
  std::stable_sort(p.begin(), p.end(), [](const Pair &a, const Pair &b) {
    if (a.score != b.score)
      return a.score > b.score;
    return std::tie(a.a, a.b) < std::tie(b.a, b.b);
  });
  return p;
}
// General-graph augmenting paths with explicit odd-cycle contraction. Quality
// ordering chooses the initial matching and the traversal preference.
class Matching {
  std::vector<std::vector<int>> g;
  std::vector<int> parent, base, queue;
  std::vector<bool> used, flower;
  int ancestor(int a, int b) {
    std::vector<bool> seen(g.size());
    while (true) {
      a = base[a];
      seen[a] = true;
      if (mate[a] < 0)
        break;
      a = parent[mate[a]];
    }
    while (true) {
      b = base[b];
      if (seen[b])
        return b;
      b = parent[mate[b]];
    }
  }
  void mark(int v, int b, int child) {
    while (base[v] != b) {
      flower[base[v]] = flower[base[mate[v]]] = true;
      parent[v] = child;
      child = mate[v];
      v = parent[mate[v]];
    }
  }
  int path(int root) {
    std::fill(used.begin(), used.end(), false);
    std::fill(parent.begin(), parent.end(), -1);
    std::iota(base.begin(), base.end(), 0);
    queue.clear();
    queue.push_back(root);
    used[root] = true;
    for (size_t h = 0; h < queue.size(); ++h) {
      int v = queue[h];
      for (int u : g[v]) {
        if (base[u] == base[v] || mate[v] == u)
          continue;
        if (u == root || (mate[u] >= 0 && parent[mate[u]] >= 0)) {
          int b = ancestor(v, u);
          std::fill(flower.begin(), flower.end(), false);
          mark(v, b, u);
          mark(u, b, v);
          for (size_t i = 0; i < g.size(); ++i)
            if (flower[base[i]]) {
              base[i] = b;
              if (!used[i]) {
                used[i] = true;
                queue.push_back(int(i));
              }
            }
        } else if (parent[u] < 0) {
          parent[u] = v;
          if (mate[u] < 0)
            return u;
          u = mate[u];
          used[u] = true;
          queue.push_back(u);
        }
      }
    }
    return -1;
  }

public:
  std::vector<int> mate;
  Matching(size_t n, const std::vector<Pair> &p)
      : g(n), parent(n), base(n), used(n), flower(n), mate(n, -1) {
    for (auto &a : p) {
      g[a.a].push_back(a.b);
      g[a.b].push_back(a.a);
      if (mate[a.a] < 0 && mate[a.b] < 0) {
        mate[a.a] = a.b;
        mate[a.b] = a.a;
      }
    }
    for (size_t v = 0; v < n; ++v)
      if (mate[v] < 0) {
        int u = path(int(v));
        while (u >= 0) {
          int prev = parent[u], next = mate[prev];
          mate[u] = prev;
          mate[prev] = u;
          u = next;
        }
      }
  }
};
void pair_triangles(QuadMesh &m, const QuadOptions &o) {
  auto p = candidates(m, o.pair_min_angle, 180 - o.pair_min_angle);
  Matching match(m.triangles.size(), p);
  std::vector<bool> used(m.triangles.size());
  for (auto &a : p)
    if (match.mate[a.a] == a.b && !used[a.a] && !used[a.b]) {
      m.quads.push_back(a.q);
      used[a.a] = used[a.b] = true;
    }
  std::vector<Tri> remain;
  for (size_t i = 0; i < used.size(); ++i)
    if (!used[i])
      remain.push_back(m.triangles[i]);
  m.triangles = std::move(remain);
}
struct Neighborhood {
  std::vector<Element> e;
  std::vector<std::vector<int>> incidence, neighbors, rings;
  Neighborhood(const QuadMesh &m, bool make_rings = false)
      : e(elements(m)), incidence(m.xyz.size()), neighbors(m.xyz.size()),
        rings(m.xyz.size()) {
    for (size_t i = 0; i < e.size(); ++i)
      for (int j = 0; j < e[i].n; ++j) {
        int v = e[i].ids[j];
        incidence[v].push_back(int(i));
        for (int offset : {1, e[i].n - 1}) {
          int u = e[i].ids[(j + offset) % e[i].n];
          if (std::find(neighbors[v].begin(), neighbors[v].end(), u) ==
              neighbors[v].end())
            neighbors[v].push_back(u);
        }
      }
    if (make_rings)
      for (size_t v = 0; v < m.xyz.size(); ++v) {
        std::map<int, std::vector<int>> pieces;
        bool valid = true;
        for (int id : incidence[v]) {
          auto &a = e[id];
          int j = 0;
          while (a.ids[j] != int(v))
            ++j;
          std::vector<int> chain;
          for (int k = 1; k < a.n; ++k)
            chain.push_back(a.ids[(j + k) % a.n]);
          if (!pieces.emplace(chain.front(), chain).second) {
            valid = false;
            break;
          }
        }
        if (!valid || pieces.empty())
          continue;
        int start = pieces.begin()->first, next = start;
        std::vector<int> ring;
        for (size_t k = 0; k < pieces.size(); ++k) {
          auto it = pieces.find(next);
          if (it == pieces.end()) {
            valid = false;
            break;
          }
          auto &c = it->second;
          ring.insert(ring.end(), c.begin(), c.end() - 1);
          next = c.back();
        }
        if (valid && next == start)
          rings[v] = std::move(ring);
      }
  }
};
double node_h(const QuadMesh &m, int v, const QuadOptions &o) {
  return m.node_sizes.empty() ? o.target_size : m.node_sizes[v];
}
struct Objective {
  double minimum = 2, mean = 0;
};
Objective objective(const QuadMesh &m, const Neighborhood &nb, int v, double h,
                    double sq) {
  Objective r;
  double shape = 0;
  for (int k : nb.incidence[v]) {
    auto &a = nb.e[k];
    auto q = element_quality(m, a.ids.data(), a.n, sq > 0);
    // The size objective below is unbounded on the negative side.  An
    // inverted element's sentinel quality (-1) is therefore not a usable
    // penalty: it can outrank a valid, very small or very large element.
    // Geometry is an admissibility condition, separate from optimization.
    if (q.quality < 0 || !std::isfinite(q.quality))
      return {-INFINITY, -INFINITY};
    if (q.quality >= 0)
      shape = q.shape;
    double value = q.quality;
    if (value > 0 && h > 0)
      value = std::min(
          value, 1 - std::abs(std::log(
                         characteristic_length(m, a.ids.data(), a.n) / h)) /
                         std::log(2.5));
    r.minimum = std::min(r.minimum, value);
    r.mean += value + (sq > 0 ? sq * shape : 0);
  }
  if (!nb.incidence[v].empty())
    r.mean /= nb.incidence[v].size();
  return r;
}
std::vector<double> lengths(const QuadMesh &m, const Neighborhood &nb, int v,
                            double h) {
  std::vector<double> r;
  for (int k : nb.incidence[v]) {
    auto &a = nb.e[k];
    r.push_back(characteristic_length(m, a.ids.data(), a.n) / h);
  }
  return r;
}
std::vector<double> qualities(const QuadMesh &m, const Neighborhood &nb,
                              int v) {
  std::vector<double> r;
  for (int k : nb.incidence[v]) {
    auto &a = nb.e[k];
    r.push_back(element_quality(m, a.ids.data(), a.n, false).quality);
  }
  return r;
}
double smallest(const std::vector<double> &v) {
  return *std::min_element(v.begin(), v.end());
}
bool size_floor(const std::vector<double> &now,
                const std::vector<double> &before) {
  for (size_t i = 0; i < now.size(); ++i)
    if (now[i] < .5 && now[i] < before[i] - 1e-9)
      return false;
  return true;
}
bool size_window(const std::vector<double> &now,
                 const std::vector<double> &before) {
  for (size_t i = 0; i < now.size(); ++i)
    if (now[i] < std::min(.8, before[i]) - 1e-9 ||
        now[i] > std::max(1.25, before[i]) + 1e-9)
      return false;
  return true;
}
bool shape_floor(const std::vector<double> &now,
                 const std::vector<double> &before, double floor) {
  for (size_t i = 0; i < now.size(); ++i)
    if (now[i] < std::min(floor, before[i]) - 1e-9)
      return false;
  return true;
}
std::pair<Vec3, Vec3> tangent_basis(Vec3 n) {
  Vec3 axis = std::abs(n.x) < .9 ? Vec3{1, 0, 0} : Vec3{0, 1, 0};
  Vec3 u = unit(cross(n, axis));
  return {u, cross(n, u)};
}
void pattern_search(QuadMesh &m, const Neighborhood &nb, int v, double h,
                    double threshold, double step,
                    const std::vector<double> &initial_sizes) {
  double best = smallest(qualities(m, nb, v));
  if (best >= threshold)
    return;
  auto baseline = h > 0 ? lengths(m, nb, v, h) : std::vector<double>{};
  const auto original_quality = m.project ? qualities(m, nb, v) : std::vector<double>{};
  auto [u, w] = tangent_basis(m.normals[v]);
  Vec3 position = m.xyz[v], position_normal = m.normals[v];
  for (int scale = 0; scale < 6; ++scale, step *= .5) {
    bool improved = true;
    for (int sweep = 0; sweep < 4 && improved; ++sweep) {
      improved = false;
      Vec3 origin = position, origin_normal = position_normal;
      for (int d = 0; d < 8; ++d) {
        double a = d * pi / 4, candidate;
        auto accept = [&]() {
          candidate = smallest(qualities(m, nb, v));
          if (candidate <= best + 1e-6)
            return false;
          if (m.project && !shape_floor(qualities(m, nb, v), original_quality, threshold))
            return false;
          auto sizes = h > 0 ? lengths(m, nb, v, h) : std::vector<double>{};
          return h <= 0 || (size_window(sizes, baseline) &&
                            size_floor(sizes, initial_sizes));
        };
        if (m.trial(v, origin + (u * std::cos(a) + w * std::sin(a)) * step,
                    origin, origin_normal, accept)) {
          best = candidate;
          position = m.xyz[v];
          position_normal = m.normals[v];
          improved = true;
        }
      }
    }
  }
  m.xyz[v] = position;
  m.normals[v] = position_normal;
}
void size_search(QuadMesh &m, const Neighborhood &nb, int v, double h,
                 double step) {
  auto baseline = lengths(m, nb, v, h);
  double best = smallest(baseline);
  if (best >= .5)
    return;
  auto before_q = qualities(m, nb, v);
  auto [u, w] = tangent_basis(m.normals[v]);
  Vec3 position = m.xyz[v], position_normal = m.normals[v];
  for (int scale = 0; scale < 6; ++scale, step *= .5) {
    bool improved = true;
    for (int sweep = 0; sweep < 4 && improved; ++sweep) {
      improved = false;
      Vec3 origin = position, origin_normal = position_normal;
      for (int d = 0; d < 8; ++d) {
        double a = d * pi / 4, candidate;
        auto accept = [&]() {
          auto sizes = lengths(m, nb, v, h);
          candidate = smallest(sizes);
          if (candidate <= best + 1e-6)
            return false;
          auto qs = qualities(m, nb, v);
          for (size_t i = 0; i < qs.size(); ++i)
            if (qs[i] < std::min(.6, before_q[i]) - 1e-9 ||
                sizes[i] > std::max(1.25, baseline[i]) + 1e-9)
              return false;
          return true;
        };
        if (m.trial(v, origin + (u * std::cos(a) + w * std::sin(a)) * step,
                    origin, origin_normal, accept)) {
          best = candidate;
          position = m.xyz[v];
          position_normal = m.normals[v];
          improved = true;
        }
      }
    }
  }
  m.xyz[v] = position;
  m.normals[v] = position_normal;
}
} // namespace
bool triangle_oriented(const QuadMesh &m, const Tri &t) {
  Vec3 a = m.xyz[t[1]] - m.xyz[t[0]], b = m.xyz[t[2]] - m.xyz[t[0]],
       n = m.normals[t[0]] + m.normals[t[1]] + m.normals[t[2]];
  double l = std::max({norm(a), norm(b), 1e-30});
  return dot(cross(a, b), n) > 1e-6 * l * l &&
         (!m.project || element_quality(m, t.data(), 3, false).quality >= 0);
}
QuadMetrics quad_metrics(const QuadMesh &m, const Quad &q) {
  QuadMetrics r{180, 0, 1};
  Vec3 n = normal(m, q.data(), 4);
  Vec3 facet_normal;
  if (m.project)
    facet_normal = cross(m.xyz[q[1]] - m.xyz[q[0]], m.xyz[q[2]] - m.xyz[q[0]]) +
                   cross(m.xyz[q[2]] - m.xyz[q[0]], m.xyz[q[3]] - m.xyz[q[0]]);
  for (int i = 0; i < 4; ++i) {
    Vec3 a = m.xyz[q[(i + 1) % 4]] - m.xyz[q[i]],
         b = m.xyz[q[(i + 3) % 4]] - m.xyz[q[i]];
    double la = norm(a), lb = norm(b);
    if (la < 1e-30 || lb < 1e-30)
      return {0, 180, 0};
    if (dot(cross(a, b), n) <= 0)
      r.valid = 0;
    if (m.project && dot(cross(a, b), facet_normal) <= 0)
      r.valid = 0;
    double deg =
        std::acos(std::clamp(dot(a, b) / (la * lb), -1., 1.)) * 180 / pi;
    r.min_angle = std::min(r.min_angle, deg);
    r.max_angle = std::max(r.max_angle, deg);
  }
  return r;
}
ElementQuality element_quality(const QuadMesh &m, const int32_t *ids, int count,
                               bool want_shape) {
  Vec3 n = normal(m, ids, count);
  Vec3 facet_normal;
  if (m.project && count == 4)
    facet_normal = cross(m.xyz[ids[1]] - m.xyz[ids[0]], m.xyz[ids[2]] - m.xyz[ids[0]]) +
                   cross(m.xyz[ids[2]] - m.xyz[ids[0]], m.xyz[ids[3]] - m.xyz[ids[0]]);
  double maxabs = 0, minj = INFINITY, maxj = 0, minangle = 180, deviation = 0,
         maxcos = -1;
  for (int i = 0; i < count; ++i) {
    Vec3 backward = m.xyz[ids[(i + count - 1) % count]] - m.xyz[ids[i]],
         forward = m.xyz[ids[(i + 1) % count]] - m.xyz[ids[i]];
    // Positive orientation in the smooth CAD tangent plane alone does not
    // exclude a folded bilinear shell element on a strongly curved patch.
    if (m.project && count == 4 && dot(cross(forward, backward), facet_normal) <= 0)
      return {-1, 0};
    Vec3 a = tangent(backward, n), b = tangent(forward, n);
    double j = dot(cross(b, a), n);
    if (j <= 0)
      return {-1, 0};
    minj = std::min(minj, j);
    maxj = std::max(maxj, j);
    double c =
        std::clamp(dot(a, b) / std::sqrt(dot(a, a) * dot(b, b)), -1., 1.);
    maxabs = std::max(maxabs, std::abs(c));
    maxcos = std::max(maxcos, c);
    if (count == 3 && want_shape) {
      double angle = std::acos(c) * 180 / pi;
      minangle = std::min(minangle, angle);
      deviation += std::abs(angle - 60);
    } else if (want_shape) {
      double a = std::abs(c);
      deviation += ((.075 * a * a + 1. / 6) * a * a + 1) * a * 180 / pi;
    }
  }
  if (count == 3 && !want_shape)
    minangle = std::acos(maxcos) * 180 / pi;
  if (count == 3) {
    const double q = minangle / 60;
    if (m.project && q < m.triangle_quality_floor - 1e-12)
      return {-1, 0};
    return {q, 1 - deviation / (count * 60)};
  }
  return {std::min(1 - std::asin(maxabs) * 180 / pi / 90, minj / maxj / 1.2),
          1 - deviation / (count * 90)};
}
double characteristic_length(const QuadMesh &m, const int32_t *ids, int count) {
  double area = norm(cross(m.xyz[ids[1]] - m.xyz[ids[0]],
                           m.xyz[ids[2]] - m.xyz[ids[0]])) *
                .5;
  if (count == 3)
    return std::sqrt(4 * area / std::sqrt(3.));
  area += norm(cross(m.xyz[ids[2]] - m.xyz[ids[0]],
                     m.xyz[ids[3]] - m.xyz[ids[0]])) *
          .5;
  return std::sqrt(area);
}
void smooth(QuadMesh &m, const QuadOptions &o) {
  Neighborhood nb(m, o.sq_weight > 0);
  std::vector<bool> active(m.xyz.size(), true), next(active.size());
  for (int iter = 0; iter < o.smooth_iters; ++iter) {
    std::fill(next.begin(), next.end(), false);
    bool changed = false;
    for (size_t vi = 0; vi < m.xyz.size(); ++vi) {
      int v = int(vi);
      if (m.fixed[v] || !active[v] || nb.neighbors[v].empty())
        continue;
      double h = node_h(m, v, o);
      Objective best = objective(m, nb, v, h, o.sq_weight);
      if (best.minimum >= .85 && best.mean >= .93 * (1 + o.sq_weight))
        continue;
      double floor = std::min(best.minimum, o.relax_floor);
      Vec3 original = m.xyz[v], position = original, centroid;
      Vec3 original_normal = m.normals[v], position_normal = original_normal;
      double mean_distance = 0;
      for (int u : nb.neighbors[v]) {
        centroid += m.xyz[u];
        mean_distance += norm(m.xyz[u] - original);
      }
      centroid = centroid / double(nb.neighbors[v].size());
      mean_distance /= nb.neighbors[v].size();
      std::vector<Vec3> cand{centroid};
      if (h > 0) {
        Vec3 radial;
        for (int u : nb.neighbors[v]) {
          Vec3 d = original - m.xyz[u];
          double length = norm(d);
          radial += length > 1e-30 ? m.xyz[u] + d * (h / length) : original;
        }
        radial = radial / double(nb.neighbors[v].size());
        cand.push_back(radial);
        cand.push_back((radial + centroid) * .5);
      }
      if (o.sq_weight > 0 && !nb.rings[v].empty()) {
        Vec3 square;
        int count = 0;
        auto &r = nb.rings[v];
        for (size_t i = 0; i < r.size(); ++i) {
          int u = r[i];
          if (std::find(nb.neighbors[v].begin(), nb.neighbors[v].end(), u) ==
              nb.neighbors[v].end())
            continue;
          Vec3 a = tangent(m.xyz[r[(i + r.size() - 1) % r.size()]] - m.xyz[u],
                           m.normals[v]),
               b = tangent(m.xyz[r[(i + 1) % r.size()]] - m.xyz[u],
                           m.normals[v]),
               d = tangent(original - m.xyz[u], m.normals[v]);
          double la = norm(a), lb = norm(b), ld = norm(d);
          if (std::min({la, lb, ld}) < 1e-30)
            continue;
          Vec3 bisector = a / la + b / lb;
          double length = norm(bisector);
          if (length < 1e-9)
            continue;
          bisector = bisector / length;
          if (dot(bisector, d) < 0)
            bisector = bisector * -1;
          square += m.xyz[u] + bisector * ld;
          ++count;
        }
        if (count) {
          square = square / double(count);
          cand.push_back(square);
          cand.push_back((square + centroid) * .5);
        }
      }
      auto initial_sizes = h > 0 ? lengths(m, nb, v, h) : std::vector<double>{};
      const auto initial_quality = m.project ? qualities(m, nb, v) : std::vector<double>{};
      for (Vec3 p : cand) {
        Objective value;
        auto accept = [&]() {
          value = objective(m, nb, v, h, o.sq_weight);
          if (m.project && !shape_floor(qualities(m, nb, v), initial_quality, o.relax_floor))
            return false;
          return (value.minimum > best.minimum + 1e-6 ||
                  (value.minimum > floor - 1e-9 && value.mean > best.mean + 1e-6)) &&
                 (h <= 0 || size_floor(lengths(m, nb, v, h), initial_sizes));
        };
        if (m.trial(v, original + tangent(p - original, original_normal),
                    original, original_normal, accept)) {
          position = m.xyz[v];
          position_normal = m.normals[v];
          best = value;
        }
      }
      m.xyz[v] = position;
      m.normals[v] = position_normal;
      if (o.maxmin_below > 0) {
        pattern_search(m, nb, v, h, o.maxmin_below, .1 * mean_distance,
                       initial_sizes);
        if (h > 0)
          size_search(m, nb, v, h, .1 * mean_distance);
      }
      Vec3 delta = m.xyz[v] - original;
      if (delta.x != 0 || delta.y != 0 || delta.z != 0) {
        changed = true;
        next[v] = true;
        for (int id : nb.incidence[v])
          for (int j = 0; j < nb.e[id].n; ++j)
            next[nb.e[id].ids[j]] = true;
      }
    }
    if (!changed)
      break;
    active.swap(next);
  }
}
namespace {
bool pentagon(const Tri &t, const Quad &q, std::array<int, 5> &p) {
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 4; ++j)
      if (q[j] == t[(i + 1) % 3] && q[(j + 1) % 4] == t[i]) {
        p = {t[i], q[(j + 2) % 4], q[(j + 3) % 4], t[(i + 1) % 3],
             t[(i + 2) % 3]};
        std::set<int> unique(p.begin(), p.end());
        return unique.size() == 5;
      }
  return false;
}
bool preserves_locks(const QuadMesh &m, const Tri &t, const Quad &q,
                     const Tri &nt, const Quad &nq) {
  std::set<Edge> before, after;
  for (int i = 0; i < 3; ++i) {
    before.insert(edge(t[i], t[(i + 1) % 3]));
    after.insert(edge(nt[i], nt[(i + 1) % 3]));
  }
  for (int i = 0; i < 4; ++i) {
    before.insert(edge(q[i], q[(i + 1) % 4]));
    after.insert(edge(nq[i], nq[(i + 1) % 4]));
  }
  for (auto &e : m.locked_edges)
    if (before.count(e) && !after.count(e))
      return false;
  return true;
}
struct QuadAdjacency {
  std::map<Edge, std::set<size_t>> owners;
  explicit QuadAdjacency(const QuadMesh &m) {
    for (size_t i = 0; i < m.quads.size(); ++i)
      add(i, m.quads[i]);
  }
  void add(size_t id, const Quad &q) {
    for (int j = 0; j < 4; ++j)
      owners[edge(q[j], q[(j + 1) % 4])].insert(id);
  }
  void replace(size_t id, const Quad &before, const Quad &after) {
    for (int j = 0; j < 4; ++j) {
      auto key = edge(before[j], before[(j + 1) % 4]);
      auto it = owners.find(key);
      if (it != owners.end()) {
        it->second.erase(id);
        if (it->second.empty()) owners.erase(it);
      }
    }
    add(id, after);
  }
  std::set<size_t> incident(const Tri &t) const {
    std::set<size_t> result;
    for (int j = 0; j < 3; ++j) {
      auto it = owners.find(edge(t[j], t[(j + 1) % 3]));
      if (it != owners.end()) result.insert(it->second.begin(), it->second.end());
    }
    // Keep the original increasing quad-index traversal and tie decisions.
    return result;
  }
};
int resplit(QuadMesh &m, double angle) {
  int changed = 0;
  std::vector<bool> replaced(m.triangles.size());
  std::vector<Tri> additions;
  QuadAdjacency adjacency(m);
  for (size_t ti = 0; ti < m.triangles.size(); ++ti) {
    auto t = m.triangles[ti];
    double tq = element_quality(m, t.data(), 3).quality;
    if (tq < 0 || tq * 60 >= angle)
      continue;
    bool accepted = false;
    for (size_t qi : adjacency.incident(t)) {
      if (accepted) break;
      auto q = m.quads[qi];
      std::array<int, 5> p;
      if (!pentagon(t, q, p))
        continue;
      double pairq = std::min(tq, element_quality(m, q.data(), 4).quality);
      for (int j = 0; j < 4; ++j) {
        Tri nt{p[(j + 4) % 5], p[j], p[(j + 1) % 5]};
        Quad nq{p[(j + 1) % 5], p[(j + 2) % 5], p[(j + 3) % 5], p[(j + 4) % 5]};
        if (!preserves_locks(m, t, q, nt, nq))
          continue;
        double a = element_quality(m, nt.data(), 3).quality,
               b = element_quality(m, nq.data(), 4).quality;
        if (a > tq + 1e-6 && std::min(a, b) > pairq + 1e-6) {
          m.triangles[ti] = nt;
          replaced[ti] = true; additions.push_back(nt);
          m.quads[qi] = nq;
          adjacency.replace(qi, q, nq);
          ++changed;
          accepted = true;
          break;
        }
      }
    }
  }
  std::vector<Tri> remaining;
  for(size_t i=0;i<m.triangles.size();++i)if(!replaced[i])remaining.push_back(m.triangles[i]);
  remaining.insert(remaining.end(),additions.begin(),additions.end());m.triangles=std::move(remaining);
  return changed;
}
struct LocalScore {
  double minimum = 2, size = 1e9, shape = 0;
  int bad = 0;
};
LocalScore local_score(const QuadMesh &m, const std::set<int> &nodes,
                       double h, const Neighborhood *neighborhood = nullptr) {
  LocalScore s;
  std::vector<Element> candidates;
  if (neighborhood) {
    std::set<int> incident;
    for (int v : nodes)
      incident.insert(neighborhood->incidence[v].begin(), neighborhood->incidence[v].end());
    for (int index : incident) candidates.push_back(neighborhood->e[index]);
  } else {
    candidates = elements(m);
  }
  for (auto &a : candidates) {
    bool incident = false;
    for (int j = 0; j < a.n; ++j)
      if (nodes.count(a.ids[j]))
        incident = true;
    if (!incident)
      continue;
    auto q = element_quality(m, a.ids.data(), a.n);
    s.minimum = std::min(s.minimum, q.quality);
    s.bad += q.quality < .5;
    if (a.n == 4)
      s.shape += q.shape;
    double target = h;
    if (!m.node_sizes.empty()) {
      target = 0;
      for (int j = 0; j < a.n; ++j)
        target += m.node_sizes[a.ids[j]];
      target /= a.n;
    }
    s.size = std::min(
        s.size, target > 0 ? characteristic_length(m, a.ids.data(), a.n) / target : 1.);
  }
  return s;
}
void local_smooth(QuadMesh &m, const std::array<int,5> &nodes, double h) {
  Neighborhood nb(m);
  for (int pass = 0; pass < 2; ++pass)
    for (int v : nodes) {
      if (m.fixed[v] || nb.neighbors[v].empty())
        continue;
      const double target = m.node_sizes.empty() ? h : m.node_sizes[v];
      std::set<int> center{v};
      auto best = local_score(m, center, h, &nb);
      auto initial = target > 0 ? lengths(m, nb, v, target) : std::vector<double>{};
      const auto initial_quality = m.project ? qualities(m, nb, v) : std::vector<double>{};
      Vec3 position = m.xyz[v], position_normal = m.normals[v];
      double step = 0;
      size_t samples=0;
      for(int id:nb.incidence[v]){const auto &cell=nb.e[id];for(int j=0;j<cell.n;++j)if(cell.ids[j]!=v){step+=norm(m.xyz[cell.ids[j]]-position);++samples;}}
      step *= .15 / samples;
      auto [u, w] = tangent_basis(m.normals[v]);
      for (int scale = 0; scale < 4; ++scale, step *= .5) {
        Vec3 origin = position, origin_normal = position_normal;
        for (int d = 0; d < 8; ++d) {
          double a = d * pi / 4;
          decltype(best) q;
          auto accept = [&]() {
            q = local_score(m, center, h, &nb);
            if (m.project && !shape_floor(qualities(m, nb, v), initial_quality, .55))
              return false;
            return q.minimum > best.minimum + 1e-6 &&
                   (q.size >= .5 || q.size >= best.size - 1e-9) &&
                   (target <= 0 || size_window(lengths(m, nb, v, target), initial));
          };
          if (m.trial(v, origin + (u * std::cos(a) + w * std::sin(a)) * step,
                      origin, origin_normal, accept)) {
            best = q;
            position = m.xyz[v];
            position_normal = m.normals[v];
          }
        }
      }
      m.xyz[v] = position;
      m.normals[v] = position_normal;
    }
}
void recut_smooth(QuadMesh &m, double angle, double h) {
  QuadAdjacency adjacency(m);
  for (size_t ti = 0; ti < m.triangles.size(); ++ti) {
    auto t = m.triangles[ti];
    double tq = element_quality(m, t.data(), 3).quality;
    if (tq < 0 || tq * 60 >= angle)
      continue;
    bool accepted = false;
    std::vector<size_t> neighbors;
    for(int k=0;k<3;++k){auto it=adjacency.owners.find(edge(t[k],t[(k+1)%3]));if(it!=adjacency.owners.end()&&it->second.size()==1)neighbors.push_back(*it->second.begin());}
    for (size_t qi : neighbors) {
      if (accepted) break;
      auto q = m.quads[qi];
      std::array<int, 5> p;
      if (!pentagon(t, q, p))
        continue;
      std::set<int> nodes(p.begin(), p.end());
      auto before = local_score(m, nodes, h);
      std::vector<Vec3> saved, saved_normals;
      for (int v : nodes) {
        saved.push_back(m.xyz[v]);
        saved_normals.push_back(m.normals[v]);
      }
      for (int j = 0; j < 4; ++j) {
        Tri nt{p[(j + 4) % 5], p[j], p[(j + 1) % 5]};
        Quad nq{p[(j + 1) % 5], p[(j + 2) % 5], p[(j + 3) % 5], p[(j + 4) % 5]};
        if (!preserves_locks(m, t, q, nt, nq) ||
            element_quality(m, nt.data(), 3).quality < -.5 ||
            element_quality(m, nq.data(), 4).quality < -.5)
          continue;
        m.triangles[ti] = nt;
        m.quads[qi] = nq;
        local_smooth(m, p, h);
        auto after = local_score(m, nodes, h);
        if (after.minimum > before.minimum + 1e-6 &&
            element_quality(m, nt.data(), 3).quality > tq + 1e-6 &&
            (after.size >= .5 || after.size >= before.size - 1e-9) &&
            after.shape >= before.shape - 1e-9 && after.bad <= before.bad) {
          adjacency.replace(qi, q, nq);
          accepted = true;
          break;
        }
        m.triangles[ti] = t;
        m.quads[qi] = q;
        size_t i = 0;
        for (int v : nodes) {
          m.xyz[v] = saved[i];
          m.normals[v] = saved_normals[i++];
        }
      }
    }
  }
}
// The CAD front can consume an otherwise matchable strip. Compare against the
// untouched triangulation using the same smoothing, sizing and projection.
double corner_jacobian(const QuadMesh &m, const Quad &q) {
  Vec3 n = unit(cross(m.xyz[q[2]] - m.xyz[q[0]], m.xyz[q[3]] - m.xyz[q[1]]));
  double minimum = 1;
  for (int i = 0; i < 4; ++i) {
    Vec3 a = m.xyz[q[(i + 1) % 4]] - m.xyz[q[i]];
    Vec3 b = m.xyz[q[(i + 3) % 4]] - m.xyz[q[i]];
    minimum = std::min(minimum, dot(cross(unit(a), unit(b)), n));
  }
  return minimum;
}

struct SurfaceFloor {
  double sj = 1, angle = 180, quality = 1;
};
SurfaceFloor surface_floor(const QuadMesh &m) {
  SurfaceFloor score;
  for (auto &t : m.triangles) {
    score.quality = std::min(score.quality, element_quality(m, t.data(), 3, false).quality);
    for (int i = 0; i < 3; ++i) {
      Vec3 a = m.xyz[t[(i + 1) % 3]] - m.xyz[t[i]];
      Vec3 b = m.xyz[t[(i + 2) % 3]] - m.xyz[t[i]];
      score.angle = std::min(score.angle, std::atan2(norm(cross(a, b)), dot(a, b)) * 180 / pi);
    }
  }
  for (auto &q : m.quads) {
    score.quality = std::min(score.quality, element_quality(m, q.data(), 4, false).quality);
    score.sj = std::min(score.sj, corner_jacobian(m, q));
  }
  return score;
}

// Roll back only pairings that would lower a measured quality floor.
// Both diagonals are tested against the current CAD normals.
void unpair_below_floor(QuadMesh &m, SurfaceFloor floor) {
  std::vector<Quad> retained;
  std::set<Edge> occupied;
  for (const auto &t : m.triangles)
    for (int i = 0; i < 3; ++i)
      occupied.insert(edge(t[i], t[(i + 1) % 3]));
  for (const auto &q : m.quads)
    for (int i = 0; i < 4; ++i)
      occupied.insert(edge(q[i], q[(i + 1) % 4]));
  for (const auto &q : m.quads) {
    if (corner_jacobian(m, q) >= floor.sj &&
        element_quality(m, q.data(), 4, false).quality >= floor.quality) {
      retained.push_back(q);
      continue;
    }
    double best = 0;
    Tri a{}, b{};
    for (int j = 0; j < 2; ++j) {
      if (occupied.count(edge(q[j], q[j + 2])))
        continue;
      Tri u{q[j], q[j + 1], q[j + 2]}, v{q[j], q[j + 2], q[(j + 3) % 4]};
      double quality = std::min(element_quality(m, u.data(), 3, false).quality,
                                element_quality(m, v.data(), 3, false).quality);
      if (quality > best && triangle_oriented(m, u) && triangle_oriented(m, v)) {
        best = quality;
        a = u;
        b = v;
      }
    }
    if (best > 0) {
      occupied.insert(edge(a[0], a[2]));
      m.triangles.push_back(a);
      m.triangles.push_back(b);
    } else {
      retained.push_back(q);
    }
  }
  m.quads.swap(retained);
}
// Remove adjacent residual triangles only when the two interior endpoint
// stars intersect exactly in their opposite vertices (the link condition).
// Require quad-only stars elsewhere to avoid conflicts between contractions.
bool contract_pairs(QuadMesh &m, const QuadOptions &o, SurfaceFloor floor) {
  Neighborhood nb(m, true);
  auto owners = tri_edges(m);
  std::set<int> taken;
  std::vector<bool> removed(m.triangles.size());
  for (auto &[e, tris] : owners) {
    int a = e[0], b = e[1];
    if (tris.size() != 2 || m.fixed[a] || m.fixed[b] ||
        taken.count(a) || taken.count(b))
      continue;
    // A ring exists only for a closed, consistently oriented fan.
    // Including the opposite corners of quads prevents pinching a face.
    std::set<int> star;
    bool eligible = true;
    for (int v : e) {
      for (int k : nb.incidence[v])
        if (nb.e[k].n == 3 && k != tris[0] && k != tris[1])
          eligible = false;
      std::set<int> ring(nb.rings[v].begin(), nb.rings[v].end());
      if (ring.empty() || ring.size() != nb.rings[v].size())
        eligible = false;
      for (int u : ring)
        if (taken.count(u))
          eligible = false;
      star.insert(ring.begin(), ring.end());
    }
    if (!eligible || star.size() + 2 != nb.rings[a].size() + nb.rings[b].size())
      continue;
    Vec3 origin = m.xyz[a], direction = m.normals[a];
    if (!m.move(a, (origin + m.xyz[b]) * .5, origin))
      continue;
    for (int v : e)
      for (int k : nb.incidence[v]) {
        auto cell = nb.e[k];
        if (cell.n != 4)
          continue;
        std::replace(cell.ids.begin(), cell.ids.end(), b, a);
        if (!quad_metrics(m, cell.ids).valid)
          eligible = false;
      }
    if (!eligible) {
      m.xyz[a] = origin;
      m.normals[a] = direction;
      continue;
    }
    for (int k : nb.incidence[b])
      if (nb.e[k].n == 4) {
        auto &q = m.quads[k - m.triangles.size()];
        std::replace(q.begin(), q.end(), b, a);
      }
    if (!m.node_sizes.empty())
      m.node_sizes[a] = std::min(m.node_sizes[a], m.node_sizes[b]);
    taken.insert(star.begin(), star.end());
    removed[tris[0]] = removed[tris[1]] = true;
  }
  if (taken.empty())
    return false;
  std::vector<Tri> retained;
  for (size_t i = 0; i < m.triangles.size(); ++i)
    if (!removed[i])
      retained.push_back(m.triangles[i]);
  m.triangles.swap(retained);
  // Request extra max-min smoothing near the angle floor. Use the
  // geometric mean of the normalized target angle and the ideal score.
  auto tightened = o;
  double angle = std::asin(std::clamp(floor.sj, 0., 1.)) * 2 / pi;
  tightened.maxmin_below = std::max({o.maxmin_below, floor.quality, std::sqrt(angle)});
  smooth(m, tightened);
  return true;
}
} // namespace
QuadMesh quad_mesh(QuadMesh m, const QuadOptions &o) {
  if (o.use_qmorph == QuadOptions::adaptive_front && m.project && o.make_quads) {
    auto strategy = o;
    strategy.use_qmorph = 1;
    auto front = quad_mesh(m, strategy);
    // For a fixed boundary, parity prevents eliminating a single triangle.
    if (front.triangles.size() < 2)
      return front;
    strategy.use_qmorph = 0;
    auto before = surface_floor(front);
    if (front.quads.empty())
      before.sj = std::sin(o.pair_min_angle * pi / 180);
    for (bool contract : {false, true}) {
      auto paired = contract ? front : quad_mesh(m, strategy);
      if (contract && (o.smooth_iters <= 0 || !contract_pairs(paired, o, before)))
        continue;
      // Previously rejected pairs can become admissible after smoothing.
      // Recompute the graph with the projected positions.
      pair_triangles(paired, strategy);
      unpair_below_floor(paired, before);
      if (paired.triangles.size() >= front.triangles.size() ||
          paired.quads.size() * front.triangles.size() <=
          front.quads.size() * paired.triangles.size())
        continue;
      auto after = surface_floor(paired);
      if (after.sj < before.sj || after.angle < before.angle ||
          after.quality < before.quality)
        continue;
      paired.diagnostic += contract ? ". CAD contraction" : ". CAD pairing";
      paired.diagnostic += " reduced front triangles from " +
                           std::to_string(front.triangles.size()) + " to " +
                           std::to_string(paired.triangles.size());
      return paired;
    }
    return front;
  }
  for (auto &n : m.normals) {
    n = unit(n);
  }
  const bool oriented_input = std::all_of(
      m.triangles.begin(), m.triangles.end(), [&](const Tri &t) {
        return element_quality(m, t.data(), 3, false).quality >= 0;
      });
  if (m.project && oriented_input) {
    // Front bisection can halve an angle. Preserve the background mesh's
    // poorest angle below that bound so repeated successful splits cannot
    // create progressively vanishing triangles in the remaining front.
    double minimum = 1;
    for (const auto &t : m.triangles)
      minimum = std::min(minimum, element_quality(m, t.data(), 3, false).quality);
    m.triangle_quality_floor = std::min(minimum, o.min_angle / 120.);
  }
  for (auto &[e, t] : tri_edges(m))
    if (t.size() == 1 || m.locked_edges.count(e)) {
      m.fixed[e[0]] = m.fixed[e[1]] = 1;
    }
  if (o.use_qmorph && o.make_quads) {
    advancing_quads(m, o);
  }
  if (o.make_quads) {
    pair_triangles(m, o);
  }
  if (o.smooth_iters > 0) {
    smooth(m, o);
  }
  if (o.make_quads && o.resplit_deg > 0) {
    if (resplit(m, o.resplit_deg) > 0 && o.smooth_iters > 0) {
      auto half = o;
      half.smooth_iters = std::max(2, o.smooth_iters / 2);
      smooth(m, half);
    }
    if (o.recut_smooth)
      recut_smooth(m, std::min(o.resplit_deg, 30.), o.target_size);
  }
  std::vector<Quad> valid;
  for (auto q : m.quads) {
    auto g = quad_metrics(m, q);
    if (g.valid) {
      valid.push_back(q);
      continue;
    }
    Tri a{q[0], q[1], q[2]}, b{q[0], q[2], q[3]};
    if (!triangle_oriented(m, a) || !triangle_oriented(m, b)) {
      a = {q[0], q[1], q[3]};
      b = {q[1], q[2], q[3]};
    }
    if (!triangle_oriented(m, a) || !triangle_oriented(m, b))
      throw std::runtime_error("Quad conversion has no valid triangle diagonal");
    m.triangles.push_back(a);
    m.triangles.push_back(b);
  }
  m.quads = std::move(valid);
  if (oriented_input)
    for (const auto &t : m.triangles)
      if (element_quality(m, t.data(), 3, false).quality < 0)
        throw std::runtime_error("Quad conversion produced an inverted triangle");
  m.diagnostic = "Independent quad pipeline with advancing-front edge "
                 "recovery; exact topology tie-order, front splitting, and "
                 "full CAD equivalence not yet certified";
  return m;
}
} // namespace caelab::reconstruction
using namespace caelab::reconstruction;
namespace {
void error_text(char *b, int64_t n, const std::string &s) {
  if (b && n > 0) {
    std::strncpy(b, s.c_str(), size_t(n - 1));
    b[n - 1] = 0;
  }
}
QuadMesh metric_mesh(const double *x, const double *n, int count) {
  QuadMesh m;
  for (int i = 0; i < count; ++i) {
    m.xyz.push_back({x[3 * i], x[3 * i + 1], x[3 * i + 2]});
    m.normals.push_back({n[3 * i], n[3 * i + 1], n[3 * i + 2]});
  }
  return m;
}
} // namespace
CAELAB_EXPORT int caelab_quad_metrics(const double *x, const double *n,
                                      int32_t count, double *out) {
  if (!x || !n || !out || (count != 3 && count != 4))
    return 1;
  auto m = metric_mesh(x, n, count);
  Quad ids{0, 1, 2, 3};
  auto q = element_quality(m, ids.data(), count);
  out[0] = q.quality;
  out[1] = q.shape;
  out[2] = characteristic_length(m, ids.data(), count);
  if (count == 4) {
    auto g = quad_metrics(m, ids);
    out[3] = g.min_angle;
    out[4] = g.max_angle;
    out[5] = g.valid;
  } else
    out[3] = triangle_oriented(m, Tri{0, 1, 2});
  return 0;
}
CAELAB_EXPORT int caelab_quad_run_projected(const double *x, const double *n,
                                  int64_t count, const int32_t *t, int64_t nt,
                                  const uint8_t *f, const int32_t *edges,
                                  int64_t ne, const double *sizes,
                                  const QuadOptions *options, CaelabSurfaceProject project, void **result,
                                  char *err, int64_t errsize) {
  if (result)
    *result = nullptr;
  try {
    if (!result || !options || count < 0 || nt < 0 || ne < 0 ||
        count > INT32_MAX || (count && (!x || !n)) || (nt && !t) ||
        (ne && !edges))
      throw std::invalid_argument("Invalid mesh buffers");
    QuadMesh m = metric_mesh(x, n, int(count));
    if (project)
      m.project = [project](Vec3 &point, Vec3 &normal, const Vec3 &origin) {
        const double p[3]{point.x, point.y, point.z};
        const double o[3]{origin.x, origin.y, origin.z};
        double out[3], n[3];
        const int status = project(p, o, out, n);
        if (status > 1)
          throw std::runtime_error("CAD surface evaluation failed");
        if (status != 0)
          return false;
        point = {out[0], out[1], out[2]};
        normal = {n[0], n[1], n[2]};
        if (!finite(point) || !finite(normal) || norm(normal) <= 0)
          throw std::runtime_error("CAD surface evaluation returned invalid data");
        normal = unit(normal);
        return true;
      };
    m.fixed.resize(count);
    for (int64_t i = 0; i < count; ++i) {
      if (!finite(m.xyz[i]) || !finite(m.normals[i]))
        throw std::invalid_argument("Non-finite coordinates or normals");
      m.fixed[i] = f ? f[i] : 0;
      if (sizes) {
        if (!std::isfinite(sizes[i]) || sizes[i] <= 0)
          throw std::invalid_argument(
              "Node target sizes must be finite and positive");
        m.node_sizes.push_back(sizes[i]);
      }
    }
    auto check = [&](int v) {
      if (v < 0 || v >= count)
        throw std::invalid_argument(
            "Connectivity index outside coordinate array");
    };
    for (int64_t i = 0; i < nt; ++i) {
      Tri tri{t[3 * i], t[3 * i + 1], t[3 * i + 2]};
      for (int v : tri)
        check(v);
      if (tri[0] == tri[1] || tri[1] == tri[2] || tri[0] == tri[2])
        throw std::invalid_argument("Triangle contains repeated indices");
      m.triangles.push_back(tri);
    }
    for (int64_t i = 0; i < ne; ++i) {
      int a = edges[2 * i], b = edges[2 * i + 1];
      check(a);
      check(b);
      if (a == b)
        throw std::invalid_argument("Constraint edge has identical endpoints");
      m.locked_edges.insert({std::min(a, b), std::max(a, b)});
    }
    auto em = tri_edges(m);
    for (auto &[e, incident] : em)
      if (incident.size() > 2)
        throw std::invalid_argument("Non-manifold triangle edge");
    for (auto &e : m.locked_edges)
      if (!em.count(e))
        throw std::invalid_argument(
            "Constraint edge is absent from input triangles");
    for (double v :
         {options->min_angle, options->max_angle, options->pair_min_angle,
          options->target_size, options->sq_weight, options->relax_floor,
          options->resplit_deg, options->maxmin_below})
      if (!std::isfinite(v))
        throw std::invalid_argument("Non-finite meshing option");
    if (options->smooth_iters < 0 || options->target_size < 0 ||
        options->sq_weight < 0 || options->pair_min_angle < 0 ||
        options->pair_min_angle > 180)
      throw std::invalid_argument("Meshing option outside domain");
    *result = new QuadMesh(quad_mesh(std::move(m), *options));
    error_text(err, errsize, "");
    return 0;
  } catch (const std::exception &e) {
    error_text(err, errsize, e.what());
    return 1;
  } catch (...) {
    error_text(err, errsize, "Unknown meshing error");
    return 2;
  }
}
CAELAB_EXPORT int caelab_quad_run(const double *x, const double *n,
                                  int64_t count, const int32_t *t, int64_t nt,
                                  const uint8_t *f, const int32_t *edges,
                                  int64_t ne, const double *sizes,
                                  const QuadOptions *options, void **result,
                                  char *err, int64_t errsize) {
  return caelab_quad_run_projected(x, n, count, t, nt, f, edges, ne, sizes,
                                  options, nullptr, result, err, errsize);
}
CAELAB_EXPORT int caelab_quad_sizes(void *p, int64_t *n, int64_t *t,
                                    int64_t *q) {
  if (!p || !n || !t || !q)
    return 1;
  auto &m = *static_cast<QuadMesh *>(p);
  *n = m.xyz.size();
  *t = m.triangles.size();
  *q = m.quads.size();
  return 0;
}
CAELAB_EXPORT int caelab_quad_copy(void *p, double *x, int32_t *t, int32_t *q) {
  if (!p)
    return 1;
  auto &m = *static_cast<QuadMesh *>(p);
  if ((!m.xyz.empty() && !x) || (!m.triangles.empty() && !t) ||
      (!m.quads.empty() && !q))
    return 1;
  for (size_t i = 0; i < m.xyz.size(); ++i) {
    x[3 * i] = m.xyz[i].x;
    x[3 * i + 1] = m.xyz[i].y;
    x[3 * i + 2] = m.xyz[i].z;
  }
  for (size_t i = 0; i < m.triangles.size(); ++i)
    std::copy(m.triangles[i].begin(), m.triangles[i].end(), t + 3 * i);
  for (size_t i = 0; i < m.quads.size(); ++i)
    std::copy(m.quads[i].begin(), m.quads[i].end(), q + 4 * i);
  return 0;
}
CAELAB_EXPORT void caelab_quad_free(void *p) {
  delete static_cast<QuadMesh *>(p);
}
CAELAB_EXPORT const char *caelab_quad_diagnostic(void *p) {
  return p ? static_cast<QuadMesh *>(p)->diagnostic.c_str()
           : "Null mesh handle";
}
CAELAB_EXPORT int caelab_quad_smooth(double *x, const double *n, int64_t count,
                                     const int32_t *t, int64_t nt,
                                     const int32_t *q, int64_t nq,
                                     const uint8_t *f, const QuadOptions *o,
                                     char *err, int64_t errsize) {
  try {
    if (!o || count < 0 || count > INT32_MAX || nt < 0 || nq < 0 ||
        (count && (!x || !n)) || (nt && !t) || (nq && !q))
      throw std::invalid_argument("Invalid smoothing buffers");
    QuadMesh m = metric_mesh(x, n, int(count));
    m.fixed.resize(count);
    for (int64_t i = 0; i < count; ++i) {
      if (!finite(m.xyz[i]) || !finite(m.normals[i]))
        throw std::invalid_argument("Non-finite geometry");
      m.fixed[i] = f ? f[i] : 0;
    }
    auto check = [&](int v) {
      if (v < 0 || v >= count)
        throw std::invalid_argument("Connectivity outside coordinates");
    };
    for (int64_t i = 0; i < nt; ++i) {
      Tri a{t[3 * i], t[3 * i + 1], t[3 * i + 2]};
      for (int v : a)
        check(v);
      m.triangles.push_back(a);
    }
    for (int64_t i = 0; i < nq; ++i) {
      Quad a{q[4 * i], q[4 * i + 1], q[4 * i + 2], q[4 * i + 3]};
      for (int v : a)
        check(v);
      m.quads.push_back(a);
    }
    smooth(m, *o);
    for (int64_t i = 0; i < count; ++i) {
      x[3 * i] = m.xyz[i].x;
      x[3 * i + 1] = m.xyz[i].y;
      x[3 * i + 2] = m.xyz[i].z;
    }
    error_text(err, errsize, "");
    return 0;
  } catch (const std::exception &e) {
    error_text(err, errsize, e.what());
    return 1;
  }
}
