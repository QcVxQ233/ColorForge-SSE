#pragma once
// Public SKSE64 2.0.20 plugin API. Only the portions used by this plugin.
#include <cstddef>
#include <cstdint>

namespace cf::skse {
using U32 = std::uint32_t;
using Handle = U32;
enum : U32 { serialization = 3, tasks = 4, messaging = 5, trampoline = 7 };
enum : U32 { postLoad = 0, preLoadGame = 2, postLoadGame = 3, saveGame = 4, newGame = 7, dataLoaded = 8 };
struct Info {
    U32 version;
    const char* name;
    U32 pluginVersion;
};
struct Interface {
    U32 skseVersion, runtimeVersion, editorVersion, isEditor;
    void* (*query)(U32);
    Handle (*handle)();
};
struct Message {
    const char* sender;
    U32 type, length;
    void* data;
};
struct Messaging {
    U32 version;
    bool (*listen)(Handle, const char*, void(*)(Message*));
};
struct Task {
    virtual void Run() = 0;
    virtual void Dispose() = 0;
};
struct Tasks {
    U32 version;
    void (*add)(Task*);
};
struct Trampoline {
    U32 version;
    void* (*branchPool)(Handle, std::size_t);
};
struct Serialization {
    using Callback = void(*)(Serialization*);
    U32 version;
    void (*id)(Handle, U32);
    void (*onRevert)(Handle, Callback);
    void (*onSave)(Handle, Callback);
    void (*onLoad)(Handle, Callback);
    void (*onDelete)(Handle, void(*)(std::uint64_t));
    bool (*write)(U32, U32, const void*, U32);
    bool (*open)(U32, U32);
    bool (*append)(const void*, U32);
    bool (*next)(U32*, U32*, U32*);
    U32 (*read)(void*, U32);
    bool (*resolveHandle)(std::uint64_t, std::uint64_t*);
    bool (*resolveForm)(U32, U32*);
};
static_assert(sizeof(Info)==24 && offsetof(Message, data)==16 && offsetof(Serialization, resolveForm)==96);
}
