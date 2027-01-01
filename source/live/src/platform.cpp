#include "platform.hpp"
#include <algorithm>
#include <utility>
#include <fstream>
#include <shlobj.h>

namespace cf {
namespace fs = std::filesystem;
void log(std::string_view text) noexcept {
    try {
        // The same library is linked into tests. Never truncate a player's log from a test host.
        if (GetModuleHandleW(L"SkyrimSE.exe") != GetModuleHandleW(nullptr)) {
            OutputDebugStringA(std::string(text).c_str());
            return;
        }
        static std::mutex guard;
        std::lock_guard lock(guard);
        static const auto file = []() -> fs::path {
            wchar_t path[MAX_PATH]{};
            if (FAILED(SHGetFolderPathW(nullptr, CSIDL_PERSONAL, nullptr, 0, path))) return {};
            auto dir = fs::path(path) / "My Games" / "Skyrim Special Edition" / "SKSE";
            std::error_code ec;
            fs::create_directories(dir, ec);
            return dir / "ColorForgeLive.log";
        }();
        static std::ofstream out(file, std::ios::trunc);
        out << text << std::endl;
    } catch (...) {} // Logging is optional, including when the Documents directory is read-only.
}

Settings readSettings(const fs::path& path) {
    Settings out;
    const auto ini = fs::absolute(path);
    auto number = [&](const wchar_t* name, int fallback, int low, int high){
        const auto value = int(GetPrivateProfileIntW(L"Editor", name, fallback, ini.c_str()));
        return value >= low && value <= high ? value : fallback;
    };
    out.toggle = number(L"ToggleKey", 66, 2, 255);
    const int edge = number(L"TextureLimit", 2048, 512, 2048);
    if (edge == 512 || edge == 1024) out.textureLimit = static_cast<unsigned>(edge);
    out.mouseSpeed = number(L"MouseSpeed", 100, 50, 200) / 100.f;
    out.scale = number(L"UIScale", 100, 75, 150) / 100.f;
    out.invertY = number(L"InvertMouseY", 0, 0, 1) != 0;
    wchar_t language[32]{};
    GetPrivateProfileStringW(L"Editor", L"Language", L"zh-CN", language, 32, ini.c_str());
    out.chinese = _wcsicmp(language, L"en") != 0;
    return out;
}

constexpr std::uint32_t styleRecord = 0x4B4F4F4C; // LOOK
bool saveLooks(skse::Serialization& stream, const Looks& saved) {
    for (const auto& [key,style] : saved) {
        auto bytes = encode(key, style);
        if (bytes.empty() || !stream.write(styleRecord, 1, bytes.data(), std::uint32_t(bytes.size()))) return false;
    }
    return true;
}
Looks loadLooks(skse::Serialization& stream) {
    Looks saved;
    std::uint32_t type, version, length;
    std::array<std::byte, maxRecordBytes> data{};
    while (stream.next(&type, &version, &length)) {
        if (type != styleRecord || version != 1 || length > data.size() || saved.size() >= maxRecords) continue;
        if (stream.read(data.data(), length) != length) break;
        auto rec = decode(std::span{data}.first(length));
        if (!rec) continue;
        auto& key = rec->key;
        if (!stream.resolveForm(key.armor, &key.armor) ||
            (key.addon && !stream.resolveForm(key.addon, &key.addon)) || !validKey(key)) continue;
        saved.emplace(std::move(key), std::move(rec->style));
    }
    return saved;
}

void InputPacket::suppress(Input* previous, Input* event) {
    if (!previous) ++leading;
    else if (!links.empty() && links.back().previous == previous) links.back().next = event->next;
    else links.push_back({previous, event, event->next});
}

Input* InputPacket::forward(Input* head) noexcept {
    for (std::size_t i = 0; head && i < leading; ++i) head = head->next;
    for (auto& link : links) link.previous->next = link.next;
    applied = true;
    return head;
}

InputPacket::~InputPacket() {
    if (applied) for (auto& link : links) link.previous->next = link.original;
}

// The queue keeps only primitive values. Input objects expire after dispatch.
bool InputQueue::poll(Input* head, const Settings& cfg, bool canOpen, InputPacket* packet) {
    std::lock_guard guard(lock);
    if (!canOpen && open) {
        open = false;
        events = {{Signal::Close}};
    }
    bool filtered = false;
    Input* previous = nullptr;
    for (auto e=head; e; e=e->next) {
        bool consume = open && e->type != 4; // always deliver device connections
        if (e->type == 0) {
            auto* b = static_cast<Button*>(e);
            const bool down = b->value > 0;
            const int code = int(b->code);
            const bool wheel = e->device == 1 && (code == 8 || code == 9);
            const bool start = down && (b->held == 0 || wheel);
            const bool shortcut = e->device == 0 && (code == cfg.toggle || code == 1);
            const bool toggle = canOpen && start && shortcut && (open || code == cfg.toggle);
            if (toggle) {
                open = !open;
                events = {{open ? Signal::Toggle : Signal::Close}};
            }

            // A release belongs to whoever received the press, even across Esc,
            // a menu, or a UI close. A fresh press recovers from a lost key-up.
            const auto id = (std::uint64_t(e->device) << 32) | b->code;
            auto it = std::find(capturedButtons.begin(), capturedButtons.end(), id);
            const bool owned = start ? (open || toggle) : it != capturedButtons.end();
            if (down && owned) {
                if (it == capturedButtons.end()) capturedButtons.push_back(id);
            } else if (it != capturedButtons.end()) capturedButtons.erase(it);

            // Suppress gameplay repeats without turning a held attack into a UI click.
            consume = owned || (open && down);
            if (owned && open && !shortcut && events.size() < 1024 && (start || !down)) {
                if (e->device == 0) events.push_back({Signal::Key, code, down});
                else if (e->device == 1) {
                    if (code >= 0 && code < 5) events.push_back({Signal::Click, code, down});
                    if (down && wheel) events.push_back({Signal::Wheel, code == 8 ? 1 : -1});
                }
            }
        } else if (open && events.size() < 1024) {
            if (e->type == 1 && e->device == 1) {
                auto* mouse = static_cast<Mouse*>(e);
                events.push_back({Signal::Move, mouse->dx, mouse->dy});
            } else if (e->type == 2) {
                struct Character : Input { std::uint32_t character; };
                auto ch = static_cast<Character*>(e)->character;
                if (ch >= 32 && ch <= 126) events.push_back({Signal::Char, int(ch)});
            }
        }
        if (consume) {
            filtered = true;
            if (packet) packet->suppress(previous, e);
        } else previous = e;
    }
    return filtered;
}
std::vector<Signal> InputQueue::drain() {
    std::lock_guard guard(lock);
    return std::exchange(events, {});
}
void InputQueue::close() {
    std::lock_guard guard(lock);
    open = false;
    // Keep capturedButtons until their releases so the game sees no orphan key-ups.
    events.clear();
}
bool InputQueue::finishEdit() {
    std::lock_guard guard(lock);
    // A cancel or new F8 session may have arrived after the render callback
    // requested a main-thread save. Keep these events for the next frame.
    if (!open || std::ranges::any_of(events, [](auto e) { return e.type == Signal::Toggle; }))
        return false;
    open = false;
    events.clear();
    return true;
}
bool InputQueue::capturing() {
    std::lock_guard guard(lock);
    return open;
}
}
