#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "gpu.hpp"
#include "overlay_state.hpp"

#include <d3dcompiler.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <numbers>
#include <optional>
#include <utility>

namespace cf::gpu {
namespace {
using Microsoft::WRL::ComPtr;
constexpr char shader[] =
#include "surface.hlsl.inc"
;

constexpr UINT present = 1, srgb = 2, twoChannel = 4, signedNormal = 8;
struct Size {
    UINT w{}, h{};
};
struct Map {
    Size size;
    UINT flags{};
};

// Match the 16-byte register boundaries in the HLSL Recipe buffer.
struct Recipe {
    float dye[4], surface[4], detail[4], transform[4], mip[4];
    UINT dimensions[4], flags[4], preset, replace, pad[2];
};
static_assert(sizeof(Recipe) == 128);

bool check(HRESULT hr, const char* operation, std::string& error) {
    if (SUCCEEDED(hr)) return true;
    char code[16];
    std::snprintf(code, sizeof(code), " (0x%08lX)", static_cast<unsigned long>(hr));
    error = std::string(operation) + code;
    return false;
}

UINT formatFlags(DXGI_FORMAT format, bool normal) {
    switch (format) {
    case DXGI_FORMAT_R8G8B8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8X8_UNORM_SRGB:
    case DXGI_FORMAT_BC1_UNORM_SRGB:
    case DXGI_FORMAT_BC2_UNORM_SRGB:
    case DXGI_FORMAT_BC3_UNORM_SRGB:
    case DXGI_FORMAT_BC7_UNORM_SRGB:
        return present | srgb;
    case DXGI_FORMAT_R8G8B8A8_UNORM:
    case DXGI_FORMAT_B8G8R8A8_UNORM:
    case DXGI_FORMAT_B8G8R8X8_UNORM:
    case DXGI_FORMAT_R16G16B16A16_UNORM:
    case DXGI_FORMAT_BC1_UNORM:
    case DXGI_FORMAT_BC2_UNORM:
    case DXGI_FORMAT_BC3_UNORM:
    case DXGI_FORMAT_BC7_UNORM:
        return present;
    case DXGI_FORMAT_R8G8_UNORM:
    case DXGI_FORMAT_R16G16_UNORM:
    case DXGI_FORMAT_BC5_UNORM:
        return normal ? present | twoChannel : 0;
    case DXGI_FORMAT_R8G8_SNORM:
    case DXGI_FORMAT_R16G16_SNORM:
    case DXGI_FORMAT_BC5_SNORM:
        return normal ? present | twoChannel | signedNormal : 0;
    default:
        return 0;
    }
}

bool describe(ID3D11ShaderResourceView* view, ID3D11Device* device, bool normal,
              Map& map, std::string& error) {
    ComPtr<ID3D11Device> owner;
    view->GetDevice(owner.GetAddressOf());
    D3D11_SHADER_RESOURCE_VIEW_DESC desc{};
    view->GetDesc(&desc);
    map.flags = formatFlags(desc.Format, normal);
    if (owner.Get() != device || !map.flags || desc.ViewDimension != D3D11_SRV_DIMENSION_TEXTURE2D) {
        error = normal ? "Unsupported normal texture" : "Unsupported diffuse texture";
        return false;
    }
    ComPtr<ID3D11Resource> resource;
    ComPtr<ID3D11Texture2D> texture;
    view->GetResource(resource.GetAddressOf());
    if (!check(resource.As(&texture), "Query Texture2D", error)) return false;
    D3D11_TEXTURE2D_DESC info{};
    texture->GetDesc(&info);
    const UINT top = desc.Texture2D.MostDetailedMip;
    if (top >= info.MipLevels || info.ArraySize != 1 || info.SampleDesc.Count != 1) {
        error = "Expected a single non-MSAA 2D texture";
        return false;
    }
    map.size = {std::max(1u, info.Width >> top), std::max(1u, info.Height >> top)};
    return true;
}

Size limited(Size size, UINT maxEdge) {
    while (std::max(size.w, size.h) > maxEdge) {
        size = {std::max(1u, size.w / 2), std::max(1u, size.h / 2)};
    }
    return size;
}

// Compare only the inputs read by each pass in surface.hlsl.inc. Output
// ownership stays with the caller's equipment slot, never with the Baker.
bool sameTransform(const Style& a, const Style& b) {
    return a.textureScale == b.textureScale && a.textureAngle == b.textureAngle;
}

bool sameLayer(const Style& a, const Style& b, std::string_view pathA, std::string_view pathB,
               std::uintptr_t viewA, std::uintptr_t viewB) {
    if (pathA.empty() || a.textureStrength == 0)
        return pathB.empty() || b.textureStrength == 0;
    return pathA == pathB && viewA == viewB && a.replace == b.replace && a.textureStrength == b.textureStrength &&
           sameTransform(a, b);
}

bool sameDye(const Style& a, const Style& b) {
    // The diffuse pass applies reflectance compensation only on metal.
    auto tint = [](const Style& s) {
        const float gain = std::max(.035f, s.specular * s.reflection);
        return s.metallic > 0 && gain != 1 ? std::pair{s.metallic, gain} : std::pair{0.f, 1.f};
    };
    return a.strength == b.strength && tint(a) == tint(b) &&
           (a.strength == 0 || (a.color == b.color && a.detail == b.detail));
}

bool sameRelief(const Style& a, const Style& b) {
    // Fold detail affects explicit roughness. Grain follows the UV transform
    // even when there is no imported normal map.
    return a.preset == b.preset && a.normalStrength == b.normalStrength && a.grain == b.grain &&
           a.roughness == b.roughness && a.metallic == b.metallic &&
           a.specular * a.reflection == b.specular * b.reflection &&
           (a.roughness < 0 || a.detail == b.detail) && (a.grain == 0 || sameTransform(a, b));
}

float lod(Size source, Size dest, float scale = 1, float c = 1, float s = 0) {
    // Compute shaders lack implicit derivatives. Account for rotated and non-square atlases.
    float dx = std::hypot(float(source.w) * c, float(source.h) * s) / float(dest.w);
    float dy = std::hypot(float(source.w) * s, float(source.h) * c) / float(dest.h);
    return std::log2(std::max(1.f, std::max(dx, dy) / scale));
}

Recipe constants(const Style& style, const Map (&maps)[4], Size d, Size n) {
    const float angle = style.textureAngle * (std::numbers::pi_v<float> / 180.f);
    const float c = std::cos(angle), s = std::sin(angle);
    const float period = std::max(1.f, std::min(float(std::min(n.w, n.h) / 3),
                                               std::round(126.f / style.textureScale)));
    return {
        {style.color[0], style.color[1], style.color[2], style.strength},
        {style.roughness, style.metallic, style.specular, style.reflection},
        {style.detail, style.grain, style.normalStrength, style.textureStrength},
        {c, s, 1 / style.textureScale, period * 2.f * std::numbers::pi_v<float>},
        {lod(maps[0].size, d), lod(maps[1].size, n),
         lod(maps[2].size, d, style.textureScale, c, s),
         lod(maps[3].size, n, style.textureScale, c, s)},
        {d.w, d.h, n.w, n.h},
        {maps[0].flags, maps[1].flags, maps[2].flags, maps[3].flags},
        static_cast<UINT>(style.preset), static_cast<UINT>(style.replace), {}
    };
}

bool makeMap(ID3D11Device* device, Size size, bool isSRGB, ID3D11ShaderResourceView** read,
             ID3D11UnorderedAccessView** write, std::string& error) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = size.w;
    desc.Height = size.h;
    desc.ArraySize = desc.SampleDesc.Count = 1;
    // Store encoded bytes in an UNORM UAV. The game samples via its original color space.
    desc.Format = isSRGB ? DXGI_FORMAT_R8G8B8A8_TYPELESS : DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_UNORDERED_ACCESS | D3D11_BIND_SHADER_RESOURCE;
    desc.MiscFlags = D3D11_RESOURCE_MISC_GENERATE_MIPS;
    ComPtr<ID3D11Texture2D> tex;
    if (!check(device->CreateTexture2D(&desc, nullptr, tex.GetAddressOf()), "Create material map", error))
        return false;
    D3D11_SHADER_RESOURCE_VIEW_DESC srv{};
    srv.Format = isSRGB ? DXGI_FORMAT_R8G8B8A8_UNORM_SRGB : DXGI_FORMAT_R8G8B8A8_UNORM;
    srv.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2D;
    srv.Texture2D.MipLevels = UINT(-1);
    D3D11_UNORDERED_ACCESS_VIEW_DESC uav{};
    uav.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    uav.ViewDimension = D3D11_UAV_DIMENSION_TEXTURE2D;
    return check(device->CreateShaderResourceView(tex.Get(), &srv, read), "Create material SRV", error) &&
           check(device->CreateUnorderedAccessView(tex.Get(), &uav, write), "Create material UAV", error);
}

bool compile(ID3D11Device* device, const char* entry, ID3D11ComputeShader** out, std::string& error) {
    ComPtr<ID3DBlob> code, messages;
    const auto flags = D3DCOMPILE_ENABLE_STRICTNESS | D3DCOMPILE_OPTIMIZATION_LEVEL3;
    HRESULT hr = D3DCompile(shader, sizeof(shader) - 1, "ColorForge.hlsl", nullptr, nullptr,
                            entry, "cs_5_0", flags, 0, code.GetAddressOf(), messages.GetAddressOf());
    if (!check(hr, entry, error)) {
        if (messages) error.append(" ").append(static_cast<const char*>(messages->GetBufferPointer()));
        return false;
    }
    return check(device->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr, out),
                 entry, error);
}
} // namespace

