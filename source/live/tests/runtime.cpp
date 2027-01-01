// Exercise the production render/UI -> main task -> scene -> SKSE serialization path.
// The player and co-save callbacks are fixtures. The swap chain, compute and pixel passes are real.
#include "runtime.hpp"
#include "../scene/camera.hpp"
#include "addresses.hpp"
#include "textures.hpp"
#include "scene_fixture.hpp"
#include "gpu_fixture.hpp"
#include <imgui.h>
#include <imgui_internal.h>
#include <wincodec.h>

namespace {
camera::PlayerCamera playerCam{};
camera::PlayerCamera* cameraSlot = &playerCam;
camera::ThirdPerson third{};
std::uintptr_t resolveLive(std::uint64_t id, std::uint64_t ae) {
    if (id == 514642) return addr(&cameraSlot);
    if (id == 12193) return addr(+[](std::uint32_t& out, Player* p) {
        CHECK(p == &player);
        out = 0x100007u;
    });
    return resolve(id, ae);
}

std::vector<std::byte> saved;
std::uint32_t tag{}, format{};
std::vector<Record> written;
bool consumed{}, missing{};
skse::Serialization cosave() {
    skse::Serialization stream{};
    stream.write = +[](std::uint32_t t, std::uint32_t v, const void* data, std::uint32_t size) {
        tag = t; format = v;
        auto* bytes = static_cast<const std::byte*>(data);
        saved.assign(bytes, bytes+size);
        auto rec = decode(saved);
        if (!rec) return false;
        written.push_back(std::move(*rec));
        return true;
    };
    stream.next = +[](std::uint32_t* t, std::uint32_t* v, std::uint32_t* size) {
        if (consumed || saved.empty()) return false;
        *t = tag; *v = format; *size = std::uint32_t(saved.size());
        consumed = true;
        return true;
    };
    stream.read = +[](void* out, std::uint32_t n) { std::memcpy(out,saved.data(),n); return n; };
    stream.resolveForm = +[](std::uint32_t old, std::uint32_t* out) {
        *out = old + 0x1000000;
        return !(missing && old == 0x456);
    };
    return stream;
}

struct Screen {
    gpu_test::Fixture gpu;
    ComPtr<IDXGISwapChain> swap;
    ComPtr<ID3D11RenderTargetView> target;
    Renderer renderer{};
    Screen() {
        renderer.window = CreateWindowExW(0, L"STATIC", L"ColorForge test", WS_POPUP,
            0, 0, 1920, 1080, nullptr, nullptr, GetModuleHandleW(nullptr), nullptr);
        CHECK(renderer.window);
        ComPtr<IDXGIDevice> device;
        ComPtr<IDXGIAdapter> adapter;
        ComPtr<IDXGIFactory> factory;
        CHECK(SUCCEEDED(gpu.device.As(&device)));
        CHECK(SUCCEEDED(device->GetAdapter(adapter.GetAddressOf())));
        CHECK(SUCCEEDED(adapter->GetParent(IID_PPV_ARGS(factory.GetAddressOf()))));
        DXGI_SWAP_CHAIN_DESC desc{};
        desc.BufferDesc.Width = 1920;
        desc.BufferDesc.Height = 1080;
        desc.BufferDesc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.SampleDesc.Count = desc.BufferCount = 1;
        desc.OutputWindow = renderer.window;
        desc.Windowed = TRUE;
        desc.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT;
        CHECK(SUCCEEDED(factory->CreateSwapChain(gpu.device.Get(), &desc, swap.GetAddressOf())));
        renderer.swap = swap.Get();
        renderer.device = gpu.device.Get();
        renderer.context = gpu.ctx.Get();
        ComPtr<ID3D11Texture2D> buffer;
        CHECK(SUCCEEDED(swap->GetBuffer(0, IID_PPV_ARGS(buffer.GetAddressOf()))));
        CHECK(SUCCEEDED(gpu.device->CreateRenderTargetView(buffer.Get(), nullptr, target.GetAddressOf())));
    }
    ~Screen() { target.Reset(); swap.Reset(); DestroyWindow(renderer.window); }
    bool deferSync = false;
    void frame(Runtime& r) {
        const float background[]{.16f,.18f,.23f,1.f};
        gpu.ctx->ClearRenderTargetView(target.Get(), background);
        if (r.frame(renderer) && !deferSync) r.sync();
    }
    // Optional off-screen gallery for visual review. Keep only the panel column.
    void capture(int page, const char* path) {
        if (!path) return;
        constexpr UINT w=560,h=972;
        static std::vector<BYTE> rgba(w * 3 * h * 4);
        ComPtr<ID3D11Texture2D> buffer, copy;
        CHECK(SUCCEEDED(swap->GetBuffer(0, IID_PPV_ARGS(buffer.GetAddressOf()))));
        D3D11_TEXTURE2D_DESC desc{};
        buffer->GetDesc(&desc);
        desc.Width=w; desc.Height=h;
        desc.Usage=D3D11_USAGE_STAGING;
        desc.BindFlags=desc.MiscFlags=0;
        desc.CPUAccessFlags=D3D11_CPU_ACCESS_READ;
        CHECK(SUCCEEDED(gpu.device->CreateTexture2D(&desc, nullptr, copy.GetAddressOf())));
        D3D11_BOX box{1920-w,54,0,1920,54+h,1};
        gpu.ctx->CopySubresourceRegion(copy.Get(),0,0,0,0,buffer.Get(),0,&box);
        D3D11_MAPPED_SUBRESOURCE map{};
        CHECK(SUCCEEDED(gpu.ctx->Map(copy.Get(),0,D3D11_MAP_READ,0,&map)));
        for (UINT row=0; row<h; ++row)
            std::memcpy(rgba.data() + (row*3+page)*w*4, static_cast<BYTE*>(map.pData)+row*map.RowPitch,w*4);
        gpu.ctx->Unmap(copy.Get(),0);
        if (page!=2) return;
        ComPtr<IWICImagingFactory> f;
        ComPtr<IWICStream> stream;
        ComPtr<IWICBitmapEncoder> encoder;
        ComPtr<IWICBitmapFrameEncode> image;
        CHECK(SUCCEEDED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(f.GetAddressOf()))));
        CHECK(SUCCEEDED(f->CreateStream(stream.GetAddressOf())));
        CHECK(SUCCEEDED(stream->InitializeFromFilename(std::filesystem::path(path).c_str(), GENERIC_WRITE)));
        CHECK(SUCCEEDED(f->CreateEncoder(GUID_ContainerFormatPng,nullptr,encoder.GetAddressOf())));
        CHECK(SUCCEEDED(encoder->Initialize(stream.Get(),WICBitmapEncoderNoCache)));
        CHECK(SUCCEEDED(encoder->CreateNewFrame(image.GetAddressOf(),nullptr)));
        CHECK(SUCCEEDED(image->Initialize(nullptr)));
        CHECK(SUCCEEDED(image->SetSize(3*w,h)));
        GUID pix=GUID_WICPixelFormat32bppBGRA;
        CHECK(SUCCEEDED(image->SetPixelFormat(&pix)) && pix==GUID_WICPixelFormat32bppBGRA);
        CHECK(SUCCEEDED(image->WritePixels(h,w*12,UINT(rgba.size()),rgba.data())));
        CHECK(SUCCEEDED(image->Commit()) && SUCCEEDED(encoder->Commit()));
    }
};

