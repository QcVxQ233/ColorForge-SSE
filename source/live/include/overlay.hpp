#pragma once
#include "editor.hpp"
#include "platform.hpp"
#include <memory>

namespace cf {
class Overlay {
public:
    explicit Overlay(std::filesystem::path fonts);
    ~Overlay();
    editor::Action draw(Renderer&, const Settings&, std::span<const Signal>, editor::View&);
    void resetInput();
private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
}
