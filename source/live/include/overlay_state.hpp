#pragma once
#include <d3d11_1.h>
#include <wrl/client.h>
#include <array>
#include <optional>

namespace cf {
namespace overlay_detail {
using Microsoft::WRL::ComPtr;

// Get* returns a reference for every occupied slot (even repeated bindings).
template<class T, UINT N>
struct Slots {
    T* items[N]{};
    ~Slots() { for (auto* p : items) if (p) p->Release(); }
};

template<class T>
struct Stage {
    ComPtr<T> shader;
    Slots<ID3D11ClassInstance, 256> instances;
    UINT count{256};
};

enum class Use { Overlay, Compute };

// D3D11.0 fallback. ImGui 1.91.9b restores IA/RS, blend/depth state and
// VS/GS/PS. Both ImGui and the immediate material pass change CS bindings
// and may implicitly unbind conflicting SRVs or outputs.
class ExtraBindings {
    using DC = ID3D11DeviceContext;
    static constexpr UINT resources = D3D11_COMMONSHADER_INPUT_RESOURCE_SLOT_COUNT;
    static constexpr UINT targets = D3D11_SIMULTANEOUS_RENDER_TARGET_COUNT;
    static constexpr auto get = std::array{&DC::VSGetShaderResources, &DC::GSGetShaderResources,
        &DC::PSGetShaderResources, &DC::HSGetShaderResources, &DC::DSGetShaderResources, &DC::CSGetShaderResources};
    static constexpr auto set = std::array{&DC::VSSetShaderResources, &DC::GSSetShaderResources,
        &DC::PSSetShaderResources, &DC::HSSetShaderResources, &DC::DSSetShaderResources, &DC::CSSetShaderResources};

    DC* ctx;
    UINT slots;
    Use use;
    ID3D11DeviceContext1* extended;
    ComPtr<ID3D11Buffer> constants;
    ComPtr<ID3D11SamplerState> sampler;
    UINT firstConstant{}, constantCount{};
    Stage<ID3D11GeometryShader> gs;
    Stage<ID3D11HullShader> hs;
    Stage<ID3D11DomainShader> ds;
    Stage<ID3D11ComputeShader> cs;
    Slots<ID3D11RenderTargetView, targets> rt;
    ComPtr<ID3D11DepthStencilView> depth;
    Slots<ID3D11UnorderedAccessView, D3D11_1_UAV_SLOT_COUNT> omUAV, csUAV;
    Slots<ID3D11ShaderResourceView, resources> views[6];

