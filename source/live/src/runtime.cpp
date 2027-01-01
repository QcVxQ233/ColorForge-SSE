#include "runtime.hpp"
#include "../scene/camera.hpp"
#include "overlay.hpp"
#include "textures.hpp"
#include <algorithm>
#include <chrono>

namespace cf {
namespace {
using Clock = std::chrono::steady_clock;
using editor::Action;

// A render job carries an opaque token and strong COM references, never a Skyrim pointer.
// Only sync() touches a live geometry or material.
struct Replacement {
    std::string name, error;
    ID3D11Device* owner{};
    ViewPtr view;

    // Retain the selected pair across frames, including negative results, even
    // when two 4K DDS mip chains are larger than the general-purpose cache.
    ViewPtr get(Textures& textures, ID3D11Device* device, const std::string& path, std::string& message) {
        if (owner != device || name != path || (!view && error.empty())) {
            name = path;
            owner = device;
            view = textures.request(device, path, error);
        }
        message = error;
        return view;
    }
};
struct Slot {
    std::uintptr_t token{};
    Key key;
    ViewPtr base, normal;
    Style applied;
    std::optional<Style> prepared, failed;
    gpu::Output maps;
    std::optional<gpu::Output> rollback;
    enum class Issue { Texture, GPU, Material };
    std::string error;
    Issue issue{};
    bool reload = false;

    std::string_view reason(bool chinese) const {
        if (!chinese) return error;
        if (issue == Issue::Texture) return "贴图缺失或无法读取，请检查文件并刷新列表";
        if (issue == Issue::Material) return "无法更新材质，请尝试重新穿戴此部件";
        return "贴图处理失败，详见 ColorForgeLive.log";
    }

    explicit Slot(const scene::Target& t)
        : token(t.instance), key(t.part.key), base(t.base), normal(t.normal) {}

    void fail(const Style& s, Issue why, std::string message) {
        failed = s;
        issue = why;
        error = std::move(message);
        log("Part " + key.shape + " (" + key.diffuse + "): " + error);
        maps = {};
        prepared.reset();
    }
    bool outstanding(const Style& s) const { return reload || s != applied; }
};
}

struct Runtime::Impl {
    explicit Impl(Settings s, const std::filesystem::path& data)
        : cfg(s), overlay(data/"SKSE/Plugins/ColorForgeLive"), textures(data/"textures/ColorForge/Live"),
          baker(s.textureLimit) {}

    Settings cfg;
    std::mutex guard;
    InputQueue input;
    std::atomic_bool playing{};
    bool clearScene{}, scan{}, catalogDirty = true;
    bool saveRequested{}, opening{};
    Clock::time_point nextScan{};
    Wardrobe looks;
    scene::Scene scene;
    camera::Orbit orbit;
    Overlay overlay;
    Textures textures;
    gpu::Baker baker;
    std::vector<Slot> slots;
    // A large second map may evict the first from the LRU while it is decoding.
    // Keep both alive until the bake completes, including during automatic reloads.
    std::array<Replacement,2> selectedMaps, loadingMaps;
    std::string status;

    void close(bool commit, bool reopening = false) {
        orbit.end();
        if (commit) commit = input.finishEdit();
        else if (!reopening) input.close();
        for (auto& slot : slots) {
            if (!slot.rollback) continue;
            if (!commit) {
                slot.prepared = looks.committed().at(slot.key);
                slot.maps = std::move(*slot.rollback);
                slot.failed.reset();
            }
            slot.rollback.reset();
        }
        if (commit) {
            looks.commit();
            log("Applied edits. Make a game save to persist changes.");
        } else looks.cancel();
        saveRequested = opening = false;
        scan = true;
        textures.discardPending();
        selectedMaps = loadingMaps = {};
        status.clear();
    }

    void resetSession(bool active, Looks saved = {}) {
        playing = false;
        slots.clear();
        close(false);
        looks.load(std::move(saved));
        clearScene = catalogDirty = true;
        playing = active;
    }

    void refresh() {
        selectedMaps = loadingMaps = {};
        textures.refresh();
        catalogDirty = false;
        for (auto& slot : slots) {
            slot.failed.reset();
            slot.prepared.reset();
            slot.rollback.reset();
            slot.maps = {};
            slot.reload = !slot.applied.base.empty() || !slot.applied.normal.empty();
        }
    }

