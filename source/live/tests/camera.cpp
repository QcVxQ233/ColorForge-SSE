// Exercise the SE camera driver with mutable engine slots, without SKSE or D3D.
#include "../scene/camera.hpp"

#include <climits>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <numbers>

namespace {
using namespace cf;
using namespace cf::camera;
using Float = std::numeric_limits<float>;
constexpr float pi = std::numbers::pi_v<float>;
constexpr std::uint32_t playerHandle = 0x00a00123;

#define CHECK(x) do { if (!(x)) { \
    std::fprintf(stderr, "FAIL camera.cpp:%d: %s\n", __LINE__, #x); \
    std::exit(EXIT_FAILURE); \
} } while (0)

bool closeTo(float a, float b) { return std::abs(a - b) < 1e-5f; }

// Compare even the opaque bytes (e.g. savedZoomOffset, collision data, FOV).
template<class T> auto bytes(const T& value) {
    std::array<std::byte, sizeof(T)> copy;
    std::memcpy(copy.data(), &value, copy.size());
    return copy;
}

struct Game {
    PlayerCamera cam{};
    ThirdPerson third{};
    Player who{};
    SettingsList settings{};
    Orbit orbit;

    // Address Library returns the addresses of the slots, not today's occupants.
    static inline PlayerCamera* cameraSlot;
    static inline Player* playerSlot;
    static inline SettingsList* settingsSlot;
    static inline std::uint32_t handle;
    static inline unsigned handleCalls;
    static inline std::uint64_t missing;

    static void makeHandle(std::uint32_t& out, Player* player) {
        CHECK(player && player == playerSlot && (player->handleRefCount & 0x3ffu));
        ++handleCalls;
        out = handle;
    }
    static std::uintptr_t resolve(std::uint64_t se, std::uint64_t) {
        if (se == missing) return 0;
        switch (se) {
        case 514642: return reinterpret_cast<std::uintptr_t>(&cameraSlot);
        case 517014: return reinterpret_cast<std::uintptr_t>(&playerSlot);
        case 524557: return reinterpret_cast<std::uintptr_t>(&settingsSlot);
        case 12193: return reinterpret_cast<std::uintptr_t>(&makeHandle);
        default: return 0;
        }
    }

    Game() {
        cameraSlot = &cam;
        playerSlot = &who;
        settingsSlot = &settings;
        handleCalls = 0;
        missing = 0;
        cam.current = cam.third = &third;
        cam.target = handle = playerHandle;
        cam.idleTimer = 119.f;
        cam.rotation[12] = std::byte{1}; // allowAutoVanityMode at 0x160
        third.owner = &cam;
        third.id = 9;
        third.yaw = .3f;
        third.pitch = -.15f;
        third.targetZoom = .61f;
        third.currentZoom = .45f; // A zoom in progress must restore both values.
        std::ranges::fill(third.offsets, std::byte{0x53});
        who.handleRefCount = 1;
        who.pitch = .23f;
    }

    void start() {
        CHECK(orbit.bind(resolve, se1597));
        CHECK(!orbit.available());
        orbit.sync(true);
        CHECK(orbit.available());
    }
    void move(CameraMotion motion = {135, 54, 2}) {
        orbit.queue(motion);
        orbit.sync(true);
    }
};

void eligibility() {
    Game g;
    CHECK(!g.orbit.bind(nullptr, se1597));
    CHECK(!g.orbit.bind(Game::resolve, 0x01062920)); // AE
    for (auto id : {514642u, 517014u, 12193u}) {
        Game::missing = id;
        Orbit unbound;
        CHECK(!unbound.bind(Game::resolve, se1597));
        unbound.sync(true);
        CHECK(!unbound.available());
    }
    auto excluded = [](auto change) {
        Game w;
        change(w);
        const auto camera = bytes(w.cam);
        const auto state = bytes(w.third);
        CHECK(w.orbit.bind(Game::resolve, se1597));
        w.move();
        CHECK(!w.orbit.available());
        w.orbit.beforeSave();
        w.orbit.sync(false);
        CHECK(bytes(w.cam) == camera && bytes(w.third) == state);
    };
    excluded([](Game&) { Game::cameraSlot = nullptr; });
    excluded([](Game&) { Game::playerSlot = nullptr; });
    excluded([](Game&) { Game::handle = 0; });
    excluded([](Game& w) { w.who.handleRefCount = 0x400; });
    excluded([](Game& w) { w.cam.target ^= 1u << 21; }); // same index, different generation
    excluded([](Game& w) { w.cam.current = nullptr; });
    excluded([](Game& w) { w.cam.current = &w.who; }); // another camera state
    excluded([](Game& w) { w.cam.third = nullptr; });
    excluded([](Game& w) { w.cam.bowZoom = true; });
    excluded([](Game& w) { w.third.owner = nullptr; });
    excluded([](Game& w) { w.third.id = 8; });
    excluded([](Game& w) { w.third.leaving = true; });
    excluded([](Game& w) { w.third.yaw = Float::quiet_NaN(); });
    excluded([](Game& w) { w.third.pitch = Float::infinity(); });
    excluded([](Game& w) { w.who.pitch = Float::quiet_NaN(); });
    excluded([](Game& w) { w.third.currentZoom = -Float::infinity(); });
    excluded([](Game& w) { w.third.targetZoom = Float::quiet_NaN(); });
}

