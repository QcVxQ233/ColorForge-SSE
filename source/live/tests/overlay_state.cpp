#include "gpu_fixture.hpp"
#include "overlay_state.hpp"

#include <d3dcompiler.h>

using namespace cf;
using namespace cf::gpu_test;
namespace {
constexpr char program[] = R"HLSL(
struct Vertex { float4 position : SV_Position; };
struct Tess { float edges[3] : SV_TessFactor; float inner : SV_InsideTessFactor; };
Tess factors(InputPatch<Vertex,3> v) {
    Tess t;
    t.edges[0] = t.edges[1] = t.edges[2] = t.inner = 1;
    return t;
}
[domain("tri")] [partitioning("integer")] [outputtopology("triangle_cw")]
[outputcontrolpoints(3)] [patchconstantfunc("factors")]
Vertex hull(InputPatch<Vertex,3> v, uint i : SV_OutputControlPointID) { return v[i]; }
[domain("tri")]
Vertex domain(Tess t, float3 at : SV_DomainLocation, const OutputPatch<Vertex,3> v) { return v[0]; }
[maxvertexcount(1)]
void geom(point Vertex v[1], inout PointStream<Vertex> outputStream) { outputStream.Append(v[0]); }
RWTexture2D<float4> dst : register(u0);
[numthreads(1, 1, 1)] void compute(uint3 p : SV_DispatchThreadID) { dst[p.xy] = 1; }
)HLSL";

void shader(Fixture& f, const char* entry, const char* profile, auto method, auto& result) {
    ComPtr<ID3DBlob> code, errors;
    if (FAILED(D3DCompile(program, sizeof(program) - 1, nullptr, nullptr, nullptr,
            entry, profile, D3DCOMPILE_ENABLE_STRICTNESS, 0, code.GetAddressOf(), errors.GetAddressOf()))) {
        throw std::runtime_error(errors ? static_cast<const char*>(errors->GetBufferPointer()) : entry);
    }
    CHECK(SUCCEEDED((f.device.Get()->*method)(code->GetBufferPointer(), code->GetBufferSize(),
        nullptr, result.GetAddressOf())));
}

struct Surface {
    ComPtr<ID3D11RenderTargetView> target;
    ComPtr<ID3D11UnorderedAccessView> writer;
    ComPtr<ID3D11ShaderResourceView> view;
    explicit Surface(Fixture& f) {
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = desc.Height = 16;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
        desc.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_UNORDERED_ACCESS | D3D11_BIND_SHADER_RESOURCE;
        ComPtr<ID3D11Texture2D> tex;
        CHECK(SUCCEEDED(f.device->CreateTexture2D(&desc, nullptr, tex.GetAddressOf())));
        CHECK(SUCCEEDED(f.device->CreateRenderTargetView(tex.Get(), nullptr, target.GetAddressOf())));
        CHECK(SUCCEEDED(f.device->CreateUnorderedAccessView(tex.Get(), nullptr, writer.GetAddressOf())));
        CHECK(SUCCEEDED(f.device->CreateShaderResourceView(tex.Get(), nullptr, view.GetAddressOf())));
    }
};

void draw(Fixture& f, OverlayState::Cache& cache) {
    using D = ID3D11Device;
    ComPtr<ID3D11HullShader> hs;
    ComPtr<ID3D11DomainShader> ds;
    ComPtr<ID3D11GeometryShader> gs;
    ComPtr<ID3D11ComputeShader> cs;
    shader(f, "hull", "hs_5_0", &D::CreateHullShader, hs);
    shader(f, "domain", "ds_5_0", &D::CreateDomainShader, ds);
    shader(f, "geom", "gs_5_0", &D::CreateGeometryShader, gs);
    shader(f, "compute", "cs_5_0", &D::CreateComputeShader, cs);
    auto* ctx = f.ctx.Get();
    ctx->HSSetShader(hs.Get(), nullptr, 0);
    ctx->DSSetShader(ds.Get(), nullptr, 0);
    ctx->GSSetShader(gs.Get(), nullptr, 0);
    ctx->CSSetShader(cs.Get(), nullptr, 0);

    Surface saved(f), om(f), compute(f), buffer(f);
    ID3D11RenderTargetView* targets[]{nullptr, saved.target.Get()};
    ctx->OMSetRenderTargetsAndUnorderedAccessViews(2, targets, nullptr, 4, 1, om.writer.GetAddressOf(), nullptr);
    ctx->CSSetUnorderedAccessViews(3, 1, compute.writer.GetAddressOf(), nullptr);
    ctx->PSSetShaderResources(7, 1, buffer.view.GetAddressOf());
    ctx->CSSetShaderResources(2, 1, buffer.view.GetAddressOf());

    auto render = [&] {
        // Simulate the back-buffer bind and the stages cleared by imgui_impl_dx11.
        ID3D11UnorderedAccessView* empty = nullptr;
        ctx->OMSetRenderTargetsAndUnorderedAccessViews(1, buffer.target.GetAddressOf(), nullptr,
                                                      4, 1, &empty, nullptr);
        ctx->CSSetUnorderedAccessViews(3, 1, &empty, nullptr);
        ctx->GSSetShader(nullptr, nullptr, 0);
        ctx->HSSetShader(nullptr, nullptr, 0);
        ctx->DSSetShader(nullptr, nullptr, 0);
        ctx->CSSetShader(nullptr, nullptr, 0);
    };
    auto verify = [&] {
        ComPtr<ID3D11HullShader> h;
        ComPtr<ID3D11DomainShader> d;
        ComPtr<ID3D11GeometryShader> g;
        ComPtr<ID3D11ComputeShader> c;
        ctx->HSGetShader(h.GetAddressOf(), nullptr, nullptr);
        ctx->DSGetShader(d.GetAddressOf(), nullptr, nullptr);
        ctx->GSGetShader(g.GetAddressOf(), nullptr, nullptr);
        ctx->CSGetShader(c.GetAddressOf(), nullptr, nullptr);
        CHECK(h.Get() == hs.Get() && d.Get() == ds.Get() && g.Get() == gs.Get() && c.Get() == cs.Get());
        ComPtr<ID3D11UnorderedAccessView> a, b;
        ComPtr<ID3D11ShaderResourceView> p, q;
        ID3D11RenderTargetView* restored[2]{};
        ctx->OMGetRenderTargetsAndUnorderedAccessViews(2, restored, nullptr, 4, 1, a.GetAddressOf());
        ctx->CSGetUnorderedAccessViews(3, 1, b.GetAddressOf());
        ctx->PSGetShaderResources(7, 1, p.GetAddressOf());
        ctx->CSGetShaderResources(2, 1, q.GetAddressOf());
        CHECK(!restored[0] && restored[1] == saved.target.Get());
        restored[1]->Release();
        CHECK(a.Get() == om.writer.Get() && b.Get() == compute.writer.Get());
        CHECK(p.Get() == buffer.view.Get() && q.Get() == buffer.view.Get());
    };
    verify();
    for (int i = 0; i < 3; ++i) {
        {
            OverlayState guard(ctx, cache);
            render();
        }
        verify();
    }
    // Also cover the complementary backup used when context-state swapping is unavailable.
    {
        overlay_detail::ExtraBindings guard(ctx, 8);
        render();
    }
    verify();
    ctx->ClearState();
}
} // namespace

int main() try {
    OverlayState::Cache cache;
    Fixture first, second;
    draw(first, cache);
    draw(second, cache);
    std::cout << "PASS overlay shader stages, RTV, SRVs, OM/CS UAVs, repeat and device change\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
