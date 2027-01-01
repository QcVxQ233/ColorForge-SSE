// Windows D3D11 WARP test. No game data, mod loader or physical GPU required.
#include "gpu_fixture.hpp"
#include "overlay_state.hpp"
#include <d3dcompiler.h>

using namespace cf;
using namespace cf::gpu_test;

namespace {
void dyeAndRecovery(Fixture& f) {
    // Golden values from studio.paint.recolor for a dark atlas with translucent
    // trim and a transparent white texel that should not affect the percentile.
    Image src = {{4,4,4,255}, {6,6,6,1}, {8,8,8,77}, {12,12,12,254},
                 {16,16,16,132}, {20,20,20,64}, {24,24,24,255}, {255,255,255,0}};
    Image expected = {{86,26,13,255}, {100,31,15,1}, {115,35,18,77}, {142,44,22,254},
                      {169,52,26,132}, {195,60,30,64}, {221,68,34,255}, {229,114,88,0}};
    auto source = f.texture(8, 1, src);
    Style s;
    auto neutral = f.bake({source.Get()}, s);
    CHECK(!neutral.base && !neutral.normal);
    s.strength = 1;
    s.color = {221/255.f, 68/255.f, 34/255.f};
    f.ctx->CSSetShaderResources(0, 1, source.GetAddressOf());
    f.ctx->PSSetShaderResources(3, 1, source.GetAddressOf());
    auto out = f.bake({source.Get()}, s);
    View cs, ps;
    f.ctx->CSGetShaderResources(0, 1, cs.GetAddressOf());
    f.ctx->PSGetShaderResources(3, 1, ps.GetAddressOf());
    CHECK(cs.Get() == source.Get() && ps.Get() == source.Get());
    CHECK(out.base && !out.normal && f.read(source) == src);
    auto dyed = f.read(out.base);
    CHECK(dyed.size() == src.size());
    for (std::size_t i = 0; i < src.size(); ++i) {
        CHECK(dyed[i][3] == src[i][3]);
        nearPixel(dyed[i], expected[i]);
    }
    // An invalid edit cannot destroy the last usable preview.
    auto before = out.base;
    std::string error;
    s.base = "missing.dds";
    CHECK(!f.baker.bake({source.Get()}, s, out, error));
    CHECK(!error.empty() && out.base.Get() == before.Get());
    s.textureScale = 0;
    CHECK(!f.baker.bake({source.Get()}, s, out, error));
    CHECK(!error.empty() && f.read(out.base) == dyed);
}

void immediateContext(Fixture& f) {
    auto* ctx = f.ctx.Get();
    auto* device = f.device.Get();
    auto white = f.texture(8, 8, Image(64, {255,255,255,77}));
    auto normal = f.texture(8, 8, Image(64, {156,128,250,174}));
    Style s;
    s.strength = 1;
    s.normalStrength = 0;
    s.color = {1,0,0};
    auto maps = f.bake({white.Get(), normal.Get()}, s);
    s.color = {0,1,0};
    auto pattern = f.bake({white.Get()}, s);
    s = {};
    s.base = "tile.dds";
    s.replace = true;
    s.normalStrength = 0;
    gpu::Input input{maps.base.Get(), maps.normal.Get(), pattern.base.Get()};
    auto reference = f.bake(input, s);

    // Bind all three inputs as outputs of the game's preceding pass.
    auto writer = [&](const View& view, auto method, auto& result) {
        ComPtr<ID3D11Resource> resource;
        view->GetResource(resource.GetAddressOf());
        CHECK(SUCCEEDED((device->*method)(resource.Get(), nullptr, result.GetAddressOf())));
    };
    ComPtr<ID3D11RenderTargetView> rt;
    ComPtr<ID3D11UnorderedAccessView> cs, om;
    writer(maps.base, &ID3D11Device::CreateRenderTargetView, rt);
    writer(maps.normal, &ID3D11Device::CreateUnorderedAccessView, cs);
    writer(pattern.base, &ID3D11Device::CreateUnorderedAccessView, om);
    ctx->OMSetRenderTargetsAndUnorderedAccessViews(1, rt.GetAddressOf(), nullptr, 4, 1, om.GetAddressOf(), nullptr);
    ctx->CSSetUnorderedAccessViews(0, 1, cs.GetAddressOf(), nullptr);
    ctx->CSSetShaderResources(0, 1, white.GetAddressOf());
    ctx->CSSetShaderResources(4, 1, normal.GetAddressOf());

    constexpr char program[] = "RWTexture2D<float4> dst; [numthreads(1,1,1)] void main(){dst[uint2(0,0)]=1;}";
    ComPtr<ID3DBlob> code;
    ComPtr<ID3D11ComputeShader> shader;
    CHECK(SUCCEEDED(D3DCompile(program, sizeof(program)-1, nullptr, nullptr, nullptr, "main", "cs_5_0",
                              0, 0, code.GetAddressOf(), nullptr)));
    CHECK(SUCCEEDED(device->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr,
                                                shader.GetAddressOf())));
    ctx->CSSetShader(shader.Get(), nullptr, 0);
    D3D11_BUFFER_DESC cb{};
    cb.ByteWidth = 16;
    cb.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
    ComPtr<ID3D11Buffer> constants;
    CHECK(SUCCEEDED(device->CreateBuffer(&cb, nullptr, constants.GetAddressOf())));
    ctx->CSSetConstantBuffers(0, 1, constants.GetAddressOf());
    D3D11_SAMPLER_DESC sam{};
    sam.AddressU = sam.AddressV = sam.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sam.MaxAnisotropy = 1;
    sam.ComparisonFunc = D3D11_COMPARISON_NEVER;
    ComPtr<ID3D11SamplerState> sampler;
    CHECK(SUCCEEDED(device->CreateSamplerState(&sam, sampler.GetAddressOf())));
    ctx->CSSetSamplers(0, 1, sampler.GetAddressOf());