void test(const char* capture) {
    installFixture();
    Screen screen;
    auto& gpu = screen.gpu;
    auto base = gpu.texture(32,16, gpu_test::Image(512, {144,128,128,193}));
    auto normal = gpu.texture(32,16, gpu_test::Image(512, {128,128,255,128}));
    EnvMaterial mat{};
    mat.base.table = materialTable.data();
    mat.base.renderTarget = -1;
    mat.base.diffuse = original("Textures/Armor/Scale.dds", base.Get());
    mat.base.normal = original("Textures/Armor/Scale_n.dds", normal.Get());
    mat.base.refs = 1;
    Shader shared{};
    shared.ni = {shaderTable.data(), 1, 0};
    shared.material = &mat.base;
    Geometry vest{};
    vest.name = "外套";
    vest.ni = {geometryTable.data(), 1, 0};
    assign(vest.shader,&shared);
    Armor armor{};
    armor.form = {{}, 0x123, 0, 0x1A};
    armor.fullName = "星纹礼服";
    Form addon{{}, 0x456, 0, 0x66};
    Node root{};
    root.ni.table = nodeTable.data();
    biped.root=&root.ni;
    auto& slot = biped.armor[2];
    slot.item=&armor; slot.addon=&addon; slot.partClone=&vest.ni;
    auto cfg = readSettings("SKSE/Plugins/ColorForgeLive.ini");
    CHECK(cfg.toggle==66 && cfg.chinese);
    Runtime r(cfg, ".");
    std::string error;
    playerCam.target = 0x100007u;
    playerCam.current = playerCam.third = &third;
    third.id = 9;
    third.owner = &playerCam;
    third.targetZoom = third.currentZoom = .4f;
    CHECK(r.initialize(resolveLive,se1597,error));
    auto stream=cosave();
    auto frame = [&]{screen.frame(r);};
    auto waitForMaterial = [&] {
        const auto start = GetTickCount64();
        while (vest.shader == &shared && GetTickCount64() - start < 10000) {
            frame();
            Sleep(1);
        }
        CHECK(vest.shader!=&shared);
    };
    auto press = [&](int code, bool allowed=true) {
        Button b{};
        b.code=code; b.value=1;
        return r.input(&b,allowed);
    };
    auto move = [&](int x,int y) {
        auto p=ImGui::GetIO().MousePos;
        Mouse move{};
        move.type=move.device=1;
        move.dx=x-int(p.x); move.dy=y-int(p.y);
        CHECK(r.input(&move,true)); frame();
    };
    auto button = [&](int code, bool down) {
        Button b{};
        b.device=1; b.code=code; b.value=down; b.held=down ? 0.f : .05f;
        CHECK(r.input(&b,true));
    };
    auto wheel = [&](int code) {
        button(code,true); button(code,false); frame();
    };
    auto delta = [&](int dx, int dy) {
        Mouse m{};
        m.device=m.type=1; m.dx=dx; m.dy=dy;
        CHECK(r.input(&m,true));
    };
    auto originalView = [&] {
        CHECK(!third.freeRotation && third.yaw==0 && third.pitch==0);
        CHECK(third.currentZoom==.4f && third.targetZoom==.4f);
    };
    auto click = [&](int x,int y) {
        move(x,y);
        Button b{};
        b.device=1; b.value=1;
        CHECK(r.input(&b,true)); frame();
        b.value=0; b.held=.04f;
        CHECK(r.input(&b,true)); frame(); frame();
    };

    CHECK(!press(66));
    r.session(true);
    CHECK(!press(66,false) && !press(12));
    CHECK(press(66)); frame(); frame(); frame();
    CHECK(ImGui::GetIO().Fonts->Fonts.Size==2);
    CHECK(ImGui::GetIO().Fonts->TexID && !ImGui::GetIO().Fonts->TexPixelsRGBA32);
    CHECK(ImGui::GetIO().Fonts->Fonts[0]->FindGlyphNoFallback(0x67D3));
    auto* panel = ImGui::FindWindowByName("###ColorForge");
    CHECK(panel && panel->Size.y > 800);
    const int x = int(panel->Pos.x), y = int(panel->Pos.y);
    // A popup owns the first outside click, and panel wheels remain UI events.
    move(x+180, y+110);
    wheel(8); originalView();
    click(x+180,y+100);
    CHECK(!ImGui::GetCurrentContext()->OpenPopupStack.empty());
    move(400,500); wheel(9); originalView();
    button(0,true); frame(); delta(25,20); frame();
    button(0,false); frame(); frame();
    CHECK(ImGui::GetCurrentContext()->OpenPopupStack.empty());
    originalView();

    // A press on the panel stays with ImGui even after crossing the boundary.
    move(x+165,y+42); button(0,true); frame();
    move(220,300); wheel(8);
    button(0,false); frame(); frame(); originalView();

    // A single input burst can cross the panel edge before pressing. Keep
    // rotating past screen bounds, then reveal the cursor at its anchor.
    move(x+180,y+110);
    auto anchor = ImGui::GetIO().MousePos;
    delta(210-int(anchor.x),300-int(anchor.y)); button(0,true); frame();
    CHECK(!ImGui::GetIO().MouseDrawCursor);
    delta(1350,-90); frame();
    CHECK(third.freeRotation && third.yaw > 1.56f && third.yaw < 1.58f && third.pitch < -.5f);
    CHECK(ImGui::GetIO().MousePos.x==210 && ImGui::GetIO().MousePos.y==300);
    const float yaw = third.yaw;
    wheel(8);
    CHECK(third.currentZoom<.4f && third.targetZoom==third.currentZoom);
    const float nearZoom = third.currentZoom;
    button(0,false); frame(); frame();
    CHECK(ImGui::GetIO().MouseDrawCursor && third.yaw==yaw);
    wheel(9); CHECK(third.currentZoom>nearZoom);
    button(2,true); button(2,false); frame(); originalView();

    // A first-person or cinematic state must never receive camera commands.
    playerCam.current=nullptr; frame(); frame();
    button(0,true); delta(300,50); button(0,false); wheel(8); frame(); originalView();
    playerCam.current=&third; frame(); frame();
    move(400,500); button(0,true); delta(90,-15); frame();
    CHECK(third.freeRotation);
    r.input(nullptr,false); frame(); originalView();
    CHECK(!press(12));
    CHECK(press(66)); frame(); frame();
    CHECK(ImGui::GetIO().MouseDrawCursor);
    button(0,false); frame(); // swallowed late release from the previous edit
    originalView();
    click(x+260, y+156); // material
    CHECK(panel->StateStorage.GetInt(panel->GetID("section"))==1);
    click(x+88, y+379); // gold
    CHECK(vest.shader != &shared);
    auto* preview = vest.shader->material->diffuse->renderer->view;
    CHECK(preview != base.Get());
    auto gold = gpu.read(gpu_test::View(preview))[0];
    CHECK(gold[0] > gold[1] && gold[1] > gold[2] && gold[3]==193);
    move(200,400);
    button(0,true); delta(180,10); button(0,false); wheel(8);
    CHECK(third.freeRotation && third.currentZoom<.4f);
    CHECK(vest.shader->material->diffuse->renderer->view==preview);
    r.beforeSave(); originalView();
    r.save(stream);
    CHECK(saved.empty()); // autosave while previewing
    frame();
    CHECK(third.freeRotation && third.currentZoom<.4f);
    button(2,true); button(2,false); frame(); originalView();
    CHECK(vest.shader->material->diffuse->renderer->view==preview);
    wheel(9); CHECK(third.currentZoom>.4f);
    CHECK(press(1)); frame(); frame();
    CHECK(vest.shader==&shared && !press(12)); originalView();
    CHECK(press(66)); frame(); frame();
    click(x+88,y+379);
    move(200,400); wheel(8); CHECK(third.currentZoom<.4f);
    click(x+403,y+852); // save
    originalView();
    r.save(stream);
    auto rec = decode(saved);
    CHECK(rec && rec->style.preset==8);
    CHECK(!press(12));
    missing=true;
    CHECK(loadLooks(stream).empty());
    consumed=missing=false;
    auto remapped=loadLooks(stream);
    CHECK(remapped.size()==1 && remapped.begin()->first.armor==0x1000123);
    r.session(false); frame();
    CHECK(vest.shader==&shared && !press(66));
    slot.item->form.id+=0x1000000;
    addon.id+=0x1000000;
    auto& silk=remapped.begin()->second;
    applyPreset(silk,3);
    silk.color={.47f,.34f,.83f};
    silk.strength=.8f;
    silk.base="Lattice.png";
    silk.normal="Lattice_n.png";
    r.session(true,remapped);
    waitForMaterial(); frame(); frame();
    CHECK(vest.shader!=&shared && vest.shader->material->normal!=mat.base.normal);
    slot.partClone=nullptr; r.sync();
    CHECK(vest.shader==&shared);
    slot.partClone=&vest.ni; r.sync(); frame(); frame();
    CHECK(vest.shader!=&shared);
    CHECK(press(66)); frame(); frame();
    // Show the idle guide, the save reminder and the active orbit as three
    // actual panel renders in the optional gallery.
    click(x+90,y+156);
    CHECK(panel->StateStorage.GetInt(panel->GetID("section"))==0);
    move(200,400); frame();
    screen.capture(0,capture);
    click(x+398,y+156); // textures
    auto* layered = vest.shader->material->diffuse->renderer->view;
    click(x+372,y+426); // direct replacement
    CHECK(vest.shader!=&shared && vest.shader->material->diffuse->renderer->view!=layered);
    // Compare hides the whole edited part, then restores the prepared result.
    auto* replaced = vest.shader->material->diffuse->renderer->view;
    move(x+110,y+852);
    Button compare{};
    compare.device=1; compare.value=1;
    CHECK(r.input(&compare,true)); frame(); frame();
    CHECK(vest.shader==&shared);
    compare.held=.2f; compare.value=0;
    CHECK(r.input(&compare,true)); frame(); frame();
    CHECK(vest.shader!=&shared && vest.shader->material->diffuse->renderer->view==replaced);
    for (int i=1; i<3; ++i) {
        click(x+90+154*i, y+156);
        CHECK(panel->StateStorage.GetInt(panel->GetID("section"))==i);
        move(200,400); frame();
        if (i==2) {
            button(0,true); delta(-230,50); frame();
            CHECK(third.freeRotation && !ImGui::GetIO().MouseDrawCursor);
            CHECK(vest.shader->material->diffuse->renderer->view==replaced);
        }
        screen.capture(i,capture);
    }
    button(0,false); frame();
    // A failed game load rolls back to the last committed state, not to the draft.
    click(x+260, y+156);
    click(x+88, y+379);
    move(200,400); wheel(9); CHECK(third.currentZoom>.4f);
    auto previous = r.suspend();
    originalView();
    CHECK(previous.playing && previous.saved == remapped && !press(66));
    r.revert(); // SKSE Revert may fire during a failed load.
    CHECK(!press(66));
    frame();
    CHECK(vest.shader==&shared);
    r.session(previous.playing, std::move(previous.saved));
    waitForMaterial(); frame(); frame();
    CHECK(vest.shader!=&shared);
    written.clear(); r.save(stream);
    CHECK(written.size()==1 && written.front().style==silk);

    // An allocation failure on a changed part keeps the editor open and the
    // last successful preview intact. Esc still returns control to the game.
    auto* before = vest.shader;
    CHECK(press(66)); frame(); frame();
    failAlloc = true;
    click(x+88, y+379);
    // Delay the SKSE main task while the user attempts to compare a failed
    // preview. The original appearance cannot count as a valid preparation.
    screen.deferSync = true;
    click(x+403,y+852);
    move(x+110,y+852);
    compare.held=0; compare.value=1;
    CHECK(r.input(&compare,true)); frame(); frame();
    screen.deferSync = false;
    r.sync();
    compare.held=.2f; compare.value=0;
    CHECK(r.input(&compare,true)); frame(); frame();
    written.clear(); r.save(stream);
    CHECK(vest.shader==before && written.size()==1 && written.front().style==silk);
    CHECK(press(12)); // still in editor
    failAlloc = false;
    CHECK(press(1)); frame(); frame();
    CHECK(!press(12));

    // Keep the exact committed GPU maps when cancelling a different preview,
    // including when the changed part was reset to the original geometry.
    for (bool reset : {false,true}) {
        ViewPtr committed = vest.shader->material->diffuse->renderer->view;
        CHECK(press(66)); frame(); frame();
        if (reset) click(x+260,y+852);
        else click(x+88,y+379);
        CHECK(vest.shader->material->diffuse->renderer->view!=committed.Get());
        CHECK(press(1)); frame();
        CHECK(vest.shader->material->diffuse->renderer->view==committed.Get());
        before=vest.shader;
    }

    // Cancel after the renderer queues a save but before the SKSE task runs.
    // Focus loss and a fast Esc + F8 have the same cancellation semantics.
    for (int how=0; how<3; ++how) {
        CHECK(press(66)); frame(); frame();
        click(x+88, y+379);
        CHECK(vest.shader!=&shared && vest.shader!=before);
        move(200,400);
        button(0,true); delta(35,50); button(0,false); wheel(9);
        CHECK(third.freeRotation && third.currentZoom>.4f);
        screen.deferSync = true;
        click(x+403,y+852);
        if (how==0) r.input(nullptr,false);
        else {
            CHECK(press(1));
            if (how==2) CHECK(press(66));
        }
        r.sync();
        screen.deferSync = false;
        frame(); frame();
        originalView();
        written.clear(); r.save(stream);
        CHECK(written.size()==1 && written.front().style==silk);
        if (how==2) {
            CHECK(press(12)); // the replacement session is still open
            CHECK(press(1)); frame(); frame();
        }
        CHECK(!press(12));
        before=vest.shader;
    }

    // A missing texture on an unrelated, unchanged part must not block edits.
    r.session(false); frame();
    Geometry trim{};
    trim.name="饰边";
    trim.ni={geometryTable.data(),1,0};
    assign(trim.shader, &shared);
    auto& second = biped.armor[3];
    second.item = &armor; second.addon = &addon; second.partClone = &trim.ni;
    Key trimKey;
    {
        Scene scene;
        CHECK(scene.initialize(resolve,se1597,error));
        auto parts = scene.scan();
        CHECK(parts.size()==2 && parts.front().part.key==remapped.begin()->first);
        trimKey = parts.back().part.key;
    }
    auto& unavailable = remapped[trimKey];
    unavailable.base="absent.png";
    unavailable.replace=true;
    r.session(true,remapped);
    waitForMaterial(); frame(); frame();
    CHECK(vest.shader!=&shared && trim.shader==&shared);
    CHECK(press(66)); frame(); frame();
    click(x+88,y+379);
    click(x+403,y+852);
    CHECK(!press(12));
    written.clear(); r.save(stream);
    CHECK(written.size()==2);
    Looks output;
    for (const auto& rec: written) output.emplace(rec.key,rec.style);
    CHECK(output.at(trimKey)==unavailable && output.at(remapped.begin()->first).preset==8);
    r.revert(); frame(); // Script-only reverts should not permanently disable input.
    CHECK(vest.shader==&shared && trim.shader==&shared);
    CHECK(press(66)); frame(); frame();
    move(220,400); wheel(8); CHECK(third.currentZoom<.4f);
    CHECK(press(66)); frame(); originalView();
    CHECK(press(66)); frame(); frame();
    move(220,400); wheel(9); CHECK(third.currentZoom>.4f);
    click(x+470,y+42); // close icon
    CHECK(!press(12)); originalView();
    r.session(false); frame();
    release(trim.shader);
    release(vest.shader); release(mat.base.diffuse); release(mat.base.normal);
    CHECK(!shaders && !textures && !names && !materials);
}
}

int main(int argc, char** argv) try {
    CHECK(SUCCEEDED(CoInitializeEx(nullptr,COINIT_MULTITHREADED)));
    test(argc>2 ? argv[2] : nullptr);
    CoUninitialize();
    std::puts("PASS input, orbit, zoom, reset, D3D11 UI, baking, cancel, co-save, FormID remap, re-equip, failed load and isolated edits");
} catch (const std::exception& e) {
    std::fprintf(stderr,"%s\n",e.what()); return 1;
}
