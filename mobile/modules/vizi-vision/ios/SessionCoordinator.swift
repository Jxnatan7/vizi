import AVFoundation
import UIKit
import CoreImage
import CoreMedia
import CoreVideo
import Foundation

/// Amarra câmera, fila e amostragem.
///
/// A transformação e a inferência entram aqui na fase 3 (T008–T013). Nesta
/// etapa o objetivo é só provar que os frames chegam — se a captura não estiver
/// sólida antes, todo problema posterior vai parecer problema de inferência.
final class SessionCoordinator: NSObject, CameraSessionDelegate {
  private let camera = CameraSession()
  private let gate = FrameGate()
  private let transform = FrameTransform()
  let attitude = DeviceAttitude()
  private let telemetry = Telemetry()
  let results = ResultStore()
  /// A faixa de interesse (spec 005). O gesto escreve; a contagem da
  /// telemetria, o overlay e a captura leem.
  let band = BandModel()

  /// Carregado pelo módulo antes de iniciar a sessão.
  weak var engine: InferenceEngine?

  private let modeLock = NSLock()
  private var _mode: TransformMode = .stretch
  var mode: TransformMode {
    get { modeLock.lock(); defer { modeLock.unlock() }; return _mode }
    set { modeLock.lock(); _mode = newValue; modeLock.unlock() }
  }

  // Sentinelas inválidas de propósito. O TypeScript sempre envia os valores em
  // `start()`; se algum dia deixar de enviar, a detecção zera na hora em vez de
  // usar um valor plausível e desatualizado — que foi exatamente o modo de
  // falha que a auditoria T037 do marco 1 encontrou.
  //
  // Legíveis de fora porque a foto infere com os MESMOS limiares: com valores
  // próprios, o SC-004 compararia contagens feitas com réguas diferentes.
  private(set) var confidenceThreshold: Float = -1
  private(set) var iouThreshold: Float = -1
  /// A regra de cobertura (spec 009). Lido pela foto e pela releitura, pelo
  /// mesmo motivo dos outros dois.
  private(set) var coverThreshold: Float = -1

  /// Janela corrente. Zerada a cada amostra — médias acumuladas escondem
  /// exatamente a degradação que este marco procura.
  private let statsLock = NSLock()
  private var transformMs: [Double] = []
  private var inferMs: [Double] = []
  private var decodeMs: [Double] = []
  private var coverMs: [Double] = []
  private var e2eMs: [Double] = []
  private var lastInstanceCount = 0

  /// Sem as condições iniciais, uma sessão não é comparável com outra. O
  /// protótipo web mediu 20% de variação no mesmo modelo só por temperatura.
  /// Instantes em que houve captura. Sem isto, a queda de fps aparece na
  /// telemetria sem causa atribuível.
  private var captureMarks: [Double] = []

  private var thermalAtStart = "unknown"
  private var batteryAtStart: Double = -1

  private var timer: DispatchSourceTimer?
  private let timerQueue = DispatchQueue(label: "com.jxnatan7.vizi.telemetry")

  /// Emitido a ~2 Hz, NUNCA por frame: 60 travessias por segundo violariam os
  /// princípios II e III de uma vez.
  var onSample: (([String: Any]) -> Void)?

  private var startedAt = Date()
  private var lastSampleAt = Date()
  private var lastReceived = 0
  private var lastProcessed = 0

  /// Uma marca à espera do próximo quadro processado (spec 007, R37). Sem
  /// pedido, o laço não paga nada.
  private let markLock = NSLock()
  private var pendingMark: CheckedContinuation<CollectionTrace.LiveFrame, Error>?

  // MARK: - Ciclo de vida

  func start(sampleIntervalMs: Int, mode: TransformMode,
             confidenceThreshold: Float, iouThreshold: Float, coverThreshold: Float,
             bandPolicy: BandPolicy) throws -> [String: Any] {
    gate.reset()
    telemetry.reset()
    captureMarks.removeAll()
    self.mode = mode
    self.confidenceThreshold = confidenceThreshold
    self.iouThreshold = iouThreshold
    self.coverThreshold = coverThreshold
    // Toda sessão começa com a faixa no centro (FR-002), antes do primeiro
    // frame — é por isso que a política chega junto com a sessão.
    band.reset(policy: bandPolicy)
    resetWindow()
    camera.delegate = self
    try camera.configure(minSide: engine?.inputWidth ?? 640)
    camera.start()
    attitude.start()

    startedAt = Date()
    lastSampleAt = startedAt
    lastReceived = 0
    lastProcessed = 0
    thermalAtStart = InferenceEngine.thermalStateLabel()
    batteryAtStart = Self.batteryLevel()
    startTimer(intervalMs: max(100, sampleIntervalMs))

    return [
      "captureWidth": camera.captureWidth,
      "captureHeight": camera.captureHeight,
      "maxFrameRate": camera.maxFrameRate,
      "thermalAtStart": thermalAtStart,
      "batteryAtStart": batteryAtStart,
    ]
  }