    auto verify = [&] {
        ComPtr<ID3D11RenderTargetView> target;
        ComPtr<ID3D11UnorderedAccessView> a, b;
        ComPtr<ID3D11ComputeShader> compute;
        ComPtr<ID3D11Buffer> buffer;
        ComPtr<ID3D11SamplerState> state;
        View t0, t4;
        ctx->OMGetRenderTargetsAndUnorderedAccessViews(1, target.GetAddressOf(), nullptr, 4, 1, a.GetAddressOf());
        ctx->CSGetUnorderedAccessViews(0, 1, b.GetAddressOf());
        ctx->CSGetShader(compute.GetAddressOf(), nullptr, nullptr);
        ctx->CSGetConstantBuffers(0, 1, buffer.GetAddressOf());
        ctx->CSGetSamplers(0, 1, state.GetAddressOf());
        ctx->CSGetShaderResources(0, 1, t0.GetAddressOf());
        ctx->CSGetShaderResources(4, 1, t4.GetAddressOf());
        CHECK(target.Get() == rt.Get() && a.Get() == om.Get() && b.Get() == cs.Get());
        CHECK(compute.Get() == shader.Get() && buffer.Get() == constants.Get() && state.Get() == sampler.Get());
        CHECK(t0.Get() == white.Get() && t4.Get() == normal.Get());
    };
    verify();
    // Some Wine versions discard SINGLETHREADED. Force the production
    // immediate path as well to exercise it on every test host.
    gpu::Baker immediate(2048, gpu::ContextMode::Immediate);
    for (int i = 0; i < 2; ++i) {
        gpu::Output out;
        std::string error;
        CHECK(immediate.bake(input, s, out, error) && error.empty());
        verify();
        CHECK(f.read(out.base) == f.read(reference.base));
        CHECK(f.read(out.normal) == f.read(reference.normal));
        nearPixel(f.read(out.base, 3)[0], {0,255,0,77}, 1);
        nearPixel(f.read(out.normal, 3)[0], {128,128,255,174}, 1);
    }
    // Force the 11.0 manual backup even on 11.1 hosts.
    {
        overlay_detail::ExtraBindings guard(ctx, 8, OverlayState::Use::Compute);
        ID3D11ShaderResourceView* views[]{input.base, input.normal, input.replacementBase};
        ctx->CSSetShaderResources(0, 3, views);
        for (UINT i = 0; i < 3; ++i) {
            View v;
            ctx->CSGetShaderResources(i, 1, v.GetAddressOf());
            CHECK(v.Get() == views[i]);
        }
        ID3D11Buffer* emptyBuffer{};
        ID3D11SamplerState* emptySampler{};
        ctx->CSSetConstantBuffers(0, 1, &emptyBuffer);
        ctx->CSSetSamplers(0, 1, &emptySampler);
        ctx->CSSetShader(nullptr, nullptr, 0);
    }
    verify();
    ctx->ClearState();
}

