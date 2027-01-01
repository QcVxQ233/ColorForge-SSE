#include "platform.hpp"
#include <array>
#include <cstdio>
#include <fstream>
#include <stdexcept>

namespace {
using namespace cf;
#define CHECK(expr) do { if (!(expr)) throw std::runtime_error("input: " #expr); } while (false)

constexpr unsigned f8 = 66, esc = 1, w = 17;
Button press(unsigned code, unsigned device = 0) {
    Button b{};
    b.device = device;
    b.code = code;
    b.value = 1;
    return b;
}
Button held(unsigned code, unsigned device = 0) {
    auto b = press(code, device);
    b.held = .04f;
    return b;
}
Button release(unsigned code, unsigned device = 0) {
    auto b = held(code, device);
    b.value = 0;
    return b;
}

struct Fixture {
    InputQueue queue;
    Settings cfg;

    // Mirror the hook, including dispatch of an empty event list. Check the
    // exact node identities and order both during and after the callback.
    void poll(const std::vector<Input*>& all, const std::vector<Input*>& game, bool allowed = true) {
        Input* head = nullptr;
        for (auto i = all.rbegin(); i != all.rend(); ++i) {
            (*i)->next = head;
            head = *i;
        }
        auto check = [](Input* e, const std::vector<Input*>& expected) {
            for (auto* wanted : expected) {
                CHECK(e == wanted);
                e = e->next;
            }
            CHECK(!e);
        };
        {
            InputPacket packet;
            const bool filtered = queue.poll(head, cfg, allowed, &packet);
            CHECK(filtered == (game.size() != all.size()));
            check(head, all);
            check(filtered ? packet.forward(head) : head, game);
        }
        check(head, all);
    }

