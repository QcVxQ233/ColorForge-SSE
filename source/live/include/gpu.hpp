#pragma once
#include "style.hpp"
#include <d3d11.h>
#include <wrl/client.h>
#include <memory>

namespace cf::gpu {
struct Input {
    ID3D11ShaderResourceView *base{}, *normal{}, *replacementBase{}, *replacementNormal{};
};
struct Output {
    Microsoft::WRL::ComPtr<ID3D11ShaderResourceView> base, normal;
    // Compare SRV identities without pinning replacement textures in the LRU.
    struct Sources {
        std::uintptr_t base{}, normal{}, replacementBase{}, replacementNormal{};
        unsigned maxEdge{};
    } sources{};
};
enum class ContextMode { Auto, Immediate };
class Baker {
public:
    // Only generated maps are capped. Unsupported limits fall back to 2048.
    explicit Baker(unsigned maxEdge = 2048, ContextMode mode = ContextMode::Auto);
    ~Baker();
    // Invoked on render thread. On failure keep previous textures, set error.
    // Only pass previous for the same part and its last successful Output.
    // Invalidate it when refreshing files, replacing the part or changing inputs in place.
    bool bake(const Input&, const Style&, Output&, std::string& error, const Style* previous = nullptr);
private:
    struct Impl;
    const unsigned edgeLimit;
    const ContextMode mode;
    std::unique_ptr<Impl> impl;
};
}
