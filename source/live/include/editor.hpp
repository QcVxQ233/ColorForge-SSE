#pragma once
#include "style.hpp"
#include <span>

namespace cf::editor {
enum class Action { None, Select, Preview, Reset, Save, Cancel, Rescan };
struct View {
    std::span<const Part> parts;
    std::span<const std::string> textures;
    int selected=-1;  // set to new index on Select
    Style style;      // edit directly, Preview when changed
    bool hasChinese=false, chinese=false;
    bool dirty=false, saving=false, comparing=false; // update comparing each frame
    std::string_view status;
    bool error=false;
    std::uintptr_t basePreview=0, normalPreview=0;
    bool orbitAvailable=false, orbitActive=false;
};
Action draw(View& view);
const char* glyphs(); // extra Chinese glyphs
}
