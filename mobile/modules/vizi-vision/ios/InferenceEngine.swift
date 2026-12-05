import CoreGraphics
import CoreML
import CoreVideo
import Foundation
import ImageIO

/// Carga do modelo, preparo da entrada e cronometragem.
///
/// Nada aqui decide política: repetições, descarte de aquecimento e limiar de
/// confiança chegam como parâmetro do TypeScript (princípio IV).
final class InferenceEngine {
  enum EngineError: LocalizedError {
    case notLoaded
    case badOutput(String)
    case imageDecode

    var errorDescription: String? {
      switch self {
      case .notLoaded: return "Modelo não carregado. Chame loadModel() antes."
      case .badOutput(let d): return "Saída do modelo em formato inesperado: \(d)"
      case .imageDecode: return "Não foi possível decodificar a imagem de referência."
      }
    }
  }

  private var model: MLModel?
  private var inputName = ""
  private var referenceBuffer: CVPixelBuffer?

  private(set) var inputWidth = 0
  private(set) var inputHeight = 0
  private(set) var maskCoeffCount = 32
  var isLoaded: Bool { model != nil }
  private(set) var classes: [Int: String] = [:]
  private(set) var requestedComputeUnits = "all"
  private(set) var compiledAtRuntime = false
  private(set) var compileMs: Double = 0
  /// SHA-256 dos pesos e de qual arquivo saiu (spec 007, R45). É o que separa
  /// as sessões de coleta de um modelo das de outro, depois de um retreino.
  private(set) var weightsDigest: (sha256: String, source: String)?
  /// Os metadados que o export grava no modelo — data, versão, `imgsz`, classes.
  private(set) var modelMetadata: [String: String] = [:]

  // MARK: - Carga

  func load() throws {
    let started = CFAbsoluteTimeGetCurrent()
    let (url, compiled) = try ModelAssets.compiledModelURL()
    compiledAtRuntime = compiled

    let config = MLModelConfiguration()
    config.computeUnits = .all   // deixa o sistema usar o acelerador dedicado
    let m = try MLModel(contentsOf: url, configuration: config)
    compileMs = (CFAbsoluteTimeGetCurrent() - started) * 1000

    let desc = m.modelDescription

    guard let input = desc.inputDescriptionsByName.first(where: {
      $0.value.type == .image
    }) else {
      throw EngineError.badOutput("nenhuma entrada do tipo imagem")
    }
    inputName = input.key
    if let c = input.value.imageConstraint {
      inputWidth = c.pixelsWide
      inputHeight = c.pixelsHigh
    }

    // Os nomes de saída são gerados automaticamente (var_1011, var_1049) e
    // mudam entre exports. Resolver por FORMA: 3 dimensões é detecção,
    // 4 dimensões são os protótipos de máscara.
    for (_, out) in desc.outputDescriptionsByName {
      guard let shape = out.multiArrayConstraint?.shape.map({ $0.intValue }) else { continue }
      if shape.count == 4 { maskCoeffCount = shape[1] }
    }

    classes = parseClassNames(from: desc.metadata)
    modelMetadata = desc.metadata[.creatorDefinedKey] as? [String: String] ?? [:]
    // Uma vez, na carga: ~6 MB, alguns milissegundos.
    weightsDigest = ModelAssets.weightsDigest(compiled: url)
    model = m
    referenceBuffer = try makeReferenceBuffer()
  }

  func unload() {
    model = nil
    referenceBuffer = nil
  }

