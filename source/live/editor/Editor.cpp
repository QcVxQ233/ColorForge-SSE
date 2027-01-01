#include "editor.hpp"
#include <imgui.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <numbers>

namespace cf::editor {
namespace {
namespace ui = ImGui;
using std::string_view;

constexpr ImU32 rgb(unsigned c, unsigned a = 255)
{
    return IM_COL32(c >> 16, (c >> 8) & 255, c & 255, a);
}

constexpr auto ink = rgb(0xf6f5fb), muted = rgb(0xabaaba), accent = rgb(0xc2afff);
constexpr auto layer = rgb(0x2a2a37), hover = rgb(0x393848), line = rgb(0x41404f);
constexpr auto accentBg = rgb(0x45395f), dark = rgb(0x211b32), white = rgb(0xffffff);

// A subset of the desktop swatches, ordered for the smaller in-game panel.
constexpr unsigned palette[] = {
    0xffffff, 0xc4c6d4, 0x515365, 0x171822, 0xf28795, 0xca465e, 0x922945, 0xf6a555,
    0xf9da8d, 0x99cb8e, 0x227e60, 0x71dad9, 0x4588e1, 0x223d79, 0x7153c7, 0xe679bb,
};

float em(float factor) { return std::round(ui::GetFontSize() * .90f * factor); }
float width() { return ui::GetContentRegionAvail().x; }
void space(float h) { ui::Dummy({0, em(h)}); }
void next(float gap) { ui::SameLine(0, em(gap)); }
ImDrawList* canvas() { return ui::GetWindowDrawList(); }

struct Theme {
    ImGuiStyle original = ui::GetStyle();

    Theme()
    {
        auto& s = ui::GetStyle();
        s.WindowPadding = {em(1.25f), em(1.15f)};
        s.ItemSpacing = {0, 0};
        s.FramePadding = {em(.75f), em(.48f)};
        s.WindowRounding = em(1.05f);
        s.PopupRounding = s.FrameRounding = em(.55f);
        s.WindowBorderSize = s.PopupBorderSize = 1;
        s.FrameBorderSize = 0;
        s.ScrollbarSize = em(.6f);
        s.GrabMinSize = em(.84f);
        auto color = [&](ImGuiCol c, ImU32 v) { s.Colors[c] = ui::ColorConvertU32ToFloat4(v); };
        color(ImGuiCol_WindowBg, rgb(0x191923, 248));
        color(ImGuiCol_PopupBg, rgb(0x22222d));
        color(ImGuiCol_Border, line);
        color(ImGuiCol_Text, ink);
        color(ImGuiCol_TextDisabled, muted);
        color(ImGuiCol_FrameBg, layer);
        color(ImGuiCol_FrameBgHovered, hover);
        color(ImGuiCol_FrameBgActive, hover);
        color(ImGuiCol_Header, accentBg);
        color(ImGuiCol_HeaderHovered, hover);
        color(ImGuiCol_HeaderActive, accentBg);
        color(ImGuiCol_ScrollbarBg, 0);
        color(ImGuiCol_ScrollbarGrab, line);
        color(ImGuiCol_NavCursor, accent);
        color(ImGuiCol_TextSelectedBg, rgb(0x7964b5));
    }

