// Address Library v1 format as documented by CommonLibSSE-NG (MIT, see NOTICE.txt).
#include "addresses.hpp"
#include <algorithm>
#include <array>
#include <cstring>
#include <limits>

namespace cf {
namespace {
struct Input {
    std::span<const std::byte> data;
    bool ok = true;
    std::uint64_t read(unsigned n = 4) {
        if (n > data.size()) { ok = false; return 0; }
        std::uint64_t result{};
        std::memcpy(&result, data.data(), n);
        data = data.subspan(n);
        return result;
    }
    // Each field can be absolute, incremental, or a signed delta.
    std::uint64_t field(std::uint64_t last, unsigned mode) {
        switch (mode) {
        case 0: return read(8);
        case 1: return last + 1;
        case 2: return last + read(1);
        case 3: return last - read(1);
        case 4: return last + read(2);
        case 5: return last - read(2);
        case 6: return read(2);
        case 7: return read();
        default: ok = false; return 0;
        }
    }
};
}
bool Addresses::parse(std::span<const std::byte> data) {
    values.clear();
    constexpr std::array ids{
        11045u, 12193u, 66859u, 67315u, 67819u, 67847u, 68835u, 69335u, 75458u, 75459u,
        75461u, 98893u, 98897u, 514178u, 514642u, 517014u, 523939u, 524557u, 524907u,
        527752u, 528103u};
    static_assert(std::is_sorted(ids.begin(), ids.end()));
    Input in{data};
    if (in.read() != 1 || in.read() != 1 || in.read() != 5 || in.read() != 97 || in.read() != 0)
        return false;
    constexpr std::string_view name = "SkyrimSE.exe";
    if (in.read() != name.size() || in.data.size() < name.size() ||
        std::memcmp(in.data.data(), name.data(), name.size())) return false;
    in.data = in.data.subspan(name.size());
    if (in.read() != 8) return false;
    const auto count = in.read();
    if (count > in.data.size() || count > 2'000'000) return false;
    decltype(values) found;
    std::uint64_t id = 0, offset = 0;
    for (std::uint64_t i = 0; i < count; ++i) {
        const auto mode = unsigned(in.read(1));
        const int stride = (mode & 128) ? 8 : 1;
        id = in.field(id, mode & 15);
        const auto raw = in.field(offset / stride, (mode >> 4) & 7);
        if (!in.ok || raw > std::numeric_limits<std::uint32_t>::max() / stride) return false;
        offset = raw * stride;
        if (std::binary_search(ids.begin(), ids.end(), id) &&
            (!offset || !found.emplace(id, static_cast<std::uint32_t>(offset)).second)) return false;
    }
    if (!in.data.empty() || found.size() != ids.size()) return false;
    values.swap(found);
    return true;
}
std::uint32_t Addresses::offset(std::uint64_t id) const {
    auto it = values.find(id);
    return it == values.end() ? 0 : it->second;
}
}