void encodedAndMips(Fixture& f) {
    auto source = f.texture(16, 8, Image(128, {64,128,192,79}), DXGI_FORMAT_R8G8B8A8_UNORM_SRGB);
    Style s;
    s.color = {1,0,0};
    s.strength = .5f;
    s.detail = 0;
    auto out = f.bake({source.Get()}, s);
    D3D11_SHADER_RESOURCE_VIEW_DESC desc{};
    out.base->GetDesc(&desc);
    CHECK(desc.Format == DXGI_FORMAT_R8G8B8A8_UNORM_SRGB && desc.Texture2D.MipLevels == 5);
    for (UINT mip = 0; mip < 5; ++mip) {
        for (auto pixel : f.read(out.base, mip)) {
            nearPixel(pixel, {160,64,96,79});
            CHECK(pixel[3] == 79);
        }
    }
}

void outputLimits(Fixture& f) {
    auto diffuse = f.texture(4096, 8, Image(4096*8, {0,0,0,170}));
    auto normal = f.texture(16, 2048, Image(16*2048, {148,128,253,156}));
    gpu::Input input{diffuse.Get(), normal.Get()};
    Style s;
    s.color = {1,0,0};
    s.strength = 1;
    s.detail = s.normalStrength = 0;
    auto checkSize = [&](const View& view, UINT w, UINT h, Pixel expected) {
        CHECK(view);
        ComPtr<ID3D11Resource> resource;
        view->GetResource(resource.GetAddressOf());
        ComPtr<ID3D11Texture2D> texture;
        CHECK(SUCCEEDED(resource.As(&texture)));
        D3D11_TEXTURE2D_DESC desc{};
        texture->GetDesc(&desc);
        CHECK(desc.Width == w && desc.Height == h);
        nearPixel(f.read(view, desc.MipLevels - 1).front(), expected, 1);
    };
    auto out = f.bake(input, s);
    checkSize(out.base, 2048, 4, {255,0,0,170});
    checkSize(out.normal, 16, 2048, {128,128,255,156});
    std::string error;
    for (unsigned requested : {512u, 1024u, 2048u, 0u, 1536u, 4096u}) {
        gpu::Baker baker(requested);
        // A previous bake of the same style must obey the new limit too.
        CHECK(baker.bake(input, s, out, error, &s) && error.empty());
        const UINT edge = requested == 512 || requested == 1024 ? requested : 2048;
        checkSize(out.base, edge, edge/512, {255,0,0,170});
        checkSize(out.normal, edge/128, edge, {128,128,255,156});
        if (requested == 512) {
            auto small = f.texture(17, 11, Image(17*11, {0,0,0,33}));
            gpu::Output other;
            CHECK(baker.bake({small.Get(), normal.Get()}, s, other, error));
            checkSize(other.base, 17, 11, {255,0,0,33});
            checkSize(other.normal, 4, 512, {128,128,255,156});
            CHECK(baker.bake({diffuse.Get()}, s, other, error));
            checkSize(other.normal, 512, 1, {128,128,255,115});
        }
    }
}

void fabric(Fixture& f) {
    auto white = f.texture(4, 4, Image(16, {255,255,255,97}));
    auto tile = f.texture(2, 2, {{255,0,0,255}, {0,255,0,255}, {0,0,255,255}, {0,0,0,0}});
    auto normal = f.texture(13, 7, Image(91, {128,128,255,170}));
    auto weave = f.texture(1, 1, {{204,128,230,255}});
    Style s;
    s.base = "weave.png";
    s.normal = "weave_n.dds";
    s.textureScale = .5f;
    s.textureAngle = 90;
    auto out = f.bake({white.Get(), normal.Get(), tile.Get(), weave.Get()}, s);
    Image expected = {{0,255,0,97}, {255,255,255,97}, {255,0,0,97}, {0,0,255,97}};
    auto color = f.read(out.base);
    CHECK(color.size() == 16);
    for (int y = 0; y < 4; ++y)
        for (int x = 0; x < 4; ++x)
            nearPixel(color[y*4 + x], expected[(y%2)*2 + x%2], 1);
    auto relief = f.read(out.normal);
    CHECK(relief.size() == 91);
    for (auto p : relief) nearPixel(p, {128,204,230,170});
    // Dye normalizes the *replaced* texture. Reusing the white source cut would give dark red.
    auto dark = f.texture(1, 1, {{12,12,12,255}});
    s.normal.clear();
    s.strength = 1;
    s.color = {1,0,0};
    auto dyed = f.bake({white.Get(), nullptr, dark.Get()}, s);
    nearPixel(f.read(dyed.base)[0], {255,0,0,97});
    CHECK(!dyed.normal);
}