    ~Theme() { ui::GetStyle() = original; }
};

void text(ImVec2 at, ImU32 color, string_view value)
{
    if (!value.empty()) canvas()->AddText(at, color, value.data(), value.data() + value.size());
}

void centered(ImVec2 p, ImVec2 size, ImU32 color, string_view value)
{
    const auto length = ui::CalcTextSize(value.data(), value.data() + value.size());
    text({p.x + (size.x - length.x) / 2, p.y + (size.y - length.y) / 2}, color, value);
}

// Labels and paths come from the game. Draw them literally, including '#' and '%'.
void clipped(ImVec2 p, float available, ImU32 color, string_view value)
{
    if (value.empty() || available <= 0) return;
    if (ui::CalcTextSize(value.data(), value.data() + value.size()).x <= available) {
        text(p, color, value);
        return;
    }
    const float stop = available - ui::CalcTextSize("...").x;
    if (stop <= 0) return;
    const char* end = value.data();
    const auto extent = ui::GetFont()->CalcTextSizeA(ui::GetFontSize(), stop, 0, value.data(),
        value.data() + value.size(), &end);
    text(p, color, value.substr(0, end - value.data()));
    text({p.x + extent.x, p.y}, color, "...");
}

void tip(string_view value)
{
    if (!value.empty() && ui::BeginItemTooltip()) {
        ui::PushTextWrapPos(em(24));
        ui::TextUnformatted(value.data(), value.data() + value.size());
        ui::PopTextWrapPos();
        ui::EndTooltip();
    }
}

enum class Tone { Plain, Quiet, Primary, Active };
enum class Icon { None, Eye, Check };
bool button(const char* id, const char* label, float w, float h, Tone tone = Tone::Plain, Icon icon = Icon::None)
{
    const auto p = ui::GetCursorScreenPos();
    const bool clicked = ui::InvisibleButton(id, {w, h}, ImGuiButtonFlags_EnableNav);
    const bool down = ui::IsItemActive();
    const bool hot = ui::IsItemHovered() || down;
    const auto bg = tone == Tone::Primary ? (down ? rgb(0xab91fa) : hot ? rgb(0xd4c6ff) : accent)
                  : down ? rgb(0x504664)
                  : tone == Tone::Active ? (hot ? rgb(0x544772) : accentBg)
                  : hot ? hover : tone == Tone::Quiet ? 0 : layer;
    const auto fg = tone == Tone::Primary ? dark : tone == Tone::Active ? accent
                  : tone == Tone::Quiet && !hot ? muted : ink;
    canvas()->AddRectFilled(p, {p.x + w, p.y + h}, ui::GetColorU32(bg), em(.55f));
    if (tone == Tone::Active)
        canvas()->AddRect(p, {p.x + w, p.y + h}, rgb(0xc2afff, 140), em(.55f));
    const auto fontColor = ui::GetColorU32(fg);
    const float free = w - ui::CalcTextSize(label).x;
    if (icon == Icon::None || free < em(2.4f)) {
        centered(p, {w, h}, fontColor, label);
    } else {
        const float x = p.x + free/2 - em(.2f), y = p.y + h/2, r = em(.47f);
        if (icon == Icon::Eye) {
            canvas()->AddBezierQuadratic({x-r,y}, {x,y-r*1.35f}, {x+r,y}, fontColor, 1.5f);
            canvas()->AddBezierQuadratic({x-r,y}, {x,y+r*1.35f}, {x+r,y}, fontColor, 1.5f);
            canvas()->AddCircleFilled({x,y}, r*.36f, fontColor);
        } else {
            canvas()->AddLine({x-r*.8f,y}, {x-r*.3f,y+r*.5f}, fontColor, 2);
            canvas()->AddLine({x-r*.3f,y+r*.5f}, {x+r*.8f,y-r*.6f}, fontColor, 2);
        }
        text({x+r*2, y-ui::GetFontSize()/2}, fontColor, label);
    }
    return clicked;
}

ImU32 color32(const std::array<float, 3>& c)
{
    return ui::ColorConvertFloat4ToU32({c[0], c[1], c[2], 1});
}

void dye(Style& style, const std::array<float, 3>& color)
{
    style.presetTint = false;
    style.color = color;
    if (style.strength <= 0) style.strength = 1;
}

// Let ImGui manage focus, dragging, keyboard steps and clipping. Only the track
// and value readout are drawn here, so all ranges share the same controls.
bool slider(const char* id, const char* label, float& value, int lo, int hi,
            const char* autoLabel = nullptr, float inherit = 0)
{
    const auto p = ui::GetCursorScreenPos();
    const float w = width(), h = ui::GetFrameHeight(), field = std::min(em(7.8f), w * .38f);
    const bool angle = lo < 0, automatic = autoLabel && value < 0;
    const float unit = angle ? 1.f : 100.f;
    int n = int(std::round((automatic ? inherit : value) * unit + .0001f));
    ui::AlignTextToFramePadding();
    ui::TextUnformatted(label);
    ui::SameLine(field);
    ui::SetNextItemWidth(std::max(em(2), w - field - em(3.5f)));
    ui::PushStyleVar(ImGuiStyleVar_Alpha, 0);
    const bool moved = ui::SliderInt(id, &n, lo, hi, "%d", ImGuiSliderFlags_NoInput);
    ui::PopStyleVar();
    const bool changed = moved || (automatic && ui::IsItemClicked());
    if (changed) value = n / unit;
    const float y = p.y + h / 2;
    const float start = ui::GetItemRectMin().x + em(.44f), end = ui::GetItemRectMax().x - em(.44f);
    const float x = start + (end - start) * float(n - lo) / float(hi - lo);
    const bool hot = ui::IsItemHovered() || ui::IsItemActive() || ui::IsItemFocused();
    const auto thick = std::max(3.f, em(.2f));
    canvas()->AddLine({start, y}, {end, y}, line, thick);
    canvas()->AddLine({start, y}, {x, y}, automatic && !changed ? muted : accent, thick);
    if (hot) canvas()->AddCircleFilled({x, y}, em(.65f), rgb(0xc2afff, 60));
    canvas()->AddCircleFilled({x, y}, em(.38f), hot ? white : ink);
    char display[16];
    std::snprintf(display, sizeof(display), angle ? "%d°" : "%d%%", n);
    const char* readout = automatic && !changed ? autoLabel : display;
    text({p.x + w - ui::CalcTextSize(readout).x, y - ui::GetFontSize()/2}, hot ? accent : ink, readout);
    return changed;
}

// Tint the rounded primitive's vertices. Two layers produce a true HSV field
// without an extra texture, backend extension or square corners.
void gradient(ImVec2 a, ImVec2 b, ImU32 start, ImU32 end, bool vertical = false,
              ImDrawFlags corners = 0)
{
    auto* dl = canvas();
    const int first = dl->VtxBuffer.Size;
    dl->AddRectFilled(a, b, white, em(.55f), corners);
    const auto c0 = ui::ColorConvertU32ToFloat4(start), c1 = ui::ColorConvertU32ToFloat4(end);
    for (int i = first; i < dl->VtxBuffer.Size; ++i) {
        auto& v = dl->VtxBuffer[i];
        float k = vertical ? (v.pos.y - a.y) / (b.y - a.y) : (v.pos.x - a.x) / (b.x - a.x);
        k = std::clamp(k, 0.f, 1.f);
        v.col = ui::ColorConvertFloat4ToU32({std::lerp(c0.x, c1.x, k), std::lerp(c0.y, c1.y, k),
            std::lerp(c0.z, c1.z, k), std::lerp(c0.w, c1.w, k) * ui::ColorConvertU32ToFloat4(v.col).w});
    }
}

void marker(ImVec2 at)
{
    canvas()->AddCircle(at, em(.42f), rgb(0x000000, 140), 24, 4);
    canvas()->AddCircle(at, em(.42f), white, 24, 2);
}

bool spectrum(Style& s, float height)
{
    float h, sat, v;
    ui::ColorConvertRGBtoHSV(s.color[0], s.color[1], s.color[2], h, sat, v);
    auto* storage = ui::GetStateStorage();
    const auto hueKey = ui::GetID("rememberHue"), satKey = ui::GetID("rememberSat");
    if (sat == 0 || (h == 0 && storage->GetFloat(hueKey) == 1)) h = storage->GetFloat(hueKey);
    if (v == 0) sat = storage->GetFloat(satKey);
    const auto pos = ui::GetCursorScreenPos();
    const float w = width();
    auto mouse = ui::GetMousePos();
    ui::InvisibleButton("##spectrum", {w, height});
    bool changed = ui::IsItemActive();
    if (changed) {
        sat = std::clamp((mouse.x - pos.x) / w, 0.f, 1.f);
        v = std::clamp(1.f - (mouse.y - pos.y) / height, 0.f, 1.f);
    }
    space(.77f);
    const auto strip = ui::GetCursorScreenPos();
    ui::InvisibleButton("##hue", {w, em(1.2f)});
    if (ui::IsItemActive()) {
        h = std::clamp((mouse.x - pos.x) / w, 0.f, 1.f);
        if (s.strength == 0 && sat == 0) sat = .7f;
        changed = true;
    }
    if (changed) {
        std::array<float, 3> c;
        ui::ColorConvertHSVtoRGB(h, sat, v, c[0], c[1], c[2]);
        changed = s.color != c || s.strength == 0;
        if (changed) dye(s, c);
    }
    storage->SetFloat(hueKey, h);
    storage->SetFloat(satKey, sat);
    const ImVec2 end{pos.x + w, pos.y + height};
    gradient(pos, end, white, ImColor::HSV(h, 1, 1));
    gradient(pos, end, 0, rgb(0), true);
    const float margin = em(.52f);
    marker({pos.x + std::clamp(sat * w, margin, w - margin),
            pos.y + std::clamp((1 - v) * height, margin, height - margin)});
    for (int i = 0; i < 6; ++i) {
        auto corners = i == 0 ? ImDrawFlags_RoundCornersLeft : i == 5 ? ImDrawFlags_RoundCornersRight
                        : ImDrawFlags_RoundCornersNone;
        gradient({strip.x + w * i / 6, strip.y + em(.3f)},
                 {strip.x + w * (i + 1) / 6, strip.y + em(.9f)},
                 ImColor::HSV(i / 6.f, 1, 1), ImColor::HSV((i + 1) / 6.f, 1, 1), false, corners);
    }
    marker({strip.x + std::clamp(h * w, margin, w - margin), strip.y + em(.6f)});
    return changed;
}

// Shade miniature material samples once. This is a tiny mesh in the ImGui
// vertex buffer, so no extra textures or D3D state changes are needed.
void ball(ImVec2 center, float radius, int index)
{
    constexpr int slices = 24, rings = 8;
    struct Vertex { ImVec2 pos; ImU32 color; };
    static const auto samples = [] {
        std::array<std::array<Vertex, (rings+1)*slices>, presets.size()> result;
        for (std::size_t i = 0; i < presets.size(); ++i) {
            const auto& p = presets[i];
            const auto base = ui::ColorConvertU32ToFloat4(rgb(p.tint ? p.tint : 0xb6afca));
            const auto rough = p.roughness < 0 ? .55f : p.roughness;
            for (int j = 0; j <= rings; ++j) {
                const float angle = std::numbers::pi_v<float> * j / (2*rings);
                const float z = std::cos(angle);
                for (int k = 0; k < slices; ++k) {
                    const float phi = 2 * std::numbers::pi_v<float> * k / slices;
                    const float x = std::sin(angle)*std::cos(phi), y = std::sin(angle)*std::sin(phi);
                    const float diffuse = std::max(0.f, -.46f*x - .7f*y + .55f*z);
                    const float highlight = std::pow(std::max(0.f, -.33f*x - .45f*y + .83f*z),
                        4.f + 82.f*(1-rough)*(1-rough));
                    float light = .33f + .67f*diffuse;
                    if (p.metallic > .5f) {
                        // The two bands stand in for sky and ground reflections.
                        const float ry = 2*y*z + .18f*x;
                        light = .16f + .86f * std::clamp(-ry * 6, 0.f, 1.f) +
                            .52f * std::max(0.f, 1 - std::abs(ry - .83f)*4);
                    }
                    const float shine = highlight * p.specular * .75f + .18f*(1-z)*(1-z);
                    const auto shade = [=](float c) { return c*light + shine; };
                    auto color = ui::ColorConvertFloat4ToU32({shade(base.x), shade(base.y), shade(base.z), 1});
                    result[i][j*slices+k] = {{x, y}, color};
                }
            }
        }
        return result;
    }();
    auto* dl = canvas();
    dl->PrimReserve(rings*slices*6, (rings+1)*slices);
    const auto first = dl->_VtxCurrentIdx;
    for (const auto& [p, tint] : samples[index])
        dl->PrimWriteVtx({center.x+p.x*radius, center.y+p.y*radius}, ui::GetFontTexUvWhitePixel(), tint);
    for (int j = 0; j < rings; ++j) {
        for (int k = 0; k < slices; ++k) {
            const auto a = first + j*slices + k, b = first + j*slices + (k+1)%slices;
            for (auto offset : {a, a+slices, b+slices, a, b+slices, b}) dl->PrimWriteIdx(ImDrawIdx(offset));
        }
    }
    dl->AddCircle(center, radius, rgb(0xffffff, 44), slices, 1);
}

string_view basename(string_view file)
{
    return file.substr(file.find_last_of("/\\") + 1);
}

// Only pair a sibling map after an explicit click. Prefer the same extension,
// but keep a matching normal the player has already chosen even in mixed sets.
string_view pairedNormal(const Style& style, std::span<const std::string> files)
{
    string_view base = style.base;
    if (base.size() < 5) return {};
    const string_view ext = base.substr(base.size()-4);
    base.remove_suffix(4);
    if (base.size() >= 2 && sameTexturePath(base.substr(base.size()-2), "_n")) return {};
    if (basename(base).size() > 2 && sameTexturePath(base.substr(base.size()-2), "_d")) base.remove_suffix(2);
    string_view match;
    for (string_view path : files) {
        if (path.size() != base.size()+6 || !sameTexturePath(path.substr(0, base.size()), base)
            || !sameTexturePath(path.substr(base.size(), 2), "_n")) continue;
        if (sameTexturePath(path, style.normal)) return path;
        const bool preferred = sameTexturePath(path.substr(path.size()-4), ext);
        if (preferred && style.normal.empty()) return path;
        if (match.empty() || preferred) match = path;
    }
    return match;
}

void thumbnail(std::uintptr_t image)
{
    const auto a = ui::GetCursorScreenPos();
    const auto edge = ui::GetFrameHeight() + em(1.8f);
    const auto b = ImVec2{a.x+edge, a.y+edge};
    ui::Dummy({edge, edge});
    if (image) {
        canvas()->AddImageRounded(ImTextureID(image), a, b, {0,0}, {1,1}, white, em(.55f));
        if (ui::BeginItemTooltip()) {
            ui::Image(ImTextureID(image), {em(13), em(13)});
            ui::EndTooltip();
        }
    } else {
        canvas()->AddRectFilled(a, b, layer, em(.55f));
        const auto x = a.x+edge*.5f, y = a.y+edge*.5f, r = em(.72f);
        canvas()->AddRect({x-r,y-r*.82f}, {x+r,y+r*.82f}, muted, em(.18f), 0, 1.5f);
        canvas()->AddCircleFilled({x+r*.46f, y-r*.36f}, r*.17f, muted);
        canvas()->AddLine({x-r, y+r*.4f}, {x-r*.35f, y-r*.2f}, muted, 1.5f);
        canvas()->AddLine({x-r*.35f, y-r*.2f}, {x+r*.7f, y+r*.82f}, muted, 1.5f);
    }
}

struct Panel {
    View& view;
    Action action = Action::None;