    // Bake at most one changed part per frame. Slider updates supersede old jobs.
    bool stage(Slot& slot, ID3D11Device* device) {
        const auto& s = looks.desired(slot.key);
        if (slot.failed && slot.failed != s && !looks.comparison()) slot.failed.reset();
        if (!slot.outstanding(s) || slot.prepared == s || slot.failed == s) return false;
        slot.failed.reset();
        slot.error.clear();
        // Keep up to three committed map pairs (at most 128 MiB) for immediate
        // cancellation even if new source files evict them from the texture LRU.
        if (looks.changed(slot.key) && slot.prepared && !slot.rollback) {
            auto prior = looks.committed().find(slot.key);
            if (prior != looks.committed().end() && prior->second == *slot.prepared &&
                std::ranges::count_if(slots, [](const auto& other) { return other.rollback.has_value(); }) < 3)
                slot.rollback = slot.maps;
        }
        if (!editsColor(s) && !editsSurface(s)) {
            scan = true;
            return false;
        }
        std::string message;
        ViewPtr base, normal;
        const bool selected = looks.editing() && looks.selection() >= 0 && &slots[looks.selection()] == &slot;
        auto& pair = selected ? selectedMaps : loadingMaps;
        const bool useBase = !s.base.empty() && s.textureStrength > 0;
        const bool useNormal = !s.normal.empty() && s.textureStrength > 0;
        if (useBase) base = pair[0].get(textures, device, s.base, message);
        if (useNormal && message.empty()) normal = pair[1].get(textures, device, s.normal, message);
        if (!message.empty()) {
            slot.fail(s, Slot::Issue::Texture, std::move(message));
        } else if ((useBase && !base) || (useNormal && !normal)) {
            return true; // Waiting for disk/decode. Keep the last successful appearance visible.
        } else if (!baker.bake({slot.base.Get(), slot.normal.Get(), base.Get(), normal.Get()},
                               s, slot.maps, message, slot.prepared ? &*slot.prepared : nullptr)) {
            slot.fail(s, Slot::Issue::GPU, std::move(message));
        } else slot.prepared = s;
        if (!selected) loadingMaps = {};
        scan = true;
        return true;
    }

    void show(Renderer& renderer, std::span<const Signal> events) {
        editor::View view;
        view.parts = looks.parts();
        view.selected = looks.selection();
        view.style = looks.current();
        view.textures = textures.names();
        view.chinese = cfg.chinese;
        view.orbitAvailable = orbit.available();
        view.dirty = looks.dirty();
        view.saving = saveRequested;
        view.comparing = looks.comparison();
        view.status = status;
        view.error = !status.empty();
        if (saveRequested && !view.error)
            view.status = cfg.chinese ? "正在应用修改…" : "Applying changes…";
        ViewPtr previews[2]; // hold through draw, even on eviction from the texture cache
        if (view.selected >= 0) {
            auto& current = slots[view.selected];
            if (current.failed == view.style) {
                view.status = current.reason(cfg.chinese);
                view.error = true;
            }
            auto preview = [&](const auto& path, auto& fallback, int index) {
                std::string ignored;
                auto& p = previews[index];
                if (path.empty()) {
                    selectedMaps[index] = {};
                    p = fallback;
                } else {
                    p = selectedMaps[index].get(textures, renderer.device, path, ignored);
                    if (!p && ignored.empty() && view.status.empty())
                        view.status = cfg.chinese ? "正在读取贴图…" : "Loading textures…";
                }
                return reinterpret_cast<std::uintptr_t>(p.Get());
            };
            view.basePreview = preview(view.style.base, current.base, 0);
            view.normalPreview = preview(view.style.normal, current.normal, 1);
        }
        CameraMotion motion{};
        auto action = overlay.draw(renderer, cfg, events, view, motion);
        orbit.queue(motion);
        cfg.chinese = view.chinese;
        if (action != Action::None) {
            status.clear();
            saveRequested = false;
        }
        // A compare press while loading must never substitute the unedited
        // part for the draft that the save path needs to validate.
        if (saveRequested) view.comparing = false;
        if (looks.comparison() != view.comparing) {
            looks.compare(view.comparing);
            scan = true;
        }
        switch (action) {
        case Action::Select: looks.select(view.selected); break;
        case Action::Reset: looks.edit({}); scan = true; break;
        case Action::Preview:
            if (!looks.edit(view.style))
                status = cfg.chinese ? "参数无效或存档部件已达上限" : "Invalid settings or too many saved parts";
            break;
        case Action::Save: looks.compare(false); saveRequested = scan = true; break;
        case Action::Cancel: close(false); break;
        case Action::Rescan: refresh(); scan = true; break;
        default: break;
        }
    }

    void inspect() {
        auto targets = scene.scan();
        if (opening) {
            log("Editor opened. Editable parts: " + std::to_string(targets.size()) +
                ", custom textures: " + std::to_string(textures.names().size()));
            opening = false;
        }
        std::vector<Part> parts;
        std::vector<Slot> next;
        next.reserve(targets.size());
        parts.reserve(targets.size());
        for (auto& target : targets) {
            auto it = std::ranges::find(slots, target.instance, &Slot::token);
            if (it == slots.end()) next.emplace_back(target);
            else next.push_back(std::move(*it));
            parts.push_back(std::move(target.part));
        }
        slots.swap(next);
        looks.update(std::move(parts));
    }

