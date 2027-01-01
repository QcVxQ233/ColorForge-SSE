// SKSE64 2.0.20 entry points and the two SE 1.5.97 frame callbacks.
// The game owns the plugin for its process lifetime. No additional window or launcher.
#include "addresses.hpp"
#include "runtime.hpp"
#include <array>
#include <cstring>
#include <fstream>
#include <limits>
#include <utility>

namespace cf {
namespace {
using namespace skse;
using Address = std::uintptr_t;
using Dispatch = void(*)(void*, Input* const*);
using StopTimer = void(*)(U32);
using RendererFn = void(*)(Renderer*);

struct Plugin {
    Runtime runtime;
    Tasks* jobs;
    Renderer* renderer{};
    MenuState** menu{};
    RendererFn lock{}, unlock{};
    Dispatch dispatch{};
    StopTimer stop{};
    std::atomic_bool scheduled{}, active{};
    Looks incoming;
    Runtime::Session previous;
    bool connected = false;

    Plugin(Settings cfg, const std::filesystem::path& data, Tasks* tasks)
        : runtime(cfg,data), jobs(tasks) {}
};

// Never destroy game-backed NiPointers during CRT teardown after the engine has gone away.
// A save transition releases them explicitly in the next SKSE task.
Plugin* plugin{};
Addresses db;
Address base{};
U32 imageSize{};
Address resolve(std::uint64_t id, std::uint64_t = 0) {
    auto offset = db.offset(id);
    return offset >= 4096 && offset < imageSize - 256 ? base + offset : 0;
}

bool loadDatabase(const std::filesystem::path& file) {
    auto game = GetModuleHandleW(L"SkyrimSE.exe");
    if (!game || game != GetModuleHandleW(nullptr)) return false;
    base = reinterpret_cast<Address>(game);
    auto* dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(game);
    auto* nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(base + dos->e_lfanew);
    imageSize = nt->OptionalHeader.SizeOfImage;
    if (imageSize < 4096) return false;
    std::ifstream stream(file, std::ios::binary | std::ios::ate);
    auto size = stream.tellg();
    if (size <= 0 || size > 16*1024*1024) return false;
    std::vector<std::byte> bytes(static_cast<std::size_t>(size));
    stream.seekg(0);
    return stream.read(reinterpret_cast<char*>(bytes.data()), size) && db.parse(bytes);
}

void inputDispatch(void* dispatcher, Input* const* events) noexcept {
    auto& p = *plugin;
    bool consumed = false;
    InputPacket packet;
    try {
        if (p.active) {
            auto* menu = *p.menu;
            const bool gameplay = menu && !menu->busy() && p.renderer->device &&
                p.renderer->context && p.renderer->swap && p.renderer->window &&
                p.renderer->window == GetForegroundWindow();
            consumed = p.runtime.input(events ? *events : nullptr, gameplay, &packet);
        }
    } catch (...) { p.runtime.abort(); }
    Input* forwarded = consumed ? packet.forward(*events) : nullptr;
    p.dispatch(dispatcher, consumed ? &forwarded : events);
}

struct MainTask final : Task {
    void Run() noexcept override {
        auto& p = *plugin;
        p.lock(p.renderer);
        try {
            p.runtime.sync();
        } catch (...) {
            log("Failed to update player equipment. Editor closed.");
            p.runtime.abort();
        }
        p.unlock(p.renderer);
        p.scheduled = false;
    }
    void Dispose() noexcept override { delete this; }
};

void endFrame(U32 timer) noexcept {
    auto& p = *plugin;
    p.stop(timer);
    if (!p.active) return;
    if (!p.renderer->device || !p.renderer->context || !p.renderer->swap) {
        p.runtime.abort();
        return;
    }
    try {
        // Some window modes stop dispatching input immediately on Alt-Tab,
        // while frames are still being presented and a button is held.
        if (!p.renderer->window || p.renderer->window != GetForegroundWindow())
            p.runtime.input(nullptr, false);
        if (p.runtime.frame(*p.renderer) && !p.scheduled.exchange(true)) {
            auto* job = new (std::nothrow) MainTask;
            if (job) p.jobs->add(job);
            else p.scheduled = false;
        }
    } catch (...) {
        log("Failed to render the editor. Closing it to restore input.");
        p.runtime.abort();
    }
}

// Use SKSE's branch pool and the established SKSE five-byte call convention.
// Only the input dispatcher and renderer end timer are redirected. Existing SKSE
// plugins on either call remain in the chain. Unsupported call layouts fail closed.
struct GameCall {
    std::byte* site;
    std::int32_t previous{}, next{};

