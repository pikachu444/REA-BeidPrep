#include "tetra.hpp"

#include <algorithm>
#include <bit>
#include <cmath>
#include <cstring>
#include <deque>
#include <iomanip>
#include <limits>
#include <map>
#include <numeric>
#include <random>
#include <set>
#include <sstream>
#include <stdexcept>
#include <tuple>

namespace caelab::reconstruction {
namespace {
// Independent signed integer arithmetic for exact dyadic determinants. Every
// finite binary64 value is an integer times a power of two; no tolerance enters
// this fallback, and it also handles subnormals and very large exponent gaps.
class Integer {
  int sign_ = 0;
  std::vector<std::uint32_t> word_;
  void trim() {
    while (!word_.empty() && !word_.back())
      word_.pop_back();
    if (word_.empty())
      sign_ = 0;
  }
  static int magnitude(const Integer &a, const Integer &b) {
    if (a.word_.size() != b.word_.size())
      return a.word_.size() < b.word_.size() ? -1 : 1;
    for (std::size_t i = a.word_.size(); i--;)
      if (a.word_[i] != b.word_[i])
        return a.word_[i] < b.word_[i] ? -1 : 1;
    return 0;
  }

public:
  Integer() = default;
  Integer(std::uint64_t mantissa, int shift, bool negative) {
    if (!mantissa)
      return;
    sign_ = negative ? -1 : 1;
    word_.assign(static_cast<std::size_t>(shift / 32), 0);
    const unsigned bits = static_cast<unsigned>(shift % 32);
    const std::uint64_t lo = (mantissa & 0xffffffffu) << bits;
    word_.push_back(static_cast<std::uint32_t>(lo));
    const std::uint64_t hi = (mantissa >> 32) << bits | (lo >> 32);
    word_.push_back(static_cast<std::uint32_t>(hi));
    word_.push_back(static_cast<std::uint32_t>(hi >> 32));
    trim();
  }
  int sign() const { return sign_; }
  Integer operator-() const {
    auto c = *this;
    c.sign_ = -c.sign_;
    return c;
  }
  friend Integer operator+(const Integer &a, const Integer &b) {
    if (!a.sign_)
      return b;
    if (!b.sign_)
      return a;
    Integer c;
    if (a.sign_ == b.sign_) {
      c.sign_ = a.sign_;
      c.word_.resize(std::max(a.word_.size(), b.word_.size()) + 1);
      std::uint64_t carry = 0;
      for (std::size_t i = 0; i + 1 < c.word_.size(); ++i) {
        std::uint64_t v = carry + (i < a.word_.size() ? a.word_[i] : 0ull) +
                          (i < b.word_.size() ? b.word_[i] : 0ull);
        c.word_[i] = static_cast<std::uint32_t>(v);
        carry = v >> 32;
      }
      c.word_.back() = static_cast<std::uint32_t>(carry);
    } else {
      int cmp = magnitude(a, b);
      if (!cmp)
        return c;
      const auto &x = cmp > 0 ? a : b;
      const auto &y = cmp > 0 ? b : a;
      c.sign_ = x.sign_;
      c.word_.resize(x.word_.size());
      std::uint64_t borrow = 0;
      for (std::size_t i = 0; i < x.word_.size(); ++i) {
        std::uint64_t sub = (i < y.word_.size() ? y.word_[i] : 0ull) + borrow;
        c.word_[i] =
            static_cast<std::uint32_t>(std::uint64_t(x.word_[i]) - sub);
        borrow = std::uint64_t(x.word_[i]) < sub;
      }
    }
    c.trim();
    return c;
  }
  friend Integer operator-(const Integer &a, const Integer &b) {
    return a + (-b);
  }
  friend Integer operator*(const Integer &a, const Integer &b) {
    Integer c;
    if (!a.sign_ || !b.sign_)
      return c;
    c.sign_ = a.sign_ * b.sign_;
    c.word_.assign(a.word_.size() + b.word_.size(), 0);
    for (std::size_t i = 0; i < a.word_.size(); ++i) {
      std::uint64_t carry = 0;
      for (std::size_t j = 0; j < b.word_.size(); ++j) {
        std::uint64_t v =
            std::uint64_t(a.word_[i]) * b.word_[j] + c.word_[i + j] + carry;
        c.word_[i + j] = static_cast<std::uint32_t>(v);
        carry = v >> 32;
      }
      c.word_[i + b.word_.size()] = static_cast<std::uint32_t>(carry);
    }
    c.trim();
    return c;
  }
};
struct Dyadic {
  std::uint64_t mantissa;
  int exponent;
  bool negative;
};
Dyadic unpack(double value) {
  auto bits = std::bit_cast<std::uint64_t>(value);
  int raw = static_cast<int>((bits >> 52) & 2047u);
  if (raw == 2047)
    throw std::invalid_argument("coordinates must be finite");
  return {(bits & ((1ull << 52) - 1)) | (raw ? (1ull << 52) : 0),
          raw ? raw - 1075 : -1074, (bits >> 63) != 0};
}
template <std::size_t N>
auto exact_points(const std::array<TetraPoint, N> &points) {
  std::array<std::array<Dyadic, 3>, N> d{};
  int exponent = 1024;
  for (std::size_t i = 0; i < N; ++i)
    for (int j = 0; j < 3; ++j) {
      d[i][j] = unpack(points[i][j]);
      if (d[i][j].mantissa)
        exponent = std::min(exponent, d[i][j].exponent);
    }
  std::array<std::array<Integer, 3>, N> out{};
  for (std::size_t i = 0; i < N; ++i)
    for (int j = 0; j < 3; ++j)
      if (d[i][j].mantissa)
        out[i][j] = Integer(d[i][j].mantissa, d[i][j].exponent - exponent,
                            d[i][j].negative);
  return out;
}
template <class T>
T det3(const std::array<T, 3> &a, const std::array<T, 3> &b,
       const std::array<T, 3> &c) {
  return a[0] * (b[1] * c[2] - b[2] * c[1]) -
         a[1] * (b[0] * c[2] - b[2] * c[0]) +
         a[2] * (b[0] * c[1] - b[1] * c[0]);
}
template <class T> T det4(const std::array<std::array<T, 4>, 4> &m) {
  T out{};
  for (int j = 0; j < 4; ++j) {
    std::array<std::array<T, 3>, 3> minor{};
    for (int r = 1; r < 4; ++r)
      for (int c = 0, k = 0; c < 4; ++c)
        if (c != j)
          minor[r - 1][k++] = m[r][c];
    T term = m[0][j] * det3(minor[0], minor[1], minor[2]);
    out = j % 2 ? out - term : out + term;
  }
  return out;
}
int exact_orient(const TetraPoint &a, const TetraPoint &b, const TetraPoint &c,
                 const TetraPoint &d) {
  auto p = exact_points(std::array{a, b, c, d});
  std::array<std::array<Integer, 3>, 3> m{};
  for (int i = 0; i < 3; ++i)
    for (int j = 0; j < 3; ++j)
      m[i][j] = p[i][j] - p[3][j];
  return det3(m[0], m[1], m[2]).sign();
}
int exact_sphere(const TetraPoint &a, const TetraPoint &b, const TetraPoint &c,
                 const TetraPoint &d, const TetraPoint &e) {
  auto p = exact_points(std::array{a, b, c, d, e});
  std::array<std::array<Integer, 4>, 4> m{};
  for (int i = 0; i < 4; ++i)
    for (int j = 0; j < 3; ++j) {
      m[i][j] = p[i][j] - p[4][j];
      m[i][3] = m[i][3] + m[i][j] * m[i][j];
    }
  return det4(m).sign();
}
TetraPoint sub(const TetraPoint &a, const TetraPoint &b) {
  return {a[0] - b[0], a[1] - b[1], a[2] - b[2]};
}
TetraPoint cross(const TetraPoint &a, const TetraPoint &b) {
  return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
          a[0] * b[1] - a[1] * b[0]};
}
double dot(const TetraPoint &a, const TetraPoint &b) {
  return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}
double norm(const TetraPoint &a) { return std::hypot(a[0], a[1], a[2]); }
int sign(double a) { return (a > 0) - (a < 0); }
thread_local std::size_t exact_o = 0, exact_s = 0;
void finite(const TetraPoint &p) {
  for (double x : p)
    if (!std::isfinite(x))
      throw std::invalid_argument("coordinates must be finite");
}
using FaceKey = std::array<std::uint32_t, 3>;
using EdgeKey = std::array<std::uint32_t, 2>;
FaceKey key(FaceKey f) {
  std::sort(f.begin(), f.end());
  return f;
}
EdgeKey edge(std::uint32_t a, std::uint32_t b) {
  return {std::min(a, b), std::max(a, b)};
}
std::array<FaceKey, 4> faces(const TetraCell &t) {
  return {{{t[1], t[2], t[3]},
           {t[0], t[3], t[2]},
           {t[0], t[1], t[3]},
           {t[0], t[2], t[1]}}};
}
int orientation(const std::vector<TetraPoint> &p, const TetraCell &t) {
  return tetra_orient3d(p[t[0]], p[t[1]], p[t[2]], p[t[3]]);
}
bool positive(TetraCell &t, const std::vector<TetraPoint> &p) {
  int o = orientation(p, t);
  if (o > 0)
    std::swap(t[0], t[1]);
  return o != 0;
}
double quality(const std::vector<TetraPoint> &p, const TetraCell &t,
               bool angle = false) {
  return tetra_quality(p[t[0]], p[t[1]], p[t[2]], p[t[3]], angle);
}
void validate(const std::vector<TetraPoint> &p, const TetraOptions &o) {
  if (p.size() < 4)
    throw std::invalid_argument("at least four points are required");
  if (p.size() > o.max_points ||
      p.size() > std::numeric_limits<std::uint32_t>::max() - 4)
    throw std::invalid_argument("point limit exceeded");
  if (!(std::isfinite(o.refine_h) && o.refine_h >= 0 &&
        std::isfinite(o.refine_ratio) && o.refine_ratio > 0 &&
        std::isfinite(o.minimum_quality) && o.minimum_quality >= 0 &&
        o.minimum_quality <= 1 && std::isfinite(o.quality_target) &&
        o.quality_target >= 0 && o.quality_target <= 1))
    throw std::invalid_argument("invalid tetrahedralization options");
  std::set<TetraPoint> seen;
  for (const auto &v : p) {
    finite(v);
    if (!seen.insert(v).second)
      throw std::invalid_argument("duplicate point coordinates");
  }
}
struct Work {
  std::vector<TetraPoint> p;
  std::vector<TetraCell> t;
  std::size_t n = 0;
};
bool collinear(const TetraPoint &a, const TetraPoint &b, const TetraPoint &c) {
  auto p = exact_points(std::array{a, b, c});
  std::array<Integer, 3> x, y;
  for (int j = 0; j < 3; ++j) {
    x[j] = p[1][j] - p[0][j];
    y[j] = p[2][j] - p[0][j];
  }
  for (int j = 0; j < 3; ++j)
    if ((x[j] * y[(j + 1) % 3] - x[(j + 1) % 3] * y[j]).sign())
      return false;
  return true;
}
Work triangulate(const std::vector<TetraPoint> &input, std::uint32_t seed,
                 double enclosing_factor = 32) {
  Work w{input, {}, input.size()};
  std::size_t third = 2;
  while (third < input.size() && collinear(input[0], input[1], input[third]))
    ++third;
  if (third == input.size())
    return w;
  bool full_dimension = false;
  for (auto &p : input)
    if (tetra_orient3d(input[0], input[1], input[third], p)) {
      full_dimension = true;
      break;
    }
  if (!full_dimension)
    return w;
  TetraPoint lo = input[0], hi = lo, center{};
  for (auto &p : input)
    for (int j = 0; j < 3; ++j) {
      lo[j] = std::min(lo[j], p[j]);
      hi[j] = std::max(hi[j], p[j]);
    }
  double span = 0;
  for (int j = 0; j < 3; ++j) {
    center[j] = lo[j] / 2 + hi[j] / 2;
    span = std::max(span, hi[j] - lo[j]);
  }
  double r = span * enclosing_factor;
  if (!(r > 0 && std::isfinite(r)))
    throw std::invalid_argument(
        "coordinate extent cannot form a finite enclosing tetrahedron");
  for (auto q : std::array<TetraPoint, 4>{
           {{r, r, r}, {r, -r, -r}, {-r, r, -r}, {-r, -r, r}}}) {
    for (int j = 0; j < 3; ++j)
      q[j] += center[j];
    finite(q);
    w.p.push_back(q);
  }
  std::uint32_t n = static_cast<std::uint32_t>(w.n);
  TetraCell super{n, n + 1, n + 2, n + 3};
  positive(super, w.p);
  w.t.push_back(super);
  struct Cell {
    TetraCell vertices;
    std::array<int, 4> adjacent{-1, -1, -1, -1};
    bool alive = true;
  };
  std::vector<Cell> cells{{super}};
  std::vector<int> available;
  int previous = 0;
  auto allocate = [&](const TetraCell &t) {
    if (available.empty()) {
      if (cells.size() >=
          static_cast<std::size_t>(std::numeric_limits<int>::max()))
        throw std::length_error(
            "tetrahedron adjacency index representation exhausted");
      cells.push_back(Cell{t});
      return static_cast<int>(cells.size() - 1);
    }
    int index = available.back();
    available.pop_back();
    cells[index] = Cell{t};
    return index;
  };
  auto contains = [&](int index, std::uint32_t point, int &crossed) {
    const auto &t = cells[index].vertices;
    crossed = -1;
    for (int side = 0; side < 4; ++side) {
      auto replaced = t;
      replaced[side] = point;
      if (orientation(w.p, replaced) > 0) {
        crossed = side;
        return false;
      }
    }
    return true;
  };
  std::vector<std::uint32_t> order(n);
  std::iota(order.begin(), order.end(), 0);
  std::mt19937 rng(seed);
  std::shuffle(order.begin(), order.end(), rng);
  for (auto point : order) {
    int located = previous, side = -1;
    std::set<int> walked;
    while (located >= 0 && cells[located].alive &&
           !contains(located, point, side)) {
      if (!walked.insert(located).second) {
        located = -1;
        break;
      }
      located = cells[located].adjacent[side];
    }
    if (located < 0 || !cells[located].alive) {
      located = -1;
      for (std::size_t i = 0; i < cells.size(); ++i)
        if (cells[i].alive && contains(static_cast<int>(i), point, side)) {
          located = static_cast<int>(i);
          break;
        }
    }
    if (located < 0)
      throw std::runtime_error(
          "Delaunay insertion found no containing tetrahedron");
    std::set<int> cavity, visited;
    std::deque<int> pending{located};
    while (!pending.empty()) {
      int i = pending.front();
      pending.pop_front();
      if (i < 0 || !visited.insert(i).second)
        continue;
      const auto &t = cells[i].vertices;
      int sphere = tetra_insphere(w.p[t[0]], w.p[t[1]], w.p[t[2]], w.p[t[3]],
                                  w.p[point]);
      if (sphere <= 0) {
        cavity.insert(i);
        for (int neighbor : cells[i].adjacent)
          if (neighbor >= 0)
            pending.push_back(neighbor);
      }
    }
    if (cavity.empty())
      throw std::runtime_error("Delaunay insertion found no enclosing cavity");
    struct Boundary {
      FaceKey face;
      int outside;
    };
    std::vector<Boundary> boundary;
    for (int i : cavity) {
      auto fs = faces(cells[i].vertices);
      for (int j = 0; j < 4; ++j)
        if (!cavity.contains(cells[i].adjacent[j]))
          boundary.push_back({fs[j], cells[i].adjacent[j]});
    }
    for (int i : cavity) {
      cells[i].alive = false;
      available.push_back(i);
    }
    std::map<FaceKey, std::pair<int, int>> stitch;
    std::vector<int> created;
    for (auto &b : boundary) {
      TetraCell t{b.face[0], b.face[1], b.face[2], point};
      if (!positive(t, w.p))
        throw std::runtime_error("degenerate Delaunay cavity boundary");
      int i = allocate(t);
      created.push_back(i);
      auto fs = faces(t);
      for (int j = 0; j < 4; ++j) {
        auto k = key(fs[j]);
        if (k == key(b.face)) {
          cells[i].adjacent[j] = b.outside;
          if (b.outside >= 0) {
            auto outside_faces = faces(cells[b.outside].vertices);
            bool found = false;
            for (int z = 0; z < 4; ++z)
              if (key(outside_faces[z]) == k) {
                cells[b.outside].adjacent[z] = i;
                found = true;
                break;
              }
            if (!found)
              throw std::runtime_error("Delaunay cavity neighbor mismatch");
          }
        } else {
          auto it = stitch.find(k);
          if (it == stitch.end())
            stitch[k] = {i, j};
          else {
            auto [other, slot] = it->second;
            cells[i].adjacent[j] = other;
            cells[other].adjacent[slot] = i;
            stitch.erase(it);
          }
        }
      }
    }
    if (!stitch.empty() || created.empty())
      throw std::runtime_error("Delaunay insertion did not close its cavity");
    previous = created.front();
  }
  w.t.clear();
  for (auto &cell : cells)
    if (cell.alive)
      w.t.push_back(cell.vertices);
  // A finite enclosing tetrahedron can truncate extremely anisotropic hulls.
  // Certify every finite boundary face as a supporting plane; enlarge and
  // repeat if an artificial enclosing vertex still influences that hull.
  std::map<FaceKey, std::pair<unsigned, std::uint32_t>> hull;
  std::size_t finite_cells = 0;
  for (auto &t : w.t)
    if (*std::max_element(t.begin(), t.end()) < w.n) {
      ++finite_cells;
      auto fs = faces(t);
      for (int j = 0; j < 4; ++j) {
        auto &v = hull[key(fs[j])];
        ++v.first;
        v.second = t[j];
      }
    }
  bool complete = finite_cells > 0;
  for (auto &[f, count] : hull)
    if (count.first == 1) {
      int inside =
          tetra_orient3d(w.p[f[0]], w.p[f[1]], w.p[f[2]], w.p[count.second]);
      for (auto &p : input) {
        int s = tetra_orient3d(w.p[f[0]], w.p[f[1]], w.p[f[2]], p);
        if (s && s != inside) {
          complete = false;
          break;
        }
      }
      if (!complete)
        break;
    }
  if (!complete) {
    double next = enclosing_factor * 256;
    if (!std::isfinite(next) || !std::isfinite(span * next))
      throw std::runtime_error("could not certify the Delaunay convex hull "
                               "within finite coordinate range");
    return triangulate(input, seed, next);
  }
  return w;
}
using FaceMap = std::map<FaceKey, std::vector<std::size_t>>;
FaceMap incidence(const std::vector<TetraCell> &t) {
  FaceMap m;
  for (std::size_t i = 0; i < t.size(); ++i)
    for (auto f : faces(t[i]))
      m[key(f)].push_back(i);
  return m;
}
std::size_t missing(const FaceMap &m,
                    const std::map<FaceKey, std::uint64_t> &constraints) {
  std::size_t n = 0;
  for (auto &[f, b] : constraints)
    n += !m.contains(f);
  return n;
}
bool replace_cavity(Work &w, const std::vector<std::size_t> &old,
                    std::vector<TetraCell> next,
                    const std::map<FaceKey, std::uint64_t> &constraints) {
  std::map<FaceKey, int> before, after;
  for (auto i : old)
    for (auto f : faces(w.t[i]))
      ++before[key(f)];
  for (auto &t : next) {
    if (!positive(t, w.p))
      return false;
    for (auto f : faces(t))
      ++after[key(f)];
  }
  for (auto &[f, c] : before) {
    if (c == 1 && after[f] != 1)
      return false;
    if (c == 2 && constraints.contains(f) && after[f] != 2)
      return false;
  }
  for (auto &[f, c] : after)
    if (c == 1 && before[f] != 1)
      return false;
  std::set<std::uint32_t> vertices;
  for (auto i : old)
    for (auto v : w.t[i])
      vertices.insert(v);
  if (vertices.size() > 6)
    return false;
  std::array<TetraPoint, 6> positions{};
  std::map<std::uint32_t, int> local;
  int vi = 0;
  for (auto v : vertices) {
    positions[vi] = w.p[v];
    local[v] = vi++;
  }
  auto exact = exact_points(positions);
  auto volume = [&](const TetraCell &t) {
    std::array<std::array<Integer, 3>, 3> matrix;
    for (int row = 0; row < 3; ++row)
      for (int col = 0; col < 3; ++col)
        matrix[row][col] = exact[local[t[row]]][col] - exact[local[t[3]]][col];
    auto value = det3(matrix[0], matrix[1], matrix[2]);
    return value.sign() < 0 ? -value : value;
  };
  Integer old_volume, new_volume;
  for (auto i : old)
    old_volume = old_volume + volume(w.t[i]);
  for (auto t : next)
    new_volume = new_volume + volume(t);
  if ((old_volume - new_volume).sign() != 0)
    return false;
  std::set<std::size_t> erase(old.begin(), old.end());
  std::vector<TetraCell> out;
  out.reserve(w.t.size() - old.size() + next.size());
  for (std::size_t i = 0; i < w.t.size(); ++i)
    if (!erase.contains(i))
      out.push_back(w.t[i]);
  out.insert(out.end(), next.begin(), next.end());
  w.t.swap(out);
  return true;
}
bool pierces(const std::vector<TetraPoint> &p, EdgeKey segment, FaceKey face) {
  auto &a = p[segment[0]];
  auto &b = p[segment[1]];
  auto &x = p[face[0]];
  auto &y = p[face[1]];
  auto &z = p[face[2]];
  int left = tetra_orient3d(x, y, z, a), right = tetra_orient3d(x, y, z, b);
  if (!left || !right || left == right)
    return false;
  int one = tetra_orient3d(a, b, x, y), two = tetra_orient3d(a, b, y, z),
      three = tetra_orient3d(a, b, z, x);
  return one && one == two && one == three;
}
std::size_t recover_flips(Work &w,
                          const std::map<FaceKey, std::uint64_t> &constraints,
                          unsigned passes) {
  std::set<EdgeKey> wanted;
  for (auto &[f, b] : constraints)
    for (int j = 0; j < 3; ++j)
      wanted.insert(edge(f[j], f[(j + 1) % 3]));
  std::size_t changes = 0;
  for (std::size_t pass = 0;
       pass <
       std::size_t(passes) * std::max<std::size_t>(1, constraints.size());
       ++pass) {
    bool changed = false;
    auto m = incidence(w.t);
    auto previous_missing = missing(m, constraints);
    if (!previous_missing)
      break;
    std::set<EdgeKey> present;
    for (auto &t : w.t)
      for (int a = 0; a < 4; ++a)
        for (int b = a + 1; b < 4; ++b)
          present.insert(edge(t[a], t[b]));
    for (auto &[f, owners] : m) {
      if (owners.size() != 2 || constraints.contains(f))
        continue;
      auto opposite = [&](std::size_t i) {
        for (auto v : w.t[i])
          if (std::find(f.begin(), f.end(), v) == f.end())
            return v;
        return f[0];
      };
      auto d = opposite(owners[0]), e = opposite(owners[1]);
      std::vector<TetraCell> next{
          {f[0], f[1], d, e}, {f[1], f[2], d, e}, {f[2], f[0], d, e}};
      bool useful =
          wanted.contains(edge(d, e)) && !present.contains(edge(d, e));
      if (!useful) {
        // Remove an intersected face only if the replacement strictly
        // reduces proper crossings of a still-missing PLC edge.
        std::map<FaceKey, unsigned> local_before, local_after;
        for (auto i : owners)
          for (auto face : faces(w.t[i]))
            ++local_before[key(face)];
        for (auto t : next)
          for (auto face : faces(t))
            ++local_after[key(face)];
        for (auto target : wanted)
          if (!present.contains(target) && pierces(w.p, target, f)) {
            int before = 0, after = 0;
            for (auto &[face, n] : local_before)
              if (n == 2)
                before += pierces(w.p, target, face);
            for (auto &[face, n] : local_after)
              if (n == 2)
                after += pierces(w.p, target, face);
            if (after < before) {
              useful = true;
              break;
            }
          }
      }
      if (useful && replace_cavity(w, owners, next, constraints)) {
        changed = true;
        ++changes;
        break;
      }
    }
    if (changed)
      continue;
    std::map<EdgeKey, std::vector<std::size_t>> rings;
    for (std::size_t i = 0; i < w.t.size(); ++i)
      for (int a = 0; a < 4; ++a)
        for (int b = a + 1; b < 4; ++b)
          rings[edge(w.t[i][a], w.t[i][b])].push_back(i);
    for (auto &[e, owners] : rings) {
      if (wanted.contains(e))
        continue;
      std::set<std::uint32_t> ring;
      std::map<std::uint32_t, std::set<std::uint32_t>> adjacent;
      for (auto i : owners) {
        EdgeKey other{};
        int k = 0;
        for (auto v : w.t[i])
          if (v != e[0] && v != e[1]) {
            ring.insert(v);
            other[k++] = v;
          }
        if (k == 2) {
          adjacent[other[0]].insert(other[1]);
          adjacent[other[1]].insert(other[0]);
        }
      }
      if (owners.size() == 3 && ring.size() == 3) {
        FaceKey f;
        std::copy(ring.begin(), ring.end(), f.begin());
        if (!constraints.contains(f) || m.contains(f))
          continue;
        if (replace_cavity(w, owners,
                           {{f[0], f[1], f[2], e[0]}, {f[0], f[2], f[1], e[1]}},
                           constraints)) {
          changed = true;
          ++changes;
          break;
        }
      } else if (owners.size() == 4 && ring.size() == 4 &&
                 std::all_of(adjacent.begin(), adjacent.end(),
                             [](auto &x) { return x.second.size() == 2; })) {
        std::array<std::uint32_t, 4> cycle{};
        cycle[0] = *ring.begin();
        cycle[1] = *adjacent[cycle[0]].begin();
        for (int j = 2; j < 4; ++j)
          for (auto v : adjacent[cycle[j - 1]])
            if (v != cycle[j - 2])
              cycle[j] = v;
        for (int rotate = 0; rotate < 2 && !changed; ++rotate) {
          auto a = cycle[rotate], b = cycle[(rotate + 1) % 4],
               c = cycle[(rotate + 2) % 4], d = cycle[(rotate + 3) % 4];
          std::vector<TetraCell> next{{a, c, e[0], b},
                                      {a, c, b, e[1]},
                                      {a, c, e[1], d},
                                      {a, c, d, e[0]}};
          bool useful = false;
          for (auto t : next)
            for (auto f : faces(t))
              if (constraints.contains(key(f)) && !m.contains(key(f)))
                useful = true;
          if (useful && replace_cavity(w, owners, next, constraints)) {
            changed = true;
            ++changes;
          }
        }
        if (changed)
          break;
      }
    }
    if (!changed)
      break;
  }
  return changes;
}
std::vector<std::uint64_t>
classify(const Work &w, const std::map<FaceKey, std::uint64_t> &constraints) {
  auto m = incidence(w.t);
  std::vector<std::uint64_t> labels(w.t.size());
  std::vector<bool> known(w.t.size());
  std::deque<std::size_t> q;
  for (std::size_t i = 0; i < w.t.size(); ++i)
    if (std::any_of(w.t[i].begin(), w.t[i].end(),
                    [&](auto v) { return v >= w.n; })) {
      known[i] = true;
      q.push_back(i);
    }
  while (!q.empty()) {
    auto i = q.front();
    q.pop_front();
    for (auto f : faces(w.t[i])) {
      auto k = key(f);
      auto owners = m[k];
      if (owners.size() > 2)
        throw std::runtime_error("nonmanifold tetrahedron face");
      auto ci = constraints.find(k);
      auto mask = ci == constraints.end() ? 0 : ci->second;
      for (auto j : owners)
        if (j != i) {
          auto next = labels[i] ^ mask;
          if (known[j]) {
            if (labels[j] != next)
              throw std::runtime_error(
                  "inconsistent body classification across constrained faces");
          } else {
            known[j] = true;
            labels[j] = next;
            q.push_back(j);
          }
        }
    }
  }
  if (std::find(known.begin(), known.end(), false) != known.end())
    throw std::runtime_error("unclassified tetrahedral component");
  return labels;
}
std::map<FaceKey, std::uint64_t>
validate_surface(const std::vector<TetraPoint> &p,
                 const std::vector<TetraFace> &f,
                 const std::vector<std::uint64_t> &masks) {
  if (f.empty())
    throw std::invalid_argument("surface triangles are required");
  if (!masks.empty() && masks.size() != f.size())
    throw std::invalid_argument("one body mask per triangle is required");
  std::map<FaceKey, std::uint64_t> out;
  std::map<std::pair<EdgeKey, unsigned>, unsigned> counts;
  for (std::size_t i = 0; i < f.size(); ++i) {
    auto t = f[i];
    for (auto v : t)
      if (v >= p.size())
        throw std::invalid_argument("surface index out of range");
    if (t[0] == t[1] || t[0] == t[2] || t[1] == t[2])
      throw std::invalid_argument("repeated surface triangle vertex");
    if (collinear(p[t[0]], p[t[1]], p[t[2]]))
      throw std::invalid_argument("zero-area surface triangle");
    auto mask = masks.empty() ? 1 : masks[i];
    if (!mask)
      throw std::invalid_argument("zero body mask");
    auto k = key(t);
    if (out[k] & mask)
      throw std::invalid_argument("duplicate surface triangle in one body");
    out[k] |= mask;
    for (unsigned b = 0; b < 64; ++b)
      if (mask & (1ull << b))
        for (int j = 0; j < 3; ++j)
          ++counts[{edge(t[j], t[(j + 1) % 3]), b}];
  }
  for (auto &[e, n] : counts)
    if (n != 2)
      throw std::invalid_argument("surface is not closed manifold per body");
  return out;
}
// Boundary-preserving fallback for a single connected star-shaped shell. The
// kernel point is verified against every consistently oriented face. This is
// an independent recovery strategy, not a claim of vendor topology identity.
bool star_mesh(const std::vector<TetraPoint> &input,
               const std::vector<TetraFace> &surface,
               const std::map<FaceKey, std::uint64_t> &constraints,
               TetraResult &r) {
  std::uint64_t body = constraints.begin()->second;
  if (std::popcount(body) != 1)
    return false;
  for (auto &[f, b] : constraints)
    if (b != body)
      return false;
  std::map<EdgeKey, std::vector<std::pair<std::size_t, int>>> edges;
  for (std::size_t i = 0; i < surface.size(); ++i)
    for (int j = 0; j < 3; ++j) {
      auto a = surface[i][j], b = surface[i][(j + 1) % 3];
      edges[edge(a, b)].push_back({i, a < b ? 1 : -1});
    }
  std::vector<int> flip(surface.size());
  flip[0] = 1;
  std::deque<std::size_t> q{0};
  std::size_t seen = 0;
  while (!q.empty()) {
    auto i = q.front();
    q.pop_front();
    ++seen;
    for (int j = 0; j < 3; ++j) {
      auto a = surface[i][j], b = surface[i][(j + 1) % 3];
      int dir = a < b ? 1 : -1;
      for (auto [k, kdir] : edges[edge(a, b)])
        if (k != i) {
          int required = -flip[i] * dir * kdir;
          if (flip[k] && flip[k] != required)
            return false;
          if (!flip[k]) {
            flip[k] = required;
            q.push_back(k);
          }
        }
    }
  }
  if (seen != surface.size())
    return false;
  std::vector<TetraFace> f = surface;
  for (std::size_t i = 0; i < f.size(); ++i)
    if (flip[i] < 0)
      std::swap(f[i][1], f[i][2]);
  TetraPoint center{};
  std::set<std::uint32_t> vertices;
  for (auto t : f)
    for (auto v : t)
      vertices.insert(v);
  if (vertices.size() != input.size())
    return false;
  for (auto v : vertices)
    for (int j = 0; j < 3; ++j)
      center[j] += input[v][j] / vertices.size();
  long double volume = 0;
  for (auto t : f) {
    auto a = sub(input[t[0]], center), b = sub(input[t[1]], center),
         c = sub(input[t[2]], center);
    volume += static_cast<long double>(dot(a, cross(b, c)));
  }
  if (volume == 0)
    return false;
  if (volume < 0)
    for (auto &t : f)
      std::swap(t[1], t[2]);
  double span = 0;
  for (auto v : vertices)
    span = std::max(span, norm(sub(input[v], center)));
  double margin = span * 1e-9;
  struct Plane {
    TetraPoint origin, normal;
  };
  std::vector<Plane> planes;
  for (auto t : f) {
    auto normal =
        cross(sub(input[t[1]], input[t[0]]), sub(input[t[2]], input[t[0]]));
    double length = norm(normal);
    if (!(length > 0) || !std::isfinite(length))
      return false;
    for (double &value : normal)
      value /= length;
    planes.push_back({input[t[0]], normal});
  }
  // Seek a strictly interior kernel point with useful clearance. Merely
  // projecting the vertex mean just inside each halfspace creates slivers at
  // re-entrant corners. Feasibility is checked after every projection sweep;
  // the final exact orientation test remains the acceptance condition.
  auto feasible = [&](TetraPoint &candidate, double clearance) {
    for (int iteration = 0; iteration < 512; ++iteration) {
      for (const auto &plane : planes) {
        double excess =
            dot(sub(candidate, plane.origin), plane.normal) + clearance;
        if (excess > 0)
          for (int j = 0; j < 3; ++j)
            candidate[j] -= excess * plane.normal[j];
      }
      bool inside = true;
      for (const auto &plane : planes)
        if (dot(sub(candidate, plane.origin), plane.normal) >
            -clearance + margin * .01) {
          inside = false;
          break;
        }
      if (inside)
        return true;
    }
    return false;
  };
  if (!feasible(center, margin))
    return false;
  double low = margin, high = span;
  for (int iteration = 0; iteration < 32; ++iteration) {
    double trial = (low + high) * .5;
    auto candidate = center;
    if (feasible(candidate, trial)) {
      center = candidate;
      low = trial;
    } else
      high = trial;
  }
  for (auto t : f)
    if (tetra_orient3d(input[t[0]], input[t[1]], input[t[2]], center) <= 0)
      return false;
  r.points = input;
  auto id = static_cast<std::uint32_t>(r.points.size());
  r.points.push_back(center);
  for (auto t : f) {
    TetraCell cell{t[0], t[1], t[2], id};
    positive(cell, r.points);
    r.tetrahedra.push_back(cell);
    r.body_masks.push_back(body);
  }
  r.added_points = 1;
  r.star_recovery = true;
  return true;
}
void refine_and_improve(TetraResult &r,
                        const std::map<FaceKey, std::uint64_t> &constraints,
                        const TetraOptions &o, std::size_t fixed_count) {
  std::set<EdgeKey> boundary_edges;
  for (auto &[f, b] : constraints)
    for (int j = 0; j < 3; ++j)
      boundary_edges.insert(edge(f[j], f[(j + 1) % 3]));
  if (o.refine_h > 0) {
    for (unsigned round = 0; round < o.quality_passes; ++round) {
      std::map<EdgeKey, double> candidates;
      for (auto &t : r.tetrahedra)
        for (int a = 0; a < 4; ++a)
          for (int b = a + 1; b < 4; ++b) {
            auto e = edge(t[a], t[b]);
            if (!boundary_edges.contains(e)) {
              double length = norm(sub(r.points[e[0]], r.points[e[1]]));
              if (length > o.refine_ratio * o.refine_h)
                candidates[e] = length;
            }
          }
      if (candidates.empty())
        break;
      std::vector<std::pair<EdgeKey, double>> ordered(candidates.begin(),
                                                      candidates.end());
      std::sort(ordered.begin(), ordered.end(),
                [](auto &a, auto &b) { return a.second > b.second; });
      bool changed = false;
      for (auto &[selected, length] : ordered) {
        if (r.points.size() >= o.max_points) {
          r.status = TetraStatus::limit_reached;
          r.message = "interior refinement reached the point limit";
          r.tetrahedra.clear();
          r.body_masks.clear();
          return;
        }
        TetraPoint midpoint;
        for (int j = 0; j < 3; ++j)
          midpoint[j] =
              r.points[selected[0]][j] / 2 + r.points[selected[1]][j] / 2;
        auto new_id = static_cast<std::uint32_t>(r.points.size());
        r.points.push_back(midpoint);
        std::vector<TetraCell> next;
        std::vector<std::uint64_t> labels;
        bool valid = true;
        std::size_t split = 0;
        for (std::size_t i = 0; i < r.tetrahedra.size(); ++i) {
          auto t = r.tetrahedra[i];
          auto a = std::find(t.begin(), t.end(), selected[0]),
               b = std::find(t.begin(), t.end(), selected[1]);
          if (a != t.end() && b != t.end()) {
            auto one = t, two = t;
            one[a - t.begin()] = new_id;
            two[b - t.begin()] = new_id;
            if (!positive(one, r.points) || !positive(two, r.points) ||
                (o.quality_gate &&
                 std::min(quality(r.points, one), quality(r.points, two)) <
                     o.minimum_quality)) {
              valid = false;
              break;
            }
            next.push_back(one);
            next.push_back(two);
            labels.push_back(r.body_masks[i]);
            labels.push_back(r.body_masks[i]);
            ++split;
          } else {
            next.push_back(t);
            labels.push_back(r.body_masks[i]);
          }
        }
        if (valid && split) {
          r.tetrahedra.swap(next);
          r.body_masks.swap(labels);
          changed = true;
        } else
          r.points.pop_back();
      }
      if (!changed)
        break;
      ++r.refinement_rounds;
    }
  }
  for (unsigned pass = 0; pass < o.quality_passes; ++pass) {
    bool moved = false;
    for (std::size_t node = fixed_count; node < r.points.size(); ++node) {
      std::vector<std::size_t> incident;
      std::set<std::uint32_t> adjacent;
      double previous = 1;
      for (std::size_t i = 0; i < r.tetrahedra.size(); ++i)
        if (std::find(r.tetrahedra[i].begin(), r.tetrahedra[i].end(), node) !=
            r.tetrahedra[i].end()) {
          incident.push_back(i);
          for (auto v : r.tetrahedra[i])
            if (v != node)
              adjacent.insert(v);
          previous =
              std::min(previous, quality(r.points, r.tetrahedra[i], true));
        }
      if (incident.empty() || previous >= o.quality_target)
        continue;
      TetraPoint target{};
      for (auto v : adjacent)
        for (int j = 0; j < 3; ++j)
          target[j] += r.points[v][j] / adjacent.size();
      auto original = r.points[node], best = original;
      double best_quality = previous;
      for (double fraction : {1.0, 0.5, 0.25}) {
        for (int j = 0; j < 3; ++j)
          r.points[node][j] =
              original[j] + fraction * (target[j] - original[j]);
        double candidate = 1;
        for (auto i : incident) {
          if (orientation(r.points, r.tetrahedra[i]) >= 0) {
            candidate = -1;
            break;
          }
          candidate =
              std::min(candidate, quality(r.points, r.tetrahedra[i], true));
        }
        if (candidate > best_quality * 1.001 + 1e-12) {
          best = r.points[node];
          best_quality = candidate;
        }
      }
      r.points[node] = best;
      moved |= best != original;
    }
    if (!moved)
      break;
  }
  r.added_points = r.points.size() - fixed_count;
  if (o.refine_h > 0) {
    std::set<EdgeKey> remaining;
    for (auto &t : r.tetrahedra)
      for (int a = 0; a < 4; ++a)
        for (int b = a + 1; b < 4; ++b) {
          auto e = edge(t[a], t[b]);
          if (!boundary_edges.contains(e) &&
              norm(sub(r.points[e[0]], r.points[e[1]])) >
                  o.refine_ratio * o.refine_h)
            remaining.insert(e);
        }
    r.unresolved_long_edges = remaining.size();
  }
  // Exactly the requested facets must delimit each body after refinement.
  auto all = incidence(r.tetrahedra);
  for (auto &[f, b] : constraints)
    if (!all.contains(f))
      throw std::runtime_error(
          "a constrained surface facet was lost during refinement");
}
void finish(TetraResult &r, const TetraOptions &o) {
  if (r.tetrahedra.empty()) {
    r.status = TetraStatus::degenerate;
    r.message = "no nondegenerate interior tetrahedra";
    return;
  }
  r.minimum_quality = 1;
  for (auto &t : r.tetrahedra)
    r.minimum_quality = std::min(r.minimum_quality, quality(r.points, t));
  if (o.quality_gate && r.minimum_quality < o.minimum_quality) {
    r.status = TetraStatus::quality_rejected;
    r.message = "tetrahedral quality gate rejected the whole result";
    r.tetrahedra.clear();
    r.body_masks.clear();
  }
  r.exact_orientation = exact_o;
  r.exact_insphere = exact_s;
}
} // namespace

