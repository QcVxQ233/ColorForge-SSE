#pragma once

// Minimal Skyrim Special Edition 1.5.97 x64 ABI. Only the fields used here
// are declared. Offsets and slots are cross-checked against CommonLibSSE-NG
// and SKSE 2.0.20. Do not enable another runtime by changing the version check.
#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <utility>

struct ID3D11Texture2D;
struct ID3D11ShaderResourceView;

namespace cf::scene::engine {
using std::byte;
using std::uint8_t;
using std::uint16_t;
using std::uint32_t;
using std::uint64_t;
using std::uintptr_t;
using VTable = const uintptr_t*;

struct Type {
    const char* name;
    const Type* base;
};

struct Ni {
    VTable table;
    uint32_t refs;
    uint32_t pad;
};

struct RendererData {
    ID3D11Texture2D* texture;
    void* uav;
    ID3D11ShaderResourceView* view;
    uint16_t width, height;
    uint8_t levels, format;
    uint16_t reserved;
    uint32_t refs, flags;
};
struct Texture {
    Ni ni;
    byte formatPrefs[0x10];
    const char* name;
    byte rest[0x20];
    RendererData* renderer;
};

struct Material {
    VTable table;
    uint32_t refs;
    byte uvAndHash[0x2C];
    std::array<float, 3> specularColor;
    uint32_t pad;
    Texture* diffuse;
    std::int32_t renderTarget;
    uint32_t pad2;
    Texture* normal;
    byte misc[0x18];
    Ni* textureSet;
    float alpha, refraction, power, scale;
    byte lighting[0x10];
};
struct EnvMaterial {
    Material base;
    Texture* environment;
    Texture* mask;
    float envScale;
};

struct Shader {
    Ni ni;
    byte objectNet[0x20];
    float alpha;
    std::int32_t lastRenderPass;
    uint64_t flags;
    byte passes[0x38];
    Material* material;
};

struct Geometry {
    Ni ni;
    const char* name;
    byte transformAndProperties[0x110];
    Shader* shader;
};
struct Node {
    Ni ni;
    byte transformAndName[0x100];
    VTable childrenTable;
    Ni** children;
    uint16_t capacity, freeIndex, size, growth;
};

struct Form {
    byte header[0x14];
    uint32_t id;
    uint16_t flags;
    uint8_t type;
};
struct Armor {
    Form form;
    byte components[0x1C];
    const char* fullName;
};
struct Slot {
    Armor* item;
    Form* addon;
    void* model;
    void* skinSet;
    Ni* partClone;
    byte state[0x50];
};
struct Biped {
    uint64_t header;
    Ni* root;
    Slot armor[32]; // slots 30..61 only, excludes weapons and buffered parts
};
// A player's equipped models also include the NPC/race skin (WNAM).
// These are normal ARMO records and may use arbitrary mesh and texture names.
struct Race {
    Form form;
    byte components[0x58 - sizeof(Form)];
    Armor* skin;
};
struct Npc {
    Form form;
    byte components[0x108 - sizeof(Form)];
    Armor* skin;
    byte otherComponents[0x48];
    Race* race;
};
struct Player {
    VTable table;
    byte reference[0x20];
    uint32_t handleRefCount;
    byte interfaces[0x14];
    Form* baseObject;
    float pitch;
    byte actor[0x1A4];
    Race* race;
};

static_assert(sizeof(void*) == 8 && sizeof(Ni) == 0x10);
static_assert(sizeof(RendererData) == 0x28 && offsetof(RendererData, view) == 0x10);
static_assert(offsetof(Texture, name) == 0x20 && offsetof(Texture, renderer) == 0x48);
static_assert(sizeof(Material) == 0xA0 && offsetof(Material, diffuse) == 0x48);
static_assert(offsetof(Material, normal) == 0x58 && offsetof(Material, textureSet) == 0x78);
static_assert(offsetof(Material, power) == 0x88 && offsetof(EnvMaterial, envScale) == 0xB0);
static_assert(offsetof(Shader, flags) == 0x38 && offsetof(Shader, material) == 0x78);
static_assert(offsetof(Geometry, shader) == 0x128 && offsetof(Node, children) == 0x118);
static_assert(offsetof(Form, type) == 0x1A && offsetof(Armor, fullName) == 0x38);
static_assert(offsetof(Biped, armor) == 0x10 && sizeof(Slot) == 0x78);
static_assert(offsetof(Slot, partClone) == 0x20);
static_assert(offsetof(Player, handleRefCount) == 0x28);
static_assert(offsetof(Player, baseObject) == 0x40 && offsetof(Player, pitch) == 0x48);
static_assert(offsetof(Player, race) == 0x1F0);
static_assert(offsetof(Npc, skin) == 0x108 && offsetof(Npc, race) == 0x158);
static_assert(offsetof(Race, skin) == 0x58);

template<class R, class T, class... Args>
R invoke(T* self, unsigned index, Args... args) {
    return reinterpret_cast<R(*)(T*, Args...)>(self->table[index])(self, args...);
}

// NiPointer semantics. Never free game-owned objects through the DLL heap.
// A new object from the engine's factories starts with zero references.
template<class T> void retain(T* p) {
    if (p) ++std::atomic_ref(p->ni.refs);
}
template<class T> void release(T* p) {
    if (p && --std::atomic_ref(p->ni.refs) == 0)
        invoke<void>(&p->ni, 1); // NiRefObject::DeleteThis
}
template<class T> void assign(T*& destination, T* source) {
    if (destination == source) return;
    retain(source);
    release(std::exchange(destination, source));
}
template<class T> struct Drop {
    void operator()(T* p) const { release(p); }
};
template<class T> using Ref = std::unique_ptr<T, Drop<T>>;
template<class T> Ref<T> hold(T* p) {
    retain(p);
    return Ref<T>(p);
}

struct Engine {
    Player** player;
    const void* lightingType;
    const void* textureType;
    const Type* textureSetType;
    Shader* (*clone)(Shader*);
    void (*setMaterial)(Shader*, Material*, bool);
    void (*setFlag)(Shader*, uint8_t, bool);
    Texture* (*createTexture)(const char* const*);
    void* (*heap)();
    void* (*allocate)(void*, std::size_t, std::int32_t, bool);
    const char** (*stringInit)(const char**, const char*);
    void (*stringRelease)(const char**);
};
}
