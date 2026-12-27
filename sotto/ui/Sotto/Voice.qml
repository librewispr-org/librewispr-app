import QtQuick
import QtQuick.Window

// The voice as fine lines, in the pill. All of it is one movement: it wakes with the pill, listens, gathers while the text is being tidied up, and goes back into the pill.
Item {
    id: root
    property var bands: []         // how loud it is, for low sounds to high ones, 50 times a second
    property bool on: true
    property bool live: true       // off: dim, because nothing is being heard yet
    property bool thinking: false
    property color color: "#FDFCF0"
    property real wide: 61
    property real tall: 20
    property real open: 1          // how far the pill around it is
    property int kind: 1

    readonly property real dot: 1 / Screen.devicePixelRatio
    function snap(v) { return Math.max(dot, Math.round(v / dot) * dot) }
    readonly property real pitch: snap(kind === 2 ? 2.5 : 3.5)
    readonly property real thick: snap(kind === 2 ? 1.25 : 1.5)
    property bool sharp: false     // upright lines that don't wander begin at a whole pixel of the screen
    property real edge: 0        // where on the screen it begins
    readonly property int count: 2 * Math.floor(((wide - (kind === 3 ? 6 : 0) - thick) / pitch) / 2) + 1  // odd, so that one is in the middle
    readonly property bool calm: Theme.still  // less movement, please
    readonly property bool moving: !calm && visible && shown && !settled
    property bool shown: false     // something can still be seen
    property bool quiet: false     // a pause, and what was said before it has ebbed away
    property bool settled: false   // paused, or the microphone isn't on yet: nothing moves, so nothing is drawn
    property real clock: 0
    property real gold: 0          // while it's being tidied up, and until it is gone
    readonly property color ink: Qt.rgba(color.r, color.g + (0.859 - color.g) * gold, color.b + (0.502 - color.b) * gold, 1)
    width: wide; height: tall

    // What it knows from one frame to the next
    property var s: ({ now: [], top: 0, t: 0, last: 0, at: 0, loud: 0, high: 0, bands: [0, 0, 0, 0, 0, 0, 0], ring: new Array(256).fill(0), highs: new Array(256).fill(0), n: 0, gather: 0, lit: 0, gone: 1, hush: 0 })
    readonly property var mark: [0.32, 0.68, 1, 0.55, 0.26]  // the five bars of the logo

    NumberAnimation on clock { running: !Theme.still && root.moving && !root.quiet; from: 0; to: 3600000; duration: 3600000; loops: Animation.Infinite }
    onClockChanged: {
        if (!moving) return
        if (clock < s.last) s.last = 0
        if (clock - s.last >= 11) step(Math.min(60, clock - s.last))  // on a fast screen, every other frame is enough
    }
    Timer { running: root.moving && root.quiet; interval: 33; repeat: true; onTriggered: root.step(33) }  // in a pause, 30 pictures a second are plenty for what moves
    onBandsChanged: {
        const now = s.now = [...bands], top = s.top = Math.max(0, ...now)  // once: every look at the list fetches all of it from Python
        if (calm) { heard = Math.max(top, heard - 0.04); if (on) still() }
        else if (quiet && top > 0.02) { quiet = false; s.last = 0; step(8) }  // the first sound doesn't wait for the next of them
    }
    onOnChanged: { if (on) shown = true; wake(); if (on && !calm) step(1) }  // it's there with the first frame
    onLiveChanged: wake()
    onThinkingChanged: wake()
    onMovingChanged: if (calm) still()
    Component.onCompleted: if (on) { shown = true; wake() }
    // The lines are drawn once before they're needed, too faint to be seen: the graphics driver takes 50 to 80 ms to get ready for the first ones, and the pill would open late after the first key.
    property bool first: true
    Connections { target: root.first ? root.Window.window : null; function onFrameSwapped() { root.step(1); root.first = false } }  // and the first step of all is the slowest too
    function wake() { settled = quiet = false; s.hush = s.last = 0; if (calm) still() }

    function near(value, goal, ms, dt) { return value + (goal - value) * (1 - Math.exp(-dt / ms)) }
    function smooth(x) { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x) }
    function past(ring, ms) {  // how it was so long ago
        const x = Math.max(0, (s.t - s.at + ms) / 8), i = Math.floor(x), f = x - i
        return ring[(s.n - 1 - i + 512) % 256] * (1 - f) + ring[(s.n - 2 - i + 512) % 256] * f
    }
    function outline(x) {  // of the logo, from -1 to 1
        const at = Math.max(0, Math.min(4, x * 2 + 2)), i = Math.min(3, Math.floor(at)), f = smooth(at - i)
        return mark[i] * (1 - f) + mark[i + 1] * f
    }
    function step(dt) {
        s.last = clock; s.t += dt
        const hears = on && live && !thinking, now = s.now, top = s.top
        let sum = 0, high = 0
        for (let b = 0; b < 7; b++) { const v = now[b] ?? 0; sum += v; high += v * b / 6 }
        s.loud = near(s.loud, hears ? top : 0, hears && top > s.loud ? 20 : 90, dt)
        s.high = near(s.high, sum > 0 ? high / sum : 0.4, 45, dt)
        for (let b = 0; b < 7; b++) s.bands[b] = near(s.bands[b], top > 0.02 ? (b ? now[b] ?? 0 : Math.max(now[0] ?? 0, now[1] ?? 0, now[2] ?? 0)) / top : 0.6, 40, dt)  // a voice is strongest a little above its deepest sounds
        while (s.at + 8 <= s.t) { s.at += 8; s.ring[s.n % 256] = s.loud; s.highs[s.n % 256] = s.high; s.n++ }
        s.gather = near(s.gather, thinking || !on && s.gather > 0.5 ? 1 : 0, 85, dt)
        s.lit = near(s.lit, on && live || thinking ? 1 : 0, 60, dt)
        s.gone = on ? 0 : near(s.gone, 1, s.gather > 0.5 ? 60 : 35, dt)
        place()
        s.hush = s.loud < 0.02 ? s.hush + dt : 0
        quiet = hears && s.lit > 0.98 && s.hush > (kind === 2 ? 1000 : 250)
        settled = on && !live && !thinking && s.lit < 0.01 && s.loud < 0.01 && s.gather < 0.01
        if (!on && s.gone > 0.98) { shown = false; s.gather = s.loud = s.last = 0; s.ring.fill(0) }
    }
    function place() {
        const g = s.gather < 0.004 ? 0 : smooth(s.gather)
        if (Math.abs(gold - g) > 0.01 || g === 0) gold = g
        sharp = g === 0 && open === 1 && kind !== 3
        if (sharp) edge = mapToItem(null, 0, 0).x
        for (let i = 0; i < count; i++) {
            const line = lines.itemAt(i)
            if (line) kind === 1 ? breathe(line, i, g) : kind === 2 ? write(line, i, g) : reeds(line, i, g)
        }
    }
    function put(line, x, y, w, h, angle, alpha) {
        line.width = w; line.x = sharp ? Math.round((edge + x - w / 2) / dot) * dot - edge : x - w / 2; line.height = Math.max(w, h); line.y = y - line.height / 2; line.rotation = angle; line.opacity = alpha
    }
    function lightness(d) { return (0.36 + 0.64 * smooth(s.lit * 1.6 - d * 0.6)) * Math.min(1, 2 - 2 * s.gone) }
    function fall(g) { return open * (1 - s.gone * (1 - g)) }  // how much of its height is left: when it's cancelled, the lines fall down

    function middle(i) { const five = Math.floor(i * 5 / count); return i === Math.round((five + 0.5) * count / 5 - 0.5) }  // the one that is left of those that gather into one

    // 1: the logo, which breathes. The voice begins in the middle and runs outwards.
    function breathe(line, i, g) {
        const m = (count - 1) / 2, d = i - m, a = Math.abs(d) / m
        const b = a * 5.99, shape = s.bands[Math.floor(b)] * (1 - b % 1) + (s.bands[Math.floor(b) + 1] ?? 0) * (b % 1)
        const voice = past(s.ring, a * 105) * (0.4 * outline(d / m) + 0.6 * Math.pow(shape, 1.35) * (1 - 0.35 * a))
        const breath = (0.13 + 0.05 * Math.sin(s.t / 620 - a * 2.6)) * outline(d / m)
        const five = Math.min(4, Math.floor(i * 5 / count)), home = five - 2
        const work = mark[five] * (0.84 + 0.12 * Math.sin(s.t / 210 - five * 0.9))
        const x = d * pitch * (0.45 + 0.55 * open) * (1 - g) + home * 4.4 * g, h = tall * fall(g) * ((breath + voice * (1 - breath)) * (1 - g) + work * g)
        put(line, width / 2 + x, height / 2, thick + (2.5 - thick) * g, h, 0, lightness(a) * (middle(i) ? 1 : 1 - g))
    }
    // 2: handwriting. The last second runs from right to left: low sounds hang below the line, high ones stand above it.
    function write(line, i, g) {
        const m = (count - 1) / 2, d = i - m, a = Math.abs(d) / m, age = (count - 1 - i) * 1000 / count
        const loud = past(s.ring, age), high = smooth((past(s.highs, age) - 0.12) / 0.5), ends = smooth((i + 1) / 5) * smooth((count - i + 1) / 3)
        const swell = 0.10 * Math.pow(Math.max(0, Math.sin(s.t / 420 + d * 0.32)), 3)
        const up = (loud * (0.3 + 0.75 * high) + swell) * ends, down = (loud * (1 - 0.75 * high) + swell) * ends
        const even = 0.34 + 0.1 * Math.sin(s.t / 200 - d * 0.3)
        const hi = up * (1 - g) + even * g, lo = down * (1 - g) + even * g
        put(line, width / 2 + d * (pitch * (1 - g) + 1.75 * g) * (0.45 + 0.55 * open), height / 2 + (lo - hi) * tall * fall(g) / 4, thick, (hi + lo) * tall * fall(g) / 2, 0, lightness(a))
    }
    // 3: reeds. Each stands by itself, and the voice goes through them like wind. Gathered, they are a sheaf.
    function reeds(line, i, g) {
        const m = (count - 1) / 2, d = i - m, a = Math.abs(d) / m, x = i / (count - 1)
        const own = 0.82 + 0.18 * Math.sin(i * 2.4 + 1), b = x * 5.99, shape = s.bands[Math.floor(b)] * (1 - b % 1) + (s.bands[Math.floor(b) + 1] ?? 0) * (b % 1)
        const wind = past(s.ring, x * 120), ebb = past(s.ring, x * 120 + 140), stem = Math.min(4, Math.floor(i * 5 / count)) - 2
        const h = tall * fall(g) * ((0.22 + 0.04 * Math.sin(s.t / 700 - i * 0.6) + 0.76 * wind * (0.45 + 0.55 * shape)) * own * (1 - g) + (0.94 - 0.09 * Math.abs(stem)) * g)
        const lean = (7 * Math.sin(s.t / 900 - i * 0.45) + 24 * (wind - ebb)) * (1 - g) + g * (stem * 11 + 2.5 * Math.sin(s.t / 300 - stem * 0.5)), r = lean * Math.PI / 180
        const foot = width / 2 + d * pitch * (0.45 + 0.55 * open) * (1 - g) + stem * 2.6 * g, ground = height / 2 + tall * open / 2
        put(line, foot + Math.sin(r) * h / 2, ground - Math.cos(r) * h / 2, thick + 0.5 * g, h, lean, lightness(a) * (middle(i) ? 1 : 1 - g))
    }
    // For somebody who wants less movement: the outline of the logo stands still. Dim: nothing is heard yet. Bright: a voice is. Gold: it's being tidied up.
    property real heard: 0
    onOpenChanged: if (calm) still(); else if (shown) place()  // in the same frame as the pill around it
    function still() {
        if (moving) return
        sharp = true
        edge = mapToItem(null, 0, 0).x
        for (let i = 0; i < count; i++) {
            const line = lines.itemAt(i), d = i - (count - 1) / 2
            if (line) put(line, width / 2 + d * pitch, height / 2, thick, tall * open * 0.8 * outline(d / count * 2), 0, !on ? 0 : thinking || live && heard > 0.15 ? 1 : live ? 0.62 : 0.36)
        }
        gold = thinking ? 1 : 0
        shown = on
    }

    Repeater {
        id: lines
        model: root.count
        Rectangle { width: root.thick; height: width; radius: width / 2; color: root.ink; antialiasing: true; opacity: 0.005 }
    }
}
