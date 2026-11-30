// Conservative exact-sign rejection for triangle intersection admission.
// Unresolved pairs always return to the caller's full exact predicate.
#include "tetra.hpp"
#include <algorithm>
#include <cmath>
#include <cstring>

namespace caelab::reconstruction {
namespace {
using Face = std::array<TetraPoint, 3>;
int projected_orientation(const TetraPoint &a, const TetraPoint &b,
                          const TetraPoint &c, int omitted) {
  int u = (omitted + 1) % 3, v = (omitted + 2) % 3;
  return tetra_orient3d({a[u],a[v],0}, {b[u],b[v],0},
                        {c[u],c[v],0}, {0,0,1});
}
bool separate(const Face &a, const Face &b,
              const std::array<std::int64_t,3> &ia,
              const std::array<std::int64_t,3> &ib) {
  int shared = 0;
  for (auto i : ia) for (auto j : ib) shared += i == j;
  bool coplanar = true;
  for (int direction = 0; direction < 2; ++direction) {
    const auto &plane = direction ? b : a;
    const auto &points = direction ? a : b;
    int positive = 0, negative = 0;
    for (const auto &p : points) {
      int side = tetra_orient3d(plane[0],plane[1],plane[2],p);
      positive += side > 0; negative += side < 0;
    }
    if (positive == 3 || negative == 3) return true;
    if (positive || negative) {
      coplanar = false;
      if (shared == 2) return true;
      if (shared == 1 && (positive == 2 || negative == 2)) return true;
    }
  }
  if (!coplanar) return false;
  int axis = -1;
  for (int i = 0; i < 3; ++i)
    if (projected_orientation(a[0],a[1],a[2],i)) { axis=i; break; }
  if (axis < 0) return false;
  for (int direction = 0; direction < 2; ++direction) {
    const auto &source = direction ? b : a;
    const auto &target = direction ? a : b;
    const auto &source_ids = direction ? ib : ia;
    const auto &target_ids = direction ? ia : ib;
    for (int edge = 0; edge < 3; ++edge) {
      int next=(edge+1)%3;
      int interior=projected_orientation(source[edge],source[next],source[(edge+2)%3],axis);
      if (!interior) continue;
      bool outside=true, contact_allowed=true;
      for (int j=0;j<3;++j) {
        int side=projected_orientation(source[edge],source[next],target[j],axis)*interior;
        if (side>0) outside=false;
        if (!side && std::find(source_ids.begin(),source_ids.end(),target_ids[j])==source_ids.end())
          contact_allowed=false;
      }
      // Intersection with a separating line is the convex hull of target
      // vertices on that line. Only existing shared vertices/edges may remain.
      if (outside && contact_allowed) return true;
    }
  }
  return false;
}
} // namespace
} // namespace caelab::reconstruction

extern "C" CAELAB_EXPORT int caelab_surface_separate_batch(
    const double *xyz, std::int64_t n, const std::int64_t *triangles,
    std::int64_t nt, const std::int64_t *pairs, std::int64_t count,
    std::uint8_t *output) {
  using namespace caelab::reconstruction;
  if (!xyz || !triangles || !pairs || !output || n<0 || nt<0 || count<0) return 1;
  try {
    for (std::int64_t row=0;row<count;++row) {
      Face faces[2];std::array<std::int64_t,3> ids[2];
      for (int side=0;side<2;++side) {
        auto t=pairs[2*row+side];if (t<0 || t>=nt) return 1;
        for (int j=0;j<3;++j) {
          auto node=triangles[3*t+j];if (node<0 || node>=n) return 1;
          ids[side][j]=node;
          for (int k=0;k<3;++k) {
            double value=xyz[3*node+k];if (!std::isfinite(value)) return 1;
            faces[side][j][k]=value;
          }
        }
      }
      output[row]=separate(faces[0],faces[1],ids[0],ids[1]);
    }
    return 0;
  } catch (...) { return 2; }
}
