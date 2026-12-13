import Foundation
import AppKit
import Metal
import MetalKit
import QuartzCore
import simd

// ============================================================================
// Interactive Metal 3D Viewport (Shared by Native Game Window & Native Studio)
// ============================================================================

final class VenusMetalView: MTKView, MTKViewDelegate {
    let renderer: MetalRenderer
    let hudRenderer = HUDRenderer()
    var sim = NativeGameSim()
    var scenePath: String = ""
    var lastFileMTime: Date = .distantPast
    var pollAccum: Float = 0
    private let telemetry = VenusFrameTelemetry()
    private var clock = VenusRenderClock()
    private var keyTimeline = VenusTimedKeys()
    private var previousPlayer: Vec3?
    private var terminating = false
    private var reloadWarning = ""
    private var hotReloadKind = "initial"

    // Mode: true = playable game, false = Studio editor camera
    var editFloor24:Int?
    var playMode: Bool = true
    var followCamera: Bool = true
    var cameraIndex: Int = 0
    var editorCam = CameraSpec(id: "editor", name: V("Editor Camera"), position: Vec3(2.6, 5.6, 20.5), target: Vec3(-0.4, 3.1, -7.0), fov: 50.0)
    var rightDragging: Bool = false
    var lastMouse: NSPoint = .zero
    var mouseCaptured: Bool = false
    var commandHeld: Bool = false
    var leftMouseHeld: Bool = false
    var rightMouseHeld: Bool = false
    private var trackingArea: NSTrackingArea? = nil
    var heldKeys: Set<UInt16> = []
    var frameCounter: Int = 0
    var quitAfterFrames: Int = 0

    // Callbacks for Studio
    weak var studio: NativeStudioDelegate?
    var onSceneReloaded: (([String: Any]) -> Void)?
    var onFrameTick: (() -> Void)?

    private var depthTex: MTLTexture? = nil
    private var depthW = 0, depthH = 0

