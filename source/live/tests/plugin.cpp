// Exercise the actual shipping DLL. An ordinary host must never be mistaken for Skyrim.
#include "addresses.hpp"
#include "skse.hpp"
#include <windows.h>
#include <cstring>
#include <cstdio>

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "Failed: %s\n", #x); return 1; } } while(false)
int main() {
    using namespace cf;
    HMODULE module = LoadLibraryW(L"ColorForgeLive.dll");
    CHECK(module);
    auto query = reinterpret_cast<bool(*)(const skse::Interface*, skse::Info*)>(
        GetProcAddress(module, "SKSEPlugin_Query"));
    auto load = reinterpret_cast<bool(*)(const skse::Interface*)>(
        GetProcAddress(module, "SKSEPlugin_Load"));
    CHECK(query && load);
    skse::Info info{};
    skse::Interface s{skse2020, se1597, 0, 0, nullptr, nullptr};
    CHECK(!query(nullptr, &info) && !query(&s, nullptr) && !load(nullptr));
    CHECK(query(&s, &info));
    CHECK(info.version == 1 && info.pluginVersion == 2 && std::strcmp(info.name, "ColorForgeLive") == 0);
    CHECK(!load(&s));
    s.runtimeVersion = 0x01064920;
    CHECK(!query(&s, &info) && !load(&s));
    s.runtimeVersion = se1597;
    s.isEditor = 1;
    CHECK(!query(&s, &info) && !load(&s));
    s.isEditor = 0;
    s.skseVersion = 0x02000120;
    CHECK(!query(&s, &info) && !load(&s));
    s.skseVersion = skse2020;
    s.query = +[](std::uint32_t) -> void* {return nullptr;};
    s.handle = +[]() -> std::uint32_t {return 1;};
    CHECK(!load(&s));
    // Enter the real loader with each required interface. A partial or
    // mismatched SDK must be rejected before the plugin asks for a handle.
    static unsigned handles{}, callbacks{};
    static skse::Handle handle = 0xFFFFFFFF;
    static skse::Tasks jobs{2, +[](skse::Task*) { ++callbacks; }};
    static skse::Messaging bus{2, +[](skse::Handle, const char*, void(*)(skse::Message*)) {
        ++callbacks; return true;
    }};
    static skse::Trampoline pool{1, +[](skse::Handle, std::size_t) -> void* {
        ++callbacks; return nullptr;
    }};
    static skse::Serialization stream{};
    stream.version=4;
    stream.id=+[](skse::Handle, skse::U32) { ++callbacks; };
    stream.onRevert=stream.onLoad=stream.onSave=+[](skse::Handle, skse::Serialization::Callback) {
        ++callbacks;
    };
    stream.write=+[](skse::U32, skse::U32, const void*, skse::U32) { return false; };
    stream.next=+[](skse::U32*, skse::U32*, skse::U32*) { return false; };
    stream.read=+[](void*, skse::U32) -> skse::U32 { return 0; };
    s.query=+[](skse::U32 id) -> void* {
        switch (id) {
        case 3: return &stream;
        case 4: return &jobs;
        case 5: return &bus;
        case 7: return &pool;
        default: return nullptr;
        }
    };
    s.handle=+[] { ++handles; return handle; };
    CHECK(!load(&s) && !handles && !callbacks); // missing FormID resolution
    stream.resolveForm=+[](skse::U32, skse::U32*) { return false; };
    pool.version=0;
    CHECK(!load(&s) && !handles && !callbacks);
    pool.version=1;
    CHECK(!load(&s) && handles==1 && !callbacks); // invalid SKSE handle
    handle=1;
    CHECK(!load(&s) && handles==2 && !callbacks); // complete interface, ordinary host
    CHECK(FreeLibrary(module));
    std::puts("PASS actual DLL load, SE query, missing SKSE interfaces, wrong version and editor rejection");
}