struct Baker::Impl {
    ComPtr<ID3D11Device> device;
    ComPtr<ID3D11DeviceContext> recorder;
    std::unique_ptr<OverlayState::Cache> immediateState;
    ComPtr<ID3D11ComputeShader> analyse, dye, relief;
    ComPtr<ID3D11SamplerState> sampler;
    ComPtr<ID3D11Buffer> parameters;
    ComPtr<ID3D11UnorderedAccessView> statsWrite;
    ComPtr<ID3D11ShaderResourceView> statsRead;

    bool initialize(ID3D11Device* d, ContextMode mode, std::string& error) {
        if (d->GetFeatureLevel() < D3D_FEATURE_LEVEL_11_0) {
            error = "Direct3D feature level 11.0 required";
            return false;
        }
        device = d;
        // D3D11 forbids deferred contexts on single-threaded devices. Also
        // tolerate drivers that cannot create one on an otherwise valid device.
        if (mode == ContextMode::Immediate || (d->GetCreationFlags() & D3D11_CREATE_DEVICE_SINGLETHREADED) ||
            FAILED(d->CreateDeferredContext(0, recorder.GetAddressOf()))) {
            recorder.Reset();
            immediateState = std::make_unique<OverlayState::Cache>();
        }
        if (!compile(d, "Analyse", analyse.GetAddressOf(), error) ||
            !compile(d, "Dye", dye.GetAddressOf(), error) ||
            !compile(d, "Relief", relief.GetAddressOf(), error))
            return false;

        D3D11_SAMPLER_DESC sam{};
        sam.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
        sam.AddressU = sam.AddressV = sam.AddressW = D3D11_TEXTURE_ADDRESS_WRAP;
        sam.MaxAnisotropy = 1;
        sam.ComparisonFunc = D3D11_COMPARISON_NEVER;
        sam.MaxLOD = D3D11_FLOAT32_MAX;
        D3D11_BUFFER_DESC cb{};
        cb.ByteWidth = sizeof(Recipe);
        cb.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        if (!check(d->CreateSamplerState(&sam, sampler.GetAddressOf()), "Create material sampler", error) ||
            !check(d->CreateBuffer(&cb, nullptr, parameters.GetAddressOf()), "Create recipe buffer", error))
            return false;

        D3D11_BUFFER_DESC buf{};
        buf.ByteWidth = buf.StructureByteStride = 16;
        buf.BindFlags = D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS;
        buf.MiscFlags = D3D11_RESOURCE_MISC_BUFFER_STRUCTURED;
        ComPtr<ID3D11Buffer> stats;
        D3D11_UNORDERED_ACCESS_VIEW_DESC uav{};
        uav.ViewDimension = D3D11_UAV_DIMENSION_BUFFER;
        uav.Buffer.NumElements = 1;
        D3D11_SHADER_RESOURCE_VIEW_DESC srv{};
        srv.ViewDimension = D3D11_SRV_DIMENSION_BUFFER;
        srv.Buffer.NumElements = 1;
        return check(d->CreateBuffer(&buf, nullptr, stats.GetAddressOf()), "Create stats buffer", error) &&
               check(d->CreateUnorderedAccessView(stats.Get(), &uav, statsWrite.GetAddressOf()),
                     "Create stats UAV", error) &&
               check(d->CreateShaderResourceView(stats.Get(), &srv, statsRead.GetAddressOf()),
                     "Create stats SRV", error);
    }

