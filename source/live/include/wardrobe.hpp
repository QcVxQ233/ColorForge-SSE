#pragma once
#include "style.hpp"
#include <cstddef>
#include <map>
#include <optional>
#include <span>
#include <vector>

namespace cf {
using Looks = std::map<Key, Style>;
struct Record {
    Key key;
    Style style;
};
inline constexpr std::size_t maxRecordBytes = 4096;
inline constexpr std::size_t maxRecords = 512;
bool validKey(const Key&);
std::vector<std::byte> encode(const Key&, const Style&);
std::optional<Record> decode(std::span<const std::byte>);

class Wardrobe {
public:
    // The save callback only sees committed looks, including during autosaves.
    const Looks& committed() const { return saved; }
    void load(Looks looks);
    void begin();
    void cancel();
    void commit();
    bool editing() const { return open; }
    bool changed(const Key&) const;
    bool missingEdits() const;
    bool dirty() const { return open && pending != saved; }
    void update(std::vector<Part> parts);
    const std::vector<Part>& parts() const { return equipped; }
    int selection() const { return selected; }
    bool select(int index);
    bool edit(const Style& style);
    void compare(bool enabled) { comparing = enabled && open && selected >= 0; }
    bool comparison() const { return comparing; }
    Style current() const;
    const Style& desired(const Key&) const;
private:
    bool open = false, comparing = false;
    int selected = -1;
    std::vector<Part> equipped;
    Looks saved, pending;
    const Style& lookup(const Key&) const;
};
}