    const char* tr(const char* en, const char* zh) const { return view.chinese ? zh : en; }

    void header()
    {
        const float h = em(1.85f), w = width(), r = em(.50f);
        const auto p = ui::GetCursorScreenPos();
        // Folded swatches form the ColorForge mark.
        for (int i = 0; i < 3; ++i) {
            const float x = p.x + r * (1.0f + i * .62f), y = p.y + h*.5f;
            const auto tint = i == 0 ? rgb(0x8d70f0) : i == 1 ? accent : rgb(0xe0d6ff);
            canvas()->AddQuadFilled({x-r, y+r}, {x-r*.1f, y-r}, {x+r*.44f, y-r}, {x-r*.46f, y+r}, tint);
        }
        ImFont* heading = ui::GetIO().Fonts->Fonts.Size > 1 ? ui::GetIO().Fonts->Fonts[1] : ui::GetFont();
        const auto size = heading->FontSize * ui::GetIO().FontGlobalScale * heading->Scale;
        canvas()->AddText(heading, size, {p.x + em(1.75f), p.y + (h-size)/2}, ink, "ColorForge");
        const float remaining = h + (view.hasChinese ? em(2.8f) : 0);
        ui::Dummy({w - remaining, h});
        if (view.hasChinese) {
            next(0);
            if (button("##language", tr("中", "EN"), em(2.8f), h, Tone::Quiet)) view.chinese = !view.chinese;
        }
        next(0);
        if (button("##cancel", "", h, h, Tone::Quiet)) action = Action::Cancel;
        const auto c = ImVec2{p.x+w-h/2, p.y+h/2};
        const float x = em(.28f);
        canvas()->AddLine({c.x-x, c.y-x}, {c.x+x, c.y+x}, ink, 1.6f);
        canvas()->AddLine({c.x+x, c.y-x}, {c.x-x, c.y+x}, ink, 1.6f);
        tip(tr("Cancel all edits  (Esc)", "取消本次全部修改  (Esc)"));
    }

