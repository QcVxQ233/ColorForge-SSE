#pragma once
#include "addresses.hpp"
#include "engine.hpp"
#include "gestures.hpp"

namespace cf::camera {
using scene::engine::Player;

// Skyrim SE 1.5.97, PlayerCamera and ThirdPersonState (SKSE 2.0.20 /
// CommonLibSSE-NG). The game owns both the slots and their contents.
struct ThirdPerson;
struct PlayerCamera {
    std::byte header[0x28];
    void* current;
    std::byte camera[0x0c];
    std::uint32_t target;
    std::byte states[0xc0];
    ThirdPerson* third; // cameraStates[9]
    std::byte other[0x48];
    float idleTimer;
    std::byte rotation[0x0d];
    bool bowZoom;
    std::byte tail[6];
};
struct ThirdPerson {
    std::byte header[0x10];
    PlayerCamera* owner;
    std::uint32_t id;
    std::byte handler[0x58];
    float targetZoom, currentZoom;
    std::byte offsets[0x58];
    float yaw, pitch; // freeRotation, radians relative to the player
    bool freeRotation, leaving;
    std::byte tail[10];
};
static_assert(offsetof(PlayerCamera, current) == 0x28 && offsetof(PlayerCamera, target) == 0x3c);
static_assert(offsetof(PlayerCamera, third) == 0x100 && offsetof(PlayerCamera, idleTimer) == 0x150);
static_assert(offsetof(PlayerCamera, bowZoom) == 0x161 && sizeof(PlayerCamera) == 0x168);
static_assert(offsetof(ThirdPerson, owner) == 0x10 && offsetof(ThirdPerson, id) == 0x18);
static_assert(offsetof(ThirdPerson, targetZoom) == 0x74 && offsetof(ThirdPerson, currentZoom) == 0x78);
static_assert(offsetof(ThirdPerson, yaw) == 0xd4 && offsetof(ThirdPerson, pitch) == 0xd8);
static_assert(offsetof(ThirdPerson, freeRotation) == 0xdc && offsetof(ThirdPerson, leaving) == 0xdd);
static_assert(sizeof(ThirdPerson) == 0xe8);

// Read only the game's existing camera minimum, including profile/INI overrides.
struct Setting {
    std::byte table[8];
    float number;
    std::byte padding[4];
    const char* name;
};
struct Entry { const Setting* value; const Entry* next; };
struct SettingsList { std::byte header[0x118]; Entry first; };
static_assert(offsetof(SettingsList, first) == 0x118 && offsetof(Setting, name) == 0x10);

class Orbit {
public:
    bool bind(Resolve resolve, std::uint32_t runtime);
    bool available() const { return state && !ending; }
    // Render thread, protected by Runtime's mutex. Neither touches the game.
    void queue(CameraMotion motion);
    void end();
    // Game thread. Re-read the engine slots and check identity before any write.
    void sync(bool editing);
    void beforeSave();
    void forget();
private:
    PlayerCamera** camera{};
    Player** player{};
    SettingsList** settings{};
    void (*makeHandle)(std::uint32_t&, Player*){};
    std::uintptr_t owner{}, state{}, actor{};
    std::uint32_t target{};
    struct View {
        float yaw, pitch, targetZoom, currentZoom;
        bool free;
    } initial{}, desired{};
    float nearest{};
    bool rotated{}, zoomed{}, ending{};
    CameraMotion pending{};

    float minimum() const;
    void restore(bool leaving);
    bool same(const PlayerCamera& cam, const Player& who) const;
};
}