    bool run(ID3D11ShaderResourceView* const* inputs, const Recipe& recipe,
             ID3D11UnorderedAccessView* color, ID3D11UnorderedAccessView* normal,
             Output& result, std::string& error) {
        ComPtr<ID3D11DeviceContext> immediate;
        device->GetImmediateContext(immediate.GetAddressOf());
        auto* ctx = recorder.Get();
        std::optional<OverlayState> guard;
        if (!ctx) {
            ctx = immediate.Get();
            guard.emplace(ctx, *immediateState, OverlayState::Use::Compute);
        }
        ctx->UpdateSubresource(parameters.Get(), 0, nullptr, &recipe, 0, 0);
        ctx->CSSetConstantBuffers(0, 1, parameters.GetAddressOf());
        ctx->CSSetSamplers(0, 1, sampler.GetAddressOf());
        ctx->CSSetShaderResources(0, 4, inputs);
        ctx->CSSetShader(analyse.Get(), nullptr, 0);
        ctx->CSSetUnorderedAccessViews(0, 1, statsWrite.GetAddressOf(), nullptr);
        ctx->Dispatch(1, 1, 1);
        ID3D11UnorderedAccessView* empty = nullptr;
        ctx->CSSetUnorderedAccessViews(0, 1, &empty, nullptr);
        ctx->CSSetShaderResources(4, 1, statsRead.GetAddressOf());
        auto apply = [&](ID3D11ComputeShader* pass, ID3D11UnorderedAccessView* target,
                         ID3D11ShaderResourceView* view, const UINT* size) {
            if (!target) return;
            ctx->CSSetShader(pass, nullptr, 0);
            ctx->CSSetUnorderedAccessViews(1, 1, &target, nullptr);
            ctx->Dispatch((size[0] + 7) / 8, (size[1] + 7) / 8, 1);
            ctx->CSSetUnorderedAccessViews(1, 1, &empty, nullptr);
            if (size[0] > 1 || size[1] > 1) ctx->GenerateMips(view);
        };
        apply(dye.Get(), color, result.base.Get(), recipe.dimensions);
        apply(relief.Get(), normal, result.normal.Get(), recipe.dimensions + 2);

        if (recorder) {
            ComPtr<ID3D11CommandList> list;
            if (!check(ctx->FinishCommandList(FALSE, list.GetAddressOf()), "Record material edit", error))
                return false;
            immediate->ExecuteCommandList(list.Get(), TRUE);
        }
        guard.reset();
        return check(device->GetDeviceRemovedReason(), "Execute material edit", error);
    }
};

