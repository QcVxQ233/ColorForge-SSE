#include "overlay.hpp"
#include "overlay_state.hpp"
#include "textures.hpp"
#include <imgui.h>
#include <imgui_internal.h>
#include <imgui_impl_dx11.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <utility>

namespace cf {
namespace {
using Microsoft::WRL::ComPtr;
using Clock = std::chrono::steady_clock;

ImGuiKey keyboard(int code) {
    switch (code) {
    case 0x0E: return ImGuiKey_Backspace;
    case 0x0F: return ImGuiKey_Tab;
    case 0x1C: return ImGuiKey_Enter;
    case 0x1D: case 0x9D: return ImGuiMod_Ctrl;
    case 0x2A: case 0x36: return ImGuiMod_Shift;
    case 0x39: return ImGuiKey_Space;
    case 0xC7: return ImGuiKey_Home;
    case 0xC8: return ImGuiKey_UpArrow;
    case 0xC9: return ImGuiKey_PageUp;
    case 0xCB: return ImGuiKey_LeftArrow;
    case 0xCD: return ImGuiKey_RightArrow;
    case 0xCF: return ImGuiKey_End;
    case 0xD0: return ImGuiKey_DownArrow;
    case 0xD1: return ImGuiKey_PageDown;
    case 0xD3: return ImGuiKey_Delete;
    case 0x1E: return ImGuiKey_A;
    case 0x2E: return ImGuiKey_C;
    case 0x2F: return ImGuiKey_V;
    case 0x2D: return ImGuiKey_X;
    case 0x2C: return ImGuiKey_Z;
    default: return ImGuiKey_None;
    }
}

// Skyrim doesn't emit CharEvents during ordinary gameplay. The only free-form input is RGB hex.
char hexKey(int code) {
    if (code >= 2 && code <= 11) return "1234567890"[code-2];
    switch (code) {
    case 0x1E: return 'A';
    case 0x30: return 'B';
    case 0x2E: return 'C';
    case 0x20: return 'D';
    case 0x12: return 'E';
    case 0x21: return 'F';
    default: return 0;
    }
}
}

struct Overlay::Impl {
    std::filesystem::path fonts;
    ImGuiContext* context{};
    OverlayState::Cache renderState;
    ID3D11Device* device{};
    ImVec2 mouse{};
    Gestures gestures;
    Clock::time_point last{};
    float fontSize{};
    bool hasChinese{}, ctrl{};

    ~Impl() {
        if (!context) return;
        ImGui::SetCurrentContext(context);
        if (device) ImGui_ImplDX11_Shutdown();
        ImGui::DestroyContext(context);
    }
    bool initialize(Renderer& renderer, float size) {
        if (!context) context = ImGui::CreateContext();
        ImGui::SetCurrentContext(context);
        auto& io = ImGui::GetIO();
        if (device != renderer.device) {
            if (device) ImGui_ImplDX11_Shutdown();
            device = nullptr;
            if (!ImGui_ImplDX11_Init(renderer.device, renderer.context)) return false;
            device = renderer.device;
            io.IniFilename = io.LogFilename = nullptr;
            io.ConfigFlags |= ImGuiConfigFlags_NavEnableKeyboard | ImGuiConfigFlags_NoMouseCursorChange;
            io.MouseDrawCursor = true;
            ImGui::StyleColorsDark();
        }
        if (fontSize != size) {
            ImGui_ImplDX11_InvalidateDeviceObjects();
            io.Fonts->Clear();
            ImFontConfig config;
            io.Fonts->Flags |= ImFontAtlasFlags_NoPowerOfTwoHeight;
            config.OversampleH = size >= 32 ? 1 : 2;
            config.OversampleV = 1;
            auto add = [&](const char* file, float pixels, const ImWchar* ranges) -> ImFont* {
                if (!std::filesystem::is_regular_file(fonts/file)) return nullptr;
                auto path = (fonts/file).u8string();
                return ImGui::GetIO().Fonts->AddFontFromFileTTF(
                    reinterpret_cast<const char*>(path.c_str()), pixels, &config, ranges);
            };
            auto* regular = add("UI.otf", size, io.Fonts->GetGlyphRangesChineseFull());
            if (!regular) {
                config.SizePixels = size;
                io.Fonts->AddFontDefault(&config);
                log("Missing ColorForgeLive/UI.otf. Using English fallback.");
            }
            add("Heading.otf", std::round(size * 1.28f), nullptr);
            if (!io.Fonts->Build()) return false;
            hasChinese = regular && regular->FindGlyphNoFallback(0x4E2D);
            fontSize = size;
        }
        if (!io.Fonts->TexID) {
            if (!ImGui_ImplDX11_CreateDeviceObjects() || !io.Fonts->TexID) {
                ImGui_ImplDX11_InvalidateDeviceObjects();
                return false;
            }
            // Keep glyph metrics and source font data for a possible device reset.
            io.Fonts->ClearTexData();
        }
        return true;
    }

