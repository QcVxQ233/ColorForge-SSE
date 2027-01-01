#include "wardrobe.hpp"
#include <algorithm>
#include <bit>
#include <cstring>

namespace cf {
namespace {
const Style original{};
bool identifier(std::string_view name) {
    return name.size() <= 1024 && std::ranges::none_of(name, [](unsigned char c){ return c < 32 || c == 127; });
}

// Wire format v1 is little-endian. Never persist C++ layouts, pointers or unbounded lengths.
static_assert(std::endian::native == std::endian::little && sizeof(float) == 4);
struct Writer {
    std::vector<std::byte> bytes;
    template<class T> void put(T value) {
        auto data = std::as_bytes(std::span{&value, 1});
        bytes.insert(bytes.end(), data.begin(), data.end());
    }
    void put(const std::string& text) {
        put(static_cast<std::uint16_t>(text.size()));
        auto data = std::as_bytes(std::span{text});
        bytes.insert(bytes.end(), data.begin(), data.end());
    }
};
struct Reader {
    std::span<const std::byte> bytes;
    template<class T> bool get(T& out) {
        if (bytes.size() < sizeof(T)) return false;
        std::memcpy(&out, bytes.data(), sizeof(T));
        bytes = bytes.subspan(sizeof(T));
        return true;
    }
    bool get(std::string& out) {
        std::uint16_t len;
        if (!get(len) || bytes.size() < len) return false;
        out.assign(reinterpret_cast<const char*>(bytes.data()), len);
        bytes = bytes.subspan(len);
        return true;
    }
};
template<class S> auto fields(S& s) {
    return std::array{&s.color[0], &s.color[1], &s.color[2], &s.strength, &s.detail,
        &s.roughness, &s.metallic, &s.specular, &s.reflection, &s.grain, &s.normalStrength,
        &s.textureScale, &s.textureAngle, &s.textureStrength};
}
}

bool validKey(const Key& k) {
    return k.armor != 0 && identifier(k.shape) && identifier(k.diffuse) && !k.diffuse.empty();
}
std::vector<std::byte> encode(const Key& k, const Style& s) {
    if (!validKey(k) || !valid(s)) return {};
    Writer w;
    w.bytes.reserve(128);
    w.put(k.armor);
    w.put(k.addon);
    w.put(k.shape);
    w.put(k.diffuse);
    w.put(static_cast<std::uint8_t>(s.preset));
    w.put(static_cast<std::uint8_t>((s.presetTint ? 1 : 0) | (s.replace ? 2 : 0)));
    for (auto p : fields(s)) w.put(*p);
    w.put(s.base);
    w.put(s.normal);
    return std::move(w.bytes);
}
std::optional<Record> decode(std::span<const std::byte> data) {
    if (data.size() > maxRecordBytes) return {};
    Reader r{data};
    Record rec;
    auto& [k,s] = rec;
    std::uint8_t preset, flags;
    if (!r.get(k.armor) || !r.get(k.addon) || !r.get(k.shape) || !r.get(k.diffuse) ||
        !validKey(k) || !r.get(preset) || !r.get(flags) || flags > 3) return {};
    s.presetTint = (flags & 1) != 0;
    s.replace = (flags & 2) != 0;
    s.preset = preset;
    for (auto p : fields(s)) if (!r.get(*p)) return {};
    if (!r.get(s.base) || !r.get(s.normal) || !r.bytes.empty() || !valid(s)) return {};
    return rec;
}

void Wardrobe::load(Looks looks) {
    cancel();
    equipped.clear();
    selected = -1;
    saved = std::move(looks);
}
bool Wardrobe::changed(const Key& k) const {
    if (!open) return false;
    auto before = saved.find(k), after = pending.find(k);
    if (before == saved.end()) return after != pending.end();
    return after == pending.end() || before->second != after->second;
}
bool Wardrobe::missingEdits() const {
    // A removal is valid even after unequip. New/changed styles need a successful live preview.
    return open && std::ranges::any_of(pending, [&](const auto& item) {
        return changed(item.first) && std::ranges::find(equipped, item.first, &Part::key) == equipped.end();
    });
}
void Wardrobe::begin() {
    pending = saved;
    open = true;
    comparing = false;
}
void Wardrobe::cancel() {
    pending.clear();
    comparing = open = false;
}
void Wardrobe::commit() {
    if (!open) return;
    saved.swap(pending);
    cancel();
}
void Wardrobe::update(std::vector<Part> parts) {
    // A changed biped order must never redirect an in-progress edit to another garment.
    int next = -1;
    if (selected >= 0) {
        auto old = std::ranges::find(parts, equipped[selected].key, &Part::key);
        if (old != parts.end()) next = static_cast<int>(old - parts.begin());
    }
    if (next == -1) {
        comparing = false;
        if (!parts.empty()) next = 0;
    }
    selected = next;
    equipped = std::move(parts);
}
bool Wardrobe::select(int index) {
    if (!open || index < 0 || index >= int(equipped.size())) return false;
    selected = index;
    comparing = false;
    return true;
}
bool Wardrobe::edit(const Style& style) {
    if (!open || selected < 0 || !valid(style)) return false;
    const auto& k = equipped[selected].key;
    if (!validKey(k)) return false;
    if (style == original) pending.erase(k);
    else {
        if (pending.size() >= maxRecords && !pending.contains(k)) return false;
        pending[k] = style;
    }
    return true;
}
const Style& Wardrobe::lookup(const Key& k) const {
    const auto& looks = open ? pending : saved;
    auto it = looks.find(k);
    return it == looks.end() ? original : it->second;
}
Style Wardrobe::current() const {
    return selected < 0 ? original : lookup(equipped[selected].key);
}
const Style& Wardrobe::desired(const Key& k) const {
    if (comparing && selected >= 0 && equipped[selected].key == k) return original;
    return lookup(k);
}
}