void motionAndSave() {
    Game g;
    const auto initial = bytes(g.third);
    const auto player = bytes(g.who);
    auto expectedCamera = g.cam;
    expectedCamera.idleTimer = 0;
    g.orbit.queue({99, 99, 8});
    g.start();
    CHECK(bytes(g.cam) == bytes(expectedCamera) && bytes(g.third) == initial);
    // Only sync touches the engine. Multiple rendered frames share one main task.
    g.orbit.queue({100, 60, 4});
    g.orbit.queue({35, -6, -2});
    CHECK(bytes(g.third) == initial);
    g.cam.idleTimer = 10;
    g.orbit.sync(true);
    CHECK(bytes(g.cam) == bytes(expectedCamera) && bytes(g.who) == player);
    CHECK(g.third.freeRotation && closeTo(g.third.yaw, pi / 4) && closeTo(g.third.pitch, pi / 10));
    CHECK(closeTo(g.third.currentZoom, .35f) && g.third.targetZoom == g.third.currentZoom);
    const auto preview = bytes(g.third);
    g.third.yaw = 0;
    g.third.freeRotation = false;
    g.third.targetZoom = .5f;
    g.orbit.sync(true); // counter engine recentering, no delta repeated
    CHECK(bytes(g.third) == preview && Game::handleCalls == 1);

    g.orbit.beforeSave();
    CHECK(bytes(g.third) == initial && g.orbit.available());
    g.orbit.sync(true);
    CHECK(bytes(g.third) == preview);
    g.orbit.queue({-25, -30, -6});
    g.orbit.end();
    CHECK(!g.orbit.available() && bytes(g.third) == preview);
    g.orbit.queue({250, 50, 5});
    g.orbit.sync(true); // F8 closed and reopened before the previous task ran
    CHECK(g.orbit.available() && bytes(g.third) == initial && Game::handleCalls == 2);
    g.move();
    CHECK(bytes(g.third) == preview);
    g.orbit.sync(false);
    CHECK(!g.orbit.available() && bytes(g.third) == initial);
    CHECK(bytes(g.who) == player && bytes(g.cam) == bytes(expectedCamera));
}

void limitsAndReset() {
    Game g;
    g.third.freeRotation = true;
    g.third.yaw = pi - .1f;
    const auto initial = bytes(g.third);
    g.start();
    g.move({54, Float::max(), INT_MAX});
    CHECK(closeTo(g.third.yaw, -pi + pi / 10 - .1f));
    CHECK(closeTo(g.third.pitch - g.who.pitch, 80.f * pi / 180));
    CHECK(g.third.currentZoom == -.2f);
    g.move({-54, -Float::max(), INT_MIN});
    CHECK(closeTo(g.third.yaw, pi - .1f));
    CHECK(closeTo(g.who.pitch - g.third.pitch, 80.f * pi / 180));
    CHECK(g.third.currentZoom == 1.f);

    g.orbit.queue({360, 180, INT_MAX});
    g.orbit.queue({.reset = true});
    g.orbit.queue({Float::quiet_NaN(), Float::infinity(), INT_MIN});
    g.move({0, 54, INT_MAX}); // bounded wheel events cancel, post-reset tilt remains
    CHECK(closeTo(g.third.yaw, pi - .1f) && closeTo(g.third.pitch, -.15f + pi / 10));
    CHECK(g.third.currentZoom == .45f && g.third.targetZoom == .61f);
    g.move({.reset = true});
    CHECK(bytes(g.third) == initial);
    g.move({540, 0});
    CHECK(closeTo(g.third.yaw, -.1f));
    g.orbit.sync(false);
    CHECK(bytes(g.third) == initial);
}

