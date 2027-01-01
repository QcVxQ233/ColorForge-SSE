#pragma once
#include <cstdint>
#include <cstddef>
#include <span>
#include <string_view>
#include <unordered_map>

namespace cf {
using Resolve = std::uintptr_t (*)(std::uint64_t se, std::uint64_t ae);
inline constexpr std::uint32_t se1597 = 0x01050610, skse2020 = 0x02000140;
inline constexpr std::string_view databaseName = "version-1-5-97-0.bin";
class Addresses {
public:
    // Only SE 1.5.97's public Address Library v1 format is accepted.
    bool parse(std::span<const std::byte> file);
    std::uint32_t offset(std::uint64_t id) const;
private:
    std::unordered_map<std::uint64_t, std::uint32_t> values;
};
}