    template<class Label>
    int combo(const char* id, int count, int selected, string_view preview, Label row, bool showCount)
    {
        auto* draw = canvas();
        const auto p = ui::GetCursorScreenPos();
        const float w = width(), h = ui::GetFrameHeight();
        int clicked = -1;
        ui::PushID(id);
        ui::SetNextItemWidth(w);
        ui::SetNextWindowSizeConstraints({w, 0}, {w, em(18)});
        if (ui::BeginCombo(id, "", ImGuiComboFlags_NoArrowButton)) {
            ImGuiListClipper clipper;
            clipper.Begin(count, h);
            if (selected >= 0) clipper.IncludeItemByIndex(selected);
            while (clipper.Step()) {
                for (int i = clipper.DisplayStart; i < clipper.DisplayEnd; ++i) {
                    const auto pos = ui::GetCursorScreenPos();
                    const float rowWidth = width();
                    ui::PushID(i);
                    if (ui::Selectable("##option", i == selected, 0, {0, h})) clicked = i;
                    if (i == selected) ui::SetItemDefaultFocus();
                    const auto name = row(i);
                    const bool shorten = !showCount &&
                        ui::CalcTextSize(name.data(), name.data()+name.size()).x > rowWidth;
                    clipped({pos.x, pos.y + (h-ui::GetFontSize())/2}, rowWidth, ink, shorten ? basename(name) : name);
                    tip(name);
                    ui::PopID();
                }
            }
            ui::EndCombo();
        }
        ui::PopID();
        tip(preview);
        const float mid = p.y + h * .5f, arrow = p.x + w - em(1.1f), d = em(.26f);
        draw->AddLine({arrow-d, mid-d/2}, {arrow, mid+d/2}, muted, 1.6f);
        draw->AddLine({arrow+d, mid-d/2}, {arrow, mid+d/2}, muted, 1.6f);
        float end = arrow - em(.9f);
        if (showCount) {
            char buf[40];
            std::snprintf(buf, sizeof(buf), "%d / %d", selected + 1, count);
            end -= ui::CalcTextSize(buf).x;
            text({end, mid - ui::GetFontSize()/2}, muted, buf);
            end -= em(.65f);
        }
        const float left = p.x + em(.75f);
        clipped({left, mid-ui::GetFontSize()/2}, end-left, ink, showCount ? preview : basename(preview));
        return clicked;
    }

