#pragma once
#include "common.hpp"
#include <set>
#include <string>
namespace caelab::reconstruction {
using Tri = std::array<int32_t, 3>;
using Quad = std::array<int32_t, 4>;
struct QuadOptions {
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
  std::string diagnostic;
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
CAELAB_EXPORT int caelab_quad_sizes(void *, int64_t *, int64_t *, int64_t *);
CAELAB_EXPORT int caelab_quad_copy(void *, double *, int32_t *, int32_t *);
CAELAB_EXPORT void caelab_quad_free(void *);
CAELAB_EXPORT const char *caelab_quad_diagnostic(void *);
CAELAB_EXPORT int
caelab_quad_smooth(double *, const double *, int64_t, const int32_t *, int64_t,
                   const int32_t *, int64_t, const uint8_t *,
                   const caelab::reconstruction::QuadOptions *, char *,
                   int64_t);
