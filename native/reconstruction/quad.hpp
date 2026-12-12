#pragma once
#include "common.hpp"
#include <set>
#include <string>
#include <functional>
namespace caelab::reconstruction {
using Tri = std::array<int32_t, 3>;
using Quad = std::array<int32_t, 4>;
struct QuadOptions {
  static constexpr int32_t adaptive_front = 2;
  int32_t use_qmorph = 0, smooth_iters = 8, make_quads = 1, recut_smooth = 1;
  double min_angle = 25, max_angle = 155, pair_min_angle = 30, target_size = 0,
         sq_weight = 2, relax_floor = .55, resplit_deg = 35, maxmin_below = .55;
};
struct QuadMetrics {
  double min_angle, max_angle;
  int32_t valid;
};
struct ElementQuality {
  double quality, shape;
};
struct QuadMesh {
  std::vector<Vec3> xyz, normals;
  std::vector<uint8_t> fixed;
  std::vector<Tri> triangles;
  std::vector<Quad> quads;
  std::set<std::array<int32_t, 2>> locked_edges;
  std::vector<double> node_sizes;
  double triangle_quality_floor = 0;
  // A CAD caller can retract nominated trial points onto its surface before the
  // element objective is evaluated.  The third argument anchors the local
  // projection on the current surface sheet (including periodic surfaces).
  std::function<bool(Vec3 &, Vec3 &, const Vec3 &)> project;
  std::string diagnostic;
  bool move(int v, Vec3 proposed, const Vec3 &origin) {
    Vec3 n = normals[v];
    if (project && !project(proposed, n, origin))
      return false;
    xyz[v] = proposed;
    normals[v] = n;
    return true;
  }
  template <class Accept>
  bool trial(int v, Vec3 proposed, const Vec3 &origin,
             const Vec3 &origin_normal, Accept acceptable) {
    xyz[v] = proposed;
    normals[v] = origin_normal;
    // First nominate a promising step using the local tangent model. CAD
    // evaluation is relatively expensive; only nominated steps need it.
    // Acceptance is always decided again on the exact surface, with its
    // updated normal. Rejected trials are restored by the caller.
    if (!acceptable())
      return false;
    return !project || (move(v, proposed, origin) && acceptable());
  }
};
QuadMetrics quad_metrics(const QuadMesh &, const Quad &);
ElementQuality element_quality(const QuadMesh &, const int32_t *, int,
                               bool shape = true);
double characteristic_length(const QuadMesh &, const int32_t *, int);
bool triangle_oriented(const QuadMesh &, const Tri &);
void smooth(QuadMesh &, const QuadOptions &);
QuadMesh quad_mesh(QuadMesh, const QuadOptions &);
} // namespace caelab::reconstruction
CAELAB_EXPORT int caelab_quad_metrics(const double *, const double *, int32_t,
                                      double *);
CAELAB_EXPORT int caelab_quad_run(const double *, const double *, int64_t,
                                  const int32_t *, int64_t, const uint8_t *,
                                  const int32_t *, int64_t, const double *,
                                  const caelab::reconstruction::QuadOptions *,
                                  void **, char *, int64_t);
using CaelabSurfaceProject = int (*)(const double *, const double *, double *, double *);
CAELAB_EXPORT int caelab_quad_run_projected(const double *, const double *, int64_t,
                                  const int32_t *, int64_t, const uint8_t *,
                                  const int32_t *, int64_t, const double *,
                                  const caelab::reconstruction::QuadOptions *,
                                  CaelabSurfaceProject, void **, char *, int64_t);
CAELAB_EXPORT int caelab_quad_sizes(void *, int64_t *, int64_t *, int64_t *);
CAELAB_EXPORT int caelab_quad_copy(void *, double *, int32_t *, int32_t *);
CAELAB_EXPORT void caelab_quad_free(void *);
CAELAB_EXPORT const char *caelab_quad_diagnostic(void *);
CAELAB_EXPORT int
caelab_quad_smooth(double *, const double *, int64_t, const int32_t *, int64_t,
                   const int32_t *, int64_t, const uint8_t *,
                   const caelab::reconstruction::QuadOptions *, char *,
                   int64_t);