    void input(ImGuiIO& io, std::span<const Signal> events, const Settings& cfg, bool orbitAvailable) {
        // The current event can contain movement AND a click. Test the software
        // cursor at that point, not the previous frame's ImGui hover flag.
        auto* panel = ImGui::FindWindowByName("###ColorForge");
        auto outside = [&] {
            return orbitAvailable && panel && ImGui::GetCurrentContext()->OpenPopupStack.empty() &&
                   !panel->Rect().Contains(mouse);
        };
        if (!orbitAvailable && gestures.dragging()) gestures.reset();
        const bool text = std::ranges::any_of(events, [](const Signal& s){return s.type==Signal::Char;});
        for (auto [type,code,value] : events) {
            switch (type) {
            case Signal::Toggle:
                gestures.reset();
                io.ClearEventsQueue();
                io.ClearInputKeys();
                io.ClearInputMouse();
                ctrl = false;
                mouse = {io.DisplaySize.x*.84f, io.DisplaySize.y*.47f};
                io.AddMousePosEvent(mouse.x, mouse.y);
                break;
            case Signal::Move: {
                const float dx = code * cfg.mouseSpeed;
                const float dy = value * cfg.mouseSpeed * (cfg.invertY ? -1 : 1);
                // During an orbit keep the pointer anchored. Relative deltas
                // allow continuous rotation even at the edge of the screen.
                if (gestures.move(dx, dy)) break;
                mouse.x = std::clamp(mouse.x + dx, 0.f, io.DisplaySize.x-1);
                mouse.y = std::clamp(mouse.y + dy, 0.f, io.DisplaySize.y-1);
                io.AddMousePosEvent(mouse.x, mouse.y);
                break;
            }
            case Signal::Click:
                if (!gestures.button(code, value != 0, outside()))
                    io.AddMouseButtonEvent(code, value != 0);
                break;
            case Signal::Wheel:
                if (!gestures.wheel(code, outside())) io.AddMouseWheelEvent(0.f, float(code));
                break;
            case Signal::Char: io.AddInputCharacter(unsigned(code)); break;
            case Signal::Key:
                if (auto key = keyboard(code); key != ImGuiKey_None) {
                    if (key == ImGuiMod_Ctrl) ctrl = value != 0;
                    io.AddKeyEvent(key, value != 0);
                }
                if (value && !ctrl && !text && hexKey(code)) io.AddInputCharacter(hexKey(code));
                break;
            default: break;
            }
        }
    }
};

Overlay::Overlay(std::filesystem::path fonts) : impl(std::make_unique<Impl>()) {
    impl->fonts = std::move(fonts);
}
Overlay::~Overlay() = default;

editor::Action Overlay::draw(Renderer& renderer, const Settings& cfg, std::span<const Signal> events,
                             editor::View& view, CameraMotion& motion) {
    ComPtr<ID3D11Texture2D> buffer;
    ComPtr<ID3D11RenderTargetView> target;
    if (!renderer.swap || !renderer.device || !renderer.context ||
        FAILED(renderer.swap->GetBuffer(0, IID_PPV_ARGS(buffer.GetAddressOf()))) ||
        FAILED(renderer.device->CreateRenderTargetView(buffer.Get(), nullptr, target.GetAddressOf()))) {
        log("Cannot access the D3D11 back buffer. Editor closed.");
        return editor::Action::Cancel;
    }
    D3D11_TEXTURE2D_DESC desc{};
    buffer->GetDesc(&desc);
    const float size = std::clamp(std::round(desc.Height / 50.f * cfg.scale), 14.f, 46.f);
    if (!impl->initialize(renderer, size)) {
        log("Cannot initialize the ColorForge overlay.");
        return editor::Action::Cancel;
    }
    auto& io = ImGui::GetIO();
    auto now = Clock::now();
    io.DeltaTime = std::clamp(std::chrono::duration<float>(now-impl->last).count(), .001f, .10f);
    impl->last = now;
    io.DisplaySize = {float(desc.Width), float(desc.Height)};
    impl->input(io, events, cfg, view.orbitAvailable);
    motion = impl->gestures.take();
    view.orbitActive = impl->gestures.dragging();
    io.MouseDrawCursor = !view.orbitActive;
    ImGui_ImplDX11_NewFrame();
    ImGui::NewFrame();
    if (std::ranges::any_of(events, [](const Signal& s){ return s.type == Signal::Toggle; })) {
        ImGui::ClosePopupsOverWindow(nullptr, false);
        ImGui::ClearActiveID();
    }
    view.hasChinese = impl->hasChinese;
    auto action = editor::draw(view);
    ImGui::Render();

    auto* dc = renderer.context;
    OverlayState guard(dc, impl->renderState);
    dc->OMSetRenderTargets(1, target.GetAddressOf(), nullptr);
    ImGui_ImplDX11_RenderDrawData(ImGui::GetDrawData());
    return action;
}
}