void zoomSettings() {
    auto nearest = [](float configured, float expected) {
        Game g;
        Setting empty{};
        Setting setting{};
        setting.name = "fMinCurrentZoom:Camera";
        setting.number = configured;
        Entry value{&setting, nullptr}, unnamed{&empty, &value};
        g.settings.first = {nullptr, &unnamed};
        g.start();
        g.move({.steps = 64});
        CHECK(g.third.currentZoom == expected && g.third.targetZoom == expected);
        g.move({.steps = -1});
        CHECK(closeTo(g.third.currentZoom, expected + .05f));
    };
    nearest(.15f, .15f);
    nearest(-.13f, -.13f);
    nearest(-1.f, -.2f);
    nearest(1.f, -.2f);
    nearest(Float::quiet_NaN(), -.2f);
    nearest(Float::infinity(), -.2f);
    for (int i = 0; i < 3; ++i) {
        Game g;
        if (i == 0) Game::missing = 524557;
        if (i == 1) Game::settingsSlot = nullptr;
        if (i == 2) g.settings.first.next = &g.settings.first;
        g.start();
        g.move({.steps = 64});
        CHECK(g.third.currentZoom == -.2f);
    }
    for (auto z : {-.4f, 1.2f}) {
        Game g;
        g.third.currentZoom = z;
        g.start();
        const int away = z < 0 ? 1 : -1;
        g.move({.steps = away});
        CHECK(g.third.currentZoom == z);
        g.move({.steps = -away});
        CHECK(closeTo(g.third.currentZoom, z + (z < 0 ? .05f : -.05f)));
    }
}

void ownership() {
    Game g;
    g.cam.target = 0; // No explicit camera target in this state.
    g.start();
    g.move({.steps = 1});
    g.third.yaw = .72f;
    g.orbit.sync(false);
    CHECK(g.third.yaw == .72f && g.third.currentZoom == .45f);
    g.orbit.sync(true);
    g.move({50, 0});
    g.third.currentZoom = .68f;
    g.orbit.sync(false);
    CHECK(g.third.yaw == .72f && g.third.currentZoom == .68f);

    g.orbit.sync(true);
    g.move();
    g.orbit.queue({10, 10, 1});
    g.cam.target = 42;
    g.third.pitch = -.93f; // other mod has already taken two fields
    g.third.targetZoom = .8f;
    g.orbit.sync(true);
    CHECK(!g.orbit.available() && g.third.yaw == .72f && !g.third.freeRotation);
    CHECK(g.third.pitch == -.93f && g.third.targetZoom == .8f && g.third.currentZoom == .68f);
    g.cam.target = playerHandle;
    const auto returned = bytes(g.third);
    g.orbit.sync(true);
    CHECK(g.orbit.available() && bytes(g.third) == returned);
    g.move();
    g.cam.current = &g.who;
    g.orbit.sync(true);
    CHECK(!g.orbit.available() && bytes(g.third) == returned);
    g.cam.current = &g.third;
    g.orbit.sync(true);
    g.move();
    g.cam.bowZoom = true;
    g.orbit.sync(true);
    CHECK(!g.orbit.available() && bytes(g.third) == returned);
}

void replacements() {
    for (int i = 0; i < 3; ++i) {
        Game g;
        g.start();
        g.move();
        Player other{};
        Game::playerSlot = &other;
        g.third.pitch = .81f;
        if (i == 0) g.orbit.beforeSave();
        else g.orbit.sync(i == 1);
        CHECK(g.third.pitch == .81f);
    }
    Game g;
    g.start();
    g.move();
    const auto old = bytes(g.third);
    ThirdPerson next = g.third;
    next.yaw = -.4f;
    g.cam.current = g.cam.third = &next;
    g.orbit.sync(true);
    CHECK(!g.orbit.available() && bytes(g.third) == old && next.yaw == -.4f);
    g.orbit.sync(true);
    g.move();
    const auto active = bytes(next);
    Game::cameraSlot = nullptr;
    g.orbit.sync(false);
    CHECK(!g.orbit.available() && bytes(next) == active);

    Game::cameraSlot = &g.cam;
    g.orbit.sync(true);
    g.move();
    g.orbit.queue({.reset = true});
    g.orbit.forget(); // load boundary invalidates any outstanding restoration
    CHECK(!g.orbit.available());
    next.pitch = .18f;
    const auto loaded = bytes(next);
    g.orbit.sync(true);
    g.orbit.sync(false);
    CHECK(bytes(next) == loaded);
}
}

int main() {
    eligibility();
    motionAndSave();
    limitsAndReset();
    zoomSettings();
    ownership();
    replacements();
    std::puts("PASS camera eligibility, motion, limits, save/restore and transitions");
}