int tetra_orient3d(const TetraPoint &a, const TetraPoint &b,
                   const TetraPoint &c, const TetraPoint &d, bool exact) {
  if (!exact) {
    auto x = sub(a, d), y = sub(b, d), z = sub(c, d);
    double value = det3(x, y, z);
    double permanent =
        std::abs(x[0]) * (std::abs(y[1] * z[2]) + std::abs(y[2] * z[1])) +
        std::abs(x[1]) * (std::abs(y[0] * z[2]) + std::abs(y[2] * z[0])) +
        std::abs(x[2]) * (std::abs(y[0] * z[1]) + std::abs(y[1] * z[0]));
    if (std::isfinite(value) && std::isfinite(permanent) &&
        permanent > std::numeric_limits<double>::min() &&
        std::abs(value) > permanent * 1e-14)
      return sign(value);
  }
  ++exact_o;
  return exact_orient(a, b, c, d);
}
int tetra_insphere(const TetraPoint &a, const TetraPoint &b,
                   const TetraPoint &c, const TetraPoint &d,
                   const TetraPoint &e, bool exact) {
  if (!exact) {
    std::array<TetraPoint, 4> p{a, b, c, d};
    std::array<std::array<double, 4>, 4> m{};
    for (int i = 0; i < 4; ++i) {
      auto v = sub(p[i], e);
      for (int j = 0; j < 3; ++j)
        m[i][j] = v[j];
      m[i][3] = dot(v, v);
    }
    double value = det4(m);
    std::array<int, 4> perm{0, 1, 2, 3};
    double permanent = 0;
    do {
      double term = 1;
      for (int i = 0; i < 4; ++i)
        term *= std::abs(m[i][perm[i]]);
      permanent += term;
    } while (std::next_permutation(perm.begin(), perm.end()));
    if (std::isfinite(value) && std::isfinite(permanent) &&
        permanent > std::numeric_limits<double>::min() &&
        std::abs(value) > permanent * 1e-13)
      return sign(value);
  }
  ++exact_s;
  return exact_sphere(a, b, c, d, e);
}
double tetra_quality(const TetraPoint &a, const TetraPoint &b,
                     const TetraPoint &c, const TetraPoint &d, bool angle,
                     double degrees) {
  for (auto &p : std::array{a, b, c, d})
    finite(p);
  if (!(degrees > 0 && std::isfinite(degrees)))
    throw std::invalid_argument("reference angle must be positive and finite");
  std::array<TetraPoint, 4> p{a, b, c, d};
  double scale = 0;
  for (int i = 1; i < 4; ++i)
    p[i] = sub(p[i], a);
  p[0] = {0, 0, 0};
  for (auto &v : p)
    for (double x : v)
      scale = std::max(scale, std::abs(x));
  if (!(scale > 0 && std::isfinite(scale)))
    return 0;
  for (auto &v : p)
    for (auto &x : v)
      x /= scale;
  double longest = 0;
  for (int i = 0; i < 4; ++i)
    for (int j = i + 1; j < 4; ++j)
      longest = std::max(longest, norm(sub(p[i], p[j])));
  std::array<TetraPoint, 4> normals;
  double largest = 0;
  int i = 0;
  for (auto f : faces({0, 1, 2, 3})) {
    auto n = cross(sub(p[f[1]], p[f[0]]), sub(p[f[2]], p[f[0]]));
    double length = norm(n);
    largest = std::max(largest, length);
    normals[i++] = n;
  }
  double q = std::sqrt(1.5) * std::abs(det3(p[1], p[2], p[3])) /
             (largest + 1e-300) / (longest + 1e-300);
  if (angle) {
    double minimum = std::acos(-1.0);
    for (int j = 0; j < 4; ++j)
      for (int k = j + 1; k < 4; ++k) {
        double den = norm(normals[j]) * norm(normals[k]);
        if (den == 0)
          return 0;
        minimum = std::min(
            minimum, std::acos(std::clamp(-dot(normals[j], normals[k]) / den,
                                          -1.0, 1.0)));
      }
    q = std::min(q, minimum / (degrees * std::acos(-1.0) / 180));
  }
  return q;
}
TetraResult tetra_delaunay(const std::vector<TetraPoint> &p,
                           const TetraOptions &o) {
  TetraResult r;
  r.points = p;
  exact_o = exact_s = 0;
  try {
    validate(p, o);
    auto w = triangulate(p, o.seed);
    for (auto t : w.t)
      if (*std::max_element(t.begin(), t.end()) < p.size()) {
        r.tetrahedra.push_back(t);
        r.body_masks.push_back(1);
      }
    auto opt = o;
    opt.quality_gate = false;
    finish(r, opt);
  } catch (const std::invalid_argument &e) {
    r.status = TetraStatus::invalid_input;
    r.message = e.what();
  } catch (const std::exception &e) {
    r.status = TetraStatus::internal_error;
    r.message = e.what();
  }
  return r;
}
TetraResult tetra_recover(const std::vector<TetraPoint> &p,
                          const std::vector<TetraFace> &surface,
                          const std::vector<std::uint64_t> &masks,
                          const TetraOptions &o) {
  TetraResult r;
  r.points = p;
  exact_o = exact_s = 0;
  try {
    validate(p, o);
    auto constraints = validate_surface(p, surface, masks);
    auto w = triangulate(p, o.seed);
    r.recovered_flips = recover_flips(w, constraints, o.recovery_passes);
    auto m = incidence(w.t);
    r.missing_faces = missing(m, constraints);
    if (r.missing_faces) {
      if (!o.allow_star_recovery || p.size() + 1 > o.max_points ||
          !star_mesh(p, surface, constraints, r)) {
        r.status = TetraStatus::boundary_recovery_failed;
        r.message = "surface facets remain unrecovered; no partial volume mesh "
                    "returned";
        return r;
      }
      r.missing_faces = 0;
    } else {
      auto labels = classify(w, constraints);
      for (std::size_t i = 0; i < w.t.size(); ++i)
        if (labels[i]) {
          if (std::popcount(labels[i]) > 1) {
            r.status = TetraStatus::boundary_recovery_failed;
            r.message = "overlapping body regions";
            r.tetrahedra.clear();
            r.body_masks.clear();
            return r;
          }
          if (*std::max_element(w.t[i].begin(), w.t[i].end()) >= w.n)
            throw std::runtime_error(
                "inside region reached enclosing vertices");
          r.tetrahedra.push_back(w.t[i]);
          r.body_masks.push_back(labels[i]);
        }
    }
    refine_and_improve(r, constraints, o, p.size());
    if (r.status == TetraStatus::success)
      finish(r, o);
  } catch (const std::invalid_argument &e) {
    r.status = TetraStatus::invalid_input;
    r.message = e.what();
  } catch (const std::exception &e) {
    r.status = TetraStatus::internal_error;
    r.message = e.what();
    r.tetrahedra.clear();
    r.body_masks.clear();
  }
  return r;
}
} // namespace caelab::reconstruction

