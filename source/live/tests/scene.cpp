#include "scene_fixture.hpp"
#include <set>

namespace {
bool nullNormal{}, nullClone{}, nullMaterial{};
Shader* borrowedClone{};
Material* borrowedMaterial{};

uintptr_t resolveTest(uint64_t id, uint64_t ae) {
    if (id == 69335) return addr(+[](const char* const* name) -> Texture* {
        if (nullNormal && std::string_view(*name).starts_with("ColorForgeLive#N")) return nullptr;
        return reinterpret_cast<decltype(Engine::createTexture)>(resolve(69335, 0))(name);
    });
    if (id == 68835) return addr(+[](Shader* src) -> Shader* {
        if (nullClone) return nullptr;
        return borrowedClone ? borrowedClone : clone(src);
    });
    if (id == 98897) return addr(+[](Shader* shader, Material* src, bool unique) {
        if (unique && nullMaterial) return;
        if (unique && borrowedMaterial) {
            shader->material = borrowedMaterial;
            ++borrowedMaterial->refs;
            return;
        }
        setMaterial(shader, src, unique);
    });
    return resolve(id, ae);
}

ComPtr<View> sizedView(ID3D11Device* device, UINT width, UINT height) {
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width = width;
    desc.Height = height;
    desc.ArraySize = desc.MipLevels = desc.SampleDesc.Count = 1;
    desc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    desc.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    ComPtr<ID3D11Texture2D> tex;
    ComPtr<View> view;
    check(SUCCEEDED(device->CreateTexture2D(&desc, nullptr, tex.GetAddressOf())), "resized D3D texture");
    check(SUCCEEDED(device->CreateShaderResourceView(tex.Get(), nullptr, view.GetAddressOf())), "resized SRV");
    return view;
}
}