    void signals(std::initializer_list<Signal> expected) {
        const auto actual = queue.drain();
        CHECK(actual.size() == expected.size());
        std::size_t i = 0;
        for (const auto& s : expected) {
            CHECK(actual[i].type == s.type && actual[i].code == s.code && actual[i].value == s.value);
            ++i;
        }
    }
};

void openingAndClosing() {
    Fixture f;
    auto toggle = press(f8), repeat = held(f8), up = release(f8);
    auto walk = press(w), walkHeld = held(w), walkUp = release(w);
    auto attack = press(0,1), attackHeld = held(0,1), attackUp = release(0,1);
    f.poll({}, {});
    f.poll({&toggle}, {&toggle}, false);
    f.poll({&repeat, &up}, {&repeat, &up});
    CHECK(!f.queue.capturing());
    f.poll({&walk, &attack}, {&walk, &attack});
    f.poll({&walkHeld, &toggle, &attackHeld}, {&walkHeld});
    CHECK(f.queue.capturing());
    f.poll({&repeat, &walkHeld, &attackHeld}, {});
    f.poll({&up}, {});
    f.signals({{Signal::Toggle}});

    auto editorKey = press(30), editorHeld = held(30), editorUp = release(30);
    auto escape = press(esc), escapeHeld = held(esc), escapeUp = release(esc);
    auto next = press(31);
    f.poll({&walkUp, &editorKey, &attackUp, &escape, &next}, {&walkUp, &attackUp, &next});
    CHECK(!f.queue.capturing());
    f.signals({{Signal::Close}});
    f.poll({&escapeHeld, &editorHeld}, {});
    f.poll({&editorUp, &escapeUp}, {});
    f.poll({&escape, &escapeUp}, {&escape, &escapeUp});
    f.signals({});

    f.poll({&toggle, &up}, {});
    f.poll({&toggle}, {});
    f.poll({&repeat, &walk, &up, &walkUp}, {&walk, &walkUp});
    f.signals({{Signal::Close}});
}

void closingClick() {
    for (auto shortcut : {esc, f8}) {
        Fixture f;
        auto toggle = press(f8), toggleUp = release(f8);
        auto close = press(shortcut), closeUp = release(shortcut);
        auto gameButton = press(3,1), gameUp = release(3,1);
        auto left = press(0,1), leftHeld = held(0,1), leftUp = release(0,1);
        auto right = press(1,1), rightUp = release(1,1);
        auto key = press(w), keyUp = release(w), pad = press(0,2), padUp = release(0,2);
        f.poll({&gameButton, &toggle, &toggleUp}, {&gameButton});
        f.signals({{Signal::Toggle}});
        // No attack if the click happens to follow the shortcut in the same
        // dispatch. Preserve gameplay releases and unrelated devices in order.
        f.poll({&close, &key, &left, &pad, &right, &gameUp, &closeUp},
               {&key, &pad, &gameUp});
        CHECK(!f.queue.capturing());
        f.signals({{Signal::Close}});
        f.poll({&leftHeld, &keyUp, &leftUp, &padUp, &rightUp}, {&keyUp, &padUp});
        f.poll({&left, &leftUp}, {&left, &leftUp});
        f.signals({});
    }
}

void focusAndButtons() {
    Fixture f;
    f.cfg.toggle = 67;
    auto toggle = press(f.cfg.toggle), up = release(f.cfg.toggle);
    auto left = press(0,1), leftHeld = held(0,1), leftUp = release(0,1);
    auto right = press(1,1), rightUp = release(1,1), escUp = release(esc);
    auto pad = press(1,2), padUp = release(1,2), wheel = press(9,1);
    auto original = press(f8);
    Mouse move{};
    move.type = move.device = 1;
    move.dx = 22;
    move.dy = -8;
    f.poll({&original, &toggle, &up, &move, &left, &leftHeld, &wheel}, {&original});
    move.dx = 0; // signals are copies
    f.signals({{Signal::Toggle}, {Signal::Move,22,-8}, {Signal::Click,0,1}, {Signal::Wheel,-1}});
    f.poll({&right, &pad}, {});
    f.poll({&leftUp, &escUp, &padUp}, {&escUp}, false);
    CHECK(!f.queue.capturing());
    f.signals({{Signal::Close}});
    f.poll({&rightUp}, {});

    f.poll({&toggle, &left}, {});
    f.queue.close(); // e.g. a session reset
    f.poll({&leftHeld, &up, &leftUp}, {});
    f.signals({});
    f.poll({&toggle}, {});
    f.queue.close();
    f.poll({&toggle, &up}, {&toggle, &up}, false); // focus loss dropped a release
    f.poll({&toggle}, {});
    f.poll({}, {}, false);
    f.signals({{Signal::Close}});
    f.poll({&up, &toggle}, {});
    f.poll({&left, &original}, {&original}, false);
    f.signals({{Signal::Close}});
    f.poll({&leftHeld, &leftUp}, {});
}

void editorSignals() {
    Fixture f;
    auto toggle = press(f8), toggleUp = release(f8);
    auto key = press(30), repeat = held(30), up = release(30);
    auto left = press(0,1), dragging = held(0,1), end = release(0,1);
    auto wheel = press(8,1);
    f.poll({&toggle, &toggleUp, &key, &left}, {});
    f.poll({&repeat, &dragging, &wheel}, {});
    f.poll({&up, &end}, {});
    f.signals({{Signal::Toggle}, {Signal::Key,30,1}, {Signal::Click,0,1}, {Signal::Wheel,1},
        {Signal::Key,30,0}, {Signal::Click,0,0}});
    CHECK(f.queue.capturing());
    f.poll({&key, &toggle, &up, &toggleUp}, {});
    f.signals({{Signal::Close}});
    f.poll({&key, &up}, {&key, &up});
}

void queuePressure() {
    Fixture f;
    auto toggle = press(f8), toggleUp = release(f8);
    auto escape = press(esc), escapeUp = release(esc);
    auto left = press(0,1), dragging = held(0,1), leftUp = release(0,1);
    auto key = press(30), keyUp = release(30);
    Mouse move{};
    move.type = move.device = 1;
    auto flood = [&] {
        move.dx = 1;
        for (int i = 0; i < 1100; ++i) f.poll({&move}, {});
    };

    // Preserve the initial pointer position, press, and both release edges.
    move.dx = 321;
    f.poll({&toggle, &toggleUp, &move, &left, &key}, {});
    flood();
    f.poll({&leftUp, &keyUp}, {});
    auto events = f.queue.drain();
    CHECK(f.queue.capturing() && events.size() == 1024);
    CHECK(events[0].type == Signal::Toggle);
    CHECK(events[1].type == Signal::Move && events[1].code == 321);
    CHECK(events[2].type == Signal::Click && events[2].value == 1);
    CHECK(events[3].type == Signal::Key && events[3].value == 1);
    const auto& up = events[events.size()-2];
    CHECK(up.type == Signal::Click && up.code == 0 && up.value == 0);
    CHECK(events.back().type == Signal::Key && events.back().code == 30 && !events.back().value);

    // Esc, a rapid reopen and loss of focus supersede pending movement.
    f.poll({&left}, {});
    flood();
    f.poll({&escape, &escapeUp}, {});
    CHECK(!f.queue.capturing());
    f.poll({&toggle, &toggleUp, &dragging, &leftUp}, {});
    CHECK(!f.queue.finishEdit());
    f.signals({{Signal::Toggle}, {Signal::Click,0,0}});
    f.poll({&left}, {});
    flood();
    f.poll({&dragging}, {}, false);
    f.signals({{Signal::Close}});
    f.poll({&leftUp}, {});

    // If every slot is a button edge, cancel instead of stranding a drag.
    f.poll({&toggle, &toggleUp, &left, &key}, {});
    f.signals({{Signal::Toggle}, {Signal::Click,0,1}, {Signal::Key,30,1}});
    auto other = press(31), otherUp = release(31);
    for (int i = 0; i < 512; ++i) f.poll({&other, &otherUp}, {});
    f.poll({&leftUp}, {});
    CHECK(!f.queue.capturing() && !f.queue.finishEdit());
    f.signals({{Signal::Close}});
    f.poll({&keyUp}, {});
    f.poll({&left, &leftUp}, {&left, &leftUp});
}

void finishEdit() {
    Fixture f;
    auto toggle = press(f8), toggleUp = release(f8);
    auto escape = press(esc), escapeUp = release(esc);
    auto key = press(30), keyUp = release(30);
    auto left = press(0,1), dragging = held(0,1), leftUp = release(0,1);
    auto walk = press(w), walkUp = release(w);
    auto begin = [&] {
        f.poll({&toggle, &toggleUp}, {});
        f.signals({{Signal::Toggle}}); // render callback starts editing
        CHECK(f.queue.capturing());
    };

    CHECK(!f.queue.finishEdit());
    begin();
    f.poll({&left, &key}, {}); // input arriving after the save request
    CHECK(f.queue.finishEdit());
    CHECK(!f.queue.capturing() && !f.queue.finishEdit());
    f.signals({});
    f.poll({&dragging, &walk, &leftUp, &keyUp, &walkUp}, {&walk, &walkUp});
    f.poll({&left, &leftUp, &key, &keyUp}, {&left, &leftUp, &key, &keyUp});
    f.signals({});

    // Cancellation before the main task must win and survive until rendering.
    begin();
    f.poll({&escape}, {});
    CHECK(!f.queue.finishEdit() && !f.queue.capturing());
    f.signals({{Signal::Close}});
    f.poll({&escapeUp}, {});
    begin();
    f.poll({}, {}, false);
    CHECK(!f.queue.finishEdit() && !f.queue.capturing());
    f.signals({{Signal::Close}});
    begin();
    f.queue.close();
    CHECK(!f.queue.finishEdit());
    f.signals({});

    // F8 closes and reopens before the old task runs. The pending toggle
    // and the new session's input belong to the next render callback.
    begin();
    f.poll({&toggle, &toggleUp}, {});
    f.poll({&toggle, &toggleUp, &key}, {});
    CHECK(!f.queue.finishEdit() && f.queue.capturing());
    f.signals({{Signal::Toggle}, {Signal::Key,30,1}});
    f.poll({&keyUp}, {});
    f.signals({{Signal::Key,30,0}});
    CHECK(f.queue.finishEdit());
}

void mixedPackets() {
    Fixture f;
    auto toggle = press(f8);
    f.poll({&toggle}, {});
    f.signals({{Signal::Toggle}});
    // Exercise every combination of leading, middle and trailing hidden runs.
    std::array<Input, 8> events{};
    std::vector<Input*> all;
    for (auto& event : events) all.push_back(&event);
    for (unsigned mask = 0; mask < (1u << events.size()); ++mask) {
        std::vector<Input*> game;
        for (std::size_t i = 0; i < events.size(); ++i) {
            const bool connect = (mask & (1u << i)) != 0;
            events[i].type = connect ? 4 : 3;
            if (connect) game.push_back(&events[i]);
        }
        f.poll(all, game);
    }
    f.signals({});
}

// Keep each profile at a distinct path to avoid the Windows INI cache.
struct TemporaryIni {
    wchar_t path[MAX_PATH]{};
    TemporaryIni() {
        CHECK(GetTempFileNameW(std::filesystem::temp_directory_path().c_str(), L"cfi", 0, path));
    }
    ~TemporaryIni() { DeleteFileW(path); }
    Settings read(std::string_view rows) const {
        std::ofstream file{std::filesystem::path(path)};
        file << "[Editor]\n" << rows;
        file.close();
        CHECK(file);
        return readSettings(path);
    }
};

void settings() {
    TemporaryIni empty, low, high, below, above, custom, malformed;
    auto defaults = [](const Settings& s) {
        CHECK(s.toggle == 66 && s.mouseSpeed == 1.f && s.scale == 1.f);
        CHECK(s.chinese && !s.invertY && s.textureLimit == 2048);
    };
    defaults(empty.read("[Other]\nToggleKey=80\nLanguage=en\nTextureLimit=512\n"));
    auto s = low.read("ToggleKey=2\nMouseSpeed=50\nUIScale=75\nInvertMouseY=0\n"
                      "Language=zh-CN\nTextureLimit=512\n");
    CHECK(s.toggle == 2 && s.mouseSpeed == .5f && s.scale == .75f);
    CHECK(!s.invertY && s.chinese && s.textureLimit == 512);
    s = high.read("ToggleKey=255\nMouseSpeed=200\nUIScale=150\nInvertMouseY=1\n"
                  "Language=EN\nTextureLimit=2048\n");
    CHECK(s.toggle == 255 && s.mouseSpeed == 2.f && s.scale == 1.5f);
    CHECK(s.invertY && !s.chinese && s.textureLimit == 2048);
    s = custom.read("ToggleKey=67\nMouseSpeed=125\nUIScale=125\nLanguage=en\nTextureLimit=1024\n");
    CHECK(s.toggle == 67 && s.mouseSpeed == 1.25f && s.scale == 1.25f);
    CHECK(!s.chinese && s.textureLimit == 1024);
    defaults(below.read("ToggleKey=1\nMouseSpeed=49\nUIScale=74\nInvertMouseY=-1\nTextureLimit=256\n"));
    defaults(above.read("ToggleKey=256\nMouseSpeed=201\nUIScale=151\nInvertMouseY=2\nTextureLimit=4096\n"));
    defaults(malformed.read("ToggleKey=bad\nMouseSpeed=bad\nUIScale=bad\nLanguage=fr\nTextureLimit=1536\n"));
}
}

int main() try {
    openingAndClosing();
    closingClick();
    focusAndButtons();
    editorSignals();
    queuePressure();
    finishEdit();
    mixedPackets();
    settings();
    std::puts("PASS input capture, release ownership, edit completion, mixed packets and INI settings");
} catch (const std::exception& e) {
    std::fprintf(stderr, "%s\n", e.what());
    return 1;
}