    init?(frame: NSRect, renderer: MetalRenderer) {
        self.renderer = renderer
        super.init(frame: frame, device: renderer.device)
        self.colorPixelFormat = .bgra8Unorm_srgb
        self.depthStencilPixelFormat = .invalid
        self.preferredFramesPerSecond = telemetry.requestedFPS
        if telemetry.fixed1080 {
            self.autoResizeDrawable = false
            self.drawableSize = CGSize(width:1920,height:1080)
        }
        self.isPaused = false
        self.enableSetNeedsDisplay = false
        self.framebufferOnly = false
        self.delegate = self
        NotificationCenter.default.addObserver(self, selector: #selector(handleWindowFocusChanged), name: NSWindow.didBecomeKeyNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(handleWindowFocusChanged), name: NSWindow.didResignKeyNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(handleWindowFocusChanged), name: NSApplication.didBecomeActiveNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(handleWindowFocusChanged), name: NSApplication.didResignActiveNotification, object: nil)
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
        setMouseCaptured(false)
    }

    required init(coder: NSCoder) { fatalError("init(coder:) not supported") }

    override var acceptsFirstResponder: Bool { true }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        if let ta = trackingArea { removeTrackingArea(ta) }
        let ta = NSTrackingArea(
            rect: bounds,
            options: [.activeInKeyWindow, .mouseMoved, .inVisibleRect],
            owner: self,
            userInfo: nil
        )
        addTrackingArea(ta)
        trackingArea = ta
    }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        window?.acceptsMouseMovedEvents = true
        if window == nil {
            setMouseCaptured(false)
        } else {
            syncMouseCapture()
        }
    }

    @objc private func handleWindowFocusChanged(_ note: Notification) {
        if !(window?.isKeyWindow ?? false) || !NSApp.isActive {
            if !telemetry.automated { clock.suspend() }
            keyTimeline = VenusTimedKeys()
            sim.input.releaseAll(clearEdges:true)
            heldKeys.removeAll()
            leftMouseHeld = false
            rightMouseHeld = false
            rightDragging = false
            studio?.cancelMove()
            setMouseCaptured(false)
        } else {
            syncMouseCapture()
        }
    }

    private func centerCursorInView() {
        guard let win = window, let screen = win.screen ?? NSScreen.main else { return }
        let viewCenter = convert(NSPoint(x: bounds.midX, y: bounds.midY), to: nil)
        let screenPt = win.convertPoint(toScreen: viewCenter)
        let primaryH = NSScreen.screens.first?.frame.height ?? screen.frame.height
        let cgPt = CGPoint(x: screenPt.x, y: primaryH - screenPt.y)
        CGWarpMouseCursorPosition(cgPt)
    }

    func setMouseCaptured(_ capture: Bool) {
        if quitAfterFrames > 0 { return }
        if capture == mouseCaptured { return }
        if capture {
            guard playMode, let win = window, win.isKeyWindow, NSApp.isActive else { return }
            win.acceptsMouseMovedEvents = true
            centerCursorInView()
            CGAssociateMouseAndMouseCursorPosition(boolean_t(0))
            NSCursor.hide()
            mouseCaptured = true
        } else {
            CGAssociateMouseAndMouseCursorPosition(boolean_t(1))
            centerCursorInView()
            NSCursor.unhide()
            mouseCaptured = false
            leftMouseHeld = false
            rightMouseHeld = false
        }
    }

    func syncMouseCapture() {
        let shouldCapture = playMode && !telemetry.automated && quitAfterFrames == 0 && !commandHeld && (window?.isKeyWindow ?? false) && NSApp.isActive
        setMouseCaptured(shouldCapture)
    }

    func editorSource24(_ source:[String:Any]) -> [String:Any] {
        guard !playMode,connected24(source),let k=editFloor24,
              let entities=source["entities"] as? [[String:Any]],
              entities.contains(where:{jsonStr($0["kind"])=="blank_ground" && jsonInt($0["layer"])==k})
        else {return source}
        var doc=source;doc["surface_layer"]=k
        return doc
    }

    func loadScene(path: String, playMode: Bool) {
        let stamp = sceneStamp(path)
        guard let doc = readJSONDict(path) else {
            studio?.showError(V("Cannot read scene") + " " + path)
            return
        }
        studio?.cancelMove()
        clock = VenusRenderClock()
        keyTimeline = VenusTimedKeys()
        previousPlayer = nil
        hotReloadKind = "initial"
        reloadWarning = ""
        if path != self.scenePath || !connected24(doc) {editFloor24=nil}
        self.scenePath = path
        self.playMode = playMode
        heldKeys.removeAll()
        leftMouseHeld = false
        rightMouseHeld = false
        commandHeld = NSEvent.modifierFlags.contains(.command)
        lastFileMTime = stamp ?? .distantPast
        cameraIndex = 0
        renderer.resetWorldCaches()
        sim.load(doc: editorSource24(doc), enableAudio: playMode)
        if let firstCam = sim.world.cameras.first {
            editorCam = firstCam
            followCamera = playMode && (sim.player != nil)
        }
        if playMode {
            window?.makeFirstResponder(self)
        }
        syncMouseCapture()
        onSceneReloaded?(connected24(doc) ? sim.world.doc : doc)
    }

    func setEditorCamera(_ spec: CameraSpec) {
        editorCam = spec
        followCamera = false
    }

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    private func ensureDepth(width: Int, height: Int) -> MTLTexture {
        if let d = depthTex, depthW == width && depthH == height { return d }
        let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .depth32Float, width: max(1, width), height: max(1, height), mipmapped: false)
        desc.usage = [.renderTarget, .shaderRead]
        desc.storageMode = .private
        let t = renderer.device.makeTexture(descriptor: desc)!
        depthTex = t; depthW = width; depthH = height
        return t
    }

    private func syncInputFromKeys(_ heldKeys: Set<UInt16>) {
        sim.input.releaseAll()
        // macOS virtual keycodes: W=13, S=1, A=0, D=2, Space=49, Shift=56/60, E=14
        // Venus Actions: F=3 (glide), C=8 (dive in water / crouch on land), Ctrl=59/62 (crouch),
        // G=5 (climb), J=38 (attack / hold spin), K=40 (guard / lock-on), L=37 (dodge), Q=12 (parry), V=9 (shield surf)
        if heldKeys.contains(13) { sim.input.press("north") }
        if heldKeys.contains(1)  { sim.input.press("south") }
        if heldKeys.contains(0)  { sim.input.press("west") }
        if heldKeys.contains(2)  { sim.input.press("east") }
        if heldKeys.contains(49) { sim.input.press("jump") }
        if heldKeys.contains(3)  { sim.input.press("glide") }
        if heldKeys.contains(8) {
            if sim.player?.swimming == true { sim.input.press("dive") }
            else { sim.input.press("crouch") }
        }
        if heldKeys.contains(59) || heldKeys.contains(62) { sim.input.press("crouch") }
        if heldKeys.contains(5)  { sim.input.press("climb") }
        if heldKeys.contains(38) || (mouseCaptured && heldKeys.contains(500)) { sim.input.press("attack") }
        if heldKeys.contains(40) || (mouseCaptured && heldKeys.contains(501)) { sim.input.press("guard") }
        if heldKeys.contains(37) { sim.input.press("dodge") }
        if heldKeys.contains(12) { sim.input.press("parry") }
        if heldKeys.contains(9)  { sim.input.press("shield_surf") }
        if heldKeys.contains(56) || heldKeys.contains(60) { sim.input.press("sprint") }
        if heldKeys.contains(14) { sim.input.press("interact") }
    }

    func activeCamera() -> CameraSpec {
        if playMode && followCamera, let p = sim.player {
            return p.followCamera()
        }
        return editorCam
    }

    func draw(in view: MTKView) {
        if terminating { return }
        let now = CACurrentMediaTime()
        let elapsed = telemetry.elapsed(now)
        let paused = playMode && !telemetry.automated && quitAfterFrames == 0 && (!(window?.isKeyWindow ?? false) || !NSApp.isActive)
        var step = clock.advance(now:now,paused:paused)
        var inputTimes: [Double] = []
        let dt = Float(min(0.1,step.elapsed))
        frameCounter += 1

        // Poll scene JSON for live AI hot-reloads
        pollAccum += dt
        if pollAccum >= 0.5 && !scenePath.isEmpty {
            pollAccum = 0
            if let mtime = sceneStamp(scenePath),
               mtime != lastFileMTime, let doc = readJSONDict(scenePath) {
                studio?.cancelMove()
                lastFileMTime = mtime
                reloadWarning = ""
                if !connected24(doc) && sim.journeySource==nil && sim.patchStaticVisuals(doc,camera:activeCamera().position) {
                    hotReloadKind = "static_visual_delta"
                } else if playMode && sim.player != nil {
                    let previous = sim.world.doc["gameplay"] as? [String:Any] ?? [:]
                    let next = doc["gameplay"] as? [String:Any] ?? [:]
                    let staged = NativeGameSim()
                    if (previous as NSDictionary).isEqual(to:next) {
                        staged.load(doc:doc,enableAudio:true,resuming:true)
                    }
                    if staged.player != nil && staged.world.modelLoadErrors.isEmpty && staged.restore(sim.checkpoint()) {
                        sim = staged
                        hotReloadKind = "checkpoint_restore"
                        renderer.resetWorldCaches()
                    } else {
                        hotReloadKind = "deferred"
                        reloadWarning = V("Progress could not be transferred. The old scene is still active. Restart from a checkpoint.")
                        studio?.statusLabel.stringValue = reloadWarning
                    }
                } else {
                    renderer.resetWorldCaches()
                    sim.load(doc:editorSource24(doc),enableAudio:playMode)
                    hotReloadKind = "rebuild"
                }
                previousPlayer = nil
                clock.suspend()
                step = clock.advance(now:CACurrentMediaTime(),paused:paused)
                if reloadWarning.isEmpty { onSceneReloaded?(connected24(doc) ? sim.world.doc : doc) }
            }
        }

        if playMode {
            // Keep Command (⌘) cursor-release state strictly synced even if focus moved to toolbar
            if quitAfterFrames == 0 {
                let cmdNow = NSEvent.modifierFlags.contains(.command)
                if cmdNow != commandHeld {
                    commandHeld = cmdNow
                }
                syncMouseCapture()
            }
            telemetry.injectKeys(elapsed:elapsed,into:&keyTimeline)
            for tick in 0..<step.count {
                let stamp = step.firstTick + Double(tick) * VenusRenderClock.tick
                inputTimes.append(contentsOf:keyTimeline.consume(through:stamp))
                syncInputFromKeys(keyTimeline.held)
                if sim.input.isJustPressed("interact"),
                   let sw = sim.world.entities["station.switch"],
                   let p = sim.player,
                   simd_distance(p.position, sw.worldTransform.translationVec) < 2.2 {
                    sim.world.setLampLit(!sim.world.beaconOn)
                }
                previousPlayer = sim.player?.position
                // NativeGameSim updates the resident world at the player before every tick.
                let floor=sim.floor24
                sim.stepPhysicsTick(dt: Float(VenusRenderClock.tick))
                if sim.floor24 != floor {
                    renderer.resetWorldCaches()
                    previousPlayer=nil
                }
            }
        } else {
            // Free WASD fly movement in editor viewport
            let fwd = simd_normalize(editorCam.target - editorCam.position)
            let right = simd_normalize(simd_cross(fwd, abs(fwd.y) > 0.999 ? Vec3(0,0,-1) : Vec3(0,1,0)))
            var move = Vec3.zero
            let spd: Float = (heldKeys.contains(56) || heldKeys.contains(60)) ? 14.0 : 6.0
            if heldKeys.contains(13) { move += fwd }
            if heldKeys.contains(1)  { move -= fwd }
            if heldKeys.contains(2)  { move += right }
            if heldKeys.contains(0)  { move -= right }
            if heldKeys.contains(14) { move.y += 1 }
            if heldKeys.contains(12) { move.y -= 1 } // Q
            if simd_length_squared(move) > 1e-4 {
                let delta = simd_normalize(move) * (spd * dt)
                editorCam.position += delta
                editorCam.target += delta
            }
            sim.world.sampleTime(sim.world.wind.timeS + dt)
        }

        if let drawable = currentDrawable,
           let cb = renderer.queue.makeCommandBuffer() {
            let w = drawable.texture.width
            let h = drawable.texture.height
            let dTex = ensureDepth(width: w, height: h)
            var cam = activeCamera()
            let scriptedCamera = telemetry.camera(at:elapsed)
            if let camera = scriptedCamera {
                cam = camera
            } else if playMode && followCamera && !paused, let p = sim.player, let last = previousPlayer,
                      simd_distance_squared(last,p.position) < 16 {
                let correction = (last-p.position) * (1-step.alpha)
                cam.position += correction
                cam.target += correction
            }
            if playMode {
                sim.world.stream.observer = (scriptedCamera != nil || !followCamera) ? cam.position : nil
                sim.world.updateStreaming(at:sim.player?.position ?? cam.position)
            }

            var hudTex: MTLTexture? = nil
            if playMode {
                let obj = sim.gameplay?.objectiveText ?? ""
                var cnt = sim.gameplay?.formattedCounters() ?? ""
                if let p = sim.player, (!sim.combat.combatants.isEmpty || p.staminaPct < 99.5 || p.hp < p.maxHp || p.climbing || p.shieldSurfing || p.flurryRushTimer > 0) {
                    let stBar = V("HP {0}/{1}  Stamina {2}%  State {3}", Int(roundf(p.hp)), Int(roundf(p.maxHp)), Int(roundf(p.staminaPct)), p.actionState.rawValue)
                    cnt = cnt.isEmpty ? stBar : (cnt + "    " + stBar)
                }
                let ban = reloadWarning.isEmpty ? (sim.gameplay?.bannerText ?? "") : reloadWarning
                var prm = sim.gameplay?.promptText ?? ""
                if prm.isEmpty, let sw = sim.world.entities["station.switch"], let p = sim.player,
                   simd_distance(p.position, sw.worldTransform.translationVec) < 2.2 {
                    prm = sim.world.beaconOn ? V("Press E to extinguish") : V("Press E to light the beacon")
                }
                let hint = commandHeld
                    ? V("Cursor active · Release ⌘ to look around. Use the toolbar to stop or change presets and maps.")
                    : V("Mouse look  ⌘ cursor  Click/J attack  Right/K guard  WASD move  Shift sprint  Space jump/glide  C crouch/dive  G climb  L dodge  Q parry  V surf  E interact")
                hudTex = hudRenderer.textureFor(device: renderer.device, width: w, height: h, objective: obj, counters: cnt, banner: ban, prompt: prm, controlsHint: sim.journeySource == nil ? hint : (commandHeld ? hint : V("WASD move   Shift sprint   Mouse look   E interact   F5 save   F6 load   ⌘ cursor")),atlas:IslandMap24(sim))
            }

            let encodeStart = CACurrentMediaTime()
            renderer.encodeSceneColor(
                commandBuffer: cb,
                colorTarget: drawable.texture,
                depthTarget: dTex,
                world: sim.world,
                camera: cam,
                width: w,
                height: h,
                hudTexture: hudTex,
                realtime:true
            )
            if telemetry.enabled {
                let end = CACurrentMediaTime()
                var row = renderer.frameCounters
                row["clock_s"] = now
                row["elapsed_s"] = elapsed
                row["mode"] = telemetry.scripted ? "scripted_camera" : (playMode ? "play" : "editor")
                row["paused"] = paused
                row["hot_reload"] = hotReloadKind
                row["render_size"] = [w,h]
                row["scene"] = jsonStr(sim.world.doc["id"])
                if let p = sim.player {
                    row["player_xyz"] = v3Array(p.position)
                    row["player_action"] = p.actionState.rawValue
                }
                row["input_down_s"] = inputTimes
                row["seed"] = sim.world.seedValue
                row["camera"] = cam.toDict()
                row["simulation_ticks"] = sim.totalTicks
                row["steps"] = step.count
                row["catchup_frames"] = clock.catches
                row["dropped_ticks"] = step.dropped
                row["cpu_main_ms"] = (end-now)*1000
                row["cpu_encode_ms"] = (end-encodeStart)*1000
                row["resident_cells"] = sim.world.stream.loaded.count
                row["residency_changes"] = sim.world.stream.transitions
                row["resident_entities"] = sim.world.entityList.count
                telemetry.register(frameCounter,data:row,cb:cb,drawable:drawable,input:inputTimes)
            }
            cb.present(drawable)
            cb.commit()
        }
        onFrameTick?()

        if (quitAfterFrames > 0 && frameCounter >= quitAfterFrames) || (telemetry.seconds > 0 && elapsed >= telemetry.seconds) {
            let outW = Int(drawableSize.width)
            let outH = Int(drawableSize.height)
            let snap = sim.gameplay?.snapshot(sinceEvent: 0) ?? [:]
            let gpVars = snap["variables"] as? [String: Any] ?? [:]
            let moversDict = snap["movers"] as? [String: Any] ?? [:]
            let movers = Array(moversDict.keys)
            print("VENUS_GAME_OK " + stringifyJSON([
                "ok": true,
                "frames": frameCounter,
                "width": outW,
                "height": outH,
                "scene": jsonStr(sim.world.doc["id"]),
                "vars": gpVars,
                "movers": movers,
                "mannequin_parts": sim.world.animator.mannequinParts,
            ]))
            fflush(stdout)
            terminating = true
            if telemetry.enabled {
                DispatchQueue.main.asyncAfter(deadline:.now() + 0.35) { [telemetry] in
                    telemetry.drain()
                    NSApp.terminate(nil)
                }
            } else { NSApp.terminate(nil) }
        }
    }

    override func resignFirstResponder() -> Bool {
        keyTimeline = VenusTimedKeys()
        heldKeys.removeAll()
        return super.resignFirstResponder()
    }

    override func keyDown(with event: NSEvent) {
        if playMode && !event.isARepeat && [96,101].contains(event.keyCode) {
            sim.checkpointCommand(load: event.keyCode == 101)
            return
        }
        if !playMode && event.keyCode == 53 { studio?.cancelMove(); studio?.landscape.cancel(); return }
        if !playMode, studio?.landscape.active == true, event.keyCode == 51 { studio?.landscape.removePoint(); return }
        if !playMode && event.keyCode == 3 { studio?.onFocus(); return }
        if !playMode && event.keyCode == 51 && !event.isARepeat { studio?.onDelete(); return }
        if playMode && !event.isARepeat { keyTimeline.push(event.keyCode,down:true,at:event.timestamp) }
        heldKeys.insert(event.keyCode)
        if event.keyCode == 48 && !event.isARepeat { // Tab: cycle cameras
            if playMode && followCamera && !sim.world.cameras.isEmpty {
                followCamera = false
                cameraIndex = 0
                editorCam = sim.world.cameras[0]
            } else if !sim.world.cameras.isEmpty {
                cameraIndex += 1
                if cameraIndex >= sim.world.cameras.count {
                    cameraIndex = 0
                    if playMode && sim.player != nil { followCamera = true }
                    else { editorCam = sim.world.cameras[0] }
                } else {
                    editorCam = sim.world.cameras[cameraIndex]
                }
            }
            studio?.syncCameraMenu()
        }
    }

    override func keyUp(with event: NSEvent) {
        if playMode { keyTimeline.push(event.keyCode,down:false,at:event.timestamp) }
        heldKeys.remove(event.keyCode)
    }

    override func flagsChanged(with event: NSEvent) {
        let flags = event.modifierFlags
        if playMode {
            keyTimeline.push(56,down:flags.contains(.shift),at:event.timestamp)
            keyTimeline.push(59,down:flags.contains(.control),at:event.timestamp)
        }
        if flags.contains(.shift) { heldKeys.insert(56) }
        else { heldKeys.remove(56); heldKeys.remove(60) }
        if flags.contains(.control) { heldKeys.insert(59) }
        else { heldKeys.remove(59); heldKeys.remove(62) }
        let cmdNow = flags.contains(.command)
        if cmdNow != commandHeld {
            commandHeld = cmdNow
            syncMouseCapture()
        }
    }

    private func applyFreeLookDelta(dx: Float, dy: Float) {
        guard playMode, mouseCaptured, let p = sim.player else { return }
        if abs(dx) < 1e-4 && abs(dy) < 1e-4 { return }
        p.heading -= dx * 0.0042
        p.pitch = clampf(p.pitch - dy * 0.0032, -1.15, 0.45)
        followCamera = true
    }

    override func mouseMoved(with event: NSEvent) {
        if !playMode { studio?.landscape.hover(convert(event.locationInWindow, from: nil)) }
        applyFreeLookDelta(dx: Float(event.deltaX), dy: Float(event.deltaY))
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        if playMode {
            if !commandHeld {
                if !mouseCaptured { syncMouseCapture() }
                keyTimeline.push(500,down:true,at:event.timestamp)
                leftMouseHeld = true
            }
            return
        }
        let pt = convert(event.locationInWindow, from: nil)
        if studio?.landscape.down(pt, insert: event.modifierFlags.contains(.shift)) == true { return }
        if event.modifierFlags.contains(.option) {
            studio?.beginMove(point: pt, vertical: event.modifierFlags.contains(.shift))
            return
        }
        let w = Int(drawableSize.width), h = Int(drawableSize.height)
        guard w > 0 && h > 0 && bounds.width > 0 && bounds.height > 0 else { return }
        let px = Int(pt.x * CGFloat(w) / bounds.width)
        let row = Int(pt.y * CGFloat(h) / bounds.height)
        let py = isFlipped ? row : h - 1 - row
        if let picked = renderer.pickEntityAtPixel(world: sim.world, camera: activeCamera(), width: w, height: h, x: px, y: py) {
            studio?.pick(picked, extend: !event.modifierFlags.intersection([.shift, .command]).isEmpty)
            if event.clickCount == 2 { studio?.onFocus() }
        } else {
            studio?.setSelection([])
        }
    }

    override func mouseUp(with event: NSEvent) {
        if !playMode { studio?.endMove(); studio?.landscape.up() }
        if playMode { keyTimeline.push(500,down:false,at:event.timestamp) }
        leftMouseHeld = false
    }

    override func mouseDragged(with event: NSEvent) {
        if !playMode {
            let point = convert(event.locationInWindow, from: nil)
            studio?.landscape.drag(point)
            studio?.updateMove(point: point)
        } else {
            applyFreeLookDelta(dx: Float(event.deltaX), dy: Float(event.deltaY))
        }
    }

    override func rightMouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        if playMode {
            if !commandHeld {
                if !mouseCaptured { syncMouseCapture() }
                keyTimeline.push(501,down:true,at:event.timestamp)
                rightMouseHeld = true
            }
            return
        }
        rightDragging = true
        lastMouse = event.locationInWindow
    }

    override func rightMouseUp(with event: NSEvent) {
        rightDragging = false
        if playMode { keyTimeline.push(501,down:false,at:event.timestamp) }
        rightMouseHeld = false
    }

    override func rightMouseDragged(with event: NSEvent) {
        if playMode {
            applyFreeLookDelta(dx: Float(event.deltaX), dy: Float(event.deltaY))
            return
        }
        guard rightDragging else { return }
        let cur = event.locationInWindow
        let dx = Float(cur.x - lastMouse.x)
        let dy = Float(cur.y - lastMouse.y)
        lastMouse = cur
        let offset = editorCam.position - editorCam.target
        let r = max(0.5, simd_length(offset))
        let yaw = wrapf(atan2f(offset.x, offset.z) - dx * 0.006, -PI_F, PI_F)
        let pitch = clampf(asinf(clampf(offset.y / r, -0.98, 0.98)) - dy * 0.005, -1.35, 1.35)
        editorCam.position = editorCam.target + Vec3(sinf(yaw) * cosf(pitch), sinf(pitch), cosf(yaw) * cosf(pitch)) * r
    }

    override func otherMouseDragged(with event: NSEvent) {
        if playMode {
            applyFreeLookDelta(dx: Float(event.deltaX), dy: Float(event.deltaY))
        }
    }

    override func scrollWheel(with event: NSEvent) {
        let delta = Float(event.scrollingDeltaY)
        if delta == 0 { return }
        if playMode, let p = sim.player {
            p.zoom = clampf(p.zoom * (delta > 0 ? 0.92 : 1.09), 2.2, 22.0)
            followCamera = true
        } else {
            let off = editorCam.position - editorCam.target
            let r = clampf(simd_length(off) * (delta > 0 ? 0.90 : 1.11), 1.0, 180.0)
            editorCam.position = editorCam.target + simd_normalize(off) * r
        }
    }
}

