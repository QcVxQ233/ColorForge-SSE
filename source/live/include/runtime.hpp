#pragma once
#include "platform.hpp"
#include "scene.hpp"
#include <atomic>
#include <memory>

namespace cf {
class Runtime {
public:
    Runtime(Settings settings, std::filesystem::path data);
    ~Runtime();
    bool initialize(Resolve addresses, std::uint32_t version, std::string& error);
    void session(bool playing, Looks data = {});
    struct Session { bool playing{}; Looks saved; };
    Session suspend();
    void revert();
    void beforeSave();
    void save(skse::Serialization&);
    bool input(Input* events, bool allowed, InputPacket* packet = nullptr);
    bool frame(Renderer& renderer); // Render thread. True requests one main-thread task.
    void sync();                   // SKSE task, game renderer lock held.
    void abort();
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