    int tabs()
    {
        auto* storage = ui::GetStateStorage();
        const auto key = ui::GetID("section");
        int active = storage->GetInt(key);
        const float w = width(), gap = em(.15f), h = em(2.1f);
        const char* ids[] = {"##dye", "##material", "##texture"};
        const char* labels[] = {tr("Dye", "染色"), tr("Material", "材质"), tr("Texture", "纹理")};
        for (int i = 0; i < 3; ++i) {
            if (i) next(.15f);
            if (button(ids[i], labels[i], (w - gap*2) / 3, h, i == active ? Tone::Active : Tone::Quiet))
                active = i;
        }
        storage->SetInt(key, active);
        return active;
    }

    bool colors()
    {
        auto& s = view.style;
        const float picker = std::clamp(ui::GetContentRegionAvail().y - em(15.9f), em(7), em(13));
        bool edited = spectrum(s, picker);
        space(.6f);
        const auto p = ui::GetCursorScreenPos();
        const float w = width(), h = ui::GetFrameHeight(), clear = em(6.4f);
        const auto color = color32(s.color);
        ui::Dummy({h, h});
        canvas()->AddRectFilled(p, {p.x+h, p.y+h}, color, em(.5f));
        canvas()->AddRect(p, {p.x+h, p.y+h}, line, em(.5f));
        next(.65f);
        char hex[7];
        std::snprintf(hex, sizeof(hex), "%02X%02X%02X", color & 255, (color >> 8) & 255, (color >> 16) & 255);
        const float field = w - h - clear - em(1.3f);
        const auto pos = ui::GetCursorScreenPos();
        const bool showHash = field > em(7.5f);
        if (showHash) ui::PushStyleVarX(ImGuiStyleVar_FramePadding, em(1.5f));
        ui::SetNextItemWidth(field);
        if (ui::InputText("##hex", hex, sizeof(hex), ImGuiInputTextFlags_CharsHexadecimal |
                ImGuiInputTextFlags_CharsUppercase | ImGuiInputTextFlags_AutoSelectAll) && std::strlen(hex) == 6) {
            const auto c = ui::ColorConvertU32ToFloat4(rgb(unsigned(std::strtoul(hex, nullptr, 16))));
            dye(s, {c.x,c.y,c.z});
            edited = true;
        }
        if (showHash) {
            ui::PopStyleVar();
            text({pos.x+em(.65f),pos.y+(h-ui::GetFontSize())/2}, muted, "#");
        }
        tip(tr("Hex color, e.g. 7258D3", "输入六位颜色值，如 7258D3"));
        next(.65f);
        ui::BeginDisabled(s.strength == 0);
        if (button("##clearDye", tr("Clear dye", "清除染色"), clear, h)) {
            s.presetTint = false;
            s.strength = 0;
            edited = true;
        }
        ui::EndDisabled();
        space(1.f);
        const float gap = em(.42f), cell = (w - gap * 7) / 8;
        for (int i = 0; i < 16; ++i) {
            if (i == 8) space(.42f);
            else if (i) next(.42f);
            ui::PushID(i);
            if (button("##swatch", "", cell, em(1.5f))) {
                const auto c = ui::ColorConvertU32ToFloat4(rgb(palette[i]));
                dye(s, {c.x, c.y, c.z});
                edited = true;
            }
            const auto a = ui::GetItemRectMin(), b = ui::GetItemRectMax();
            canvas()->AddRectFilled(a, b, rgb(palette[i]), em(.42f));
            if (rgb(palette[i]) == color && s.strength > 0) {
                const auto x = (a.x+b.x)*.5f, y = (a.y+b.y)*.5f, r = em(.37f);
                const bool light = s.color[0]*.30f + s.color[1]*.59f + s.color[2]*.11f > .62f;
                canvas()->AddLine({x-r,y}, {x-r*.3f,y+r*.65f}, light ? dark : white, 2);
                canvas()->AddLine({x-r*.3f,y+r*.65f}, {x+r,y-r*.65f}, light ? dark : white, 2);
            } else if (ui::IsItemHovered())
                canvas()->AddRect(a, b, white, em(.42f), 0, 2);
            ui::PopID();
        }
        space(.9f);
        if (slider("##strength", tr("Dye strength", "染色强度"), s.strength, 0, 100)) {
            s.presetTint = false;
            edited = true;
        }
        edited |= slider("##detail", tr("Shading", "原图明暗"), s.detail, 0, 100);
        return edited;
    }

