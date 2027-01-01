#include "addresses.hpp"
#include "wardrobe.hpp"
#include <fstream>
#include <iostream>
#include <limits>
#include <stdexcept>

using namespace cf;
#define CHECK(x) do { if (!(x)) throw std::runtime_error("Failed: " #x); } while(0)

void records() {
    Key key{0xFE277925, 234, "Jacket", "衣服\\silk.dds"};
    Style s;
    s.color = {.25f, .5f, .2f};
    s.strength = .68f;
    s.textureStrength = .55f;
    s.textureAngle = -120;
    s.textureScale = .62f;
    s.base = "织纹/Jacquard.PNG";
    s.normal = "织纹/Jacquard_n.dds";
    for (int index = 0; index < 16; ++index) {
        s.replace = (index % 2 == 0);
        applyPreset(s, index);
        CHECK(valid(s) && s.preset == index && s.strength == .68f);
        auto data = encode(key, s);
        auto decoded = decode(data);
        CHECK(decoded && decoded->key == key && decoded->style == s);
        for (std::size_t n = 0; n < data.size(); ++n)
            CHECK(!decode(std::span{data}.first(n)));
        auto future = data;
        future.at(13 + key.shape.size() + key.diffuse.size()) = std::byte{4};
        CHECK(!decode(future));
        data.push_back({});
        CHECK(!decode(data));
        data[8] = std::byte{255};
        data[9] = std::byte{255};
        CHECK(!decode(data));
    }
    s.normalStrength = std::numeric_limits<float>::quiet_NaN();
    CHECK(!valid(s) && encode(key, s).empty());
    s.normalStrength = 1;
    s.roughness = -.5f;
    CHECK(!valid(s));
    s = {};
    CHECK(!editsSurface(s) && !editsColor(s));
    s.replace = true;
    CHECK(!editsSurface(s) && !editsColor(s));
    applyPreset(s, 8);
    CHECK(editsColor(s) && editsSurface(s) && s.color[0] == 245/255.f);
    CHECK(s.presetTint && decode(encode(key,s))->style == s);
    applyPreset(s,9);
    CHECK(s.presetTint && s.color[0] == 221/255.f);
    applyPreset(s,1);
    CHECK(!s.presetTint && s.strength == 0);
    for (auto path : {"../foo.dds", "/bar.dds", "t/../t.png", "a//b.dds", "t\\x.dds",
                      "C:/bad.dds", "remote:file.dds", "foo./bad.dds", "no.exe", "a\n.png"})
        CHECK(!textureName(path));
}

void fittings() {
    Wardrobe w;
    Part a{{123, 41, "cloth", "garment.dds"}, "上衣"};
    Part b{{124, 42, "trim", "garment.dds"}, "领口"};
    w.update({a,b});
    Style gold; applyPreset(gold, 8);
    Style silk; applyPreset(silk, 3);
    CHECK(!w.edit(gold));
    w.begin();
    CHECK(!w.select(-1) && !w.select(2) && w.edit(gold));
    CHECK(w.committed().empty() && w.dirty() && w.desired(a.key) == gold);
    CHECK(w.select(1) && w.edit(silk));
    w.compare(true);
    CHECK(w.current() == silk && w.desired(a.key) == gold && w.desired(b.key) == Style{});
    CHECK(w.changed(a.key) && w.changed(b.key));
    w.update({b});
    CHECK(w.missingEdits());
    w.update({b,a});
    CHECK(!w.missingEdits());
    CHECK(w.selection() == 0 && w.comparison());
    w.compare(false);
    w.commit();
    CHECK(w.committed().size() == 2 && w.desired(b.key) == silk);
    w.begin();
    CHECK(w.edit({}) && w.desired(b.key) == Style{});
    CHECK(!w.changed(a.key) && w.changed(b.key));
    w.update({a});
    CHECK(w.current() == gold);
    w.cancel();
    CHECK(w.desired(b.key) == silk);
    w.update({});
    CHECK(w.selection() == -1 && w.desired(a.key) == gold);
    w.update({b});
    w.begin();
    CHECK(w.edit({}));
    w.commit();
    CHECK(w.committed().size() == 1 && w.desired(b.key) == Style{});
    w.begin();
    w.load({});
    CHECK(!w.editing() && w.parts().empty() && w.desired(a.key) == Style{});
}

void database(const char* path) {
    Addresses a;
    CHECK(!a.parse({}));
    std::ifstream f(path, std::ios::binary | std::ios::ate);
    CHECK(f && f.tellg() > 0);
    std::vector<std::byte> bytes(static_cast<std::size_t>(f.tellg()));
    f.seekg(0);
    CHECK(f.read(reinterpret_cast<char*>(bytes.data()), bytes.size()));
    CHECK(a.parse(bytes));
    CHECK(a.offset(517014) == 0x2F26EF8 && a.offset(75461) == 0xD6A2B0);
    CHECK(a.offset(514642) == 0x02EC59B8 && a.offset(524557) == 0x0301D758);
    CHECK(a.offset(12193) == 0x1320F0);
    CHECK(a.offset(0) == 0);
    CHECK(a.offset(528103) == 0x03233508);
    bytes[12] = std::byte{98};
    CHECK(!a.parse(bytes) && !a.offset(517014));
    bytes[12] = std::byte{97};
    bytes.pop_back();
    CHECK(!a.parse(bytes));
    std::cout << "SE 1.5.97 Address Library verified\n";
}
int main(int argc, char** argv) {
    records();
    fittings();
    if (argc > 1) database(argv[1]);
    std::cout << "PASS style, co-save records, equipment, compare, commit, revert\n";
}