namespace {
using namespace caelab::reconstruction;
struct Handle {
  TetraResult result;
  std::string diagnostics;
};
std::vector<TetraPoint> read_points(const double *p, std::size_t n) {
  if (!p && n)
    throw std::invalid_argument("null coordinates");
  std::vector<TetraPoint> out(n);
  for (std::size_t i = 0; i < n; ++i)
    std::copy_n(p + 3 * i, 3, out[i].begin());
  return out;
}
const Handle *h(const void *p) { return static_cast<const Handle *>(p); }
} // namespace
extern "C" {
int caelab_tetra_orient3d(const double *p, int exact) {
  try {
    auto x = read_points(p, 4);
    return tetra_orient3d(x[0], x[1], x[2], x[3], exact != 0);
  } catch (...) {
    return 2;
  }
}
int caelab_tetra_insphere(const double *p, int exact) {
  try {
    auto x = read_points(p, 5);
    return tetra_insphere(x[0], x[1], x[2], x[3], x[4], exact != 0);
  } catch (...) {
    return 2;
  }
}
double caelab_tetra_quality(const double *p, int angle, double degrees) {
  try {
    auto x = read_points(p, 4);
    return tetra_quality(x[0], x[1], x[2], x[3], angle != 0, degrees);
  } catch (...) {
    return std::numeric_limits<double>::quiet_NaN();
  }
}
int caelab_tetra_quality_mesh(const double *p, std::uint64_t n,
                              const std::uint32_t *cells, std::uint64_t count,
                              int angle, double degrees, double *output) {
  if ((!p && n) || (!cells && count) || (!output && count))
    return 0;
  try {
    for (std::uint64_t i = 0; i < count; ++i) {
      std::array<TetraPoint, 4> vertices;
      for (int j = 0; j < 4; ++j) {
        auto index = cells[4 * i + j];
        if (index >= n)
          return 0;
        std::copy_n(p + 3 * static_cast<std::size_t>(index), 3, vertices[j].begin());
      }
      output[i] = tetra_quality(vertices[0], vertices[1], vertices[2],
                                vertices[3], angle != 0, degrees);
      if (!std::isfinite(output[i]))
        return 0;
    }
    return 1;
  } catch (...) {
    return 0;
  }
}
void *caelab_tetra_build(const double *p, std::uint64_t n,
                         const std::uint32_t *f, std::uint64_t nf,
                         const std::uint64_t *mask,
                         const CaelabTetraOptions *options) {
  auto out = new (std::nothrow) Handle;
  if (!out)
    return nullptr;
  try {
    TetraOptions o;
    if (options) {
      o.seed = options->seed;
      o.recovery_passes = options->recovery_passes;
      o.quality_passes = options->quality_passes;
      o.max_points = options->max_points;
      o.refine_h = options->refine_h;
      o.refine_ratio = options->refine_ratio;
      o.quality_target = options->quality_target;
      o.minimum_quality = options->minimum_quality;
      o.quality_gate = options->quality_gate != 0;
      o.allow_star_recovery = options->allow_star_recovery != 0;
    }
    if (n > o.max_points || nf > std::numeric_limits<std::size_t>::max() /
                                     (3 * sizeof(std::uint32_t)))
      throw std::invalid_argument("input size limit exceeded");
    auto points = read_points(p, static_cast<std::size_t>(n));
    if (nf) {
      if (!f)
        throw std::invalid_argument("null triangles");
      std::vector<TetraFace> faces(nf);
      for (std::size_t i = 0; i < nf; ++i)
        std::copy_n(f + 3 * i, 3, faces[i].begin());
      std::vector<std::uint64_t> masks;
      if (mask)
        masks.assign(mask, mask + nf);
      out->result = tetra_recover(points, faces, masks, o);
    } else
      out->result = tetra_delaunay(points, o);
  } catch (const std::exception &e) {
    out->result.status = TetraStatus::invalid_input;
    out->result.message = e.what();
  } catch (...) {
    out->result.status = TetraStatus::internal_error;
    out->result.message = "native allocation failure";
  }
  auto &r = out->result;
  std::ostringstream s;
  s << std::setprecision(17) << "{\"exact_orientation\":" << r.exact_orientation
    << ",\"exact_insphere\":" << r.exact_insphere
    << ",\"recovered_flips\":" << r.recovered_flips
    << ",\"missing_faces\":" << r.missing_faces
    << ",\"added_points\":" << r.added_points
    << ",\"refinement_rounds\":" << r.refinement_rounds
    << ",\"unresolved_long_edges\":" << r.unresolved_long_edges
    << ",\"star_recovery\":" << (r.star_recovery ? "true" : "false")
    << ",\"minimum_quality\":" << r.minimum_quality << "}";
  out->diagnostics = s.str();
  return out;
}
int caelab_tetra_status(const void *p) {
  return p ? static_cast<int>(h(p)->result.status) : 6;
}
const char *caelab_tetra_message(const void *p) {
  return p ? h(p)->result.message.c_str() : "null result handle";
}
const char *caelab_tetra_diagnostics(const void *p) {
  return p ? h(p)->diagnostics.c_str() : "{}";
}
std::uint64_t caelab_tetra_point_count(const void *p) {
  return p ? h(p)->result.points.size() : 0;
}
std::uint64_t caelab_tetra_cell_count(const void *p) {
  return p ? h(p)->result.tetrahedra.size() : 0;
}
int caelab_tetra_copy_points(const void *p, double *out,
                             std::uint64_t capacity) {
  if (!p || capacity < h(p)->result.points.size() ||
      (!out && !h(p)->result.points.empty()))
    return 0;
  std::size_t i = 0;
  for (auto q : h(p)->result.points)
    for (double v : q)
      out[i++] = v;
  return 1;
}
int caelab_tetra_copy_cells(const void *p, std::uint32_t *out,
                            std::uint64_t capacity) {
  if (!p || capacity < h(p)->result.tetrahedra.size() ||
      (!out && !h(p)->result.tetrahedra.empty()))
    return 0;
  std::size_t i = 0;
  for (auto q : h(p)->result.tetrahedra)
    for (auto v : q)
      out[i++] = v;
  return 1;
}
int caelab_tetra_copy_masks(const void *p, std::uint64_t *out,
                            std::uint64_t capacity) {
  if (!p || capacity < h(p)->result.body_masks.size() ||
      (!out && !h(p)->result.body_masks.empty()))
    return 0;
  std::copy(h(p)->result.body_masks.begin(), h(p)->result.body_masks.end(),
            out);
  return 1;
}
void caelab_tetra_free(void *p) { delete static_cast<Handle *>(p); }
}