// ============================================================================
// Standalone Native Game Runner (--game <scene.json> [--quit-after N])
// ============================================================================

final class StandaloneGameDelegate: NSObject, NSApplicationDelegate {
    let scenePath: String
    let quitAfter: Int
    var window: NSWindow?
    var metalView: VenusMetalView?

    init(scenePath: String, quitAfter: Int) {
        self.scenePath = scenePath
        self.quitAfter = quitAfter
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let ren = MetalRenderer() else {
            fputs("VenusGame: Metal unavailable\n", stderr)
            NSApp.terminate(nil)
            return
        }
        let doc = readJSONDict(scenePath)
        let title = jsonStr(doc?["name"], "Venus Engine")
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1280, height: 800),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = title
        win.center()
        let mv = VenusMetalView(frame: win.contentView!.bounds, renderer: ren)!
        mv.autoresizingMask = [.width, .height]
        mv.quitAfterFrames = quitAfter
        mv.loadScene(path: scenePath, playMode: true)
        win.contentView = mv
        win.acceptsMouseMovedEvents = true
        win.makeKeyAndOrderFront(nil)
        win.makeFirstResponder(mv)
        self.window = win
        self.metalView = mv
        NSApp.activate(ignoringOtherApps: true)
        if quitAfter == 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.08) { [weak mv] in
                mv?.syncMouseCapture()
            }
        }
        if quitAfter > 0 {
            Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { [weak mv] timer in
                guard let v = mv else { timer.invalidate(); return }
                v.draw()
                if v.frameCounter >= self.quitAfter { timer.invalidate() }
            }
        }
    }

    func applicationWillTerminate(_ notification: Notification) {
        metalView?.setMouseCaptured(false)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

private var _retainedAppDelegate: NSApplicationDelegate? = nil

func runNativeGameApp(scenePath: String, quitAfter: Int) -> Int32 {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let del = StandaloneGameDelegate(scenePath: scenePath, quitAfter: quitAfter)
    _retainedAppDelegate = del
    app.delegate = del
    withExtendedLifetime(del) {
        app.run()
    }
    return 0
}

// ============================================================================
// Native macOS Studio IDE (--studio <Venus.venus|scene.json> [--smoke-out <dir>])
// ============================================================================

final class NativeStudioDelegate: NSObject, NSApplicationDelegate, NSTableViewDataSource, NSTableViewDelegate {
    var projectPath: String
    var scenePath: String
    let smokeOut: String?
    var doc: [String: Any] = [:]
    var selectedIds: [String] = []
    var selectedId: String { selectedIds.first ?? "" }
    var allEntities: [[String: Any]] { doc["entities"] as? [[String: Any]] ?? [] }
    var revision: Int { jsonInt(doc["revision"]) }
    var entityIndex: [String: [String: Any]] = [:]
    var depths: [String: Int] = [:]
    var syncingTable = false
    var inspectorDirty = false
    var inspectorStale = false
    var programmaticReload = false
    var isProcessing = false
    var undoStack: [Int] = []
    var redoStack: [Int] = []
    var beforePlay: CameraSpec?
    var movement: StudioMovement?
    let overlay = StudioOverlay()
    lazy var landscape = StudioLandscape(self)
    lazy var review = StudioReview(self)
    lazy var creation = StudioCreation(self)
    lazy var sources = StudioModelSources(self)
    var tabs: NSTabView!
    var tabButtons: [NSButton] = []

    var statusCount: NSTextField!
    var nameField: NSTextField!
    var vectorFields: [[NSTextField]] = []
    var vectorLabels: [NSTextField] = []
    var colorDirty = false
    var roughDirty = false
    var visDirty = false
    var parentPopup: NSPopUpButton!
    var collisionPopup: NSPopUpButton!
    var gridPopup: NSPopUpButton!
    var alignPopup: NSPopUpButton!
    var toolPopup: NSPopUpButton!
    var saveBtn: NSButton!
    var editControls: [NSControl] = []

    var window: NSWindow?
    var viewport: VenusMetalView?
    var entityTable: NSTableView!
    var cameraPopup: NSPopUpButton!
    var venusMoodPopup: NSPopUpButton!
    var mapPopup: NSPopUpButton!
    var mapChoices: [(title: String, projectPath: String, scenePath: String)] = []
    var playToggleBtn: NSButton!
    var statusLabel: NSTextField!
    var revLabel: NSTextField!

    // Inspector controls
    var inspTitle: NSTextField!
    var inspInfo: NSTextField!
    var colorWell: NSColorWell!
    var roughSlider: NSSlider!
    var visCheck: NSButton!
    var assetResults: [[String: Any]] = []
    var assetTable: NSTableView!
    var assetCatPopup: NSPopUpButton!
    private let assetCategories = ["vegetation", "architecture", "material", "texture", "vfx", "sfx", "model"]
    private var assetCategory: String {
        let index = assetCatPopup.indexOfSelectedItem
        return assetCategories.indices.contains(index) ? assetCategories[index] : "vegetation"
    }
    var assetSearchField: NSTextField!
    var filteredEntities: [[String: Any]] = []
    var entitySearchField: NSTextField!

    var cliPath: String {
        ProcessInfo.processInfo.environment["VENUS_CLI"] ?? (ResourcePaths.engineRoot + "/venus")
    }
    var pythonPath: String {
        ProcessInfo.processInfo.environment["VENUS_PYTHON"] ?? "/usr/bin/python3"
    }

    init(projectOrScene: String, smokeOut: String?) {
        self.smokeOut = smokeOut
        if projectOrScene.hasSuffix(".venus"), let m = readJSONDict(projectOrScene), let sc = m["scene"] as? String {
            self.projectPath = projectOrScene
            let base = URL(fileURLWithPath: projectOrScene).deletingLastPathComponent()
            self.scenePath = base.appendingPathComponent(sc).path
        } else {
            self.scenePath = projectOrScene
            self.projectPath = ProcessInfo.processInfo.environment["VENUS_PROJECT"] ?? (ResourcePaths.engineRoot + "/Venus.venus")
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        guard let ren = MetalRenderer() else {
            fputs("VenusStudio: Metal device unavailable\n", stderr)
            NSApp.terminate(nil)
            return
        }
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1420, height: 880),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = "Venus Engine 3.0 · Native Metal"
        win.contentMinSize = NSSize(width: 1040, height: 600)
        if let screen = win.screen {
            let space = screen.visibleFrame
            win.setContentSize(NSSize(width: min(1420, space.width - 14), height: min(880, space.height - 46)))
        }
        window = win
        installMenus()
        win.appearance = NSAppearance(named: .darkAqua)
        win.center()

        let rootView = NSView(frame: win.contentView!.bounds)
        rootView.autoresizingMask = [.width, .height]
        win.contentView = rootView

        // Top Toolbar (44px)
        let topBar = NSView(frame: NSRect(x: 0, y: rootView.bounds.height - 44, width: rootView.bounds.width, height: 44))
        topBar.autoresizingMask = [.width, .minYMargin]
        topBar.wantsLayer = true
        topBar.layer?.backgroundColor = NSColor(calibratedWhite: 0.13, alpha: 1).cgColor
        rootView.addSubview(topBar)

        let brand = NSTextField(labelWithString: "Venus Engine")
        brand.font = NSFont.boldSystemFont(ofSize: 12)
        brand.textColor = NSColor(calibratedRed: 0.98, green: 0.85, blue: 0.48, alpha: 1)
        brand.frame = NSRect(x: 11, y: 12, width: 94, height: 20)
        topBar.addSubview(brand)

        revLabel = NSTextField(labelWithString: "rev 0")
        revLabel.font = NSFont.monospacedSystemFont(ofSize: 12, weight: .medium)
        revLabel.textColor = .secondaryLabelColor
        revLabel.frame = NSRect(x: 106, y: 13, width: 62, height: 18)
        topBar.addSubview(revLabel)

        cameraPopup = NSPopUpButton(frame: NSRect(x: 169, y: 9, width: 140, height: 26), pullsDown: false)
        cameraPopup.target = self
        cameraPopup.action = #selector(onCameraChanged)
        topBar.addSubview(cameraPopup)

        playToggleBtn = NSButton(title: V("▶ Play"), target: self, action: #selector(onTogglePlay))
        playToggleBtn.bezelStyle = .rounded
        playToggleBtn.frame = NSRect(x: 313, y: 8, width: 75, height: 28)
        topBar.addSubview(playToggleBtn)

        let undoBtn = NSButton(title: V("↶ Undo"), target: self, action: #selector(onUndo))
        undoBtn.bezelStyle = .rounded
        undoBtn.frame = NSRect(x: 392, y: 8, width: 70, height: 28)
        topBar.addSubview(undoBtn)
        let redoBtn = NSButton(title: V("↷ Redo"), target: self, action: #selector(onRedo))
        redoBtn.bezelStyle = .rounded
        redoBtn.frame = NSRect(x: 466, y: 8, width: 70, height: 28)
        topBar.addSubview(redoBtn)

        let valBtn = NSButton(title: V("✓ Audit"), target: self, action: #selector(onValidateLogic))
        valBtn.bezelStyle = .rounded
        valBtn.frame = NSRect(x: 540, y: 8, width: 91, height: 28)
        topBar.addSubview(valBtn)

        let expBtn = NSButton(title: V("Export .app"), target: self, action: #selector(onExportGame))
        expBtn.bezelStyle = .rounded
        expBtn.frame = NSRect(x: 635, y: 8, width: 113, height: 28)
        topBar.addSubview(expBtn)

        venusMoodPopup = NSPopUpButton(frame: NSRect(x: 752, y: 9, width: 131, height: 26), pullsDown: false)
        venusMoodPopup.addItems(withTitles: [
            V("✦ Presets…"),
            V("Clear Noon"),
            V("Golden Dusk"),
            V("Misty Dawn"),
            V("Soft Afternoon"),
            V("Starry Night"),
            V("Crimson Moon"),
            V("Station Rain"),
            V("Hybrid"),
            V("Cel"),
            V("Painterly"),
            V("PBR"),
        ])
        venusMoodPopup.target = self
        venusMoodPopup.action = #selector(onVenusMoodSelected)
        topBar.addSubview(venusMoodPopup)

        mapPopup = NSPopUpButton(frame: NSRect(x: 887, y: 9, width: max(44, topBar.bounds.width - 1006), height: 26), pullsDown: false)
        mapPopup.autoresizingMask = [.width]
        populateMapChoices()
        mapPopup.target = self
        mapPopup.action = #selector(onMapSelected)
        topBar.addSubview(mapPopup)
        let create=NSButton(title:V("Create"),target:self,action:#selector(showCreation))
        create.bezelStyle = .rounded
        create.frame=NSRect(x:topBar.bounds.width-114,y:8,width:108,height:28)
        create.autoresizingMask = [.minXMargin]
        topBar.addSubview(create)

        // Status Bar (26px bottom)
        let statusBar = NSView(frame: NSRect(x: 0, y: 0, width: rootView.bounds.width, height: 26))
        statusBar.autoresizingMask = [.width, .maxYMargin]
        statusBar.wantsLayer = true
        statusBar.layer?.backgroundColor = NSColor(calibratedWhite: 0.11, alpha: 1).cgColor
        rootView.addSubview(statusBar)
        statusLabel = NSTextField(labelWithString: V("Click select · ⇧ multi-select · F focus · ⌥ drag move · ⌥⇧ drag lift · Right drag orbit · Scroll zoom"))
        statusLabel.font = NSFont.systemFont(ofSize: 11)
        statusLabel.textColor = .secondaryLabelColor
        statusLabel.frame = NSRect(x: 12, y: 5, width: rootView.bounds.width - 24, height: 16)
        statusLabel.autoresizingMask = [.width]
        statusBar.addSubview(statusLabel)

        // Main SplitView (Left 260 | Center Viewport | Right 290)
        let split = NSSplitView(frame: NSRect(x: 0, y: 26, width: rootView.bounds.width, height: rootView.bounds.height - 70))
        split.isVertical = true
        split.dividerStyle = .thin
        split.autoresizingMask = [.width, .height]
        rootView.addSubview(split)

        // LEFT PANEL: TabView (Hierarchy | Library)
        let navigator = NSView(frame: NSRect(x: 0, y: 0, width: 260, height: split.bounds.height))
        navigator.wantsLayer = true
        navigator.layer?.backgroundColor = NSColor(calibratedWhite: 0.13, alpha: 1).cgColor
        let leftTabs = NSTabView(frame: NSRect(x: 0, y: 0, width: 260, height: split.bounds.height - 39))
        leftTabs.tabViewType = .noTabsNoBorder
        leftTabs.drawsBackground = false
        leftTabs.autoresizingMask = [.width, .height]
        navigator.addSubview(leftTabs)
        tabs = leftTabs
        let navButtons = NSStackView(frame: NSRect(x: 6, y: Int(split.bounds.height) - 34, width: 248, height: 27))
        navButtons.orientation = .horizontal
        navButtons.distribution = .fillEqually
        navButtons.spacing = 3
        navButtons.autoresizingMask = [.width, .minYMargin]
        navigator.addSubview(navButtons)
        for (i, title) in [V("Entities"), V("Library"), V("Terrain")].enumerated() {
            let b = NSButton(title: title, target: self, action: #selector(switchTab(_:)))
            b.bezelStyle = .rounded
            b.font = .systemFont(ofSize: 12)
            b.tag = i
            navButtons.addArrangedSubview(b)
            tabButtons.append(b)
        }
        let entTab = NSTabViewItem(identifier: "entities"); entTab.label = V("Entities")
        let entPane = NSView(frame: NSRect(x: 0, y: 0, width: 250, height: 700))
        entitySearchField = NSSearchField(frame: NSRect(x: 8, y: 668, width: 234, height: 24))
        entitySearchField.placeholderString = V("Name, ID, type or tag")
        entitySearchField.delegate = self
        entitySearchField.autoresizingMask = [.width, .minYMargin]
        entitySearchField.target = self; entitySearchField.action = #selector(onFilterEntities)
        entPane.addSubview(entitySearchField)

        statusCount = NSTextField(labelWithString: "")
        statusCount.frame = NSRect(x: 10, y: 4, width: 229, height: 18)
        statusCount.font = NSFont.systemFont(ofSize: 11)
        statusCount.textColor = .secondaryLabelColor
        statusCount.autoresizingMask = [.width, .maxYMargin]
        entPane.addSubview(statusCount)
        let entScroll = NSScrollView(frame: NSRect(x: 0, y: 26, width: 250, height: 634))
        entScroll.autoresizingMask = [.width, .height]
        entScroll.hasVerticalScroller = true
        entityTable = NSTableView(frame: entScroll.bounds)
        let col = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("entity"))
        col.title = V("Entity")
        col.width = 230
        entityTable.addTableColumn(col)
        entityTable.headerView = nil
        entityTable.allowsMultipleSelection = true
        entityTable.target = self
        entityTable.doubleAction = #selector(onFocus)
        entityTable.rowHeight = 36
        entityTable.columnAutoresizingStyle = .uniformColumnAutoresizingStyle
        entityTable.dataSource = self
        entityTable.delegate = self
        entScroll.documentView = entityTable
        entPane.addSubview(entScroll)
        entTab.view = entPane
        leftTabs.addTabViewItem(entTab)

        let libTab = NSTabViewItem(identifier: "library"); libTab.label = V("Library")
        let libPane = NSView(frame: NSRect(x: 0, y: 0, width: 250, height: 700))
        assetCatPopup = NSPopUpButton(frame: NSRect(x: 8, y: 668, width: 112, height: 24), pullsDown: false)
        assetCatPopup.addItems(withTitles: [V("Vegetation"), V("Architecture"), V("Materials"), V("Textures"), V("Effects"), V("Sounds"), V("Models")])
        assetCatPopup.autoresizingMask = [.minYMargin]
        assetCatPopup.target = self; assetCatPopup.action = #selector(onSearchAssets)
        libPane.addSubview(assetCatPopup)
        assetSearchField = NSTextField(frame: NSRect(x: 124, y: 668, width: 118, height: 24))
        assetSearchField.placeholderString = V("Find assets…")
        assetSearchField.autoresizingMask = [.width, .minYMargin]
        assetSearchField.target = self; assetSearchField.action = #selector(onSearchAssets)
        libPane.addSubview(assetSearchField)
        let libScroll = NSScrollView(frame: NSRect(x: 0, y: 38, width: 250, height: 622))
        libScroll.autoresizingMask = [.width, .height]
        libScroll.hasVerticalScroller = true
        assetTable = NSTableView(frame: libScroll.bounds)
        let acol = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("asset"))
        acol.width = 230
        assetTable.addTableColumn(acol)
        assetTable.headerView = nil
        assetTable.rowHeight = 24
        assetTable.columnAutoresizingStyle = .uniformColumnAutoresizingStyle
        assetTable.dataSource = self
        assetTable.delegate = self
        libScroll.documentView = assetTable
        libPane.addSubview(libScroll)
        let placeBtn = NSButton(title: V("Place in View / Apply to Selection"), target: self, action: #selector(onPlaceAsset))
        placeBtn.bezelStyle = .rounded
        placeBtn.frame = NSRect(x: 8, y: 6, width: 234, height: 26)
        placeBtn.autoresizingMask = [.width, .maxYMargin]
        libPane.addSubview(placeBtn)
        libTab.view = libPane
        leftTabs.addTabViewItem(libTab)
        let terrainTab = NSTabViewItem(identifier: "landscape")
        terrainTab.view = landscape.build()
        leftTabs.addTabViewItem(terrainTab)
        overlay.landscape = landscape
        showTab(0)
        split.addArrangedSubview(navigator)

        // CENTER: Live Metal Viewport
        let mv = VenusMetalView(frame: NSRect(x: 0, y: 0, width: split.bounds.width - 562, height: split.bounds.height), renderer: ren)!
        mv.studio = self
        mv.onFrameTick = { [weak self] in self?.updateOverlay() }
        overlay.frame = mv.bounds
        overlay.autoresizingMask = [.width, .height]
        mv.addSubview(overlay)
        mv.onSceneReloaded = { [weak self] d in self?.refreshFromDoc(d) }
        split.addArrangedSubview(mv)
        self.viewport = mv

        split.addArrangedSubview(buildInspector(height: split.bounds.height))
        split.delegate = self
        split.setHoldingPriority(.defaultHigh, forSubviewAt: 0)
        split.setHoldingPriority(.defaultLow, forSubviewAt: 1)
        split.setHoldingPriority(.defaultHigh, forSubviewAt: 2)
        split.setPosition(260, ofDividerAt: 0)
        split.setPosition(split.bounds.width - 301, ofDividerAt: 1)

        ResourcePaths.activeProjectManifest = projectPath
        mv.loadScene(path: scenePath, playMode: false)
        if !insideAppBundle(scenePath) { onSearchAssets() }
        else { showError(V("Bundled scene is read-only. Press ⌘O to open a project.")) }

        win.makeKeyAndOrderFront(nil)
        self.window = win
        NSApp.activate(ignoringOtherApps: true)

        if let out = smokeOut {
            Timer.scheduledTimer(withTimeInterval: 0.6, repeats: false) { [weak self] _ in
                self?.runAutomatedSmokeTest(outputDir: out)
            }
        }
    }

    @objc func switchTab(_ sender: NSButton) {
        showTab(sender.tag)
        if sender.tag == 1 && assetCategory == "model" { onSearchAssets() }
    }

    func showTab(_ index: Int) {
        if index != 2 && landscape.active { landscape.cancel() }
        tabs.selectTabViewItem(at: index)
        if index == 2 { landscape.refresh() }
        for b in tabButtons { b.bezelColor = b.tag == index ? .controlAccentColor : nil }
    }

    @objc func onCameraChanged() {
        guard let mv = viewport else { return }
        let idx = cameraPopup.indexOfSelectedItem
        if idx >= 0 && idx < mv.sim.world.cameras.count {
            mv.cameraIndex = idx
            mv.setEditorCamera(mv.sim.world.cameras[idx])
            statusLabel.stringValue = V("Camera · {0}", mv.sim.world.cameras[idx].id)
        }
    }

    @objc func onVenusMoodSelected() {
        let idx = venusMoodPopup.indexOfSelectedItem
        guard idx > 0 else { return }
        var ops: [[String: Any]] = []
        switch idx {
        case 1: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 12.0], ["op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"]]
        case 2: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 18.2], ["op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"]]
        case 3: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 6.4], ["op": "set", "id": "env.valley", "field": "palette", "value": "sky_island"]]
        case 4: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 15.5], ["op": "set", "id": "env.valley", "field": "palette", "value": "pasture"]]
        case 5: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 22.5], ["op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"]]
        case 6: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "clear"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 23.0], ["op": "set", "id": "env.valley", "field": "palette", "value": "blood_moon"]]
        case 7: ops = [["op": "set", "id": "env.valley", "field": "weather", "value": "rain"], ["op": "set", "id": "env.valley", "field": "time_of_day_hours", "value": 12.0], ["op": "set", "id": "env.valley", "field": "palette", "value": "meadow_field"]]
        case 8: ops = [["op": "set", "id": "env.valley", "field": "render_style", "value": "venus"]]
        case 9: ops = [["op": "set", "id": "env.valley", "field": "render_style", "value": "cel"]]
        case 10: ops = [["op": "set", "id": "env.valley", "field": "render_style", "value": "painterly"]]
        case 11: ops = [["op": "set", "id": "env.valley", "field": "render_style", "value": "pbr"]]
        default: return
        }
        apply(ops, message: V("Applied ") + (venusMoodPopup.titleOfSelectedItem ?? ""))
        venusMoodPopup.selectItem(at: 0)
    }

    func populateMapChoices() {
        mapChoices.removeAll()
        mapPopup.removeAllItems()
        let root = ResourcePaths.engineRoot
        var candidates: [(String, String, String)] = [
            (V("Station"), root + "/Venus.venus", root + "/Station/station.json"),
        ]
        if insideAppBundle(root) {
            candidates = []
            if let settings = ProcessInfo.processInfo.environment["VENUS_SETTINGS_DIR"] {
                let copy = settings + "/Workspaces/Station"
                candidates.append(("Station", copy + "/Venus.venus", copy + "/station.json"))
            }
        }
        var selectedIdx: Int?
        for (title, proj, sc) in candidates {
            if !insideAppBundle(sc), FileManager.default.fileExists(atPath: sc), FileManager.default.fileExists(atPath: proj) {
                let idx = mapChoices.count
                mapChoices.append((title, proj, sc))
                mapPopup.addItem(withTitle: title)
                if URL(fileURLWithPath: sc).standardizedFileURL == URL(fileURLWithPath: scenePath).standardizedFileURL {
                    selectedIdx = idx
                }
            }
        }
        if selectedIdx == nil {
            let original = jsonStr(readJSONDict(projectPath)?["name"], V("Current Scene"))
            let title = mapPopup.itemTitles.contains(original) ? V("Project · ") + original : original
            selectedIdx = mapChoices.count
            mapChoices.append((title, projectPath, scenePath))
            mapPopup.addItem(withTitle: title)
        }
        mapPopup.addItem(withTitle: V("Open Another…"))
        mapPopup.selectItem(at: selectedIdx ?? 0)
    }

    @objc func onMapSelected() {
        let idx = mapPopup.indexOfSelectedItem
        if idx == mapChoices.count {
            if let current = mapChoices.firstIndex(where: { $0.scenePath == scenePath }) { mapPopup.selectItem(at: current) }
            onOpenProject()
            return
        }
        guard idx >= 0 && idx < mapChoices.count else { return }
        let choice = mapChoices[idx]
        guard !isProcessing, readJSONDict(choice.scenePath) != nil else {
            if let current = mapChoices.firstIndex(where: { $0.scenePath == scenePath }) { mapPopup.selectItem(at: current) }
            showError(V("Busy or scene unavailable"))
            return
        }
        guard openProject(at: choice.projectPath) else {
            if let current = mapChoices.firstIndex(where: { $0.scenePath == scenePath }) { mapPopup.selectItem(at: current) }
            return
        }
    }

    @objc func onTogglePlay() {
        guard let mv = viewport else { return }
        if landscape.active { showTab(0) }
        let next = !mv.playMode
        if next { beforePlay = mv.editorCam }
        mv.loadScene(path: scenePath, playMode: next)
        if !next, let cam = beforePlay {
            mv.setEditorCamera(cam)
            syncCameraMenu()
        }
        window?.makeFirstResponder(mv)
        statusLabel.stringValue = next ? V("Playing · Mouse look · Hold ⌘ for cursor · Click attack · Right click guard") : V("Editing")
    }

    func applicationWillTerminate(_ notification: Notification) {
        viewport?.setMouseCaptured(false)
    }

    @objc func onValidateLogic() { _ = validateGameplay() }

    private func validateGameplay() -> Bool {
        let res = api("logic.validate", [:])
        if let r = result(res) {
            let ok = jsonBool(r["ok"])
            let errs = jsonInt(r["error_count"])
            let warns = jsonInt(r["warning_count"])
            statusLabel.stringValue = ok ? V("Audit passed (0 errors, {0} warnings)", warns) : V("{0} gameplay errors, {1} warnings", errs, warns)
            return r["ok"] is Bool && r["error_count"] != nil
        }
        return false
    }

    @objc func onExportGame() {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = "\(jsonStr(doc["name"], "VenusGame")).app"
        panel.message = V("Export a playable .app. Use .zip for synced folders, then extract to your local Applications folder.")
        let localApps = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Applications")
        if FileManager.default.fileExists(atPath: localApps.path) { panel.directoryURL = localApps }
        if panel.runModal() == .OK, let url = panel.url {
            runBackground("build.export", ["output": url.path], activity: V("Exporting game")) { studio, _ in
                studio.notify(V("Exported game") + " " + url.path)
            }
        }
    }

    @objc func onSearchAssets() {
        let cat = assetCategory
        let q = assetSearchField.stringValue
        var params: [String: Any] = ["category": cat, "ready_only": true, "limit": 30]
        if !q.isEmpty { params["text"] = q }
        let res = api("asset.search", params)
        assetResults = result(res)?["items"] as? [[String: Any]] ?? []
        assetTable.reloadData()
    }

    @objc func onPlaceAsset() {
        let row = assetTable.selectedRow
        guard row >= 0 && row < assetResults.count else { return }
        let aid = jsonStr(assetResults[row]["id"])
        if ["material", "texture"].contains(assetCategory) {
            guard !selectedIds.isEmpty else { showError(V("Select an object to apply a material")); return }
            let ops: [[String: Any]] = selectedIds.map { ["op": "bind", "id": $0, "slot": "surface", "asset": aid] }
            apply(ops, message: V("Applied material ") + aid)
        } else {
            placeSource(assetResults[row])
        }
    }

    // Automated Native Studio Smoke Test
    private func runAutomatedSmokeTest(outputDir: String) {
        var checks: [String: Bool] = [:]
        let outURL = URL(fileURLWithPath: outputDir)
        try? FileManager.default.createDirectory(at: outURL, withIntermediateDirectories: true)

        let entCount = (doc["entities"] as? [[String: Any]] ?? []).count
        checks["scene_opened"] = entCount > 0 && cameraPopup.numberOfItems > 0

        // Render live viewport snapshot
        if let mv = viewport {
            let shot = outURL.appendingPathComponent("studio_viewport.png").path
            checks["metal_viewport_render"] = mv.renderer.renderOffscreenPNG(world: mv.sim.world, camera: mv.activeCamera(), width: 960, height: 600, outputPNG: shot)
            // Pixel pick tower.roof if present, else ground
            let picked = mv.renderer.pickEntityAtPixel(world: mv.sim.world, camera: mv.activeCamera(), width: 960, height: 600, x: 480, y: 300)
            checks["pixel_pick_works"] = picked.flatMap { mv.sim.world.entities[$0] } != nil
            if let editEnt = mv.sim.world.entities["tower.roof"] ?? mv.sim.world.entityList.first {
                setSelection([editEnt.id])
                colorWell.color = NSColor(srgbRed: 0.26, green: 0.43, blue: 0.35, alpha: 1)
                let revBefore = jsonInt(doc["revision"], 0)
                onSaveInspector()
                checks["inspector_save"] = jsonInt(doc["revision"], 0) == revBefore + 1
                onUndo()
                checks["inspector_undo"] = jsonInt(doc["revision"], 0) == revBefore + 2
            }
        }
        checks["asset_library_loaded"] = !assetResults.isEmpty
        checks["logic_validate_ran"] = validateGameplay()
        let languages = NSApp.mainMenu?.items.first(where: { $0.submenu?.title == V("Language") })?.submenu?.items ?? []
        checks["language_menu"] = languages.count == 2 && languages[Language.chinese ? 1 : 0].state == .on
        checks["localized_panel"] = (V("Parent") != "Parent") == Language.chinese

        if ProcessInfo.processInfo.environment["VENUS_STUDIO_EXTENDED_TEST"] == "1" {
            runEditingChecks(&checks)
        }
        if ProcessInfo.processInfo.environment["VENUS_STUDIO_CREATION_TEST"] == "1" {
            creation.verifyPanel(outURL,checks:&checks)
        }
        let allOk = checks.values.allSatisfy { $0 }
        let report: [String: Any] = ["ok": allOk, "checks": checks, "engine": "VenusNative"]
        try? stringifyJSON(report).write(to: outURL.appendingPathComponent("studio_smoke.json"), atomically: true, encoding: .utf8)
        print("VENUS_NATIVE_STUDIO_OK " + stringifyJSON(report))
        fflush(stdout)
        NSApp.terminate(nil)
    }

    // TableView DataSource / Delegate
    func numberOfRows(in tableView: NSTableView) -> Int {
        tableView === entityTable ? filteredEntities.count : assetResults.count
    }

    func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
        let cell = NSTextField(labelWithString: "")
        cell.lineBreakMode = .byTruncatingTail
        cell.font = NSFont.systemFont(ofSize: 12)
        if tableView === entityTable, row < filteredEntities.count {
            let e = filteredEntities[row]
            return hierarchyRow(e)
        } else if tableView === assetTable, row < assetResults.count {
            let a = assetResults[row]
            cell.stringValue = "\(jsonStr(a["name"]))"
        }
        return cell
    }

    func tableViewSelectionDidChange(_ notification: Notification) {
        guard let tv = notification.object as? NSTableView, tv === entityTable else { return }
        guard !syncingTable else { return }
        let ids = tv.selectedRowIndexes.compactMap { row in
            filteredEntities.indices.contains(row) ? filteredEntities[row]["id"] as? String : nil
        }
        setSelection(ids, scroll: false)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}

func runNativeStudioApp(projectOrScene: String, smokeOut: String?) -> Int32 {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let del = NativeStudioDelegate(projectOrScene: projectOrScene, smokeOut: smokeOut)
    _retainedAppDelegate = del
    app.delegate = del
    withExtendedLifetime(del) {
        app.run()
    }
    return 0
}
