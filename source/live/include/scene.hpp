#pragma once
#include "gpu.hpp"
#include <vector>

namespace cf {
using Resolve = std::uintptr_t (*)(std::uint64_t se, std::uint64_t ae);
namespace scene {
struct Target {
    Part part;
    std::uintptr_t instance{};  // opaque token, unique while present
    ID3D11ShaderResourceView *base{}, *normal{}; // original, borrowed until next scan
};
class Scene {
public:
    Scene();
    ~Scene();
    bool initialize(Resolve resolve, std::uint32_t packedRuntime, std::string& error);
    std::vector<Target> scan(); // snapshot current player gear; prune detached instances
    bool apply(std::uintptr_t instance, const Style&, const gpu::Output&, std::string& error);
    void restore(std::uintptr_t instance);
    void clear(); // release all bindings and references
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
}