// A square RGBA8 output with mips needs up to 1.34, 5.34 or 21.34 MiB.
Baker::Baker(unsigned maxEdge, ContextMode contextMode)
    : edgeLimit(maxEdge == 512 || maxEdge == 1024 ? maxEdge : 2048), mode(contextMode) {}
Baker::~Baker() = default;

bool Baker::bake(const Input& input, const Style& style, Output& out, std::string& error,
                 const Style* previous) {
    error.clear();
    if (!valid(style)) {
        error = "Invalid material recipe";
        return false;
    }
    bool color = editsColor(style), normal = editsSurface(style);
    if (!color && !normal) {
        out = {};
        return true;
    }
    const bool replaceColor = !style.base.empty() && style.textureStrength > 0;
    const bool replaceNormal = !style.normal.empty() && style.textureStrength > 0;
    if (!input.base || (replaceColor && !input.replacementBase) ||
        (replaceNormal && !input.replacementNormal)) {
        error = "Required material texture unavailable";
        return false;
    }
    Output result;
    auto id = [](auto* view) { return reinterpret_cast<std::uintptr_t>(view); };
    result.sources = {id(input.base), id(input.normal), id(input.replacementBase),
                      id(input.replacementNormal), edgeLimit};
    const auto& now = result.sources;
    const auto& old = out.sources;
    if (previous && now.base == old.base && now.normal == old.normal && now.maxEdge == old.maxEdge) {
        if (color && out.base && sameDye(style, *previous) &&
            sameLayer(style, *previous, style.base, previous->base, now.replacementBase, old.replacementBase)) {
            result.base = out.base;
            color = false;
        }
        if (normal && out.normal && sameRelief(style, *previous) &&
            sameLayer(style, *previous, style.normal, previous->normal, now.replacementNormal, old.replacementNormal)) {
            result.normal = out.normal;
            normal = false;
        }
        if (!color && !normal) {
            out = std::move(result);
            return true;
        }
    }
    ComPtr<ID3D11Device> device;
    input.base->GetDevice(device.GetAddressOf());
    ID3D11ShaderResourceView* views[] = {input.base, normal ? input.normal : nullptr,
                                          color && replaceColor ? input.replacementBase : nullptr,
                                          normal && replaceNormal ? input.replacementNormal : nullptr};
    Map maps[4]{};
    for (UINT i = 0; i < 4; ++i) {
        if (views[i]) {
            if (!describe(views[i], device.Get(), i % 2 != 0, maps[i], error)) return false;
        } else {
            views[i] = input.base; // bind a valid fallback; zero flags disable this input
        }
    }
    if (!impl || impl->device.Get() != device.Get()) {
        auto next = std::make_unique<Impl>();
        if (!next->initialize(device.Get(), mode, error)) return false;
        impl = std::move(next);
    }

    const Size d = limited(maps[0].size, edgeLimit);
    const Size n = maps[1].flags ? limited(maps[1].size, edgeLimit) : d;
    ComPtr<ID3D11UnorderedAccessView> colorTarget, normalTarget;
    if (color && !makeMap(device.Get(), d, (maps[0].flags & srgb) != 0, result.base.GetAddressOf(),
                          colorTarget.GetAddressOf(), error))
        return false;
    if (normal && !makeMap(device.Get(), n, false, result.normal.GetAddressOf(),
                           normalTarget.GetAddressOf(), error))
        return false;
    if (!impl->run(views, constants(style, maps, d, n), colorTarget.Get(), normalTarget.Get(), result, error)) {
        impl.reset();
        return false;
    }
    out = std::move(result);
    return true;
}
} // namespace cf::gpu