void directReplacement(Fixture& f) {
    auto source = f.texture(2, 2, {{0,0,0,111}, {200,200,200,53}, {0,0,0,255}, {200,200,200,0}});
    auto pattern = f.texture(2, 2, {{120,128,72,0}, {180,100,60,255}, {80,40,120,128}, {230,145,90,255}});
    auto folded = f.texture(2, 2, Image(4, {204,128,230,151}));
    auto detail = f.texture(1, 1, {{204,128,230,9}});
    gpu::Input input{source.Get(), folded.Get(), pattern.Get(), detail.Get()};
    Style s;
    s.replace = true;
    auto neutral = f.bake(input, s);
    CHECK(!neutral.base && !neutral.normal);
    s.base = "pattern.png";
    s.normal = "detail.dds";
    s.textureAngle = 90;
    auto replaced = f.bake(input, s);
    Image expected = {{80,40,120,111}, {120,128,72,53}, {230,145,90,255}, {180,100,60,0}};
    auto rgb = f.read(replaced.base);
    CHECK(rgb.size() == expected.size());
    for (std::size_t i = 0; i < rgb.size(); ++i) {
        nearPixel(rgb[i], expected[i], 1); // no shading or alpha from the replacement
        CHECK(rgb[i][3] == expected[i][3]);
    }
    for (auto n : f.read(replaced.normal)) nearPixel(n, {127,204,230,151}, 1);
    s.textureStrength = .5f;
    auto half = f.bake(input, s);
    nearPixel(f.read(half.base)[0], {40,20,60,111}, 1);
    nearPixel(f.read(half.base)[1], {160,164,136,53}, 1);
    for (auto n : f.read(half.normal)) nearPixel(n, {169,170,240,151}, 1);
    s.textureStrength = 0;
    auto disabled = f.bake(input, s);
    CHECK(!disabled.base && !disabled.normal);
    // Dye, gloss and normal strength still run after the replacement.
    s.textureStrength = 1;
    s.color = {0,1,0};
    s.strength = 1;
    s.detail = s.normalStrength = 0;
    s.roughness = .5f;
    auto finished = f.bake(input, s);
    nearPixel(f.read(finished.base)[0], {0,255,0,111}, 0);
    nearPixel(f.read(finished.normal)[0], {128,128,255,69}, 1);
}

void materials(Fixture& f) {
    auto base = f.texture(16, 16, Image(256, {90,90,90,255}));
    // studio.paint.edit_bundle(pbr=False), flat normal with default alpha 115.
    constexpr int expected[] = {0,5,15,190,72,63,255,174,210,235,195,126,168,2,79,255};
    for (int index = 1; index < 16; ++index) {
        Style s;
        applyPreset(s, index);
        auto out = f.bake({base.Get()}, s);
        auto map = f.read(out.normal);
        CHECK(map.size() == 256);
        for (auto p : map) CHECK(std::abs(int(p[3]) - expected[index]) <= 2);
        if (index == 1) CHECK(map.front() != map[1]);
        if (index == 8) {
            auto gold = f.read(out.base)[0];
            CHECK(gold[0] > gold[1] && gold[1] > gold[2] && gold[3] == 255);
        }
    }
    Style s;
    s.reflection = 0;
    auto noShine = f.bake({base.Get()}, s);
    CHECK(!noShine.base && f.read(noShine.normal, 4)[0][3] == 0);
    auto bent = f.texture(1, 1, {{204,128,230,111}});
    s = {};
    s.normalStrength = 0;
    nearPixel(f.read(f.bake({base.Get(), bent.Get()}, s).normal)[0], {128,128,255,111});
}

