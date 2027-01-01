#include "gpu_fixture.hpp"
#include "textures.hpp"
#include <objbase.h>
#include <chrono>
#include <fstream>
#include <thread>

using namespace cf;
using namespace cf::gpu_test;
namespace fs = std::filesystem;

namespace {
struct Scratch {
    fs::path path;
    Scratch() {
        GUID id{};
        wchar_t folder[40]{};
        CHECK(SUCCEEDED(CoCreateGuid(&id)) && StringFromGUID2(id, folder, 40));
        path = fs::temp_directory_path() / folder;
        CHECK(fs::create_directory(path));
    }
    ~Scratch() {
        std::error_code ec;
        fs::remove_all(path, ec);
    }
};

using Bytes = std::vector<std::uint8_t>;

void write(const fs::path& file, const Bytes& data) {
    std::ofstream stream(file, std::ios::binary);
    CHECK(stream.write(reinterpret_cast<const char*>(data.data()), std::streamsize(data.size())));
}

void word(Bytes& data, std::size_t at, UINT value) {
    CHECK(data.size() >= at + 4);
    std::memcpy(data.data() + at, &value, sizeof(value));
}

Bytes header(UINT mips = 1) {
    Bytes data(128);
    std::memcpy(data.data(), "DDS ", 4);
    word(data, 4, 124);
    word(data, 8, mips > 1 ? 0x21007 : 0x1007);
    word(data, 12, 4);
    word(data, 16, 4);
    word(data, 28, mips);
    word(data, 76, 32);
    word(data, 108, mips > 1 ? 0x401008 : 0x1000);
    return data;
}

Bytes uncompressed() {
    auto d = header(3);
    word(d, 80, 0x41);
    word(d, 88, 32);
    word(d, 92, 0xff);
    word(d, 96, 0xff00);
    word(d, 100, 0xff0000);
    word(d, 104, 0xff000000);
    d.resize(128 + (16 + 4 + 1) * 4);
    for (int i = 0; i < 21; ++i) {
        const UINT color = i < 16 ? 0x61ffffff : i < 20 ? 0xff332211 : 0xff771122;
        word(d, 128 + 4*i, color);
    }
    return d;
}

Bytes compressed(UINT format) {
    auto d = header();
    word(d, 80, 4);
    if (format == DXGI_FORMAT_BC1_UNORM) {
        std::memcpy(d.data() + 84, "DXT1", 4);
        d.resize(136);
        d[129] = 0xf8; // RGB565 red endpoint, all indices zero
    } else {
        std::memcpy(d.data() + 84, "DX10", 4);
        d.resize(148 + 16);
        word(d, 128, format);
        word(d, 132, 3); // TEXTURE2D
        word(d, 140, 1); // one slice
        if (format == DXGI_FORMAT_BC5_UNORM) {
            d[148] = 204;
            d[156] = 128;
        } else {
            d[148] = 64; // BC7 mode 6
        }
    }
    return d;
}

View load(Fixture& f, Textures& textures, const std::string& name) {
    std::string error = "old error";
    auto view = textures.get(f.device.Get(), name, error);
    if (!view) throw std::runtime_error(error);
    CHECK(error.empty());
    return view;
}

void poll(const auto& ready) {
    using namespace std::chrono;
    const auto deadline = steady_clock::now() + seconds(10);
    while (!ready()) {
        CHECK(steady_clock::now() < deadline);
        std::this_thread::sleep_for(milliseconds(1));
    }
}

void switching(Fixture& f, const fs::path& directory) {
    Textures textures(directory);
    textures.refresh();
    auto* device = f.device.Get();
    std::string error = "previous error";
    // Abandon two preview pairs, then poll all four currently selected maps each frame.
    for (const auto* name : {"Brushed.png", "Brushed_n.png", "Lattice.png", "Lattice_n.png"})
        CHECK(!textures.request(device, name, error) && error.empty());
    const std::array active{"Twill.png", "Twill_n.png", "Quilt.png", "Quilt_n.png"};
    for (auto name : active) CHECK(!textures.request(device, name, error) && error.empty());
    std::array<View, active.size()> views;
    poll([&] {
        for (std::size_t i=0; i<active.size(); ++i) {
            if (views[i]) continue;
            views[i] = textures.request(device, active[i], error);
            CHECK(error.empty());
        }
        return std::ranges::all_of(views, [](const View& view) { return view.Get() != nullptr; });
    });
    Textures reference(directory);
    reference.refresh();
    for (std::size_t i=0; i<active.size(); ++i) {
        CHECK(textures.request(device, active[i], error).Get() == views[i].Get() && error.empty());
        CHECK(load(f, textures, active[i]).Get() == views[i].Get());
        CHECK(f.read(views[i]) == f.read(load(f, reference, active[i])));
    }
    // Exercise stop while queued or decoding, and while idle (at function exit).
    for (int i=0; i<4; ++i) {
        Textures transient(directory);
        transient.refresh();
        for (auto name : active) CHECK(!transient.request(device, name, error) && error.empty());
    }
}

void bundled(Fixture& f, const fs::path& directory) {
    Textures textures(directory);
    textures.refresh();
    CHECK(std::ranges::is_sorted(textures.names()));
    auto white = f.texture(256, 256, Image(256*256, {255,255,255,117}));
    for (std::string name : {"Brushed", "Lattice", "Quilt", "Twill"}) {
        Style s;
        s.base = name + ".png";
        s.normal = name + "_n.png";
        auto base = load(f, textures, s.base);
        auto normal = load(f, textures, s.normal);
        CHECK(base.Get() == load(f, textures, s.base).Get());
        auto expected = f.read(base);
        auto expectedNormal = f.read(normal);
        CHECK(expected.size() == 256*256 && expectedNormal.size() == expected.size());
        auto mixed = f.bake({white.Get(), nullptr, base.Get(), normal.Get()}, s);
        auto actual = f.read(mixed.base);
        auto relief = f.read(mixed.normal);
        CHECK(actual.size() == expected.size() && relief.size() == actual.size());
        CHECK(std::ranges::any_of(actual, [&](Pixel p) { return p != actual.front(); }));
        CHECK(std::ranges::any_of(relief, [&](Pixel p) { return p != relief.front(); }));
        for (std::size_t i = 0; i < actual.size(); ++i) {
            expected[i][3] = 117;
            expectedNormal[i][3] = 115;
            nearPixel(actual[i], expected[i], 1);
            nearPixel(relief[i], expectedNormal[i], 2);
        }
    }
}

void custom(Fixture& f) {
    Scratch scratch;
    const auto& root = scratch.path;
    fs::create_directory(root / u8"织物");
    write(root / u8"织物/衬里.DDS", uncompressed());
    write(root / "red.dds", compressed(DXGI_FORMAT_BC1_UNORM));
    write(root / "grain.dds", compressed(DXGI_FORMAT_BC5_UNORM));
    write(root / "bc7.dds", compressed(DXGI_FORMAT_BC7_UNORM_SRGB));
    write(root / "not-a-map.txt", {1,2,3,4});
    write(root / ".hidden.dds", uncompressed());
    Textures textures(root);
    textures.refresh();
    CHECK(textures.names().size() == 4);
    std::string error;
    auto* device = f.device.Get();
    CHECK(!textures.request(nullptr, "red.dds", error) && !error.empty());
    CHECK(!textures.request(device, "织物/衬里.DDS", error) && error.empty());
    View white;
    poll([&] {
        white = textures.request(device, "织物/衬里.DDS", error);
        CHECK(error.empty());
        return white.Get() != nullptr;
    });
    nearPixel(f.read(white, 1)[0], {17,34,51,255}, 0);
    nearPixel(f.read(white, 2)[0], {34,17,119,255}, 0);
    CHECK(!textures.request(device, "red.dds", error) && error.empty());
    auto red = load(f, textures, "RED.DDS");
    CHECK(textures.request(device, "red.dds", error).Get()==red.Get());
    CHECK(textures.request(device, "织物/衬里.dds", error).Get()==white.Get());
    auto grain = load(f, textures, "grain.dds");
    auto bc7 = load(f, textures, "bc7.dds");
    D3D11_SHADER_RESOURCE_VIEW_DESC desc{};
    bc7->GetDesc(&desc);
    CHECK(desc.Format == DXGI_FORMAT_BC7_UNORM);
    Style s;
    s.base = "red.dds";
    s.normal = "grain.dds";
    auto out = f.bake({white.Get(), nullptr, red.Get(), grain.Get()}, s);
    for (Pixel p : f.read(out.base)) nearPixel(p, {255,0,0,97}, 0);
    for (Pixel p : f.read(out.normal)) nearPixel(p, {204,128,230,115});

    for (auto name : {"../red.dds", "C:/red.dds", "oversize.png", ".hidden.dds", "not-a-map.txt"}) {
        CHECK(!textures.request(device, name, error) && !error.empty());
    }
    auto invalid = [&](Bytes data, const char* name = "invalid.dds") {
        write(root / name, data);
        textures.refresh();
        CHECK(!textures.request(device, name, error) && error.empty());
        poll([&] {
            CHECK(!textures.request(device, name, error));
            return !error.empty();
        });
        CHECK(error.find(name) != std::string::npos);
    };
    invalid({137,80,78,71,13,10,26,10,0,0,0,0}, "broken.png");
    Bytes d = uncompressed();
    d.pop_back();
    invalid(d); // truncated final mip
    d = uncompressed();
    word(d, 28, 4);
    invalid(d); // more than a 4x4 texture can have
    d = uncompressed();
    word(d, 92, 0xff0000);
    word(d, 100, 0xff);
    word(d, 104, 0x0f000000);
    invalid(d); // malformed BGRA alpha mask
    d = compressed(DXGI_FORMAT_BC7_UNORM);
    word(d, 140, 2);
    invalid(d); // array
    d = compressed(DXGI_FORMAT_BC7_UNORM);
    word(d, 136, 4);
    invalid(d); // cube
    d = compressed(DXGI_FORMAT_BC7_UNORM);
    word(d, 128, DXGI_FORMAT_UNKNOWN);
    invalid(d);
    d = compressed(DXGI_FORMAT_BC1_UNORM);
    word(d, 16, 8192);
    d.resize(128 + 8192/4*8);
    invalid(d); // exceeds edge limit even with a valid payload

    // Refresh must discard even a decode that hasn't yet been claimed by the render thread.
    CHECK(!textures.request(device, "red.dds", error) && error.empty());
    textures.refresh();
    load(f, textures, "grain.dds"); // let any previous-generation file handle close
    write(root / "red.dds", uncompressed());
    CHECK(!textures.request(device, "red.dds", error) && error.empty());
    View changed;
    poll([&] {
        changed = textures.request(device, "red.dds", error);
        CHECK(error.empty());
        return changed.Get() != nullptr;
    });
    CHECK(changed.Get() != red.Get());
    nearPixel(f.read(changed)[0], {255,255,255,97}, 0);
    Fixture other;
    auto reloaded = load(other, textures, "red.dds");
    ComPtr<ID3D11Device> owner;
    reloaded->GetDevice(owner.GetAddressOf());
    CHECK(owner.Get() == other.device.Get() && reloaded.Get() != changed.Get());
}
} // namespace

int main(int argc, char** argv) try {
    CHECK(argc == 2);
    Fixture fixture;
    switching(fixture, fs::path(argv[1]));
    bundled(fixture, fs::path(argv[1]));
    custom(fixture);
    std::cout << "PASS async switching, refresh, shutdown, PNG pairs, DDS RGBA/BC1/BC5/BC7, GPU transfer and invalid files\n";
} catch (const std::exception& e) {
    std::cerr << e.what() << '\n';
    return 1;
}