  func stop() -> [String: Any] {
    timer?.cancel()
    timer = nil
    // Sem câmera, nenhum quadro vai atender a marca.
    takePendingMark()?.resume(throwing: CollectionRecorder.RecorderError.camera)
    camera.stop()
    results.clear()
    camera.delegate = nil
    let snap = telemetry.snapshot()
    return [
      "startedAt": startedAt.timeIntervalSince1970 * 1000,
      "durationMs": Date().timeIntervalSince(startedAt) * 1000,
      "received": gate.received,
      "processed": gate.processed,
      "dropped": gate.dropped,
      "transform": mode.rawValue,
      "thermalAtStart": thermalAtStart,
      "batteryAtStart": batteryAtStart,
      "thermalAtEnd": InferenceEngine.thermalStateLabel(),
      "batteryAtEnd": Self.batteryLevel(),
      "samples": snap.samples,
      "thermalTransitions": snap.transitions,
      "captureMarks": captureMarks,
      "truncated": snap.truncated,
    ]
  }

  var isRunning: Bool { camera.isRunning }

  var fieldOfView: Double { camera.fieldOfView }

  func capturePhoto() async throws -> (buffer: CVPixelBuffer, elapsedMs: Double) {
    statsLock.lock()
    captureMarks.append(Date().timeIntervalSince(startedAt) * 1000)
    statsLock.unlock()
    return try await camera.capturePhoto()
  }

  /// A foto passa pela MESMA transformação do caminho ao vivo.
  ///
  /// Não é economia de código: se a foto fosse transformada de outro jeito, a
  /// contagem dela não seria comparável com a contagem ao vivo — e o SC-004
  /// compara exatamente isso.
  func squareFromPhoto(_ buffer: CVPixelBuffer, side: Int) throws -> CVPixelBuffer {
    guard let square = transform.transform(buffer, mode: mode, side: side) else {
      throw InferenceEngine.EngineError.imageDecode
    }
    return square
  }

  /// O recorte que está na tela, do jeito que a tela o mostra — a entrada da
  /// releitura (spec 006).
  ///
  /// Não passa pela transformação da sessão: ela é o que leva o sensor ao
  /// quadrado canônico, e o recorte já foi endireitado a partir da foto.
  func squareFromCutout(_ buffer: CVPixelBuffer, side: Int) throws
    -> (buffer: CVPixelBuffer, content: CGRect)
  {
    guard let square = transform.fit(CIImage(cvPixelBuffer: buffer), side: side) else {
      throw InferenceEngine.EngineError.imageDecode
    }
    return square
  }

  // MARK: - Marca (spec 007)

  /// O próximo quadro processado: o buffer da câmera, o quadrado que foi ao
  /// modelo, o resultado com o tensor cru, a faixa e a gravidade, todos do
  /// mesmo quadro. Quando a promessa resolve, a tela já está parada nele.
  func nextFrame() async throws -> CollectionTrace.LiveFrame {
    try await withCheckedThrowingContinuation { continuation in
      markLock.lock()
      guard pendingMark == nil else {
        markLock.unlock()
        continuation.resume(throwing: CollectionRecorder.RecorderError.busy)
        return
      }
      pendingMark = continuation
      markLock.unlock()
    }
  }

  private func takePendingMark() -> CheckedContinuation<CollectionTrace.LiveFrame, Error>? {
    markLock.lock()
    defer { markLock.unlock() }
    let taken = pendingMark
    pendingMark = nil
    return taken
  }

  // MARK: - Amostragem

  private func startTimer(intervalMs: Int) {
    let t = DispatchSource.makeTimerSource(queue: timerQueue)
    t.schedule(deadline: .now() + .milliseconds(intervalMs),
               repeating: .milliseconds(intervalMs))
    t.setEventHandler { [weak self] in self?.emitSample() }
    timer = t
    t.resume()
  }

  private func emitSample() {
    let now = Date()
    let windowSec = now.timeIntervalSince(lastSampleAt)
    guard windowSec > 0 else { return }

    let received = gate.received
    let processed = gate.processed

    // Taxas da JANELA, não acumuladas desde o início: uma média acumulada
    // esconde exatamente a degradação que este marco existe para detectar.
    statsLock.lock()
    let tMs = Self.median(transformMs)
    let iMs = Self.median(inferMs)
    let dMs = Self.median(decodeMs)
    let cMs = Self.median(coverMs)
    let eMs = Self.median(e2eMs)
    let count = lastInstanceCount
    transformMs.removeAll(keepingCapacity: true)
    inferMs.removeAll(keepingCapacity: true)
    decodeMs.removeAll(keepingCapacity: true)
    coverMs.removeAll(keepingCapacity: true)
    e2eMs.removeAll(keepingCapacity: true)
    statsLock.unlock()

    let payload: [String: Any] = [
      "t": now.timeIntervalSince(startedAt) * 1000,
      "fpsCaptured": Double(received - lastReceived) / windowSec,
      "fpsInferred": Double(processed - lastProcessed) / windowSec,
      "transformMs": tMs,
      "inferMs": iMs,
      "decodeMs": dMs,
      "coverMs": cMs,
      "e2eMs": eMs,
      "instanceCount": count,
      "overlayAttached": PreviewSink.shared.isAttached,
      "overlayDrawnCount": PreviewSink.shared.lastDrawnCount,
      "drawMs": PreviewSink.shared.lastDrawMs,
      "transform": mode.rawValue,
      "queueDepth": gate.queueDepth,
      "dropped": gate.dropped,
      "thermalState": InferenceEngine.thermalStateLabel(),
      "batteryLevel": Self.batteryLevel(),
      "lowPowerMode": ProcessInfo.processInfo.isLowPowerModeEnabled,
    ]

    lastSampleAt = now
    lastReceived = received
    lastProcessed = processed
    telemetry.record(payload)
    onSample?(payload)
  }