    bool materials()
    {
        auto& s = view.style;
        bool edited = false;
        const float gap = em(.38f), w = (width() - gap * 3) / 4;
        const float h = em(3.34f);
        for (int i = 0; i < int(presets.size()); ++i) {
            if (i && i%4 == 0) space(.38f);
            else if (i) next(.38f);
            ui::PushID(i);
            const auto& preset = presets[i];
            const auto name = view.chinese ? preset.zh : preset.en;
            const bool active = s.preset == i;
            const auto p = ui::GetCursorScreenPos();
            if (button("##preset", "", w, h, active ? Tone::Active : Tone::Plain)) {
                applyPreset(s, i);
                edited = true;
            }
            ball({p.x + w/2, p.y + em(1.04f)}, em(.76f), i);
            const auto shortName = view.chinese ? name : preset.id == "patent" ? "Patent"
                : preset.id == "steel" ? "Steel" : preset.id == "rose_gold" && ui::CalcTextSize("Rose gold").x + em(.3f) > w ? "Rose" : name;
            centered({p.x, p.y + em(1.75f)}, {w, em(1.35f)}, active ? accent : ink, shortName);
            tip(name);
            ui::PopID();
        }
        space(.75f);
        edited |= slider("##roughness", tr("Roughness", "粗糙度"), s.roughness, 0, 100, tr("Auto","自动"), .55f);
        edited |= slider("##metallic", tr("Metallic", "金属度"), s.metallic, 0, 100, tr("Auto","自动"));
        edited |= slider("##specular", tr("Specular", "高光亮度"), s.specular, 0, 200);
        edited |= slider("##reflection", tr("Reflection", "反射强度"), s.reflection, 0, 200);
        edited |= slider("##grain", tr("Grain", "纹理细节"), s.grain, 0, 100);
        edited |= slider("##normalStrength", tr("Normal depth", "法线强度"), s.normalStrength, 0, 200);
        return edited;
    }

    bool textureField(const char* id, const char* label, std::string& value, std::uintptr_t image,
                      string_view pair = {})
    {
        bool edited = false;
        thumbnail(image);
        next(.75f);
        ui::BeginGroup();
        const auto p = ui::GetCursorScreenPos();
        const float buttonWidth = pair.empty() ? 0 : em(6.1f);
        ui::Dummy({width()-buttonWidth, em(1.5f)});
        text({p.x, p.y+em(.16f)}, muted, label);
        if (!pair.empty()) {
            next(0);
            if (sameTexturePath(value, pair)) {
                const auto* matched = tr("Paired", "已配对");
                const auto right = ui::GetCursorScreenPos().x + buttonWidth;
                ui::Dummy({buttonWidth, em(1.5f)});
                text({right-ui::CalcTextSize(matched).x, p.y+em(.16f)}, accent, matched);
            } else if (button("##pair", tr("Match _n", "匹配 _n"), buttonWidth, em(1.5f), Tone::Active)) {
                value = pair;
                edited = true;
            }
            tip(pair);
        }
        space(.3f);
        const auto& paths = view.textures;
        const auto it = value.empty() ? paths.end() :
            std::ranges::find_if(paths, [&](string_view path){ return sameTexturePath(path, value); });
        const int selected = value.empty() ? 0 : it == paths.end() ? -1 : int(it - paths.begin())+1;
        const string_view original = tr("Original texture", "原贴图");
        auto row = [&](int i) -> string_view { return i == 0 ? original : string_view(paths[i-1]); };
        const int choice = combo(id, int(paths.size())+1, selected, value.empty() ? original : value, row, false);
        if (choice != -1 && choice != selected) {
            value = choice == 0 ? std::string{} : paths[choice-1];
            edited = true;
        }
        ui::EndGroup();
        return edited;
    }