void incremental(Fixture& f) {
    auto source = f.texture(8, 8, Image(64, {90,120,170,117}));
    Image data(64, {149,108,248,170});
    data[0][3] = 24; // visible variation when adjusting roughness detail
    auto normal = f.texture(8, 8, data);
    auto cloth = f.texture(2, 2, {{10,20,30,255}, {135,90,10,92}, {91,255,15,80}, {255,0,1,0}});
    auto weave = f.texture(1, 1, {{204,128,230,255}});
    gpu::Input input{source.Get(), normal.Get(), cloth.Get(), weave.Get()};
    Style s;
    applyPreset(s, 1);
    s.strength = .8f;
    auto out = f.bake(input, s);
    auto prior = s;
    std::string error;

    // Check allocation identity, compare against a complete independent bake,
    // and confirm that the previous preview is still safe for the renderer.
    auto update = [&](bool reuseBase, bool reuseNormal, bool refresh = false) {
        auto old = out;
        auto read = [&](const View& view) { return view ? f.read(view) : Image{}; };
        auto beforeBase = read(old.base), beforeNormal = read(old.normal);
        CHECK(f.baker.bake(input, s, out, error, refresh ? nullptr : &prior));
        CHECK(error.empty());
        CHECK((old.base.Get() == out.base.Get()) == reuseBase);
        CHECK((old.normal.Get() == out.normal.Get()) == reuseNormal);
        CHECK(read(old.base) == beforeBase && read(old.normal) == beforeNormal);
        auto reference = f.bake(input, s);
        CHECK(read(out.base) == read(reference.base));
        CHECK(read(out.normal) == read(reference.normal));
        prior = s;
    };

    s.color = {.4f, .5f, .6f}; update(false, true);
    s.strength = .25f; update(false, true);
    s.roughness = .6f; update(true, false);
    s.detail = .5f; update(false, false);
    s.specular = .8f; update(true, false); // linen has no metal
    s.metallic = .5f; update(false, false);
    s.reflection = 1.25f; update(false, false); // gain back to one
    s.metallic = .2f; update(true, false);
    s.normalStrength = .5f; update(true, false);
    s.roughness = -1; update(true, false);
    s.detail = .2f; update(false, true);
    s.textureScale = .35f; update(true, false); // procedural weave
    s.replace = true; update(true, true); // no imports
    s.base = "cloth.png"; update(false, true);
    s.replace = false; update(false, true); // diffuse import only
    s.textureAngle = 42; update(false, false);
    s.textureStrength = .8f; update(false, true);
    s.normal = "cloth_n.dds"; update(true, false);
    s.replace = true; update(false, false);
    s.textureScale = 2; update(false, false);
    s.base.clear(); update(false, true);
    s.replace = false; update(true, false); // normal import only
    s.base = "silk.png"; update(false, true);
    s.normal = "silk_n.png"; update(true, false);
    input.replacementBase = source.Get(); update(false, true); // reloaded under the same name
    input.replacementNormal = normal.Get(); update(true, false);
    update(false, false, true); // explicit refresh

    auto saved = out;
    input.replacementBase = nullptr;
    CHECK(!f.baker.bake(input, s, out, error, &prior) && !error.empty());
    CHECK(out.base.Get() == saved.base.Get() && out.normal.Get() == saved.normal.Get());
    s.textureStrength = 0; update(false, false);
    s.replace = true; update(true, true);
    s.base.clear(); s.normal.clear(); update(true, true);
    s.grain = 0; update(true, false);
    s.textureAngle = 0; update(true, true);
    // A different part interleaved on the same Baker cannot become a cache source.
    auto second = f.bake({cloth.Get(), weave.Get()}, s);
    CHECK(second.base.Get() != out.base.Get() && second.normal.Get() != out.normal.Get());
    s.color[0] = 1; update(false, true);
    input = {cloth.Get(), weave.Get()}; update(false, false);
    out.normal.Reset(); update(true, false); // a dropped resource must be rebuilt
    s.strength = 0; update(false, true);
    CHECK(!out.base && out.normal);
    s.strength = 1; update(false, true);
    applyPreset(s, 0); update(true, false);
    CHECK(out.base && !out.normal);
    s = {}; update(false, true);
    CHECK(!out.base && !out.normal);
}
} // namespace

int main() try {
    Fixture f;
    dyeAndRecovery(f);
    encodedAndMips(f);
    outputLimits(f);
    fabric(f);
    directReplacement(f);
    materials(f);
    incremental(f);
    Fixture single(D3D11_CREATE_DEVICE_SINGLETHREADED);
    dyeAndRecovery(single);
    immediateContext(single);
    std::cout << "PASS D3D11 dye, alpha, sRGB mips, output limits, UV/normal transfer and replacement, 15 materials, incremental maps, immediate context, bindings and recovery\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
