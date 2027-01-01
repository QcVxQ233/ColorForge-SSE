#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "scene.hpp"

#include "engine.hpp"
#include "rules.hpp"

#include <limits>
#include <map>
#include <set>
#include <unordered_set>

namespace cf::scene {
namespace {
using namespace engine;
using Microsoft::WRL::ComPtr;
using View = ID3D11ShaderResourceView;
constexpr std::string_view previewPrefix = "ColorForgeLive#";

View* resource(Texture* t) {
    return t && t->renderer ? t->renderer->view : nullptr;
}

std::string_view text(const char* s) {
    if (!s) return {};
    std::size_t n = 0;
    while (n <= 1024 && s[n]) ++n;
    return {s, n};
}

bool previewTexture(const Texture* texture) {
    return texture && text(texture->name).starts_with(previewPrefix);
}

bool exact(Ni* object, const void* type) {
    return object && invoke<const void*>(object, 2) == type; // NiObject::GetRTTI
}

bool textureSet(const Engine& api, Ni* object) {
    // An invalid NIF can link a different NiObject here. Confirm the base
    // type before calling BSTextureSet::GetTexturePath (virtual slot 0x25).
    auto* type = invoke<const Type*>(object, 2);
    for (unsigned depth = 0; type && depth < 8; ++depth, type = type->base)
        if (type == api.textureSetType) return true;
    return false;
}

// Follow only current third-person ARMO/ARMA clones. The biped's other arrays
// also contain weapons and parts waiting to be retired, not editable models.
template<class F> void visit(const Engine& api, F&& callback) {
    auto* player = api.player ? *api.player : nullptr;
    if (!player) return;
    auto* handle = invoke<Biped* const*>(player, 0x7E, false); // GetBiped1(false)
    auto* biped = handle ? *handle : nullptr;
    if (!biped || !biped->root) return;

    // Protect both races while transformations and model rebuilds are in
    // progress. A custom skin can use a conventional armor lighting shader.
    const auto* base = player->baseObject;
    const auto* npc = base && base->type == 0x2B ? reinterpret_cast<const Npc*>(base) : nullptr;
    const auto raceSkin = [](const Race* race) {
        return race && race->form.type == 0x0E ? race->skin : nullptr;
    };
    const auto* npcSkin = npc ? npc->skin : nullptr;
    const auto* defaultSkin = raceSkin(npc ? npc->race : nullptr);
    const auto* currentSkin = raceSkin(player->race);

    std::unordered_set<Ni*> visited{biped->root};
    for (unsigned index = 0; index < std::size(biped->armor); ++index) {
        const auto& slot = biped->armor[index];
        if (!slot.item || !slot.addon || !slot.partClone ||
            slot.item == npcSkin || slot.item == defaultSkin || slot.item == currentSkin ||
            slot.item->form.type != 0x1A || slot.addon->type != 0x66 ||
            !slot.item->form.id || !slot.addon->id) continue;
        // Include the slot and the actual child indices, including holes.
        // An unavailable sibling must not renumber a saved material.
        std::string location = "@";
        location += std::to_string(index + 30);
        const auto walk = [&](auto&& self, Ni* obj, int depth) -> void {
            if (!obj || depth > 64 || visited.size() >= 4096 || !visited.insert(obj).second) return;
            if (auto* geo = invoke<Geometry*>(obj, 7)) {
                callback(slot, geo, std::string_view(location));
            } else if (auto* node = invoke<Node*>(obj, 3)) {
                // NiTObjectArray can contain holes. Its size is not the end index.
                if (!node->children || node->capacity > 4096) return;
                const auto length = location.size();
                for (unsigned i = 0; i < node->capacity; ++i) {
                    if (!node->children[i]) continue;
                    location += '/';
                    location += std::to_string(i);
                    self(self, node->children[i], depth + 1);
                    location.resize(length);
                }
            }
        };
        walk(walk, slot.partClone, 0);
    }
}

bool describe(const Engine& api, const Slot& slot, Geometry* geo, Shader* shader,
              std::string_view location, Part& part) {
    if (!shader || !exact(&shader->ni, api.lightingType)) return false;
    auto* m = shader->material;
    if (!m || invoke<uint32_t>(m, 7) != 2 || !rules::supported(invoke<uint32_t>(m, 6), shader->flags) ||
        m->renderTarget != -1 || !m->diffuse || !exact(&m->diffuse->ni, api.textureType) ||
        !resource(m->diffuse)) return false;
    if (m->normal && (!exact(&m->normal->ni, api.textureType) || !resource(m->normal))) return false;

    const auto name = text(geo->name);
    if (!rules::validText(name) || rules::protectedShape(name)) return false;
    // An overridden texture can have a transient name (RaceMenu etc.). Use
    // the material's authored diffuse path for the persistent per-save key.
    if (m->textureSet && !textureSet(api, m->textureSet)) return false;
    auto path = m->textureSet ? text(invoke<const char*>(m->textureSet, 0x25, 0u)) : std::string_view{};
    const auto loaded = text(m->diffuse->name);
    if (path.empty()) path = loaded;
    if (!rules::validText(path) || !rules::validText(loaded)) return false;
    auto normalized = rules::textureKey(path);
    if (rules::protectedTexture(normalized) ||
        (!loaded.empty() && loaded != path && rules::protectedTexture(rules::textureKey(loaded))))
        return false;
    part.key = {slot.item->form.id, slot.addon->id, std::string(name), std::move(normalized)};
    part.key.shape += location;
    if (!rules::validText(part.key.shape)) return false;
    const auto armor = text(slot.item->fullName);
    if (!armor.empty() && rules::validText(armor)) {
        part.label = armor;
        part.label += " · ";
    }
    part.label += name.empty() ? std::string_view(part.key.diffuse) : name;
    return true;
}

void uniqueLabel(std::string& label, std::set<std::string>& labels) {
    const auto name = label;
    for (unsigned n = 2; !labels.insert(label).second; ++n)
        label = name + " [" + std::to_string(n) + "]";
}

ComPtr<ID3D11Texture2D> texture2D(View* view) {
    ComPtr<ID3D11Resource> resource;
    ComPtr<ID3D11Texture2D> texture;
    view->GetResource(resource.GetAddressOf());
    if (!resource || FAILED(resource.As(&texture))) return {};
    return texture;
}

// SKSE 2.0.20 names +18/+1A width/height. Only reverse these fields when
// the game's own non-square source and the underlying D3D resource prove it.
bool heightFirst(const Texture* source) {
    static_assert(offsetof(RendererData, width) == 0x18 && offsetof(RendererData, height) == 0x1A);
    const auto* data = source ? source->renderer : nullptr;
    if (!data || !data->view || data->width == data->height) return false;
    const auto first = data->width, second = data->height;
    auto texture = texture2D(data->view);
    if (!texture) return false;
    D3D11_TEXTURE2D_DESC desc{};
    texture->GetDesc(&desc);
    return desc.Width != desc.Height && first == desc.Height && second == desc.Width;
}

// Mirrors the engine's renderer data ownership. The NiSourceTexture factory
// constructs the game object. Its destructor owns and releases both D3D refs
// and frees the RendererData in the game heap.
Ref<Texture> wrap(const Engine& api, View* input, char channel, bool reverseSize, std::string& error) {
    const auto fail = [&](std::string reason) -> Ref<Texture> {
        error = channel == 'D' ? "Diffuse " : "Normal ";
        error += reason;
        return {};
    };
    D3D11_SHADER_RESOURCE_VIEW_DESC view{};
    input->GetDesc(&view);
    if (view.ViewDimension != D3D11_SRV_DIMENSION_TEXTURE2D || view.Texture2D.MostDetailedMip ||
        view.Format == DXGI_FORMAT_UNKNOWN || view.Format > 255)
        return fail("SRV has an unsupported dimension, top mip or format");
    auto texture = texture2D(input);
    if (!texture) return fail("SRV could not provide an ID3D11Texture2D");
    D3D11_TEXTURE2D_DESC desc{};
    texture->GetDesc(&desc);
    if (!desc.Width || !desc.Height || desc.Width > 16384 || desc.Height > 16384 ||
        desc.ArraySize != 1 || !desc.MipLevels || desc.MipLevels > 255)
        return fail("texture has an unsupported size, array or mip count");

    // The previous preview remains alive until commit. Name each candidate
    // independently so a name-based texture cache cannot hand it back.
    static std::atomic<uint64_t> serial{};
    const auto label = std::string(previewPrefix) + channel +
        std::to_string(serial.fetch_add(1, std::memory_order_relaxed));
    const char* name = nullptr;
    api.stringInit(&name, label.c_str());
    if (!name) return fail("BSFixedString initialization failed");
    auto result = hold(api.createTexture(&name));
    api.stringRelease(&name);
    if (!result) return fail("CreateSourceTexture returned null");
    if (!exact(&result->ni, api.textureType)) return fail("CreateSourceTexture returned unexpected RTTI");
    const auto refs = std::atomic_ref(result->ni.refs).load();
    if (result->renderer)
        return fail("CreateSourceTexture returned populated renderer data, refs=" + std::to_string(refs));
    if (refs != 1)
        return fail("CreateSourceTexture refs=" + std::to_string(refs) + " after hold (expected 1)");
    auto* heap = api.heap();
    if (!heap) return fail("renderer heap unavailable");
    auto* data = api.allocate(heap, sizeof(RendererData), 0, false);
    if (!data) return fail("RendererData allocation failed");
    if (reverseSize) std::swap(desc.Width, desc.Height);
    input->AddRef();
    result->renderer = ::new(data) RendererData{
        texture.Detach(), nullptr, input, uint16_t(desc.Width), uint16_t(desc.Height),
        uint8_t(desc.MipLevels), uint8_t(view.Format), 0, 1, 0x00130012
    };
    return result;
}

// Compare identities without dereferencing retired material/texture pointers.
// Only the live property is followed. Another mod may replace its material.
struct Snapshot {
    Material* material{};
    Texture *diffuse{}, *normal{};
    gpu::Output views;