    bool textureMode(bool& replace)
    {
        const auto p = ui::GetCursorScreenPos();
        const float inset = em(.18f), h = em(2), w = width();
        const float segment = (w - 3*inset) / 2;
        canvas()->AddRectFilled(p, {p.x+w, p.y+h+2*inset}, rgb(0x252530), em(.7f));
        space(.18f);
        ui::Dummy({inset,h});
        next(0);
        const bool keep = button("##keepFolds", tr("Keep folds", "保留褶皱"), segment, h,
            replace ? Tone::Quiet : Tone::Active, replace ? Icon::None : Icon::Check);
        tip(tr("Layer the texture over the outfit's existing shading and folds.",
               "叠加纹理，保留服装的明暗和褶皱。"));
        next(.18f);
        const bool direct = button("##replace", tr("Replace", "直接替换"), segment, h,
            replace ? Tone::Active : Tone::Quiet, replace ? Icon::Check : Icon::None);
        tip(tr("Replace color and normals at the selected blend strength. Keep the original transparency.",
               "按纹理强度替换底色和法线，保留原图透明度。"));
        space(.18f);
        if ((direct && !replace) || (keep && replace)) {
            replace = direct;
            return true;
        }
        return false;
    }

    bool textures()
    {
        auto& s = view.style;
        bool edited = textureField("##base", tr("Base color", "底色贴图"), s.base, view.basePreview);
        space(1.1f);
        edited |= textureField("##normal", tr("Normal map", "法线贴图"), s.normal,
            view.normalPreview, pairedNormal(s, view.textures));
        space(1.2f);
        edited |= textureMode(s.replace);
        space(.9f);
        edited |= slider("##scale", tr("Scale", "纹理缩放"), s.textureScale, 5, 800);
        edited |= slider("##angle", tr("Rotation", "旋转角度"), s.textureAngle, -180, 180);
        edited |= slider("##blend", tr("Blend", "纹理强度"), s.textureStrength, 0, 100);
        space(.9f);
        const float w = width(), h = em(2), refresh = em(6.3f);
        const char* ids[] = {"##half", "##one", "##double"};
        const char* names[] = {"0.5×", "1×", "2×"};
        for (int i = 0; i < 3; ++i) {
            if (i) next(.4f);
            if (button(ids[i], names[i], (w - 2*em(.4f))/3, h)) {
                s.textureScale = std::clamp(i == 1 ? 1.f : s.textureScale * (i == 0 ? .5f : 2.f), .05f, 8.f);
                edited = true;
            }
        }
        space(1.15f);
        const float infoWidth = w - refresh - em(.5f);
        const auto p = ui::GetCursorScreenPos();
        char count[64];
        std::snprintf(count, sizeof(count), tr("%d textures  ·  DDS / PNG", "%d 张贴图  ·  DDS / PNG"),
                      int(view.textures.size()));
        clipped(p, infoWidth, muted, count);
        constexpr auto folder = "Data\\textures\\ColorForge\\Live";
        clipped({p.x, p.y+em(1.35f)}, infoWidth, muted, folder);
        ui::Dummy({infoWidth, em(2.5f)});
        tip(folder);
        next(.5f);
        if (button("##refresh", tr("Refresh", "刷新列表"), refresh, em(2.5f))) action = Action::Rescan;
        return edited;
    }

    void footerHint(float w)
    {
        const auto p = ui::GetCursorScreenPos();
        ui::Dummy({w, em(1)});
        if (!view.status.empty() || view.saving) {
            const auto status = !view.status.empty() ? view.status : tr("Applying changes...", "正在应用修改");
            clipped(p, w, view.error ? rgb(0xffa49e) : muted, status);
            tip(status);
            return;
        }

        const float offset = em(1.18f);
        const bool dragging = view.orbitAvailable && view.orbitActive;
        const auto color = dragging ? accent : muted;
        auto hint = [&](const char* label, const char* compact) {
            clipped({p.x + offset, p.y}, w - offset, color,
                    ui::CalcTextSize(label).x <= w - offset ? label : compact);
        };
        if (dragging)
            hint(tr("Release to stop orbiting  ·  Scroll to zoom", "松开左键停止旋转  ·  滚轮缩放"),
                 tr("Release to stop", "松开左键停止旋转"));
        else if (view.dirty)
            hint(tr("Make a game save after applying.", "应用后请在游戏中存档"),
                 tr("Save game after applying", "应用后请存档"));
        else if (!view.orbitAvailable)
            hint(tr("Open in third person to orbit and zoom", "切换到第三人称再打开面板即可旋转和缩放"),
                 tr("Switch to third person", "请切换到第三人称"));
        else
            hint(tr("Drag outside to orbit · Scroll to zoom · Middle-click to reset",
                    "面板外左键拖动旋转视角  ·  滚轮缩放  ·  中键复位"),
                 tr("Drag to orbit  ·  Scroll to zoom", "面板外拖动旋转  ·  滚轮缩放"));

        // A small mouse marks the area that reveals the full control guide.
        const float x = p.x + em(.36f), y = p.y + ui::GetFontSize()/2;
        const float r = em(.30f), h = em(.46f);
        canvas()->AddRect({x-r, y-h}, {x+r, y+h}, color, r, 0, 1.5f);
        canvas()->AddLine({x, y-h*.55f}, {x, y-h*.14f}, view.orbitAvailable ? accent : muted, 2);
        tip(view.orbitAvailable
            ? tr("Outside the panel, drag with the left button to orbit.\nScroll to zoom. Middle-click to reset the view.\nEsc cancels all edits.",
                 "在面板外按住左键拖动，旋转视角。\n滚轮缩放，单击中键重置视角。\n按 Esc 取消本次全部修改。")
            : tr("Close the panel and switch to third person.\nReopen it to orbit and zoom.\nEsc cancels all edits.",
                 "关闭面板，切换到第三人称。\n重新打开面板即可旋转和缩放。\n按 Esc 取消本次全部修改。"));
    }