  private static func batteryLevel() -> Double {
    UIDevice.current.isBatteryMonitoringEnabled = true
    let level = UIDevice.current.batteryLevel
    // -1 significa indisponível (simulador, ou monitoramento recém-ligado).
    return level < 0 ? -1 : Double(level)
  }

  // MARK: - Frames

  func cameraSession(_ session: CameraSession, didOutput buffer: CVPixelBuffer, at time: CMTime) {
    guard let first = gate.submit(buffer, at: time) else { return }

    var current: PendingFrame? = first
    while let frame = current {
      autoreleasepool { process(frame) }
      current = gate.finishAndTakeNext()
    }
  }

  private func process(_ frame: PendingFrame) {
    guard let engine, engine.isLoaded else { return }
    let side = engine.inputWidth
    guard side > 0 else { return }

    let t0 = CFAbsoluteTimeGetCurrent()
    guard let square = transform.transform(frame.buffer, mode: mode, side: side) else { return }
    let transformElapsed = (CFAbsoluteTimeGetCurrent() - t0) * 1000

    // O preview recebe o MESMO buffer que a inferência. Ver é literalmente ver
    // o que o modelo recebe.
    PreviewSink.shared.push(square)

    guard let result = try? engine.run(
      on: square,
      confidenceThreshold: confidenceThreshold,
      iouThreshold: iouThreshold,
      coverThreshold: coverThreshold) else { return }

    // Ponta-a-ponta a partir do carimbo do PRÓPRIO frame (FR-009). Medir do
    // início do processamento esconderia o tempo que ele passou esperando.
    let now = CMClockGetTime(CMClockGetHostTimeClock())
    let e2e = (now - frame.presentationTime).seconds * 1000

    // Publica e segue. Quem desenha lê quando quiser — o princípio I.
    //
    // Publica TODAS as detecções: quem consome filtra pela faixa (R21). O
    // desenho precisa do estado mais recente dela, e o diagnóstico, das
    // descartadas.
    results.publish(instances: result.instances, protos: result.protos)

    // A contagem da telemetria é a da faixa: é o que a tela mostra e o que a
    // captura vai contar.
    let current = band.read()
    let counted = current.band.members(
      of: result.instances, imageSide: Float(side),
      membership: current.policy.membership).count

    statsLock.lock()
    transformMs.append(transformElapsed)
    inferMs.append(result.modelMs)
    decodeMs.append(result.decodeMs)
    coverMs.append(result.coverMs)
    e2eMs.append(e2e)
    lastInstanceCount = counted
    statsLock.unlock()

    // Uma marca pedida (spec 007, R37): este é o quadro marcado. O preview já
    // recebeu o quadrado dele, antes da inferência, e o store acabou de
    // receber as detecções dele, em modo ao vivo. Congelar e pausar aqui, na
    // mesma fila, garante que nenhum quadro seguinte entre por cima: a tela é
    // exatamente o que vai ser gravado.
    if let mark = takePendingMark() {
      guard !PreviewSink.shared.frozen else {
        // Uma captura congelou a tela entre o toque e este quadro.
        mark.resume(throwing: CollectionRecorder.RecorderError.busy)
        return
      }
      _ = PreviewSink.shared.freeze()
      results.setPaused(true)
      mark.resume(returning: CollectionTrace.LiveFrame(
        camera: frame.buffer, square: square, run: result,
        band: current.band, membership: current.policy.membership,
        gravity: attitude.snapshot(),
        presentationSeconds: frame.presentationTime.seconds))
    }
  }

  private func resetWindow() {
    statsLock.lock()
    transformMs.removeAll(keepingCapacity: true)
    inferMs.removeAll(keepingCapacity: true)
    decodeMs.removeAll(keepingCapacity: true)
    coverMs.removeAll(keepingCapacity: true)
    e2eMs.removeAll(keepingCapacity: true)
    statsLock.unlock()
  }

  private static func median(_ values: [Double]) -> Double {
    guard !values.isEmpty else { return 0 }
    let s = values.sorted()
    return s[s.count / 2]
  }
}