  private func parseClassNames(from metadata: [MLModelMetadataKey: Any]) -> [Int: String] {
    guard let user = metadata[.creatorDefinedKey] as? [String: String],
          let raw = user["names"] else { return [:] }
    // Formato do Ultralytics: {0: 'book', 1: 'other'}
    var out: [Int: String] = [:]
    let scanner = raw.replacingOccurrences(of: "'", with: "\"")
    for part in scanner.trimmingCharacters(in: CharacterSet(charactersIn: "{}")).split(separator: ",") {
      let kv = part.split(separator: ":", maxSplits: 1)
      guard kv.count == 2,
            let k = Int(kv[0].trimmingCharacters(in: .whitespaces)) else { continue }
      out[k] = kv[1].trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "\"")))
    }
    return out
  }

  // MARK: - Entrada

  /// A imagem vira CVPixelBuffer UMA vez, na carga.
  ///
  /// Na câmera, o frame já chega como CVPixelBuffer — decodificar JPEG a cada
  /// iteração inflaria o ciclo com um custo que o app real nunca paga.
  private func makeReferenceBuffer() throws -> CVPixelBuffer {
    let url = try ModelAssets.referenceImageURL()
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cg = CGImageSourceCreateImageAtIndex(src, 0, nil)
    else { throw EngineError.imageDecode }

    var pb: CVPixelBuffer?
    let attrs: [CFString: Any] = [
      kCVPixelBufferCGImageCompatibilityKey: true,
      kCVPixelBufferCGBitmapContextCompatibilityKey: true,
    ]
    CVPixelBufferCreate(kCFAllocatorDefault, inputWidth, inputHeight,
                        kCVPixelFormatType_32BGRA, attrs as CFDictionary, &pb)
    guard let buffer = pb else { throw EngineError.imageDecode }

    CVPixelBufferLockBaseAddress(buffer, [])
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
    guard let ctx = CGContext(
      data: CVPixelBufferGetBaseAddress(buffer),
      width: inputWidth, height: inputHeight,
      bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
      space: CGColorSpaceCreateDeviceRGB(),
      bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue
        | CGBitmapInfo.byteOrder32Little.rawValue)
    else { throw EngineError.imageDecode }

    ctx.draw(cg, in: CGRect(x: 0, y: 0, width: inputWidth, height: inputHeight))
    return buffer
  }

  // MARK: - Execução

  struct RunResult {
    var modelMs: Double
    var decodeMs: Double
    var cycleMs: Double
    var instances: [Instance]
    /// `[1, 32, 160, 160]`. Combinada com os coeficientes de cada instância,
    /// produz a silhueta. **Nunca atravessa a fronteira.**
    var protos: MLMultiArray?
    /// O tensor cru de detecção, `[1, 4 + nc + 32, 8400]`. A coleta o
    /// decodifica de novo, com um limiar mais baixo (spec 007, R38).
    ///
    /// Segurar a referência é seguro: o Core ML aloca saídas novas a cada
    /// predição — o projeto não usa `outputBackings`.
    var detections: MLMultiArray?
    /// O que saiu do `Decode`, antes da regra de cobertura (spec 009).
    /// `instances` é esta lista sem as cobertas, na mesma ordem.
    var decoded: [Instance] = []
    /// A regra de cobertura, uma por instância de **`decoded`** (não de
    /// `instances`): `coveredBy` indexa `decoded`.
    var covers: [MaskCover.Cover] = []
    /// Tempo da regra, fora do `decodeMs`.
    var coverMs: Double = 0
  }

  /// Marco 1: sobre a imagem de referência embarcada.
  func runOnce(confidenceThreshold: Float, iouThreshold: Float, coverThreshold: Float) throws -> RunResult {
    guard let referenceBuffer else { throw EngineError.notLoaded }
    return try run(on: referenceBuffer,
                   confidenceThreshold: confidenceThreshold,
                   iouThreshold: iouThreshold,
                   coverThreshold: coverThreshold)
  }

  /// Marco 2: sobre um frame da câmera já transformado.
  ///
  /// O buffer precisa ter exatamente as dimensões de entrada do modelo — o
  /// Core ML não redimensiona buffer de pixel, e um tamanho diferente falha em
  /// vez de escalar.
  func run(
    on buffer: CVPixelBuffer, confidenceThreshold: Float, iouThreshold: Float, coverThreshold: Float
  ) throws -> RunResult {
    guard let model else { throw EngineError.notLoaded }

    let cycleStart = CFAbsoluteTimeGetCurrent()

    let provider = try MLDictionaryFeatureProvider(
      dictionary: [inputName: MLFeatureValue(pixelBuffer: buffer)])

    let modelStart = CFAbsoluteTimeGetCurrent()
    let out = try model.prediction(from: provider)
    let modelMs = (CFAbsoluteTimeGetCurrent() - modelStart) * 1000

    // Resolvidas por FORMA, não por nome: var_1011 e var_1049 mudam a cada
    // export do modelo.
    var detections: MLMultiArray?
    var protos: MLMultiArray?
    for name in out.featureNames {
      guard let arr = out.featureValue(for: name)?.multiArrayValue else { continue }
      if arr.shape.count == 3 { detections = arr }
      if arr.shape.count == 4 { protos = arr }
    }
    guard let detections else { throw EngineError.badOutput("saída de detecção ausente") }

    let decodeStart = CFAbsoluteTimeGetCurrent()
    let decoded = Decode.instances(
      from: detections,
      maskCoeffCount: maskCoeffCount,
      confidenceThreshold: confidenceThreshold,
      inputWidth: inputWidth,
      inputHeight: inputHeight,
      iouThreshold: iouThreshold)
    let decodeMs = (CFAbsoluteTimeGetCurrent() - decodeStart) * 1000

    // A regra de cobertura (spec 009, R61): depois do NMS por caixa, antes de
    // qualquer faixa ou borda. Toda leitura passa por aqui: ao vivo, foto,
    // releitura e benchmark recebem a lista já sem as cobertas, e nenhum
    // consumidor precisa saber que a regra existe.
    let coverStart = CFAbsoluteTimeGetCurrent()
    let covers = MaskCover.assess(
      decoded, protos: protos, imageSide: inputWidth, threshold: coverThreshold)
    let instances = MaskCover.kept(decoded, covers)
    let coverMs = (CFAbsoluteTimeGetCurrent() - coverStart) * 1000

    return RunResult(
      modelMs: modelMs,
      decodeMs: decodeMs,
      cycleMs: (CFAbsoluteTimeGetCurrent() - cycleStart) * 1000,
      instances: instances,
      protos: protos,
      detections: detections,
      decoded: decoded,
      covers: covers,
      coverMs: coverMs)
  }

  static func thermalStateLabel() -> String {
    switch ProcessInfo.processInfo.thermalState {
    case .nominal: return "nominal"
    case .fair: return "fair"
    case .serious: return "serious"
    case .critical: return "critical"
    @unknown default: return "unknown"
    }
  }
}