int main() {
    installFixture();
    ComPtr<ID3D11Device> device;
    for (auto driver : {D3D_DRIVER_TYPE_WARP, D3D_DRIVER_TYPE_HARDWARE}) {
        if (SUCCEEDED(D3D11CreateDevice(nullptr, driver, nullptr, 0, nullptr, 0, D3D11_SDK_VERSION,
                                         device.GetAddressOf(), nullptr, nullptr))) break;
    }
    check(device.Get() != nullptr, "D3D11 device");
    auto base = makeView(device.Get()), normal = makeView(device.Get());
    gpu::Output output{makeView(device.Get()), makeView(device.Get())};
    const auto initialBase = refs(base.Get()), initialNormal = refs(normal.Get());
    const auto initialOutput = refs(output.base.Get()), initialOutputNormal = refs(output.normal.Get());

    EnvMaterial material{};
    material.base.table = materialTable.data();
    material.base.renderTarget = -1;
    material.base.diffuse = original("Textures/Armor/Scale.dds", base.Get());
    material.base.normal = original("Textures/Armor/Scale_n.dds", normal.Get());
    material.base.specularColor = {1,1,1};
    material.base.power = 17;
    material.base.scale = 1;
    material.base.refs = 1;
    material.envScale = .5f;
    Shader shared{};
    shared.ni = {shaderTable.data(), 1, 0};
    shared.material = &material.base;
    Geometry vest{};
    vest.name = "Vest";
    vest.ni = {geometryTable.data(), 1, 0};
    auto duplicate = vest, skin = vest, npc = vest;
    skin.name = "CBBE";
    for (auto* g : {&vest, &duplicate, &skin, &npc}) assign(g->shader, &shared);
    Armor armor{};
    armor.form = {{}, 0x123, 0, 0x1A};
    armor.fullName = "Scale Armor";
    Form addon{{}, 0x456, 0, 0x66};
    Node root{}, node{};
    node.ni.table = root.ni.table = nodeTable.data();
    Ni* children[]{&vest.ni, nullptr, &skin.ni, &duplicate.ni, &node.ni, &root.ni};
    node.children = children;
    node.capacity = 6;
    auto& slot = biped.armor[2];
    slot.item = &armor;
    slot.addon = &addon;
    slot.partClone = &node.ni;
    biped.root = &root.ni;
    biped.armor[3] = slot;
    Scene scene;
    std::string error;
    check(!scene.initialize(resolve, 0x01064920, error), "reject AE");
    check(!scene.initialize(+[](uint64_t, uint64_t) -> uintptr_t { return 0; }, 0x01050610, error),
          "missing addresses");
    check(scene.scan().empty(), "disabled scene");
    check(scene.initialize(resolveTest, 0x01050610, error), "SE adapter");
    Table setTable{};
    setTable[2] = addr(+[](Ni*) -> const Type* { return badSet ? &other : &textureSetDerived; });
    setTable[0x25] = addr(+[](Ni*, uint32_t slotIndex) -> const char* {
        check(!badSet && !slotIndex, "valid diffuse texture set");
        return "Armor/Scale.dds";
    });
    Ni set{setTable.data(), 1, 0};
    material.base.textureSet = &set;
    badSet = true;
    check(scene.scan().empty(), "invalid NIF texture set link");
    badSet = false;
    feature = 5;
    check(scene.scan().empty(), "facegen exclusion");
    feature = 1;
    shared.flags = uint64_t{1} << 42;
    check(scene.scan().empty(), "runtime True PBR exclusion");
    shared.flags = 0;

    // Keep ordinary names and shaders to exercise WNAM identity independently
    // of the facegen, body name and texture path exclusions.
    Npc actorBase{};
    actorBase.form.type = 0x2B;
    player.baseObject = &actorBase.form;
    actorBase.skin = &armor;
    check(scene.scan().empty(), "player-specific default skin");
    actorBase.skin = nullptr;
    Race baseRace{}, customRace{};
    baseRace.form.type = customRace.form.type = 0x0E;
    actorBase.race = &baseRace;
    baseRace.skin = &armor;
    check(scene.scan().empty(), "default race skin without an active race");
    player.race = &customRace;
    check(scene.scan().empty(), "old race skin during transformation");
    baseRace.skin = nullptr;
    customRace.skin = &armor;
    check(scene.scan().empty(), "custom race skin");
    Armor otherSkin{};
    otherSkin.form = {{}, 0x987, 0, 0x1A};
    customRace.skin = &otherSkin;
    auto targets = scene.scan();
    const Key firstKey{0x123,0x456,"Vest@32/0","armor\\scale.dds"};
    const Key secondKey{0x123,0x456,"Vest@32/3","armor\\scale.dds"};
    check(targets.size() == 2 && targets[0].part.key == firstKey && targets[1].part.key == secondKey,
          "identity, duplicate slots, holes, cycles, skin");
    check(targets[0].part.label == "Scale Armor · Vest" && targets[1].part.label == "Scale Armor · Vest [2]",
          "display labels are independent of persistent mesh locations");
    Style gold;
    applyPreset(gold, 8);
    gold.reflection = 1.5f;

    const auto removed = targets[0].instance, remaining = targets[1].instance;
    check(scene.apply(remaining, gold, output, error), "edit second identical mesh");
    children[0] = nullptr;
    targets = scene.scan();
    check(targets.size() == 1 && targets[0].part.key == secondKey && targets[0].instance == remaining &&
          !scene.apply(removed, gold, output, error) && duplicate.shader != &shared && vest.shader == &shared,
          "a hole before a duplicate must not transfer a saved look");
    scene.clear();
    targets = scene.scan();
    check(targets.size() == 1 && targets[0].part.key == secondKey, "same location after reload with a hole");

    children[0] = &vest.ni;
    RendererData loadingData{};
    Texture loadingTexture = *material.base.diffuse;
    loadingTexture.renderer = &loadingData;
    EnvMaterial loadingMaterial = material;
    loadingMaterial.base.diffuse = &loadingTexture;
    Shader loadingShader{};
    loadingShader.ni = {shaderTable.data(), 1, 0};
    loadingShader.material = &loadingMaterial.base;
    assign(vest.shader, &loadingShader);
    targets = scene.scan();
    check(targets.size() == 1 && targets[0].part.key == secondKey, "first duplicate is still streaming");
    assign(vest.shader, &shared);
    targets = scene.scan();
    check(targets.size() == 2 && targets[0].part.key == firstKey && targets[1].part.key == secondKey,
          "first duplicate returns without renumbering the second");

    // A 32x16 source can produce a smaller preview. Determine the metadata
    // order from the source resource, independently for each channel.
    auto* originalD = material.base.diffuse->renderer;
    auto* originalN = material.base.normal->renderer;
    gpu::Output small{sizedView(device.Get(), 8, 4), sizedView(device.Get(), 8, 4)};
    const auto layoutId = targets[0].instance;
    for (bool reversed : {false, true}) {
        originalD->width = originalN->height = reversed ? 16 : 32;
        originalD->height = originalN->width = reversed ? 32 : 16;
        check(scene.apply(layoutId, gold, small, error), "both renderer size orders");
        auto* d = vest.shader->material->diffuse->renderer;
        auto* n = vest.shader->material->normal->renderer;
        check(d->width == (reversed ? 4 : 8) && d->height == (reversed ? 8 : 4) &&
              n->width == d->height && n->height == d->width, "derive size order from each original SRV");
        scene.restore(layoutId);
    }
    originalD->width = 4;
    originalD->height = 8;
    check(scene.apply(layoutId, gold, small, error) && vest.shader->material->diffuse->renderer->width == 8,
          "ambiguous source metadata retains the SKSE order even when reversed output would match");
    scene.restore(layoutId);
    originalD->width = 16;
    originalD->height = 32;
    auto* normalSource = std::exchange(material.base.normal, nullptr);
    const auto noNormalId = scene.scan().at(0).instance;
    check(scene.apply(noNormalId, gold, {{}, small.normal}, error) &&
          vest.shader->material->normal->renderer->width == 4 &&
          vest.shader->material->normal->renderer->height == 8,
          "new normal uses diffuse size order when the original normal is missing");
    scene.restore(noNormalId);
    material.base.normal = normalSource;
    originalD->width = 32;
    originalD->height = 16;
    targets = scene.scan();
    const auto id = targets[0].instance;
    std::swap(children[0], children[3]);
    check(!scene.apply(id, gold, output, error), "reject queued results after a location change");
    std::swap(children[0], children[3]);
    customRace.skin = &armor;
    check(!scene.apply(id, gold, output, error) && vest.shader == &shared,
          "reject a queued preview after race skin changes");
    customRace.skin = &otherSkin;
    std::set<std::string> textureNames;
    for (int i = 0; i < 200; ++i) {
        check(scene.apply(id, gold, output, error), "repeated preview");
        check(shaders == 1 && materials == 1 && textures == 4 && !names, "bounded game allocations");
        check(vest.shader != &shared && duplicate.shader == &shared && npc.shader == &shared, "per-geometry binding");
        const auto* m = vest.shader->material;
        const auto* d = m->diffuse->renderer;
        check(textureNames.emplace(m->diffuse->name).second && textureNames.emplace(m->normal->name).second,
              "unique candidate names across repeated previews and channels");
        check(d->view == output.base.Get() && d->width == 32 && d->height == 16 && d->levels == 3 &&
              m->normal->renderer->view == output.normal.Get(), "private textures and metadata");
        check((vest.shader->flags & 1) && m->power > 17 &&
              reinterpret_cast<const EnvMaterial*>(m)->envScale == .75f, "specular and non-compounding reflection");
        check(material.base.power == 17 && material.envScale == .5f && !shared.flags, "original untouched");
        targets = scene.scan();
        check(targets[0].instance == id && targets[0].base == base.Get() &&
              targets[0].normal == normal.Get(), "rescan returns original views");
    }
    auto* previous = vest.shader;
    cachedTexture = material.base.diffuse;
    check(!scene.apply(id, gold, output, error) && vest.shader == previous &&
          cachedTexture->renderer->view == base.Get() && cachedTexture->ni.refs == 1 && !names &&
          error.find("populated renderer data, refs=2") != std::string::npos,
          "never overwrite a cached game texture returned by the factory");
    {
        const char* name = "Held by a different shader";
        auto held = hold(newTexture(&name));
        cachedTexture = held.get();
        check(!scene.apply(id, gold, output, error) && vest.shader == previous && !held->renderer &&
              error.find("Diffuse CreateSourceTexture refs=2") != std::string::npos && held->ni.refs == 1,
              "report unexpected texture references without taking ownership");
        cachedTexture = nullptr;
        auto existing = hold(clone(&shared));
        borrowedClone = existing.get();
        check(!scene.apply(id, gold, output, error) && vest.shader == previous && existing->ni.refs == 1 &&
              error.find("NiObject::Clone refs=2") != std::string::npos, "report unexpected clone references");
        borrowedClone = nullptr;
    }
    EnvMaterial otherMaterial = material;
    borrowedMaterial = &otherMaterial.base;
    check(!scene.apply(id, gold, output, error) && vest.shader == previous && borrowedMaterial->refs == 1 &&
          error.starts_with("SetMaterial returned shared material, refs=2"), "report unexpected material references");
    borrowedMaterial = nullptr;
    const std::pair<bool*, const char*> failures[]{
        {&shareMaterial, "SetMaterial reused the source material, refs=2"},
        {&failAlloc, "Diffuse RendererData allocation failed"},
        {&failSetup, "SetupGeometry returned false"},
        {&failFinish, "FinishSetupGeometry returned false"},
        {&reuseShader, "NiObject::Clone reused the original shader"},
        {&nullNormal, "Normal CreateSourceTexture returned null"},
        {&nullClone, "NiObject::Clone returned null"},
        {&nullMaterial, "SetMaterial left the clone without a material"},
    };
    for (const auto& [fail, diagnostic] : failures) {
        *fail = true;
        check(!scene.apply(id, gold, output, error) && vest.shader == previous &&
              error.starts_with(diagnostic), diagnostic);
        check(shaders == 1 && materials == 1 && textures == 4 && !names, "failed candidate cleanup");
        *fail = false;
    }
    const auto finish = shaderTable[0x28];
    shaderTable[0x28] = addr(+[](Ni* property, Geometry*) {
        auto* candidate = reinterpret_cast<Shader*>(property)->material;
        assign(candidate->normal, candidate->diffuse);
        return true;
    });
    check(!scene.apply(id, gold, output, error) && vest.shader == previous &&
          error.starts_with("Candidate material or textures changed"), "candidate changed in FinishSetupGeometry");
    shaderTable[0x28] = addr(+[](Ni*, Geometry* geometry) {
        assign(geometry->shader, static_cast<Shader*>(nullptr));
        return true;
    });
    check(!scene.apply(id, gold, output, error) && !vest.shader &&
          error.starts_with("Live geometry or source binding changed"), "live binding changed in FinishSetupGeometry");
    shaderTable[0x28] = finish;
    assign(vest.shader, previous);
    check(shaders == 1 && materials == 1 && textures == 4 && !names, "release rejected setup resources");
    scene.restore(id);
    check(vest.shader == &shared && !materials && !shaders && textures == 2 &&
          refs(output.base.Get()) == initialOutput && refs(output.normal.Get()) == initialOutputNormal,
          "rollback releases every clone and COM view");
    Style dye;
    dye.strength = 1;
    check(scene.apply(id, dye, {output.base, {}}, error) &&
          vest.shader->material->normal == material.base.normal && vest.shader->material->power == 17,
          "color-only keeps the original normal and gloss");
    slot.partClone = biped.armor[3].partClone = nullptr;
    check(!scene.apply(id, gold, output, error), "detached before next scan");
    check(scene.scan().empty() && vest.shader == &shared && vest.ni.refs == 1, "unequip restoration");
    slot.partClone = &node.ni;
    const auto newId = scene.scan().at(0).instance;
    check(newId != id && !scene.apply(id, gold, output, error), "reject old results after re-equip");
    check(scene.apply(newId, gold, output, error), "new preview");
    auto external = hold(clone(&shared));
    assign(vest.shader, external.get());
    scene.restore(newId);
    check(vest.shader == external.get(), "do not clobber external shader changes");
    assign(vest.shader, &shared);
    external.reset();

    for (bool replaceDiffuse : {true, false}) {
        targets = scene.scan();
        const auto active = targets.at(0).instance, sibling = targets.at(1).instance;
        check(scene.apply(active, gold, output, error), "preview before a single-channel external edit");
        auto* taken = vest.shader;
        if (replaceDiffuse) assign(taken->material->diffuse, material.base.diffuse);
        else assign(taken->material->normal, material.base.normal);
        for (int scan = 0; scan < 2; ++scan) {
            targets = scene.scan();
            check(targets.size() == 1 && targets[0].instance == sibling && targets[0].part.key == secondKey,
                  "exclude mixed preview textures without reassigning duplicate names");
        }
        scene.restore(active);
        check(!scene.apply(active, gold, output, error) && vest.shader == taken && textures == 3,
              "leave the externally edited shader intact and invalidate queued results");
        assign(vest.shader, &shared);
        check(!shaders && !materials && textures == 2 && !names, "retire a mixed external preview");
    }

    const auto copied = scene.scan().at(0).instance;
    check(scene.apply(copied, gold, output, error), "preview before external property copy");
    external = hold(clone(vest.shader));
    assign(vest.shader, external.get());
    check(scene.scan().size() == 1 && vest.shader == external.get() && shaders == 1 && textures == 4,
          "preserve an externally copied preview without rebaking its resources");
    assign(vest.shader, &shared);
    external.reset();
    check(!shaders && !materials && textures == 2 && !names, "retire an external property copy");

    const auto last = scene.scan().at(0).instance;
    check(scene.apply(last, gold, output, error), "final preview");
    current = nullptr;
    check(scene.scan().empty() && vest.shader == &shared, "player unload");
    scene.clear();
    for (auto* g : {&vest, &duplicate, &skin, &npc}) release(g->shader);
    release(material.base.diffuse);
    release(material.base.normal);
    check(!materials && !textures && !shaders && !names && shared.ni.refs == 1 && material.base.refs == 1,
          "no engine reference leaks");
    check(initialBase == refs(base.Get()) && initialNormal == refs(normal.Get()) &&
          initialOutput == refs(output.base.Get()) && initialOutputNormal == refs(output.normal.Get()),
          "no COM view leaks");
    std::puts("PASS 200 previews, stable keys, skin exclusion, both size orders, diagnostics, rollback and references");
}
