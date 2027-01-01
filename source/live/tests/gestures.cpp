#include "gestures.hpp"
#include <climits>
#include <limits>
#include <stdexcept>

using namespace cf;
#define CHECK(x) do { if (!(x)) throw std::runtime_error("Failed: " #x); } while (0)

static bool empty(CameraMotion m) {
    return !m.dx && !m.dy && !m.steps && !m.reset;
}

int main() {
    Gestures g;
    CHECK(!g.move(1, 2) && !g.wheel(1, false));
    CHECK(g.wheel(1, true) && g.button(0, true, true));
    CHECK(g.move(10, -2) && g.move(-1.5f, 1));
    CHECK(g.button(0, true, false) && g.wheel(-2, false));
    auto m = g.take();
    CHECK(m.dx == 8.5f && m.dy == -1 && m.steps == -1 && !m.reset);
    CHECK(empty(g.take()) && g.dragging());
    CHECK(g.move(5, 3) && g.button(0, false, false));
    CHECK(!g.dragging() && !g.move(50, 30) && !g.button(0, false, true));
    m = g.take();
    CHECK(m.dx == 5 && m.dy == 3);

    // An editor drag cannot become an orbit when it leaves the panel.
    for (int i = 0; i < 5; ++i) {
        CHECK(!g.button(i, true, false) && !g.button(i, true, true));
        CHECK(!g.wheel(1, true) && !g.move(12, 2));
        CHECK(!g.button(2, true, true) && !g.button(2, false, true));
        CHECK(!g.button(i, false, true) && empty(g.take()));
    }
    CHECK(!g.button(1, true, true) && !g.button(0, true, true));
    CHECK(!g.button(1, false, true) && !g.move(6, 7));
    CHECK(!g.button(0, false, true) && !g.dragging());

    // Middle press discards earlier motion, preserving input after the reset.
    CHECK(g.button(0, true, true) && g.move(12, 3) && g.wheel(-1, true));
    CHECK(!g.button(2, true, true) && !g.button(2, false, true));
    CHECK(g.dragging() && !g.take().reset);
    CHECK(g.move(20, 6) && g.wheel(-4, true) && g.button(0, false, true));
    CHECK(g.button(2, true, true) && !g.dragging());
    CHECK(g.wheel(2, true) && g.button(2, true, false));
    CHECK(g.button(2, false, false) && g.button(0, true, true) && g.move(1, 2));
    m = g.take();
    CHECK(m.reset && m.dx == 1 && m.dy == 2 && m.steps == 2);
    CHECK(empty(g.take()));

    using F = std::numeric_limits<float>;
    CHECK(!g.button(-1, true, true) && !g.button(INT_MAX, false, true));
    CHECK(g.move(F::quiet_NaN(), F::infinity()) && empty(g.take()));
    CHECK(g.move(F::max(), -F::max()) && g.move(F::max(), -F::max()));
    CHECK(g.wheel(INT_MAX, true) && g.wheel(INT_MAX, true));
    m = g.take();
    CHECK(m.dx == 16384 && m.dy == -16384 && m.steps == 64);
    CHECK(g.wheel(INT_MAX, true) && g.wheel(INT_MIN, true) && g.take().steps == -64);

    // Losing focus or closing the overlay cancels both kinds of capture.
    CHECK(g.move(1, 1) && !g.button(1, true, true));
    g.reset();
    CHECK(!g.dragging() && !g.move(1, 2) && empty(g.take()));
    CHECK(g.button(2, true, true));
    g.reset();
    CHECK(!g.button(2, false, true) && empty(g.take()));
    CHECK(g.button(0, true, true));
}
