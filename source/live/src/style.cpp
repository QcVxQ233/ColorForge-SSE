#include "style.hpp"
#include <algorithm>
#include <cmath>

namespace cf {
// Keep this table in the same order as studio/looks.py. tests/presets.py checks both editions.
const std::array<Preset, 16> presets{{
    {"original", "Original",       "原材质",   -1,    -1,     1,     0,     0},
    {"linen",    "Linen",          "麻布",     .84f,  0,      .46f,  .88f,  0xC2A782},
    {"cotton",   "Cotton",         "棉布",     .72f,  0,      .63f,  .38f,  0xE9E4D9},
    {"silk",     "Silk",           "丝绸",     .265f, .055f,  1.36f, .12f,  0xE7D3FC},
    {"velvet",   "Velvet",         "天鹅绒",   .59f,  .025f,  1.12f, .54f,  0x6B355D},
    {"leather",  "Leather",        "皮革",     .44f,  .015f,  .90f,  .67f,  0x7D4937},
    {"patent",   "Patent leather", "亮面皮革", .155f, .035f,  1.48f, .18f,  0x282333},
    {"metal",    "Metal",          "金属",     .285f, .96f,   1,     .09f,  0xA7B2C4},
    {"gold",     "Gold",           "黄金",     .235f, .97f,   1.10f, .07f,  0xF5BE5F},
    {"silver",   "Silver",         "白银",     .175f, .99f,   1.12f, .04f,  0xDDE5F2},
    {"rose_gold","Rose gold",      "玫瑰金",   .24f,  .94f,   1.06f, .08f,  0xF0B2A2},
    {"bronze",   "Brass",          "黄铜",     .395f, .88f,   .96f,  .15f,  0xC89746},
    {"steel",    "Black steel",    "黑钢",     .36f,  .93f,   1.09f, .16f,  0x555B68},
    {"matte",    "Matte",          "哑光",     .92f,  0,      .40f,  0,     0},
    {"satin",    "Satin",          "半光泽",   .425f, .02f,   .99f,  .035f, 0},
    {"mirror",   "Mirror",         "镜面",     .085f, 1,      1.12f, 0,     0xEBEFF5},
}};

void applyPreset(Style& style, int index) {
    if (index < 0 || index >= static_cast<int>(presets.size())) return;
    const auto& p = presets[index];
    if (style.presetTint) {
        style.color = {1,1,1};
        style.strength = 0;
        style.presetTint = false;
    }
    style.preset = index;
    style.roughness = p.roughness;
    style.metallic = p.metallic;
    style.specular = p.specular;
    style.grain = p.grain;
    style.normalStrength = style.reflection = 1;
    // Match looks.expanded: metal presets supply a default dye, never overwrite a user's dye.
    if (style.strength == 0 && p.tint && (p.id == "mirror" || (index >= 8 && index <= 12))) {
        for (int i = 0; i != 3; ++i)
            style.color[i] = float((p.tint >> ((2-i)*8)) & 255) / 255;
        style.strength = 1;
        style.presetTint = true;
    }
}

bool sameTexturePath(std::string_view a, std::string_view b) {
    auto lower = [](char c) { return c >= 'A' && c <= 'Z' ? char(c + 'a' - 'A') : c; };
    return std::ranges::equal(a, b, {}, lower, lower);
}

bool textureName(std::string_view name) {
    if (name.size() < 5 || name.size() > 512) return false;
    for (std::size_t start = 0;;) {
        const auto end = name.find('/', start);
        const auto component = name.substr(start, end-start);
        if (component.empty() || component.front() == '.' || component.back() == '.' ||
            component.back() == ' ' || component.size() > 255 ||
            component.find_first_of("\\:*?\"<>|") != std::string_view::npos ||
            std::ranges::any_of(component, [](unsigned char c){ return c < 32 || c == 127; }))
            return false;
        if (end == std::string_view::npos) break;
        start = end + 1;
    }
    std::string ext(name.substr(name.size()-4));
    for (auto& c : ext) if (c >= 'A' && c <= 'Z') c += 'a'-'A';
    return ext == ".dds" || ext == ".png";
}

bool valid(const Style& s) {
    auto unit = [](float x){ return x >= 0 && x <= 1; };
    auto scale = [](float x){ return x >= 0 && x <= 2; };
    return s.preset >= 0 && s.preset < int(presets.size()) &&
        std::ranges::all_of(s.color, unit) && unit(s.strength) && unit(s.detail) &&
        (s.roughness == -1 || unit(s.roughness)) && (s.metallic == -1 || unit(s.metallic)) &&
        scale(s.specular) && scale(s.reflection) && scale(s.normalStrength) && unit(s.grain) &&
        unit(s.textureStrength) && s.textureScale >= .05f && s.textureScale <= 8 &&
        s.textureAngle >= -180 && s.textureAngle <= 180 &&
        (s.base.empty() || textureName(s.base)) && (s.normal.empty() || textureName(s.normal));
}
bool editsSurface(const Style& s) {
    return s.preset != 0 || s.roughness >= 0 || s.metallic >= 0 || s.specular != 1 ||
        s.reflection != 1 || s.normalStrength != 1 || s.grain > 0 ||
        (!s.normal.empty() && s.textureStrength > 0);
}
bool editsColor(const Style& s) {
    return s.strength > 0 || (s.metallic > 0 && std::abs(s.specular*s.reflection - 1) > .00001f) ||
        (!s.base.empty() && s.textureStrength > 0);
}
}