    explicit Snapshot(Material* m = nullptr) : material(m) {
        if (!m) return;
        diffuse = m->diffuse;
        normal = m->normal;
        views.base = resource(diffuse);
        views.normal = resource(normal);
    }

    bool matches(Shader* shader) const {
        const auto* m = shader->material;
        return m && m == material && m->diffuse == diffuse && m->normal == normal &&
            resource(m->diffuse) == views.base.Get() && resource(m->normal) == views.normal.Get();
    }
};

struct Binding {
    uintptr_t id{};
    Key key;
    Ref<Geometry> geo;
    Ref<Shader> original, custom;
    Snapshot source, applied;
    bool seen{};

    bool owns() const {
        return custom && geo->shader == custom.get() && applied.matches(custom.get());
    }
    bool current() const {
        return (custom ? owns() : geo->shader == original.get()) && source.matches(original.get());
    }
    void restore() {
        if (owns()) assign(geo->shader, original.get());
        custom.reset();
        applied = Snapshot{};
    }

    bool apply(const Engine& api, const Style& style, const gpu::Output& output, std::string& error) {
        // Construct an entirely private candidate first, so a failed edit
        // leaves the user's last successful preview intact.
        const auto fail = [&](std::string reason) {
            error = std::move(reason);
            return false;
        };
        if (!current()) return fail("Source binding changed before texture creation");
        const bool reverseD = output.base && heightFirst(source.diffuse);
        const bool reverseN = output.normal && heightFirst(source.normal ? source.normal : source.diffuse);
        auto d = output.base ? wrap(api, output.base.Get(), 'D', reverseD, error) : Ref<Texture>{};
        if (output.base && !d) return false;
        auto n = output.normal ? wrap(api, output.normal.Get(), 'N', reverseN, error) : Ref<Texture>{};
        if (output.normal && !n) return false;
        auto next = hold(api.clone(original.get()));
        if (!next) return fail("NiObject::Clone returned null");
        const auto refs = std::atomic_ref(next->ni.refs).load();
        if (next.get() == original.get())
            return fail("NiObject::Clone reused the original shader, refs=" + std::to_string(refs));
        if (refs != 1)
            return fail("NiObject::Clone refs=" + std::to_string(refs) + " after hold (expected 1)");
        if (!exact(&next->ni, api.lightingType)) return fail("NiObject::Clone returned unexpected RTTI");
        if (!current()) return fail("Source binding changed during shader cloning");
        // Detach a shared material first to avoid setting the same pointer.
        // SetMaterial(..., true) requests a unique copy. Never modify a
        // material still owned by a second property, even on the same mesh.
        if (next->material == source.material) {
            api.setMaterial(next.get(), nullptr, false);
            if (!current()) return fail("Source binding changed during material detachment");
        }
        api.setMaterial(next.get(), source.material, true);
        auto* m = next->material;
        if (!m) return fail("SetMaterial left the clone without a material");
        const auto materialRefs = std::atomic_ref(m->refs).load();
        if (m == source.material)
            return fail("SetMaterial reused the source material, refs=" + std::to_string(materialRefs));
        if (materialRefs > 1) return fail("SetMaterial returned shared material, refs=" + std::to_string(materialRefs));
        if (!current()) return fail("Source binding changed during SetMaterial");
        if (invoke<uint32_t>(m, 7) != 2) return fail("SetMaterial returned a non-lighting material");
        if (invoke<uint32_t>(m, 6) != invoke<uint32_t>(source.material, 6))
            return fail("SetMaterial changed the shader feature");
        assign(m->diffuse, d ? d.get() : source.diffuse);
        assign(m->normal, n ? n.get() : source.normal);
        if (rules::editsHighlights(style)) {
            const auto h = rules::highlight({m->specularColor, m->power, m->scale}, style);
            m->specularColor = h.color;
            m->power = h.power;
            m->scale = h.scale;
            api.setFlag(next.get(), 0, style.specular > 0 && style.reflection > 0);
            if (invoke<uint32_t>(m, 6) == 1)
                reinterpret_cast<EnvMaterial*>(m)->envScale *= style.reflection;
        }
        next->lastRenderPass = (std::numeric_limits<std::int32_t>::max)();
        Snapshot candidate(m);
        if (!invoke<bool>(&next->ni, 0x27, geo.get())) return fail("SetupGeometry returned false");
        if (!invoke<bool>(&next->ni, 0x28, geo.get())) return fail("FinishSetupGeometry returned false");
        if (!candidate.matches(next.get())) return fail("Candidate material or textures changed during geometry setup");
        if (!current()) return fail("Live geometry or source binding changed during geometry setup");
        assign(geo->shader, next.get());
        custom = std::move(next);
        applied = std::move(candidate);
        return true;
    }
};
} // namespace

struct Scene::Impl {
    Engine api{};
    std::map<Geometry*, Binding> bindings;
    uintptr_t token{};

