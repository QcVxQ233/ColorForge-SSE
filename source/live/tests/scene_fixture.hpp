#pragma once

// The game is absent in CI. Exercise the same plugin entry points against a
// small SKSE 2.0.20-shaped fixture, using real D3D11 resources and COM refs.
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "scene.hpp"
#include "../scene/engine.hpp"

#include <cstdio>
#include <cstdlib>
#include <limits>

namespace {
using namespace cf;
using namespace cf::scene;
using namespace cf::scene::engine;
using Microsoft::WRL::ComPtr;
using View = ID3D11ShaderResourceView;

void check(bool ok, const char* test) {
    if (!ok) {
        std::fprintf(stderr, "FAIL: %s\n", test);
        std::exit(EXIT_FAILURE);
    }
}

using Table = std::array<uintptr_t, 128>;
Table playerTable{}, shaderTable{}, textureTable{}, geometryTable{}, nodeTable{}, materialTable{};
Type textureSetBase{"BSTextureSet", nullptr};
Type textureSetDerived{"BSShaderTextureSet", &textureSetBase};
Type other{"NiNode", nullptr};
bool badSet{};
Player player{playerTable.data(), {}, 1, {}, nullptr, 0.f, {}, nullptr};
Player* current = &player;
Biped biped{};
Biped* gear = &biped;
int shaders{}, textures{}, materials{}, names{};
bool failAlloc{}, shareMaterial{}, failSetup{}, failFinish{}, reuseShader{};
Texture* cachedTexture{};
uint32_t feature = 1;

template<class T> uintptr_t addr(T p) { return reinterpret_cast<uintptr_t>(p); }

void releaseMaterial(Material* mat) {
    if (!mat || --mat->refs) return;
    release(mat->diffuse);
    release(mat->normal);
    delete reinterpret_cast<EnvMaterial*>(mat);
    --materials;
}

void setMaterial(Shader* shader, Material* source, bool unique) {
    if (!source && !unique) {
        releaseMaterial(std::exchange(shader->material, nullptr));
        return;
    }
    check(unique, "requests unique material");
    check(source != shader->material, "detach shared material before copying");
    if (shareMaterial) {
        shader->material = source;
        ++source->refs;
        return;
    }
    auto* out = new EnvMaterial(*reinterpret_cast<EnvMaterial*>(source));
    ++materials;
    retain(out->base.diffuse);
    retain(out->base.normal);
    out->base.refs = 1;
    releaseMaterial(shader->material);
    shader->material = &out->base;
}

Shader* clone(Shader* src) {
    if (reuseShader) return src;
    auto* copy = new Shader(*src);
    copy->ni.refs = 0;
    ++copy->material->refs;
    ++shaders;
    return copy;
}

// The engine holds the name after the caller releases its BSFixedString.
struct FixtureTexture : Texture {
    std::string label;
};

Texture* newTexture(const char* const* name) {
    auto* out = new FixtureTexture{};
    out->ni.table = textureTable.data();
    out->label = *name;
    out->name = out->label.c_str();
    ++textures;
    return out;
}

uintptr_t resolve(uint64_t id, uint64_t) {
    switch (id) {
    case 517014: return addr(&current);
    case 527752: return addr(shaderTable.data());
    case 523939: return addr(textureTable.data());
    case 528103: return addr(&textureSetBase);
    case 68835: return addr(&clone);
    case 98897: return addr(&setMaterial);
    case 98893: return addr(+[](Shader* s, uint8_t bit, bool on) {
        check(bit == 0, "specular flag only");
        s->flags = (s->flags & ~uint64_t{1}) | unsigned(on);
    });
    case 69335: return addr(+[](const char* const* name) {
        return cachedTexture ? cachedTexture : newTexture(name);
    });
    case 11045: return addr(+[]() -> void* { return &player; });
    case 66859: return addr(+[](void* heap, std::size_t size, std::int32_t alignment, bool aligned) -> void* {
        check(heap == &player && size == sizeof(RendererData) && alignment == 0 && !aligned, "game allocation");
        return failAlloc ? nullptr : ::operator new(size);
    });
    case 67819: return addr(+[](const char** s, const char* v) {
        ++names;
        *s = v;
        return s;
    });
    case 67847: return addr(+[](const char** s) { --names; *s = nullptr; });
    default: return 0;
    }
}

void installFixture() {
    playerTable[0x7E] = addr(+[](Player* p, bool firstPerson) -> Biped* const* {
        check(p == &player && !firstPerson, "third-person player");
        return &gear;
    });
    shaderTable[1] = addr(+[](Ni* ni) {
        auto* s = reinterpret_cast<Shader*>(ni);
        releaseMaterial(s->material);
        delete s;
        --shaders;
    });
    shaderTable[2] = textureTable[2] = addr(+[](Ni* ni) -> const void* { return ni->table; });
    shaderTable[0x27] = addr(+[](Ni*, Geometry*) -> bool { return !failSetup; });
    shaderTable[0x28] = addr(+[](Ni*, Geometry*) -> bool { return !failFinish; });
    textureTable[1] = addr(+[](Ni* ni) {
        auto* t = reinterpret_cast<Texture*>(ni);
        if (auto* data = t->renderer) {
            data->view->Release();
            data->texture->Release();
            ::operator delete(data);
        }
        delete static_cast<FixtureTexture*>(t);
        --textures;
    });
    geometryTable[7] = addr(+[](Ni* n) { return reinterpret_cast<Geometry*>(n); });
    nodeTable[7] = addr(+[](Ni*) -> Geometry* { return nullptr; });
    nodeTable[3] = addr(+[](Ni* n) { return reinterpret_cast<Node*>(n); });
    materialTable[6] = addr(+[](Material*) { return feature; });
    materialTable[7] = addr(+[](Material*) -> uint32_t { return 2; });
}

ComPtr<View> makeView(ID3D11Device* device) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = 32;
    desc.Height = 16;
    desc.ArraySize = 1;
    desc.MipLevels = 3;
    desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    ComPtr<ID3D11Texture2D> tex;
    ComPtr<View> view;
    check(SUCCEEDED(device->CreateTexture2D(&desc, nullptr, tex.GetAddressOf())), "D3D11 texture");
    check(SUCCEEDED(device->CreateShaderResourceView(tex.Get(), nullptr, view.GetAddressOf())), "D3D11 view");
    return view;
}

Texture* original(const char* path, View* view) {
    auto* t = newTexture(&path);
    retain(t);
    ID3D11Resource* resource{};
    view->GetResource(&resource);
    view->AddRef();
    t->renderer = new RendererData{static_cast<ID3D11Texture2D*>(resource), nullptr, view,
        32, 16, 3, uint8_t(DXGI_FORMAT_R8G8B8A8_UNORM), 0, 1, 0x00130012};
    return t;
}

ULONG refs(IUnknown* obj) {
    obj->AddRef();
    return obj->Release();
}
}
