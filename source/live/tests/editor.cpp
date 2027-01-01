// Drive actual ImGui input and rendered widget bounds without a game or GPU.
// Compile ImGui's four core files and this target with IMGUI_ENABLE_TEST_ENGINE.
#include "editor.hpp"
#include <imgui.h>
#include <imgui_internal.h>

#include <array>
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <map>
#include <string>
#include <vector>

namespace {
using cf::editor::Action;
using cf::editor::View;
std::map<ImGuiID, ImRect> bounds;
std::map<std::string, std::vector<ImRect>> widgets;

void check(bool ok, const char* reason)
{
    if (!ok) {
        std::cerr << "Editor check failed: " << reason << '\n';
        std::exit(EXIT_FAILURE);
    }
}

ImRect item(const char* id, std::size_t i = 0)
{
    check(i < widgets[id].size(), id);
    return widgets[id][i];
}

Action frame(View& view)
{
    bounds.clear();
    widgets.clear();
    ImGui::NewFrame();
    const auto rounding = ImGui::GetStyle().WindowRounding;
    const auto result = cf::editor::draw(view);
    ImGui::Render();
    check(ImGui::GetStyle().WindowRounding == rounding, "overlay changed host configuration");
    check(cf::valid(view.style), "invalid style");
    return result;
}

Action click(View& view, const char* id, std::size_t i = 0, float x = .5f, float y = .5f)
{
    auto& io = ImGui::GetIO();
    const auto r = item(id, i);
    io.AddMousePosEvent(r.Min.x + r.GetWidth()*x, r.Min.y + r.GetHeight()*y);
    frame(view);
    io.AddMouseButtonEvent(0, true);
    const auto press = frame(view);
    io.AddMouseButtonEvent(0, false);
    const auto release = frame(view);
    frame(view); // Newly opened popup windows settle on the following frame.
    return release == Action::None ? press : release;
}

bool drawn(std::uintptr_t texture)
{
    for (auto* list : ImGui::GetDrawData()->CmdLists)
        for (const auto& cmd : list->CmdBuffer)
            if (cmd.GetTexID() == texture && cmd.ElemCount) return true;
    return false;
}

// Footer labels are drawn directly. Check the rendered glyphs above Compare,
// including the last instruction, to catch clipping with the bundled fonts.
bool hintGlyph(ImWchar c)
{
    const auto* glyph = ImGui::GetIO().Fonts->Fonts[0]->FindGlyphNoFallback(c);
    const auto compare = item("##compare");
    for (const auto& v : ImGui::FindWindowByName("###ColorForge")->DrawList->VtxBuffer)
        if (glyph && v.pos.y > compare.Min.y - compare.GetHeight() && v.pos.y < compare.Min.y &&
            v.uv.x == glyph->U0 && v.uv.y == glyph->V0) return true;
    return false;
}

void cameraHints(View view, bool chinese)
{
    view.chinese = chinese;
    frame(view);
    check(hintGlyph(chinese ? U'称' : 'h'), "third-person guidance");
    const auto pos = item("##compare").Min;
    view.orbitAvailable = true;
    frame(view);
    check(hintGlyph(chinese ? U'拖' : 'D') && hintGlyph(chinese ? U'轮' : 'z') &&
          hintGlyph(chinese ? U'位' : 'M'), "orbit, zoom and reset instructions");
    view.orbitActive = true;
    frame(view);
    check(hintGlyph(chinese ? U'松' : 'R'), "release guidance while orbiting");
    view.status = "Error!";
    view.error = true;
    frame(view);
    check(hintGlyph('!') && !hintGlyph(chinese ? U'松' : 'R'), "errors take priority");
    view.status = {};
    view.error = false;
    view.saving = true;
    frame(view);
    check(hintGlyph(chinese ? U'正' : 'A'), "applying takes priority");
    view.saving = view.orbitActive = false;
    view.dirty = true;
    frame(view);
    check(hintGlyph(chinese ? U'档' : 'g'), "game save reminder");
    const auto after = item("##compare").Min;
    check(pos.x == after.x && pos.y == after.y, "hints moved the controls");
}

void loadFonts(ImFontAtlas& atlas, const std::string& directory)
{
    auto* regular = atlas.AddFontFromFileTTF((directory + "/UI.otf").c_str(), 22, nullptr,
                                            atlas.GetGlyphRangesChineseFull());
    auto* heading = atlas.AddFontFromFileTTF((directory + "/Heading.otf").c_str(), 28);
    check(regular && heading && atlas.Build(), "bundled font atlas");
    for (const char* p = cf::editor::glyphs(); *p;) {
        unsigned int c = 0;
        int bytes = ImTextCharFromUtf8(&c, p, nullptr);
        check(bytes > 0 && regular->FindGlyphNoFallback(ImWchar(c)), "UI glyph");
        p += bytes;
    }
    for (unsigned c = 32; c < 127; ++c)
        check(regular->FindGlyphNoFallback(ImWchar(c)), "Latin glyph");
    for (char c : std::string("ColorForge"))
        check(heading->FindGlyphNoFallback(ImWchar(c)), "title glyph");
}
}

