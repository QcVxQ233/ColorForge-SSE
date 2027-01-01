#include "camera.hpp"
#include <cmath>
#include <numbers>
#include <string_view>

namespace cf::camera {
namespace {
constexpr float pi = std::numbers::pi_v<float>;
constexpr float turn = pi / 540.f; // 540 relative mouse units to see the other side
constexpr float maxPitch = 80.f * pi / 180.f;
constexpr float zoomStep = .05f;
constexpr float vanillaNear = -.2f;
constexpr float farLimit = 1.f;

bool usable(const PlayerCamera& cam, Player& who) {
    const auto* s = cam.third;
    return (std::atomic_ref(who.handleRefCount).load(std::memory_order_relaxed) & 0x3ff) &&
           s && cam.current == s && s->owner == &cam && s->id == 9 && !s->leaving && !cam.bowZoom &&
           std::isfinite(s->yaw) && std::isfinite(s->pitch) && std::isfinite(who.pitch) &&
           std::isfinite(s->targetZoom) && std::isfinite(s->currentZoom);
}
}

bool Orbit::bind(Resolve resolve, std::uint32_t runtime) {
    if (!resolve || runtime != se1597) return false;
    camera = reinterpret_cast<PlayerCamera**>(resolve(514642, 400802));
    player = reinterpret_cast<Player**>(resolve(517014, 403521));
    settings = reinterpret_cast<SettingsList**>(resolve(524557, 411155));
    makeHandle = reinterpret_cast<decltype(makeHandle)>(resolve(12193, 12326));
    return camera && player && makeHandle;
}

float Orbit::minimum() const {
    if (!settings || !*settings) return vanillaNear;
    const auto* node = &(*settings)->first;
    for (unsigned i = 0; node && i < 32768; ++i, node = node->next) {
        auto* value = node->value;
        if (value && value->name && std::string_view(value->name) == "fMinCurrentZoom:Camera") {
            // Never push closer than the vanilla limit, even with a very permissive INI.
            if (std::isfinite(value->number) && value->number < farLimit)
                return std::max(vanillaNear, value->number);
            break;
        }
    }
    return vanillaNear;
}

bool Orbit::same(const PlayerCamera& cam, const Player& who) const {
    return owner == reinterpret_cast<std::uintptr_t>(&cam) &&
           actor == reinterpret_cast<std::uintptr_t>(&who) &&
           state == reinterpret_cast<std::uintptr_t>(cam.third) && cam.target == target;
}

void Orbit::queue(CameraMotion m) {
    if (!available()) return;
    // Several Presents can occur before SKSE runs a queued main-thread task.
    if (m.reset) pending = {.reset = true};
    if (std::isfinite(m.dx)) pending.dx = std::clamp(pending.dx + m.dx, -16384.f, 16384.f);
    if (std::isfinite(m.dy)) pending.dy = std::clamp(pending.dy + m.dy, -16384.f, 16384.f);
    pending.steps = std::clamp(pending.steps + std::clamp(m.steps, -64, 64), -64, 64);
}

void Orbit::end() {
    ending = true;
    pending = {};
}

void Orbit::forget() {
    owner = state = actor = 0;
    target = 0;
    pending = {};
    rotated = zoomed = ending = false;
}

void Orbit::restore(bool leaving) {
    if (!state || (!rotated && !zoomed)) return;
    auto* cam = *camera;
    // Never dereference a cached state. The owning slot must still identify it.
    if (!cam || owner != reinterpret_cast<std::uintptr_t>(cam) ||
        state != reinterpret_cast<std::uintptr_t>(cam->third)) return;
    auto& s = *cam->third;
    if (s.owner != cam || s.id != 9) return;
    // When another camera takes over, leave any fields it has changed alone.
    const bool changed = leaving || cam->current != &s || s.leaving || cam->bowZoom ||
                         cam->target != target || actor != reinterpret_cast<std::uintptr_t>(*player);
    if (rotated) {
        if (!changed || s.yaw == desired.yaw) s.yaw = initial.yaw;
        if (!changed || s.pitch == desired.pitch) s.pitch = initial.pitch;
        if (!changed || s.freeRotation == desired.free) s.freeRotation = initial.free;
    }
    if (zoomed) {
        if (!changed || s.currentZoom == desired.currentZoom) s.currentZoom = initial.currentZoom;
        if (!changed || s.targetZoom == desired.targetZoom) s.targetZoom = initial.targetZoom;
    }
}

void Orbit::beforeSave() {
    // SKSE sends SaveGame before the vanilla serializer. The next game tick
    // resumes the preview, without putting its distance into the game save.
    restore(false);
}

void Orbit::sync(bool editing) {
    if (ending || !editing) {
        restore(false);
        forget();
        if (!editing) return;
    }
    auto* cam = camera ? *camera : nullptr;
    auto* who = player ? *player : nullptr;
    if (!cam || !who || !usable(*cam, *who) || (state && !same(*cam, *who))) {
        restore(true);
        forget();
        return;
    }
    auto& s = *cam->third;
    if (!state) {
        if (!makeHandle) return;
        std::uint32_t handle{};
        makeHandle(handle, who);
        if (!handle || (cam->target && cam->target != handle)) return;
        owner = reinterpret_cast<std::uintptr_t>(cam);
        actor = reinterpret_cast<std::uintptr_t>(who);
        state = reinterpret_cast<std::uintptr_t>(&s);
        target = cam->target;
        initial = desired = {s.yaw, s.pitch, s.targetZoom, s.currentZoom, s.freeRotation};
        nearest = minimum();
    }
    // The overlay consumes gameplay input, so the game's inactivity timer
    // would otherwise start the automatic orbit while the user is editing.
    cam->idleTimer = 0;
    const auto m = std::exchange(pending, {});
    if (m.reset) {
        restore(false);
        desired = initial;
        rotated = zoomed = false;
    }
    if (m.dx || m.dy) {
        if (!rotated && !initial.free) desired.yaw = desired.pitch = 0;
        desired.free = rotated = true;
        desired.yaw = std::remainder(desired.yaw + m.dx * turn, 2.f * pi);
        // Skyrim's effective camera pitch is actor pitch minus freeRotation.y.
        desired.pitch = std::clamp(desired.pitch + m.dy * turn, who->pitch - maxPitch, who->pitch + maxPitch);
    }
    if (m.steps) {
        const float z = desired.currentZoom;
        // An already closer/farther view from another mod must not jump in
        // the opposite direction on the first wheel notch.
        desired.currentZoom = desired.targetZoom = std::clamp(z - zoomStep * m.steps,
            std::min(z, nearest), std::max(z, farLimit));
        zoomed = true;
    }
    // Reassert only the axes the user has taken over. Skyrim still computes
    // the camera transform, collisions and animation from its own state.
    if (rotated) {
        s.freeRotation = desired.free;
        s.yaw = desired.yaw;
        s.pitch = desired.pitch;
    }
    if (zoomed) {
        s.targetZoom = desired.targetZoom;
        s.currentZoom = desired.currentZoom;
    }
}
}