    void apply() {
        bool ready = !looks.comparison();
        if (saveRequested && looks.missingEdits()) {
            saveRequested = false;
            status = cfg.chinese ? "请重新穿戴刚编辑的部件再保存" : "Re-equip the edited part before saving";
        }
        for (auto& slot : slots) {
            const auto& s = looks.desired(slot.key);
            if (!slot.outstanding(s)) continue;
            if (!editsColor(s) && !editsSurface(s)) {
                scene.restore(slot.token);
                slot.applied = s;
                slot.reload = false;
                // Keep the previous bake while the original is shown for comparison.
                if (!looks.comparison()) {
                    slot.prepared.reset();
                    slot.maps = {};
                }
            } else if (slot.prepared == s) {
                std::string error;
                if (scene.apply(slot.token, s, slot.maps, error)) {
                    slot.applied = s;
                    slot.reload = false;
                } else slot.fail(s, Slot::Issue::Material, std::move(error));
            }
            const bool changed = saveRequested && looks.changed(slot.key);
            if (!looks.editing() && (slot.failed == s || slot.applied != s)) {
                // Never leave a cancelled draft on an actor while committed
                // textures load again after a refresh or cache eviction.
                scene.restore(slot.token);
                slot.applied = {};
            } else if (changed && slot.failed == s) {
                status = slot.reason(cfg.chinese);
                saveRequested = false;
            }
            if (changed && slot.outstanding(s)) ready = false;
        }
        if (saveRequested && ready) close(true);
    }
};

Runtime::Runtime(Settings s, std::filesystem::path data) : impl(std::make_unique<Impl>(s,data)) {}
Runtime::~Runtime() = default;
bool Runtime::initialize(Resolve resolve, std::uint32_t version, std::string& error) {
    if (!impl->scene.initialize(resolve, version, error)) return false;
    if (!impl->orbit.bind(resolve, version)) {
        error = "Player camera unavailable.";
        return false;
    }
    return true;
}
void Runtime::session(bool playing, Looks saved) {
    std::lock_guard lock(impl->guard);
    // A newly loaded world can reuse the old singleton and camera state.
    impl->orbit.forget();
    impl->resetSession(playing, std::move(saved));
}
void Runtime::revert() {
    std::lock_guard lock(impl->guard);
    // SKSE can also revert scripts outside the load-game message pair.
    impl->resetSession(impl->playing.load());
}
Runtime::Session Runtime::suspend() {
    std::lock_guard lock(impl->guard);
    Session previous{impl->playing.load(), impl->looks.committed()};
    // SKSE sends PreLoadGame while the outgoing world still owns its camera.
    impl->orbit.sync(false);
    impl->resetSession(false);
    return previous;
}
void Runtime::beforeSave() {
    std::lock_guard lock(impl->guard);
    impl->orbit.beforeSave();
}
void Runtime::save(skse::Serialization& stream) {
    std::lock_guard lock(impl->guard);
    if (!saveLooks(stream, impl->looks.committed())) log("SKSE failed to write a ColorForge record.");
}
bool Runtime::input(Input* events, bool allowed, InputPacket* packet) {
    return impl->input.poll(events, impl->cfg, allowed && impl->playing, packet);
}
bool Runtime::frame(Renderer& renderer) {
    auto& r = *impl;
    std::lock_guard lock(r.guard);
    auto events = r.input.drain();
    for (auto& event : events) {
        if (event.type == Signal::Toggle && r.playing) {
            if (r.looks.editing()) r.close(false, true);
            r.looks.begin();
            r.opening = r.scan = true;
        } else if (event.type == Signal::Close) r.close(false);
    }
    if (r.playing && (r.looks.editing() || !r.looks.committed().empty())) {
        if (r.catalogDirty) r.refresh();
        if (r.looks.editing()) r.show(renderer, events);
        int selected = r.looks.selection();
        if (selected < 0 || !r.stage(r.slots[selected], renderer.device)) {
            for (auto& slot : r.slots) if (r.stage(slot, renderer.device)) break;
        }
        if (Clock::now() >= r.nextScan) r.scan = true;
    }
    return r.scan || r.clearScene || r.looks.editing();
}
void Runtime::sync() {
    auto& r = *impl;
    std::lock_guard lock(r.guard);
    // Orbit needs an update each game tick, but a pure camera move shouldn't
    // scan the skeleton, rebuild the list or upload a single texture.
    const bool inspect = r.scan || r.clearScene || !r.looks.editing();
    r.scan = false;
    if (r.clearScene || (!r.looks.editing() && r.looks.committed().empty())) {
        r.scene.clear();
        r.slots.clear();
        r.loadingMaps = {};
        r.looks.update({});
        r.clearScene = false;
    }
    if (inspect && r.playing && (r.looks.editing() || !r.looks.committed().empty())) {
        r.inspect();
        r.apply();
        r.nextScan = Clock::now() + std::chrono::milliseconds(400);
    }
    r.orbit.sync(r.playing && r.looks.editing() && r.input.capturing());
}
void Runtime::abort() {
    std::lock_guard lock(impl->guard);
    impl->close(false);
}
}