// Small test-engine callbacks. No external test engine or native window needed.
void ImGuiTestEngineHook_ItemAdd(ImGuiContext* ctx, ImGuiID id, const ImRect& r, const ImGuiLastItemData*)
{
    if (!id) return;
    bounds[id] = r;
    // BeginCombo does not emit ItemInfo in 1.91.9b.
    if (!ctx->CurrentWindow || ctx->CurrentWindow->IDStack.empty()) return;
    for (const char* name : {"##parts", "##base", "##normal"})
        if (id == ctx->CurrentWindow->GetID(name)) widgets[name].push_back(r);
}

void ImGuiTestEngineHook_ItemInfo(ImGuiContext*, ImGuiID id, const char* label, ImGuiItemStatusFlags)
{
    if (label && bounds.contains(id)) widgets[label].push_back(bounds[id]);
}
void ImGuiTestEngineHook_Log(ImGuiContext*, const char*, ...) {}
const char* ImGuiTestEngine_FindItemDebugLabel(ImGuiContext*, ImGuiID) { return nullptr; }

int main(int argc, char** argv)
{
    auto* ctx = ImGui::CreateContext();
    ctx->TestEngineHookItems = true;
    auto& io = ImGui::GetIO();
    io.IniFilename = nullptr;
    io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard;
    io.DisplaySize = {1920, 1080};
    if (argc > 1) {
        loadFonts(*io.Fonts, argv[1]);
    } else {
        ImFontConfig font;
        font.SizePixels = 22;
        io.Fonts->AddFontDefault(&font);
        io.Fonts->Build();
    }

    View view;
    view.chinese = true;
    view.comparing = true;
    view.selected = 100;
    frame(view);
    check(!view.chinese && !view.comparing, "language and comparison fallback");
    check(click(view, "##refresh") == Action::Rescan, "empty rescan");
    check(click(view, "##cancel") == Action::Cancel, "empty cancel");

    std::array<cf::Part, 3> parts{};
    parts[0].label = "Armor ##01 100%";
    parts[1].label = "Armor ##01 100%";
    parts[2].label = std::string(400, 'x');
    view.parts = parts;
    view.selected = 0;
    view.hasChinese = true;
    if (argc > 1) {
        for (const float scale : {1.f, 14.f / 22.f}) {
            io.DisplaySize = scale == 1.f ? ImVec2{1920, 1080} : ImVec2{1280, 720};
            io.FontGlobalScale = scale;
            cameraHints(view, false);
            cameraHints(view, true);
        }
        io.DisplaySize = {1920, 1080};
        io.FontGlobalScale = 1.f;
    }
    frame(view);
    check(ImGui::GetDrawData()->TotalVtxCount > 500, "empty drawing");
    check(click(view, "##save") == Action::None, "clean save should be disabled");
    click(view, "##language");
    check(view.chinese, "language toggle");
    io.AddKeyEvent(ImGuiKey_Tab, true);
    frame(view);
    io.AddKeyEvent(ImGuiKey_Tab, false);
    frame(view);
    io.AddKeyEvent(ImGuiKey_Space, true);
    frame(view);
    io.AddKeyEvent(ImGuiKey_Space, false);
    frame(view);
    check(!view.chinese, "keyboard activation of focused button");
    click(view, "##parts");
    check(click(view, "##option", 1) == Action::Select && view.selected == 1, "duplicate part labels");

    check(click(view, "##hue", 0, .33f) == Action::Preview && view.style.strength == 1,
          "hue enables dye");
    check(click(view, "##spectrum", 0, .8f, .35f) == Action::Preview && view.style.color[1] > .6f,
          "green dye");
    check(click(view, "##swatch", 2) == Action::Preview, "palette");
    check(click(view, "##strength", 0, .35f) == Action::Preview &&
          view.style.strength > .2f && view.style.strength < .45f, "strength");
    const auto slider = item("##strength");
    io.AddMousePosEvent(slider.GetCenter().x, slider.GetCenter().y);
    frame(view);
    io.AddMouseButtonEvent(0, true);
    check(frame(view) == Action::Preview, "drag in progress");
    parts[1].key.armor = 42;
    const auto before = view.style;
    io.AddMousePosEvent(slider.Max.x-1, slider.GetCenter().y);
    check(frame(view) == Action::None && view.style == before, "drag followed replaced part");
    io.AddMouseButtonEvent(0, false);
    frame(view);
    check(click(view, "##detail", 0, .1f) == Action::Preview && view.style.detail < .2f, "shading");
    check(click(view, "##clearDye") == Action::Preview && view.style.strength == 0, "clear dye");
    click(view, "##hex");
    io.AddInputCharactersUTF8("#3f80c8");
    check(frame(view) == Action::Preview && std::abs(view.style.color[1] - 128.f/255.f) < .001f &&
          view.style.strength == 1, "hex input");

    const auto dye = view.style.color;
    click(view, "##material");
    for (int i = 0; i < int(cf::presets.size()); ++i) {
        check(click(view, "##preset", i) == Action::Preview, "material selection");
        check(view.style.preset == i && view.style.color == dye, "material did not preserve dye");
    }
    for (const char* id : {"##roughness", "##metallic", "##reflection", "##specular", "##grain", "##normalStrength"})
        check(click(view, id, 0, .7f) == Action::Preview, id);

    view.basePreview = 101;
    view.normalPreview = 102;
    std::vector<std::string> textures{"Sub/Silk_d.DDS", "Sub/Silk_n.png", "Other/Silk_n.dds", "Sub/silk_N.dds"};
    view.textures = textures;
    click(view, "##texture");
    check(drawn(101) && drawn(102), "thumbnail views");
    click(view, "##base");
    check(click(view, "##option", 1) == Action::Preview && view.style.base == textures[0] &&
          view.style.normal.empty(), "base should not overwrite normal");
    check(click(view, "##pair") == Action::Preview && view.style.normal == textures[3],
          "match sibling normal with matching extension");
    check(!widgets.contains("##pair"), "offer disappeared for matched maps");
    const auto layered = view.style;
    check(!layered.replace && click(view, "##keepFolds") == Action::None, "default blend mode");
    check(click(view, "##replace") == Action::Preview && view.style.replace, "replace both channels");
    check(click(view, "##replace") == Action::None, "unchanged mode should not rebake");
    check(click(view, "##keepFolds") == Action::Preview && view.style == layered,
          "switching blend modes changed other values");
    click(view, "##normal");
    check(click(view, "##option", 2) == Action::Preview && view.style.normal == textures[1] &&
          !widgets.contains("##pair"), "honor a manually selected PNG sibling");
    click(view, "##normal");
    check(click(view, "##option", 3) == Action::Preview && view.style.normal == textures[2] &&
          widgets.contains("##pair"), "same filename in another folder is a distinct map");
    click(view, "##normal");
    check(click(view, "##option", 0) == Action::Preview && view.style.normal.empty(), "original normal");
    textures.pop_back();
    view.textures = textures;
    frame(view);
    check(click(view, "##pair") == Action::Preview && view.style.normal == textures[1], "mixed file types");
    textures.push_back("Sub/Silk_n_n.png");
    textures.push_back("Sub/Silk.png");
    view.textures = textures;
    frame(view);
    click(view, "##base");
    check(click(view, "##option", 2) == Action::Preview && !widgets.contains("##pair"),
          "no double _n pairing when a normal map is selected as the base");
    click(view, "##base");
    check(click(view, "##option", 5) == Action::Preview && view.style.normal == textures[1] &&
          !widgets.contains("##pair"), "matching stem with no diffuse suffix");
    check(click(view, "##half") == Action::Preview && view.style.textureScale == .5f, "half scale");
    check(click(view, "##one") == Action::Preview && view.style.textureScale == 1.f, "reset scale");
    check(click(view, "##double") == Action::Preview && view.style.textureScale == 2.f, "double scale");
    check(click(view, "##angle", 0, .2f) == Action::Preview && view.style.textureAngle < 0, "rotation");
    check(click(view, "##blend", 0, .2f) == Action::Preview && view.style.textureStrength < .25f, "blend");
    check(click(view, "##refresh") == Action::Rescan, "rescan files");

    for (int i=0; i<2048; ++i) textures.push_back("Texture-" + std::to_string(i) + ".png");
    view.textures = textures;
    view.style.base = textures.back();
    frame(view);
    click(view, "##base");
    check(widgets["##option"].size() > 1 && widgets["##option"].size() < 20, "large dropdown clipping");
    io.AddKeyEvent(ImGuiKey_Escape, true);
    frame(view);
    io.AddKeyEvent(ImGuiKey_Escape, false);
    frame(view);
    check(!widgets.contains("##option"), "dismiss dropdown");

    view.dirty = true;
    const auto compare = item("##compare").GetCenter();
    io.AddMousePosEvent(compare.x, compare.y);
    frame(view);
    io.AddMouseButtonEvent(0, true);
    check(frame(view) == Action::None && view.comparing, "held comparison");
    io.AddMouseButtonEvent(0, false);
    check(frame(view) == Action::None && !view.comparing, "release comparison");
    check(click(view, "##reset") == Action::Reset, "part reset");
    check(click(view, "##save") == Action::Save, "save");
    check(click(view, "##cancel") == Action::Cancel, "cancel");

    io.DisplaySize = {1280, 720};
    view.status = "Missing texture 100% ##file";
    view.error = true;
    frame(view);
    frame(view);
    check(item("##save").Max.y < io.DisplaySize.y && item("##cancel").Min.y > 0, "720p controls");
    check(item("##compare").Min.x > io.DisplaySize.x/2, "character space");
    io.FontGlobalScale = 14.f/22.f;
    view.chinese = true;
    frame(view);
    frame(view);
    check(item("##keepFolds").Max.x < item("##replace").Min.x &&
          item("##refresh").Max.y < item("##compare").Min.y, "720p texture controls fit");
    check(click(view, "##replace") == Action::Preview && view.style.replace, "720p mode switch");
    view.selected = -1;
    view.comparing = true;
    frame(view);
    check(!view.comparing && !widgets.contains("##save"), "lost part");
    io.DisplaySize = {1, 1};
    frame(view);
    check(!widgets.contains("##refresh"), "minimized display");
    ImGui::DestroyContext();
    std::cout << "Editor interactions passed\n";
}