    void footer()
    {
        const float w = width(), h = em(2.4f), gap = em(.48f);
        const auto at = ui::GetCursorScreenPos();
        canvas()->AddLine(at, {at.x + w, at.y}, line, 1);
        space(.8f);
        footerHint(w);
        space(.8f);
        const float compareWidth = (w-2*gap)*.39f;
        ui::BeginDisabled(view.saving);
        button("##compare", tr("Compare", "按住对比"), compareWidth, h, Tone::Plain, Icon::Eye);
        view.comparing = !view.saving && ui::IsItemActive();
        ui::EndDisabled();
        tip(tr("Hold to see the unedited part", "按住查看部件原貌"));
        next(.48f);
        if (button("##reset", tr("Reset", "还原"), (w-2*gap)*.25f, h)) action = Action::Reset;
        tip(tr("Restore this part only", "仅还原当前部件"));
        next(.48f);
        ui::BeginDisabled(!view.dirty || view.saving);
        if (button("##save", tr("Save", "保存"), (w-2*gap)*.36f, h, Tone::Primary, Icon::Check)) action = Action::Save;
        ui::EndDisabled();
        tip(tr("Apply changes to all edited parts", "应用本次所有部件的修改"));
    }

    void content()
    {
        header();
        space(1);
        if (view.selected < 0 || view.selected >= int(view.parts.size())) {
            ui::TextWrapped("%s", tr("Equip an outfit with editable parts.", "请穿上有可编辑部件的服装。"));
            space(1);
            if (!view.status.empty()) {
                const float available = width();
                clipped(ui::GetCursorScreenPos(), available, view.error ? rgb(0xffa49e) : muted, view.status);
                ui::Dummy({available, ui::GetFontSize()});
                tip(view.status);
            }
            space(1);
            if (button("##refresh", tr("Refresh", "刷新列表"), width(), em(2.2f))) action = Action::Rescan;
            return;
        }
        auto label = [&](int i) -> string_view { return view.parts[i].label; };
        const int choice = combo("##parts", int(view.parts.size()), view.selected, label(view.selected), label, true);
        if (choice >= 0 && choice != view.selected) {
            view.selected = choice;
            action = Action::Select;
        }
        space(.8f);
        const int section = tabs();
        space(1.f);
        const char* body[] = {"##colors", "##materials", "##textures"};
        if (ui::BeginChild(body[section], {0, -em(5.8f)}, ImGuiChildFlags_NavFlattened)) {
            // A gear refresh can replace a part at the same list index mid-drag.
            const auto& key = view.parts[view.selected].key;
            ui::PushID(view.selected);
            ui::PushID(int(key.armor));
            ui::PushID(int(key.addon));
            ui::PushID(key.shape.c_str());
            ui::PushID(key.diffuse.c_str());
            const bool edited = section == 0 ? colors() : section == 1 ? materials() : textures();
            if (edited && action == Action::None) action = Action::Preview;
            for (int i = 0; i < 5; ++i) ui::PopID();
        }
        ui::EndChild();
        space(.8f);
        footer();
    }
};
}

Action draw(View& view)
{
    view.comparing = false;
    if (!view.hasChinese) view.chinese = false;
    const auto space = ui::GetIO().DisplaySize;
    if (space.x < em(18) || space.y < em(18)) return Action::None;
    Theme theme;
    const float gap = std::min(em(1.5f), std::round(space.y * .02f));
    const float w = std::min(std::clamp(space.x*.43f, em(21.5f), em(26)), space.x-2*gap);
    const bool empty = view.selected < 0 || view.selected >= int(view.parts.size());
    const float h = std::min(space.y - 2*gap, em(empty ? (view.status.empty() ? 11.f : 14.f) : 45.5f));
    ui::SetNextWindowPos({space.x-gap, space.y/2}, ImGuiCond_Always, {1, .5f});
    ui::SetNextWindowSize({w, h});
    constexpr auto flags = ImGuiWindowFlags_NoDecoration | ImGuiWindowFlags_NoMove |
                           ImGuiWindowFlags_NoSavedSettings | ImGuiWindowFlags_NoScrollWithMouse;
    Panel panel{view};
    if (ui::Begin("###ColorForge", nullptr, flags)) panel.content();
    ui::End();
    return panel.action;
}

const char* glyphs()
{
    return
        "。上丝中亮仅件位住保修值光入全六列刷前匹半原反取可后哑图在天如存"
        "对射将属布应底度张强当戏或所按改放文新旋明暗有服本材染查档棉次比"
        "法泽消清游玫理瑰用白的皮看穿粗糙纹线细绒绸编缩色节表装角请貌质贴"
        "转辑输还部配金钢铜银镜除面革颜高鹅麻黄黑，自动°×"
        "留褶皱直接替换叠加和透已·"
        "正在松开左键停止滚轮切换到第三人称再打板即外拖复单击重置视关闭";
}
}
