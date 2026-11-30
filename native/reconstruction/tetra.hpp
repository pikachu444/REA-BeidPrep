#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

#ifndef CAELAB_EXPORT
#ifdef _WIN32
#define CAELAB_EXPORT __declspec(dllexport)
#else
#define CAELAB_EXPORT __attribute__((visibility("default")))
#endif
#endif

namespace caelab::reconstruction {
using TetraPoint = std::array<double, 3>;
using TetraCell = std::array<std::uint32_t, 4>;
using TetraFace = std::array<std::uint32_t, 3>;

enum class TetraStatus : int {
  success = 0,
  invalid_input = 1,
  degenerate = 2,
  boundary_recovery_failed = 3,
  quality_rejected = 4,
  limit_reached = 5,
  internal_error = 6
};
struct TetraOptions {
  std::uint32_t seed = 1;
  std::uint32_t recovery_passes = 6;
  std::uint32_t quality_passes = 8;
  // Index representation reserves four vertices for the enclosing tetrahedron.
  std::uint32_t max_points = UINT32_MAX - 4;
  double refine_h = 0.0;
  double refine_ratio = 1.3;
  double quality_target = 1.0 / 3.0;
  double minimum_quality = 0.2;
  bool quality_gate = true;
  bool allow_star_recovery = true;
};
struct TetraResult {
  TetraStatus status = TetraStatus::success;
  std::string message;
  std::vector<TetraPoint> points;
  std::vector<TetraCell> tetrahedra;
  std::vector<std::uint64_t> body_masks;
  std::size_t exact_orientation = 0, exact_insphere = 0;
  std::size_t recovered_flips = 0, missing_faces = 0, added_points = 0;
  std::size_t refinement_rounds = 0, unresolved_long_edges = 0;
  bool star_recovery = false;
  double minimum_quality = 0.0;
};

// Sign conventions: orient(a,b,c,d) = sign(det(a-d,b-d,c-d)).
// For a negatively oriented tetrahedron, an inside point has negative insphere.
int tetra_orient3d(const TetraPoint &, const TetraPoint &, const TetraPoint &,
                   const TetraPoint &, bool exact = false);
int tetra_insphere(const TetraPoint &, const TetraPoint &, const TetraPoint &,
                   const TetraPoint &, const TetraPoint &, bool exact = false);
double tetra_quality(const TetraPoint &, const TetraPoint &, const TetraPoint &,
                     const TetraPoint &, bool angle_penalty = false,
                     double reference_degrees = 45.0);
TetraResult tetra_delaunay(const std::vector<TetraPoint> &,
                           const TetraOptions & = {});
TetraResult tetra_recover(const std::vector<TetraPoint> &,
                          const std::vector<TetraFace> &,
                          const std::vector<std::uint64_t> &masks = {},
                          const TetraOptions & = {});
} // namespace caelab::reconstruction

extern "C" {
struct CaelabTetraOptions {
  std::uint32_t seed, recovery_passes, quality_passes, max_points;
  double refine_h, refine_ratio, quality_target, minimum_quality;
  int quality_gate, allow_star_recovery;
};
CAELAB_EXPORT int caelab_tetra_orient3d(const double *xyz12, int exact);
CAELAB_EXPORT int caelab_tetra_insphere(const double *xyz15, int exact);
CAELAB_EXPORT double caelab_tetra_quality(const double *xyz12,
                                          int angle_penalty,
                                          double reference_degrees);
CAELAB_EXPORT int
caelab_tetra_quality_mesh(const double *xyz, std::uint64_t point_count,
                          const std::uint32_t *cells, std::uint64_t cell_count,
                          int angle_penalty, double reference_degrees,
                          double *output);
CAELAB_EXPORT void *caelab_tetra_build(const double *xyz, std::uint64_t count,
                                       const std::uint32_t *triangles,
                                       std::uint64_t triangle_count,
                                       const std::uint64_t *masks,
                                       const CaelabTetraOptions *options);
CAELAB_EXPORT int caelab_tetra_status(const void *handle);
CAELAB_EXPORT const char *caelab_tetra_message(const void *handle);
CAELAB_EXPORT const char *caelab_tetra_diagnostics(const void *handle);
CAELAB_EXPORT std::uint64_t caelab_tetra_point_count(const void *handle);
CAELAB_EXPORT std::uint64_t caelab_tetra_cell_count(const void *handle);
CAELAB_EXPORT int caelab_tetra_copy_points(const void *handle, double *output,
                                           std::uint64_t capacity);
CAELAB_EXPORT int caelab_tetra_copy_cells(const void *handle,
                                          std::uint32_t *output,
                                          std::uint64_t capacity);
CAELAB_EXPORT int caelab_tetra_copy_masks(const void *handle,
                                          std::uint64_t *output,
                                          std::uint64_t capacity);
CAELAB_EXPORT void caelab_tetra_free(void *handle);
}
