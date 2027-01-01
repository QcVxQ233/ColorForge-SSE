#pragma once
#include <algorithm>
#include <cmath>
#include <utility>

namespace cf {
struct CameraMotion {
    float dx{}, dy{};
    int steps{};
    bool reset{};
};

class Gestures {
    unsigned uiHeld{}, cameraHeld{};
    CameraMotion pending{};

    // Bound the incoming delta before addition, including INT_MIN/MAX wheel events.
    template<class T>
    static void accumulate(T& current, T delta, T limit) {
        current += std::clamp(delta, -limit - current, limit - current);
    }

public:
    bool dragging() const { return (cameraHeld & 1u) != 0; }

    // A button belongs to its original press target through repeats and release.
    bool button(int button, bool down, bool outside) {
        if (button < 0 || button >= 5) return false;
        const unsigned bit = 1u << button;
        const bool captured = (cameraHeld & bit) != 0;
        if (!down) {
            uiHeld &= ~bit;
            cameraHeld &= ~bit;
            return captured;
        }
        if ((uiHeld | cameraHeld) & bit) return captured;
        if (outside && !uiHeld && !dragging() && (button == 0 || button == 2)) {
            cameraHeld |= bit;
            if (button == 2) pending = {.reset = true};
            return true;
        }
        uiHeld |= bit;
        return false;
    }

    bool wheel(int ticks, bool outside) {
        if (!dragging() && (!outside || uiHeld)) return false;
        accumulate(pending.steps, ticks, 64);
        return true;
    }

    bool move(float dx, float dy) {
        if (!dragging()) return false;
        if (std::isfinite(dx)) accumulate(pending.dx, dx, 16384.f);
        if (std::isfinite(dy)) accumulate(pending.dy, dy, 16384.f);
        return true;
    }

    CameraMotion take() { return std::exchange(pending, {}); }
    void reset() { *this = {}; }
};
}