    void save(auto& stage, auto method) {
        (ctx->*method)(stage.shader.GetAddressOf(), stage.instances.items, &stage.count);
    }
    void restore(auto& stage, auto method) {
        (ctx->*method)(stage.shader.Get(), stage.instances.items, stage.count);
    }

public:
    ExtraBindings(DC* context, UINT uavCount, Use pass = Use::Overlay, ID3D11DeviceContext1* ext = nullptr)
        : ctx(context), slots(uavCount), use(pass), extended(ext) {
        save(gs, &DC::GSGetShader);
        save(hs, &DC::HSGetShader);
        save(ds, &DC::DSGetShader);
        save(cs, &DC::CSGetShader);
        ctx->OMGetRenderTargets(targets, rt.items, depth.GetAddressOf());
        if (slots) {
            ctx->OMGetRenderTargetsAndUnorderedAccessViews(0, nullptr, nullptr, 0, slots, omUAV.items);
            ctx->CSGetUnorderedAccessViews(0, slots, csUAV.items);
        }
        for (std::size_t i = 0; i < get.size(); ++i)
            (ctx->*get[i])(0, resources, views[i].items);
        if (use == Use::Compute) {
            if (extended) extended->CSGetConstantBuffers1(0, 1, constants.GetAddressOf(), &firstConstant, &constantCount);
            else ctx->CSGetConstantBuffers(0, 1, constants.GetAddressOf());
            ctx->CSGetSamplers(0, 1, sampler.GetAddressOf());
            // A material input may still be bound as a game output. D3D11
            // would silently replace a conflicting input SRV with null.
            ID3D11UnorderedAccessView* empty[D3D11_1_UAV_SLOT_COUNT]{};
            ctx->OMSetRenderTargetsAndUnorderedAccessViews(0, nullptr, nullptr, 0, slots, empty, nullptr);
            ctx->CSSetUnorderedAccessViews(0, slots, empty, nullptr);
        } else {
            // The backend does not release the class-instance refs it reads for GS.
            ctx->GSSetShader(nullptr, nullptr, 0);
        }
    }
    ExtraBindings(const ExtraBindings&) = delete;
    ExtraBindings& operator=(const ExtraBindings&) = delete;
    ~ExtraBindings() {
        if (use == Use::Compute) {
            ID3D11ShaderResourceView* empty[5]{};
            ctx->CSSetShaderResources(0, 5, empty);
            if (extended && constantCount)
                extended->CSSetConstantBuffers1(0, 1, constants.GetAddressOf(), &firstConstant, &constantCount);
            else ctx->CSSetConstantBuffers(0, 1, constants.GetAddressOf());
            ctx->CSSetSamplers(0, 1, sampler.GetAddressOf());
        }
        UINT count = targets;
        while (count && !rt.items[count - 1]) --count;
        if (slots > count) {
            ctx->OMSetRenderTargetsAndUnorderedAccessViews(count, rt.items, depth.Get(),
                count, slots - count, omUAV.items + count, nullptr);
        } else {
            ctx->OMSetRenderTargets(count, rt.items, depth.Get());
        }
        if (slots) ctx->CSSetUnorderedAccessViews(0, slots, csUAV.items, nullptr);
        for (std::size_t i = 0; i < set.size(); ++i)
            (ctx->*set[i])(0, resources, views[i].items);
        restore(gs, &DC::GSSetShader);
        restore(hs, &DC::HSSetShader);
        restore(ds, &DC::DSSetShader);
        restore(cs, &DC::CSSetShader);
    }
};
} // namespace overlay_detail

// One cache per renderer, one guard per immediate-context pass. Reuse the blank
// D3D11.1 state until the renderer changes. No global device references.
class OverlayState {
    template<class T> using Ptr = Microsoft::WRL::ComPtr<T>;
public:
    using Use = overlay_detail::Use;
    class Cache {
        friend class OverlayState;
        Ptr<ID3D11DeviceContext> owner;
        Ptr<ID3D11DeviceContext1> extended;
        Ptr<ID3DDeviceContextState> blank;
        std::optional<overlay_detail::ExtraBindings> backup;
        UINT slots{};

        void prepare(ID3D11DeviceContext* context) {
            if (context == owner.Get()) return;
            blank.Reset();
            extended.Reset();
            owner = context;
            Ptr<ID3D11Device> device;
            context->GetDevice(device.GetAddressOf());
            const auto level = device->GetFeatureLevel();
            slots = level >= D3D_FEATURE_LEVEL_11_1 ? D3D11_1_UAV_SLOT_COUNT :
                    level >= D3D_FEATURE_LEVEL_11_0 ? D3D11_PS_CS_UAV_REGISTER_COUNT : 0;
            Ptr<ID3D11Device1> d;
            if (FAILED(device.As(&d)) || FAILED(owner.As(&extended))) return;
            const UINT flags = device->GetCreationFlags() & D3D11_CREATE_DEVICE_SINGLETHREADED ?
                D3D11_1_CREATE_DEVICE_CONTEXT_STATE_SINGLETHREADED : 0;
            if (FAILED(d->CreateDeviceContextState(flags, &level, 1, D3D11_SDK_VERSION,
                    __uuidof(ID3D11Device), nullptr, blank.GetAddressOf()))) blank.Reset();
        }
    };

    OverlayState(ID3D11DeviceContext* context, Cache& state, Use pass = Use::Overlay) : cache(state) {
        cache.prepare(context);
        context->GetPredication(predicate.GetAddressOf(), &predicateValue);
        if (predicate) context->SetPredication(nullptr, FALSE);
        if (cache.blank) {
            cache.extended->SwapDeviceContextState(cache.blank.Get(), saved.GetAddressOf());
            if (saved) return;
            cache.blank.Reset();
        }
        cache.backup.emplace(context, cache.slots, pass, cache.extended.Get());
    }
    OverlayState(const OverlayState&) = delete;
    OverlayState& operator=(const OverlayState&) = delete;

    ~OverlayState() {
        if (saved) {
            // Never retain a swap-chain buffer in the cache across ResizeBuffers.
            cache.extended->ClearState();
            cache.extended->SwapDeviceContextState(saved.Get(), nullptr);
        } else {
            cache.backup.reset();
        }
        if (predicate) cache.owner->SetPredication(predicate.Get(), predicateValue);
    }

private:
    Cache& cache;
    Ptr<ID3DDeviceContextState> saved;
    Ptr<ID3D11Predicate> predicate;
    BOOL predicateValue{};
};
} // namespace cf
