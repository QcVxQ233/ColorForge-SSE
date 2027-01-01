#pragma once

#include "style.hpp"

#include <algorithm>
#include <cmath>
#include <string>
#include <string_view>

namespace cf::scene::rules {

// Mirror the exclusions in studio/nif.py, with the additional runtime flags
// used by Community Shaders. Bit 55 from the NIF becomes bit 42 on load.
constexpr bool supported(std::uint32_t feature, std::uint64_t flags) {
    constexpr auto bit = [](int index) { return std::uint64_t{1} << index; };
    constexpr auto skip = bit(10) | bit(12) | bit(17) | bit(18) | bit(21) | bit(42) | bit(55);
    return feature <= 2 && !(flags & skip); // default, environment map, glow map
}

inline std::string lowercase(std::string_view value) {
    std::string out(value);
    for (auto& c : out) {
        if (c >= 'A' && c <= 'Z') c += 'a' - 'A';
    }
    return out;
}

inline std::string textureKey(std::string_view name) {
    auto path = lowercase(name);
    std::replace(path.begin(), path.end(), '/', '\\');
    path.erase(0, path.find_first_not_of(" \\"));
    if (path.starts_with("data\\")) path.erase(0, 5);
    if (path.starts_with("textures\\")) path.erase(0, 9);
    return path;
}

inline bool protectedTexture(std::string_view path) {
    if (path.empty()) return true;
    for (const auto* suffix : {"flat_n.dds", "flat_normal.dds", "collisioninvisible.dds", "blank.dds"})
        if (path.ends_with(suffix)) return true;
    for (const auto* keyword : {"actors\\character\\", "femalebody", "femalehands", "femalefeet",
                               "malebody", "malehands", "malefeet"})
        if (path.find(keyword) != std::string_view::npos) return true;
    return path.starts_with("pbr\\") || path.find("\\pbr\\") != std::string_view::npos;
}

inline bool protectedShape(std::string_view shape) {
    const auto s = lowercase(shape);
    for (const auto* keyword : {"virtualground", "virtualhead", "collision", "collider", "vagina", "_anus"})
        if (s.find(keyword) != std::string::npos) return true;
    for (const auto* prefix : {"cbbe", "bhunp", "3ba", "smpbody", "smp_body", "smp body",
                              "smpref", "smp_ref", "smp ref"})
        if (s.starts_with(prefix)) return true;
    return s == "body" || s == "hand" || s == "hands" || s == "feet" || s == "ref";
}

inline bool validText(std::string_view name) {
    return name.size() <= 1024 && std::ranges::none_of(name, [](unsigned char c) {
        return c < 32 || c == 127;
    });
}

// Normal alpha from the GPU already carries gloss intensity. Only adjust the
// Blinn lobe width, metal highlight RGB and existing environment map strength
// here. The original shader's specular settings survive a color-only change.
struct Highlight {
    std::array<float, 3> color;
    float power, scale;
};

inline bool editsHighlights(const Style& s) {
    return s.roughness >= 0 || s.metallic >= 0 || s.specular != 1 || s.reflection != 1;
}

inline Highlight highlight(Highlight original, const Style& s) {
    if (!editsHighlights(s)) return original;
    if (s.roughness >= 0) {
        const float r = std::max(s.roughness, .05f);
        original.power = std::clamp(2.f / (r*r) - 2.f, 1.f, 128.f);
    }
    if (!(original.scale > 0)) original.scale = 1;
    if (std::ranges::all_of(original.color, [](float c) { return c <= 0; }))
        original.color.fill(1);
    const float tint = std::max(0.f, s.metallic) * s.strength;
    for (std::size_t i = 0; i < 3; ++i)
        original.color[i] = std::lerp(original.color[i], s.color[i], tint);
    return original;
}
}