    bool prepare(std::byte* branch, Address callback) {
        if (!site || *site != std::byte{0xE8}) return false;
        const auto delta = reinterpret_cast<std::intptr_t>(branch) -
                           reinterpret_cast<std::intptr_t>(site + 5);
        if (!std::in_range<std::int32_t>(delta)) return false;
        next = static_cast<std::int32_t>(delta);
        std::memcpy(&previous, site+1, 4);
        const std::array<unsigned char,6> relay{0xFF,0x25,0,0,0,0};
        std::memcpy(branch, relay.data(), relay.size());
        std::memcpy(branch+relay.size(), &callback, sizeof(callback));
        return true;
    }
    Address original() const { return reinterpret_cast<Address>(site+5) + previous; }
};

bool connect(Plugin& p, std::byte* branch) {
    if (!branch || !resolve(67315) || !resolve(75461)) return false;
    GameCall input{reinterpret_cast<std::byte*>(resolve(67315) + 0x7B)};
    GameCall render{reinterpret_cast<std::byte*>(resolve(75461) + 0x09)};
    if (!input.prepare(branch, reinterpret_cast<Address>(inputDispatch)) ||
        !render.prepare(branch+14, reinterpret_cast<Address>(endFrame))) return false;
    p.dispatch = reinterpret_cast<Dispatch>(input.original());
    p.stop = reinterpret_cast<StopTimer>(render.original());
    DWORD inputProtection{}, renderProtection{}, ignored{};
    if (!VirtualProtect(input.site, 5, PAGE_EXECUTE_READWRITE, &inputProtection)) return false;
    const bool ok = VirtualProtect(render.site, 5, PAGE_EXECUTE_READWRITE, &renderProtection) != 0;
    if (ok) {
        std::memcpy(input.site+1, &input.next, 4);
        std::memcpy(render.site+1, &render.next, 4);
        VirtualProtect(render.site, 5, renderProtection, &ignored);
        FlushInstructionCache(GetCurrentProcess(), render.site, 5);
        FlushInstructionCache(GetCurrentProcess(), input.site, 5);
        FlushInstructionCache(GetCurrentProcess(), branch, 28);
    }
    VirtualProtect(input.site, 5, inputProtection, &ignored);
    return ok;
}

void message(Message* m) noexcept {
    auto& p = *plugin;
    if (!p.connected || !m) return;
    try {
        switch (m->type) {
        case dataLoaded:
            p.active = true;
            log("Ready. Load a save or start a new game to use ColorForge Live.");
            break;
        case saveGame:
            p.runtime.beforeSave();
            break;
        case preLoadGame:
            p.previous = p.runtime.suspend();
            p.incoming.clear();
            break;
        case postLoadGame:
            if (m->data) {
                const auto count = p.incoming.size();
                p.runtime.session(true, std::move(p.incoming));
                log("Loaded saved outfit parts: " + std::to_string(count));
            } else {
                p.runtime.session(p.previous.playing, std::move(p.previous.saved));
                log("Game load failed. Restored the previous ColorForge session.");
            }
            p.previous = {};
            p.incoming.clear();
            break;
        case newGame:
            p.previous = {};
            p.incoming.clear();
            p.runtime.session(true);
            break;
        default: break;
        }
    } catch (...) { log("SKSE session transition failed."); }
}
void revert(Serialization*) noexcept {
    plugin->incoming.clear();
    plugin->runtime.revert();
}
void save(Serialization* stream) noexcept {
    try { plugin->runtime.save(*stream); }
    catch (...) { log("Could not save ColorForge records."); }
}
void load(Serialization* stream) noexcept {
    try { plugin->incoming = loadLooks(*stream); }
    catch (...) { plugin->incoming.clear(); log("Invalid ColorForge records skipped."); }
}

bool compatible(const Interface* s) {
    return s && !s->isEditor && s->runtimeVersion == se1597 && s->skseVersion == skse2020;
}
bool install(const Interface* s) {
    if (!compatible(s) || !s->query || !s->handle || plugin) return false;
    auto* jobs = static_cast<Tasks*>(s->query(tasks));
    auto* messages = static_cast<Messaging*>(s->query(messaging));
    auto* stream = static_cast<Serialization*>(s->query(serialization));
    auto* pool = static_cast<Trampoline*>(s->query(trampoline));
    if (!jobs || jobs->version < 2 || !jobs->add || !messages || messages->version < 2 ||
        !messages->listen || !stream || stream->version < 4 || !stream->id || !stream->onRevert ||
        !stream->onSave || !stream->onLoad || !stream->write || !stream->next ||
        !stream->read || !stream->resolveForm || !pool || pool->version < 1 || !pool->branchPool) {
        log("Required SKSE 2.0.20 plugin interfaces unavailable.");
        return false;
    }
    const auto handle = s->handle();
    if (handle == std::numeric_limits<Handle>::max()) {
        log("No valid SKSE plugin handle.");
        return false;
    }
    std::array<wchar_t,32768> executable{};
    auto length = GetModuleFileNameW(nullptr, executable.data(), DWORD(executable.size()));
    if (!length || length == executable.size()) return false;
    const auto data = std::filesystem::path(executable.data()).parent_path() / L"Data";
    const auto plugins = data / "SKSE/Plugins";
    if (!loadDatabase(plugins / databaseName)) {
        log("Expected SkyrimSE.exe and Data/SKSE/Plugins/version-1-5-97-0.bin (Address Library SE).");
        return false;
    }
    auto state = std::make_unique<Plugin>(readSettings(plugins/"ColorForgeLive.ini"), data, jobs);
    state->renderer = reinterpret_cast<Renderer*>(resolve(524907));
    state->menu = reinterpret_cast<MenuState**>(resolve(514178));
    state->lock = reinterpret_cast<RendererFn>(resolve(75458));
    state->unlock = reinterpret_cast<RendererFn>(resolve(75459));
    std::string error;
    if (!state->renderer || !state->menu || !state->lock || !state->unlock ||
        !state->runtime.initialize(resolve, s->runtimeVersion, error)) {
        log("Unsupported Address Library. " + error);
        return false;
    }
    auto* relay = static_cast<std::byte*>(pool->branchPool(handle, 28));
    if (!relay || !messages->listen(handle, "SKSE", message)) {
        log("SKSE callback registration failed.");
        return false;
    }
    plugin = state.get();
    if (!connect(*state, relay)) {
        // SKSE has already registered a callback; keep the module loaded but inert.
        state.release();
        log("Conflicting input or render hook. ColorForge disabled.");
        return true;
    }
    state->connected = true;
    state.release();
    stream->id(handle, 0x564C4643); // CFLV
    stream->onRevert(handle, revert);
    stream->onLoad(handle, load);
    stream->onSave(handle, save);
    log("ColorForge Live " COLORFORGE_VERSION " loaded for Skyrim SE 1.5.97.");
    return true;
}
}
}

extern "C" __declspec(dllexport) bool SKSEPlugin_Query(const cf::skse::Interface* skse, cf::skse::Info* info) noexcept {
    if (!info) return false;
    *info = {1, "ColorForgeLive", 2};
    return cf::compatible(skse);
}

extern "C" __declspec(dllexport) bool SKSEPlugin_Load(const cf::skse::Interface* skse) noexcept {
    try { return cf::install(skse); }
    catch (...) { cf::log("ColorForge failed to initialize."); return false; }
}
