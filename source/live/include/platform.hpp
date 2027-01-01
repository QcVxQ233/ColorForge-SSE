#pragma once
#include "skse.hpp"
#include "wardrobe.hpp"
#include <filesystem>
#include <d3d11.h>
#include <mutex>

namespace cf {
struct Settings {
    int toggle = 66;
    bool chinese = true;
    float mouseSpeed = 1, scale = 1;
    bool invertY = false;
    unsigned textureLimit = 2048;
};
void log(std::string_view text) noexcept;
Settings readSettings(const std::filesystem::path& path);
bool saveLooks(skse::Serialization& stream, const Looks& saved);
Looks loadLooks(skse::Serialization& stream);

struct Renderer {
    std::byte padding[0x48];
    ID3D11Device* device;
    ID3D11DeviceContext* context;
    HWND window;
    std::byte dimensions[0x10];
    IDXGISwapChain* swap;
};
static_assert(offsetof(Renderer, swap) == 0x70);
struct MenuState {
    std::byte unused[0x160];
    std::uint32_t pauses, items, disablePause, allowSave, showCursor, custom, app;
    bool modal;
    bool busy() const { return pauses || items || app || modal || showCursor || disablePause; }
};
struct Input {
    void* table;
    std::uint32_t device, type;
    Input* next;
};
struct Button : Input {
    void* event;
    std::uint32_t code, padding;
    float value, held;
};
struct Mouse : Input {
    void* event;
    std::uint32_t code, padding;
    std::int32_t dx, dy;
};
static_assert(sizeof(Input)==24 && sizeof(Button)==48 && sizeof(Mouse)==48);
struct Signal {
    enum Type { Toggle, Close, Move, Click, Wheel, Key, Char };
    Type type;
    int code=0, value=0;
};
// One stack object per synchronous dispatch. The game owns every event.
// Mixed packets need temporary links around captured runs, restored on return.
class InputPacket {
public:
    InputPacket() = default;
    InputPacket(const InputPacket&) = delete;
    InputPacket& operator=(const InputPacket&) = delete;
    ~InputPacket();
    Input* forward(Input* head) noexcept;
private:
    friend class InputQueue;
    void suppress(Input* previous, Input* event);
    struct Link { Input* previous; Input* original; Input* next; };
    std::vector<Link> links;
    std::size_t leading = 0;
    bool applied = false;
};
class InputQueue {
public:
    bool poll(Input* head, const Settings&, bool canOpen, InputPacket* packet = nullptr);
    std::vector<Signal> drain();
    void close();
    bool finishEdit();
    bool capturing();
private:
    std::mutex lock;
    bool open = false;
    std::vector<std::uint64_t> capturedButtons;
    std::vector<Signal> events;
};
}
