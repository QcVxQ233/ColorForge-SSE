// Exercise the production co-save callbacks against an in-memory SKSE record stream.
#include "platform.hpp"
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace {
using namespace cf;
using skse::U32;
#define CHECK(expr) do { if (!(expr)) throw std::runtime_error( \
    "serialization line " + std::to_string(__LINE__) + ": " #expr); } while (false)

constexpr U32 look = 0x4B4F4F4C; // LOOK, little endian
struct Chunk {
    U32 type, version;
    std::vector<std::byte> bytes;
};
using File = std::vector<Chunk>;
using Remap = std::map<U32, U32>;

// SKSE supplies function pointers without a context parameter. One stream is
// active at a time. GetNextRecordInfo skips the unread tail of the last record.
struct Host {
    File file;
    Remap ids;
    std::size_t cursor{}, reads{}, writes{}, shortRead{}, failWrite{};
} host;

skse::Serialization callbacks() {
    skse::Serialization stream{};
    stream.version = 4;
    stream.write = +[](U32 type, U32 version, const void* data, U32 length) {
        CHECK(type == look && version == 1 && length && length <= maxRecordBytes);
        if (++host.writes == host.failWrite) return false;
        const auto* first = static_cast<const std::byte*>(data);
        host.file.push_back({type, version, {first, first + length}});
        return true;
    };
    stream.next = +[](U32* type, U32* version, U32* length) {
        if (host.cursor == host.file.size()) return false;
        const auto& record = host.file.at(host.cursor++);
        *type = record.type;
        *version = record.version;
        *length = static_cast<U32>(record.bytes.size());
        return true;
    };
    stream.read = +[](void* out, U32 length) {
        const auto& record = host.file.at(host.cursor - 1);
        CHECK(record.type == look && record.version == 1);
        CHECK(length == record.bytes.size() && length <= maxRecordBytes);
        if (++host.reads == host.shortRead && length) --length;
        if (length) std::memcpy(out, record.bytes.data(), length);
        return length;
    };
    stream.resolveForm = +[](U32 old, U32* out) {
        CHECK(old != 0); // ARMA 0 is optional and must never be resolved.
        if (!host.ids.empty() && !host.ids.contains(old)) return false;
        *out = host.ids.empty() ? old : host.ids.at(old);
        return true;
    };
    return stream;
}

File save(const Looks& looks) {
    host = {};
    auto stream = callbacks();
    CHECK(saveLooks(stream, looks));
    CHECK(host.writes == looks.size());
    return host.file;
}

Looks load(File file, Remap ids = {}, std::size_t shortRead = 0) {
    host = {};
    host.file = std::move(file);
    host.ids = std::move(ids);
    host.shortRead = shortRead;
    auto stream = callbacks();
    return loadLooks(stream);
}

const Key coat{0x02001234, 0xFE032A20, "外套", "armor\\robe.dds"};
const Key trim{coat.armor, coat.addon, "外套 [2]", coat.diffuse};
const Key belt{0xFE1208A1, 0, "Belt", coat.diffuse};
Style fabric(unsigned flags) {
    Style s;
    applyPreset(s, 8);
    // A manually picked gold and the automatic gold start with identical RGB.
    s.presetTint = (flags & 1) != 0;
    s.replace = (flags & 2) != 0;
    s.base = "织纹/Twill.png";
    s.normal = "织纹/Twill_n.DDS";
    s.textureAngle = -73;
    s.textureScale = 1.75f;
    s.textureStrength = .42f;
    return s;
}

void versionOneFlags() {
    // Two FormIDs, two length-prefixed names, then the preset index. Pin the
    // flags independently of decode() so matching reader/writer drift fails.
    const auto offset = 13 + coat.shape.size() + coat.diffuse.size();
    auto chunk = save({{coat, fabric(0)}}).front();
    for (unsigned flags = 0; flags != 4; ++flags) {
        chunk.bytes.at(offset) = static_cast<std::byte>(flags);
        const Looks expected{{coat, fabric(flags)}};
        CHECK(load({chunk}) == expected);
        CHECK(save(expected).front().bytes == chunk.bytes);
    }
}

void loadOrder() {
    const Key duplicate{coat.armor, 0xFE032A21, coat.shape, coat.diffuse};
    const Looks original{{coat, fabric(3)}, {trim, fabric(2)}, {belt, fabric(0)}, {duplicate, fabric(1)}};
    auto file = save(original);
    std::reverse(file.begin(), file.end());
    const Remap ids{{coat.armor, 0x09001234}, {coat.addon, 0xFE005A20},
                    {duplicate.addon, 0xFE005A21}, {belt.armor, 0xFE0128A1}};
    Looks expected;
    for (const auto& [key, style] : original) {
        Key mapped = key;
        mapped.armor = ids.at(key.armor);
        if (key.addon) mapped.addon = ids.at(key.addon);
        expected.emplace(mapped, style);
    }
    auto restored = load(file, ids);
    CHECK(restored == expected);
    CHECK(load(save(restored)) == expected); // write back current FormIDs
    for (auto& [key, style] : restored) {
        const auto& before = expected.at(key);
        applyPreset(style, 9);
        CHECK(style.replace == before.replace && style.presetTint == before.presetTint);
        CHECK(style.color[0] == (before.presetTint ? 221.f : 245.f) / 255.f);
    }
    // The first valid entry wins, including collisions after remapping.
    auto conflict = ids;
    conflict.at(duplicate.addon) = ids.at(coat.addon);
    file.insert(file.begin(), save({{duplicate, fabric(0)}}).front());
    file.push_back(save({{duplicate, fabric(2)}}).front());
    auto merged = load(file, conflict);
    const Key mapped{ids.at(coat.armor), ids.at(coat.addon), coat.shape, coat.diffuse};
    CHECK(merged.size() == 3 && merged.at(mapped) == fabric(0));
}

void skippedRecords() {
    const auto good = save({{coat, fabric(2)}}).front();
    const auto other = save({{belt, fabric(1)}}).front();
    auto badPath = good;
    // Corrupt a file name without changing the length or record framing.
    badPath.bytes.at(badPath.bytes.size() - fabric(2).normal.size()) = std::byte{'/'};
    const Key absent{0x03004567, coat.addon, "Missing armor", coat.diffuse};
    const Key partial{coat.armor, 0x03004568, "Missing addon", coat.diffuse};
    const Key invalid{0x03004569, 0, "Invalid resolved ID", coat.diffuse};
    auto file = save({{absent, fabric(0)}, {partial, fabric(1)}, {invalid, fabric(2)}});
    file.insert(file.begin(), other);
    file.push_back({0x12345678, 1, good.bytes});
    file.push_back({look, 99, good.bytes});
    file.push_back({look, 1, std::vector<std::byte>(maxRecordBytes + 1)});
    file.push_back({look, 1, {}});
    file.push_back(badPath);
    file.push_back(good);
    const Remap ids{{coat.armor, coat.armor}, {coat.addon, coat.addon},
                    {belt.armor, belt.armor}, {invalid.armor, 0}};
    const Looks expected{{coat, fabric(2)}, {belt, fabric(1)}};
    CHECK(load(file, ids) == expected);
    CHECK(host.cursor == file.size() && host.reads == file.size() - 3);
    // A failed stream read terminates the pass. Never combine a partial payload
    // with bytes left over from the previous successful read.
    const Looks prefix{{belt, fabric(1)}};
    CHECK(load({other, good, good}, {}, 2) == prefix);
    CHECK(host.cursor == 2 && host.reads == 2);
}

void recordLimit() {
    Looks full;
    for (std::size_t i = 0; i < maxRecords; ++i) {
        Key key = coat;
        key.shape += std::to_string(i);
        full.emplace(std::move(key), fabric(1));
    }
    auto file = save(full);
    const auto repeated = file.front();
    file.insert(file.begin(), repeated);
    file.insert(file.begin(), {look, 1, {}});
    file.push_back(save({{belt, fabric(2)}}).front());
    Wardrobe wardrobe;
    wardrobe.load(load(file));
    CHECK(wardrobe.committed() == full);
    CHECK(host.cursor == file.size() && host.reads == maxRecords + 2);
    const auto existing = full.begin()->first;
    wardrobe.update({{belt, "new"}, {existing, "old"}});
    wardrobe.begin();
    CHECK(!wardrobe.edit(fabric(2)));
    CHECK(wardrobe.select(1) && wardrobe.edit(fabric(3)) && wardrobe.edit({}));
    CHECK(wardrobe.select(0) && wardrobe.edit(fabric(2)));
    wardrobe.commit();
    full.erase(existing);
    full.emplace(belt, fabric(2));
    CHECK(load(save(wardrobe.committed())) == full);
}

void rollingSaves() {
    const Looks a{{coat, fabric(3)}, {trim, fabric(1)}, {belt, fabric(1)}};
    const Looks b{{coat, fabric(0)}};
    const auto first = save(a), second = save(b);
    Wardrobe wardrobe;
    wardrobe.load(load(first));
    wardrobe.update({{coat, "coat"}});
    wardrobe.begin();
    CHECK(wardrobe.edit(fabric(2)));
    wardrobe.compare(true);
    CHECK(load(save(wardrobe.committed())) == a); // autosave during comparison
    wardrobe.load(load(second));
    CHECK(!wardrobe.editing() && !wardrobe.comparison() && wardrobe.parts().empty());
    CHECK(wardrobe.committed() == b && wardrobe.desired(trim) == Style{});
    wardrobe.load(load(save({})));
    CHECK(wardrobe.committed().empty());
    wardrobe.load(load(first));
    CHECK(wardrobe.committed() == a);

    host = {};
    auto stream = callbacks();
    host.failWrite = 2;
    CHECK(!saveLooks(stream, wardrobe.committed()));
    CHECK(host.writes == 2 && host.file.size() == 1);
    CHECK(load(save(wardrobe.committed())) == a); // retry a fresh stream
    host = {};
    auto bad = fabric(2);
    bad.base = "../outside.dds";
    CHECK(!saveLooks(stream, {{coat, bad}}) && host.writes == 0);
}
}

int main() try {
    versionOneFlags();
    loadOrder();
    skippedRecords();
    recordLimit();
    rollingSaves();
    std::puts("PASS SKSE LOOK remapping, flags, record filtering, capacity, save switching and I/O failures");
} catch (const std::exception& e) {
    std::fprintf(stderr, "%s\n", e.what());
    return 1;
}
