#pragma once
#include <array>
#include <cstdint>
#include <string>
#include <string_view>

namespace cf {
struct Style {
    int preset = 0;
    std::array<float, 3> color{1,1,1}; // sRGB 0..1
    float strength = 0, detail = .88f;
    float roughness = -1, metallic = -1; // -1 = inherit
    float specular = 1, reflection = 1, grain = 0, normalStrength = 1;
    float textureScale = 1, textureAngle = 0, textureStrength = 1;
    std::string base, normal; // UTF-8 paths relative to textures/ColorForge/Live
    bool presetTint = false;
    bool replace = false; // Replace the pattern and tangent-space normals instead of layering them.
    bool operator==(const Style&) const = default;
};

struct Preset {
    std::string_view id, en, zh;
    float roughness, metallic, specular, grain;
    std::uint32_t tint; // 0xRRGGBB, 0 = none
};
extern const std::array<Preset,16> presets;
void applyPreset(Style& style, int index);
bool textureName(std::string_view name);
bool sameTexturePath(std::string_view a, std::string_view b);
bool valid(const Style& style);
bool editsSurface(const Style& style);
bool editsColor(const Style& style);

struct Key {
    std::uint32_t armor{}, addon{};
    std::string shape, diffuse;
    bool operator==(const Key&) const = default;
    auto operator<=>(const Key&) const = default;
};
struct Part {
    Key key;
    std::string label; // UTF-8
};
}