    Binding* find(uintptr_t id) {
        for (auto& [_, binding] : bindings)
            if (binding.id == id) return &binding;
        return nullptr;
    }
};

Scene::Scene() : impl(std::make_unique<Impl>()) {}
Scene::~Scene() { clear(); }

bool Scene::initialize(Resolve resolve, uint32_t packedRuntime, std::string& error) {
    clear();
    impl->api = {};
    if (!resolve || packedRuntime != 0x01050610) {
        error = "The scene adapter requires Skyrim SE 1.5.97";
        return false;
    }
    Engine a{};
    a.player = reinterpret_cast<Player**>(resolve(517014, 403521));
    a.lightingType = reinterpret_cast<const void*>(resolve(527752, 414675));
    a.textureType = reinterpret_cast<const void*>(resolve(523939, 410519));
    a.textureSetType = reinterpret_cast<const Type*>(resolve(528103, 415048));
    a.clone = reinterpret_cast<decltype(a.clone)>(resolve(68835, 70187));
    a.setMaterial = reinterpret_cast<decltype(a.setMaterial)>(resolve(98897, 105544));
    a.setFlag = reinterpret_cast<decltype(a.setFlag)>(resolve(98893, 105540));
    a.createTexture = reinterpret_cast<decltype(a.createTexture)>(resolve(69335, 70717));
    a.heap = reinterpret_cast<decltype(a.heap)>(resolve(11045, 11141));
    a.allocate = reinterpret_cast<decltype(a.allocate)>(resolve(66859, 68115));
    a.stringInit = reinterpret_cast<decltype(a.stringInit)>(resolve(67819, 69161));
    a.stringRelease = reinterpret_cast<decltype(a.stringRelease)>(resolve(67847, 69192));
    if (!a.player || !a.lightingType || !a.textureType || !a.textureSetType || !a.clone || !a.setMaterial ||
        !a.setFlag || !a.createTexture || !a.heap || !a.allocate || !a.stringInit || !a.stringRelease) {
        error = "Address Library is missing one or more scene symbols";
        return false;
    }
    impl->api = a;
    return true;
}

std::vector<Target> Scene::scan() {
    auto& bindings = impl->bindings;
    for (auto& [_, slot] : bindings) slot.seen = false;
    std::vector<Target> targets;
    std::set<std::string> labels;
    visit(impl->api, [&](const Slot& slot, Geometry* geo, std::string_view location) {
        auto it = bindings.find(geo);
        auto* original = it != bindings.end() && it->second.owns() ? it->second.original.get() : geo->shader;
        Part part;
        if (!describe(impl->api, slot, geo, original, location, part)) return;
        uniqueLabel(part.label, labels);
        // A different mod may have taken over only one channel or copied
        // our property. Preserve its changes, reserve this part's name and
        // never bake a surviving preview texture back into another preview.
        if (previewTexture(original->material->diffuse) || previewTexture(original->material->normal)) return;
        if (it != bindings.end() && (!it->second.current() || it->second.key != part.key)) {
            it->second.restore();
            bindings.erase(it);
            it = bindings.end();
        }
        if (it == bindings.end()) {
            Binding b;
            b.id = ++impl->token; // independent of addresses, never reset on load
            b.key = part.key;
            b.geo = hold(geo);
            b.original = hold(geo->shader);
            b.source = Snapshot(b.original->material);
            it = bindings.emplace(geo, std::move(b)).first;
        }
        auto& b = it->second;
        b.seen = true;
        targets.push_back({std::move(part), b.id, b.source.views.base.Get(), b.source.views.normal.Get()});
    });
    for (auto it = bindings.begin(); it != bindings.end();) {
        if (it->second.seen) ++it;
        else {
            it->second.restore();
            it = bindings.erase(it);
        }
    }
    return targets;
}

bool Scene::apply(uintptr_t id, const Style& style, const gpu::Output& output, std::string& error) {
    error.clear();
    auto* binding = impl->find(id);
    if (!binding || !binding->current()) {
        error = binding ? "The selected material or textures changed" : "The selected part is no longer tracked";
        return false;
    }
    if (!valid(style)) {
        error = "Invalid material settings";
        return false;
    }
    bool present = false;
    visit(impl->api, [&](const Slot& slot, Geometry* geo, std::string_view location) {
        if (geo != binding->geo.get()) return;
        Part part;
        present = describe(impl->api, slot, geo, binding->original.get(), location, part) &&
            part.key == binding->key;
    });
    if (!present) {
        error = "The selected armor or its material changed";
        return false;
    }
    return binding->apply(impl->api, style, output, error);
}

void Scene::restore(uintptr_t id) {
    if (auto* b = impl->find(id)) b->restore();
}

void Scene::clear() {
    for (auto& [_, b] : impl->bindings) b.restore();
    impl->bindings.clear();
}
}
