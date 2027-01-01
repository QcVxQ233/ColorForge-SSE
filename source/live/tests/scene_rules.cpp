#include "../scene/rules.hpp"

#include <cstdio>
#include <cstdlib>

namespace {
using namespace cf;
using namespace cf::scene::rules;

void check(bool passed, const char* name) {
    if (!passed) {
        std::fprintf(stderr, "FAIL: %s\n", name);
        std::exit(EXIT_FAILURE);
    }
}
}

int main() {
    static_assert(supported(0, 0) && supported(1, 0x80) && supported(2, 3));
    for (const auto feature : {3,4,5,6,7,11,16,19})
        check(!supported(feature, 0), "excluded shader");
    for (const auto index : {10,12,17,18,21,42,55})
        check(!supported(0, std::uint64_t{1} << index), "excluded shader flag");
    for (auto name : {"3BA", "cbbe.001", "CBBE Body", "bhunp_2", "VirtualGround", "Body",
                      "Hands", "Hand", "Feet", "Ref", "SleeveCollider", "SMP_Ref", "smp body"})
        check(protectedShape(name), name);
    for (auto name : {"Dress", "Body strap", "Foot armor", "Fingerless Gloves", "手套", "Belt"})
        check(!protectedShape(name), name);
    for (auto name : {"", "Flat_N.dds", "Data/Textures/Actors/Character/Outfit.dds",
                      "textures/PBR/Armor/A.dds", "Base/FemaleHands_1.dds", "A/Blank.dds"})
        check(protectedTexture(textureKey(name)), name);
    check(textureKey("Data/Textures/ArmOr/甲.DdS") == "armor\\甲.dds", "canonical path");
    check(!protectedTexture(textureKey("armor/iron/boots.dds")), "clothing path");
    check(validText("甲#2") && !validText("name\n") && !validText(std::string(1025, 'x')),
          "persistent key bounds");

    const Highlight raw{{.2f, .3f, .4f}, 33.f, .55f};
    Style dye;
    dye.strength = .7f;
    auto h = highlight(raw, dye);
    check(h.color == raw.color && h.power == raw.power && h.scale == raw.scale, "color-only");
    applyPreset(dye, 8); // Gold
    dye.color = {1, .5f, .3f};
    h = highlight(raw, dye);
    check(h.power > 1 && h.scale == raw.scale && h.color[0] > .2f && h.color[2] < .4f, "metallic");
    Style velvet;
    applyPreset(velvet, 4);
    check(highlight(raw, velvet).power < h.power, "velvet is broader than gold");
    for (int i = 0; i <= 100; ++i) {
        dye.roughness = i / 100.f;
        const auto width = highlight(raw, dye).power;
        check(width >= 1 && width <= 128, "bounded glossiness");
    }
    std::puts("PASS scene eligibility, protected shapes, texture keys and vanilla highlights");
}
