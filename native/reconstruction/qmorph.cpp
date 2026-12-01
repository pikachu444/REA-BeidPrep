// Independent advancing-front triangle-to-quad reconstruction with edge
// recovery.
#include "qmorph.hpp"
#include <map>
#include <queue>
#include <set>
#include <tuple>
namespace caelab::reconstruction {
namespace {
using Edge = std::array<int32_t, 2>;
Edge key(int a, int b) { return {std::min(a, b), std::max(a, b)}; }
struct Topology {
  QuadMesh &mesh;
  std::vector<Tri> triangles;
  std::vector<bool> live;
  std::map<Edge, std::vector<int>> edges;
  std::vector<std::vector<int>> incidence;
  explicit Topology(QuadMesh &m) : mesh(m), incidence(m.xyz.size()) {
    for (auto t : m.triangles)
      add(t);
  }
  int add(Tri t) {
    int id = int(triangles.size());
    // Preserve insertion order for deterministic local tie decisions.
    triangles.push_back(t);
    live.push_back(true);
    for (int j = 0; j < 3; ++j) {
      edges[key(t[j], t[(j + 1) % 3])].push_back(id);
      incidence[t[j]].push_back(id);
    }
    return id;
  }
  void remove(int id) {
    if (!live[id])
      return;
    auto t = triangles[id];
    for (int j = 0; j < 3; ++j) {
      auto e = key(t[j], t[(j + 1) % 3]);
      auto erase_swap = [](auto &items, int id) {
        auto pos = std::find(items.begin(), items.end(), id);
        if (pos != items.end()) {
          *pos = items.back();
          items.pop_back();
        }
      };
      erase_swap(edges[e], id);
      if (edges[e].empty())
        edges.erase(e);
      erase_swap(incidence[t[j]], id);
    }
    live[id] = false;
  }
  bool exists(int a, int b) const { return edges.count(key(a, b)); }
  std::vector<int> neighbors(int v) const {
    std::vector<int> result;
    for (int id : incidence[v])
      for (int u : triangles[id])
        if (u != v && std::find(result.begin(), result.end(), u) == result.end())
          result.push_back(u);
    return result;
  }
  std::pair<int, int> directed(Edge e) const {
    auto t = triangles[*edges.at(e).begin()];
    for (int j = 0; j < 3; ++j)
      if (key(t[j], t[(j + 1) % 3]) == e)
        return {t[j], t[(j + 1) % 3]};
    throw std::logic_error("Missing front edge");
  }
  int split_edge(int a, int b, double fraction) {
    auto it = edges.find(key(a, b));
    if (it == edges.end() || it->second.size() != 2 ||
        mesh.locked_edges.count(key(a, b)) ||
        (mesh.fixed[a] && mesh.fixed[b]) || fraction <= 0 || fraction >= 1)
      return -1;
    std::vector<int> old(it->second.begin(), it->second.end());
    int vertex = int(mesh.xyz.size());
    Vec3 position = mesh.xyz[a] * (1 - fraction) + mesh.xyz[b] * fraction;
    Vec3 normal = unit(mesh.normals[a] + mesh.normals[b]);
    if (mesh.project && !mesh.project(position, normal, mesh.xyz[a]))
      return -1;
    mesh.xyz.push_back(position);
    mesh.normals.push_back(normal);
    mesh.fixed.push_back(0);
    if (!mesh.node_sizes.empty())
      mesh.node_sizes.push_back(mesh.node_sizes[a] * (1 - fraction) +
                                mesh.node_sizes[b] * fraction);
    incidence.emplace_back();
    std::vector<Tri> replacement;
    for (int id : old) {
      auto t = triangles[id];
      for (int j = 0; j < 3; ++j)
        if (key(t[j], t[(j + 1) % 3]) == key(a, b)) {
          replacement.push_back({t[j], vertex, t[(j + 2) % 3]});
          replacement.push_back({vertex, t[(j + 1) % 3], t[(j + 2) % 3]});
          break;
        }
    }
    for (auto t : replacement)
      if (!triangle_oriented(mesh, t)) {
        mesh.xyz.pop_back();
        mesh.normals.pop_back();
        mesh.fixed.pop_back();
        incidence.pop_back();
        if (!mesh.node_sizes.empty())
          mesh.node_sizes.pop_back();
        return -1;
      }
    for (int id : old)
      remove(id);
    for (auto t : replacement)
      add(t);
    return vertex;
  }
  int split_ray(int center, Vec3 direction) {
    Vec3 n = mesh.normals[center];
    direction = tangent(direction, n);
    if (norm(direction) < 1e-30)
      return -1;
    std::vector<int> around(incidence[center].begin(), incidence[center].end());
    for (int id : around) {
      auto t = triangles[id];
      int a = -1, b = -1;
      for (int v : t)
        if (v != center) {
          if (a < 0)
            a = v;
          else
            b = v;
        }
      Vec3 offset = mesh.xyz[a] - mesh.xyz[center],
           side = mesh.xyz[b] - mesh.xyz[a];
      double determinant = dot(cross(direction, side), n);
      if (std::abs(determinant) < 1e-30)
        continue;
      double distance = dot(cross(offset, side), n) / determinant;
      double fraction = dot(cross(offset, direction), n) / determinant;
      if (distance > 0 && fraction > .15 && fraction < .85) {
        int v = split_edge(a, b, fraction);
        if (v >= 0)
          return v;
      }
    }
    return -1;
  }
  bool crossing(int a, int b, int c, int d, Vec3 n) const {
    if (a == c || a == d || b == c || b == d)
      return false;
    auto p = mesh.xyz[a], q = mesh.xyz[b], r = mesh.xyz[c], s = mesh.xyz[d];
    double x = dot(cross(q - p, r - p), n), y = dot(cross(q - p, s - p), n),
           u = dot(cross(s - r, p - r), n), v = dot(cross(s - r, q - r), n);
    return ((x > 0 && y < 0) || (x < 0 && y > 0)) &&
           ((u > 0 && v < 0) || (u < 0 && v > 0));
  }
  bool recover(int a, int b, Vec3 normal,
               std::vector<std::pair<Tri, Tri>> &history) {
    if (exists(a, b))
      return true;
    std::set<Edge> seen;
    size_t limit = triangles.size() * 2 + 20;
    for (size_t iter = 0; iter < limit; ++iter) {
      if (exists(a, b))
        return true;
      bool flipped = false;
      for (auto it = edges.begin(); it != edges.end(); ++it) {
        auto e = it->first;
        if (it->second.size() != 2 || mesh.locked_edges.count(e) ||
            seen.count(e) || !crossing(a, b, e[0], e[1], normal))
          continue;
        auto ii = it->second.begin();
        int i = *ii++, j = *ii;
        Tri first = triangles[i], second = triangles[j];
        int c = -1, d = -1;
        for (int v : first)
          if (v != e[0] && v != e[1])
            c = v;
        for (int v : second)
          if (v != e[0] && v != e[1])
            d = v;
        if (c == d || exists(c, d))
          continue;
        // Only convex local diagonal exchanges preserve the tessellated region.
        if (!crossing(e[0], e[1], c, d, normal))
          continue;
        Tri left{c, d, e[1]}, right{d, c, e[0]};
        if (!triangle_oriented(mesh, left) || !triangle_oriented(mesh, right)) {
          left = {c, d, e[0]};
          right = {d, c, e[1]};
        }
        if (!triangle_oriented(mesh, left) || !triangle_oriented(mesh, right))
          continue;
        history.push_back({first, second});
        remove(i);
        remove(j);
        add(left);
        add(right);
        seen.insert(e);
        flipped = true;
        break;
      }
      if (!flipped)
        return false;
    }
    return exists(a, b);
  }
  bool cavity(const Quad &q, std::vector<int> &region) const {
    std::set<Edge> boundary;
    for (int i = 0; i < 4; ++i)
      boundary.insert(key(q[i], q[(i + 1) % 4]));
    auto start = edges.find(key(q[0], q[1]));
    if (start == edges.end() || start->second.size() != 1)
      return false;
    std::set<int> visited;
    std::queue<int> pending;
    pending.push(*start->second.begin());
    while (!pending.empty()) {
      int id = pending.front();
      pending.pop();
      if (!visited.insert(id).second)
        continue;
      auto t = triangles[id];
      for (int v : t) {
        if (std::find(q.begin(), q.end(), v) == q.end() && mesh.fixed[v])
          return false;
      }
      for (int j = 0; j < 3; ++j) {
        auto e = key(t[j], t[(j + 1) % 3]);
        if (boundary.count(e))
          continue;
        auto it = edges.find(e);
        if (it == edges.end() || it->second.size() != 2)
          return false;
        for (int other : it->second)
          if (other != id)
            pending.push(other);
      }
    }
    // Exact cavity-boundary inventory prevents deleting a disconnected/exterior
    // part.
    std::map<Edge, int> counts;
    for (int id : visited) {
      auto t = triangles[id];
      for (int j = 0; j < 3; ++j)
        ++counts[key(t[j], t[(j + 1) % 3])];
    }
    std::set<Edge> actual;
    for (auto &[e, n] : counts)
      if (n == 1)
        actual.insert(e);
    if (actual != boundary)
      return false;
    for (auto &e : mesh.locked_edges)
      if (counts.count(e) && !boundary.count(e))
        return false;
    region.assign(visited.begin(), visited.end());
    return true;
  }
  void restore(const std::vector<Tri> &before) {
    triangles.clear();
    live.clear();
    edges.clear();
    for (auto &s : incidence)
      s.clear();
    for (auto t : before)
      add(t);
  }
  std::vector<Tri> snapshot() const {
    std::vector<Tri> result;
    for (size_t i = 0; i < triangles.size(); ++i)
      if (live[i])
        result.push_back(triangles[i]);
    return result;
  }
};
double sector_angle(const QuadMesh &m, int center, int from, int to) {
  const auto normal = m.normals[center];
  auto u=tangent(m.xyz[from]-m.xyz[center],normal);
  auto v=tangent(m.xyz[to]-m.xyz[center],normal);
  double angle=std::atan2(dot(cross(u,v),normal),dot(u,v));
  return angle<=0 ? angle+2*pi : angle;
}
} // namespace
void advancing_quads(QuadMesh &m, const QuadOptions &o) {
  Topology topo(m);
  using Work = std::tuple<int, int, int, int>;
  std::priority_queue<Work,std::vector<Work>,std::greater<Work>> queue;
  std::map<Edge,int> levels,retries;
  auto boundary_side = [&](int a,int b,bool left) {
    int center=left?a:b, other=left?b:a, best=-1;
    double angle=INFINITY;
    for(int u:topo.neighbors(center)) {
      if(u==other) continue;
      auto edge=key(center,u);auto it=topo.edges.find(edge);
      if(it==topo.edges.end()||it->second.size()!=1)continue;
      auto dir=topo.directed(edge);
      if(left ? dir.second!=center : dir.first!=center)continue;
      double candidate=left?sector_angle(m,center,other,u):sector_angle(m,center,u,other);
      if(candidate<angle){angle=candidate;best=u;}
    }
    return best;
  };
  auto enqueue = [&](Edge edge,int level) {
    auto it=topo.edges.find(edge);
    if(it==topo.edges.end()||it->second.size()!=1)return;
    auto [a,b]=topo.directed(edge);
    int l=boundary_side(a,b,true),r=boundary_side(a,b,false),priority=0;
    if(l>=0&&sector_angle(m,a,b,l)<3*pi/4)priority+=2;
    if(r>=0&&sector_angle(m,b,r,a)<3*pi/4)priority+=1;
    levels[edge]=level;queue.emplace(level,-priority,a,b);
  };
  auto bisector = [&](int center,int from,int to) {
    double angle=sector_angle(m,center,from,to),half=angle/2;
    int best=-1;double error=INFINITY;
    for(int u:topo.neighbors(center)) {
      if(u==from||u==to)continue;
      double a=sector_angle(m,center,from,u),err=std::abs(a-half);
      if(a>0&&a<angle&&err<error){best=u;error=err;}
    }
    if(best>=0&&error<=pi/6)return best;
    // Recover a near-bisector edge before inserting a new vertex.
    for(int attempt=0;attempt<3;++attempt){
      int a=-1,b=-1,first=-1;
      for(int id:topo.incidence[center]){
        auto t=topo.triangles[id];int k=int(std::find(t.begin(),t.end(),center)-t.begin());
        int u=t[(k+1)%3],v=t[(k+2)%3];
        double au=sector_angle(m,center,from,u),av=sector_angle(m,center,from,v);
        double lo=std::min(au,av),hi=std::max(au,av);
        if(lo<=half&&half<=hi&&hi-lo<pi&&hi<=angle+1e-9){a=u;b=v;first=id;break;}
      }
      if(a<0)break;
      auto edge=key(a,b);auto pos=topo.edges.find(edge);
      if(pos==topo.edges.end()||pos->second.size()!=2||m.locked_edges.count(edge))break;
      int second=pos->second[0]==first?pos->second[1]:pos->second[0],other=-1;
      for(int v:topo.triangles[second])if(v!=a&&v!=b)other=v;
      if(other<0||other==center||topo.exists(center,other))break;
      Tri left{center,other,b},right{other,center,a};
      if(!triangle_oriented(m,left)||!triangle_oriented(m,right))break;
      topo.remove(first);topo.remove(second);topo.add(left);topo.add(right);
      if(std::abs(sector_angle(m,center,from,other)-half)<=pi/6)return other;
    }
    auto along=unit(tangent(m.xyz[from]-m.xyz[center],m.normals[center]));
    auto direction=along*std::cos(half)+cross(m.normals[center],along)*std::sin(half);
    return topo.split_ray(center,direction);
  };
  for(auto &[e,ids]:topo.edges)if(ids.size()==1)enqueue(e,0);
  size_t limit=20*(m.triangles.size()+10),steps=0;
  while(!queue.empty()&&steps++<limit){
    auto [level,priority,a,b]=queue.top();queue.pop();auto edge=key(a,b);
    auto it=topo.edges.find(edge);
    if(it==topo.edges.end()||it->second.size()!=1||levels[edge]!=level||topo.directed(edge)!=std::pair(a,b))continue;
    int left=boundary_side(a,b,true),right=boundary_side(a,b,false);
    if(left<0||right<0||left==right)continue;
    // CAD projection changes the feasibility of a front operation. Side-edge
    // splits and bisector recovery must be transactional: a rejected quad
    // must not leave new vertices/skinny triangles behind for the next retry.
    const auto before = m.project ? topo.snapshot() : std::vector<Tri>{};
    const size_t before_nodes = m.xyz.size();
    double base=norm(m.xyz[b]-m.xyz[a]);
    auto choose=[&](int center,int from,int to,int boundary){
      if(sector_angle(m,center,from,to)<3*pi/4)return boundary;
      int side=bisector(center,from,to);
      if(side>=0){double length=norm(m.xyz[side]-m.xyz[center]);
        if(length>1.5*base){int added=topo.split_edge(center,side,base/length);if(added>=0)side=added;}}
      return side;
    };
    int c=choose(a,b,left,left),d=choose(b,right,a,right);
    bool success=false;
    if(c>=0&&d>=0&&a!=d&&b!=c&&c!=d){
      Quad q{a,b,d,c};auto metrics=quad_metrics(m,q);
      if(metrics.valid&&metrics.min_angle>=o.min_angle&&metrics.max_angle<=o.max_angle){
        auto saved=topo.exists(c,d)?std::vector<Tri>{}:topo.snapshot();
        auto n=unit(m.normals[a]+m.normals[b]+m.normals[c]+m.normals[d]);
        std::vector<std::pair<Tri,Tri>> history;std::vector<int> region;
        if(topo.recover(c,d,n,history)&&topo.cavity(q,region)){
          for (int id : region) topo.remove(id);
          m.quads.push_back(q);
          levels.erase(edge);
          success = true;
          for(int j=1;j<4;++j)enqueue(key(q[j],q[(j+1)%4]),level+1);
          for(int vertex:q)for(int neighbor:topo.neighbors(vertex)){
            auto nearby=key(vertex,neighbor);auto pos=levels.find(nearby);
            if(pos!=levels.end())enqueue(nearby,pos->second);
          }
        }else if(!history.empty())topo.restore(saved);
      }
    }
    if (!success && m.project) {
      m.xyz.resize(before_nodes);
      m.normals.resize(before_nodes);
      m.fixed.resize(before_nodes);
      if (!m.node_sizes.empty()) m.node_sizes.resize(before_nodes);
      topo.incidence.resize(before_nodes);
      topo.restore(before);
    }
    if(!success&&retries[edge]++==0)enqueue(edge,level+1);
  }
  m.triangles=topo.snapshot();
}
} // namespace caelab::reconstruction
