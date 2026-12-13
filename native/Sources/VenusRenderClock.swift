import Foundation

// One monotonic wall clock feeds fixed 60 Hz ticks. Do not round display periods to
// integer milliseconds. An inactive window never accumulates debt for the next frame.
struct VenusRenderClock {
    static let tick = 1.0 / 60.0
    static let maxTicksPerFrame = 8
    struct Step {
        let elapsed: Double
        let count: Int
        let alpha: Float
        let dropped: Int
        let firstTick: Double
    }
    private var previous: Double?
    private var remainder = 0.0
    private(set) var droppedTicks = 0
    private(set) var catches = 0

    mutating func suspend() { previous = nil }

    mutating func advance(now: Double, paused: Bool = false) -> Step {
        let elapsed = paused ? 0 : max(0, now - (previous ?? now))
        previous = paused ? nil : now
        remainder += elapsed
        let due = Int(floor((remainder + 1e-9) / Self.tick))
        let count = min(due,Self.maxTicksPerFrame)
        let dropped = due - count
        remainder = max(0,remainder - Double(due) * Self.tick)
        if count > 1 { catches += 1 }
        droppedTicks += dropped
        return Step(elapsed:elapsed, count:count, alpha:Float(remainder / Self.tick), dropped:dropped,
                    firstTick:now - remainder - Double(max(0,count-1)) * Self.tick)
    }
}

// Deliver down/up transitions in tick order, even when both arrived between two draws.
// Two transitions of the same key require distinct physics ticks so a tap stays observable.
struct VenusTimedKeys {
    private struct Event { let code: UInt16; let pressed: Bool; let time: Double }
    private var pending: [Event] = []
    private(set) var held: Set<UInt16> = []
    mutating func push(_ key: UInt16, down: Bool, at timestamp: Double) {
        pending.append(Event(code:key,pressed:down,time:timestamp))
    }
    mutating func consume(through time: Double) -> [Double] {
        guard !pending.isEmpty else { return [] }
        var changed: Set<UInt16> = []
        var applied: [Double] = []
        pending.removeAll { event in
            if event.time > time + 1e-9 || changed.contains(event.code) { return false }
            if held.contains(event.code) == event.pressed { return true }
            changed.insert(event.code)
            if event.pressed { held.insert(event.code); applied.append(event.time) }
            else { held.remove(event.code) }
            return true
        }
        return applied
    }
}
