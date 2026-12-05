import CoreML
import Foundation

/// A regra de cobertura (spec 009): uma detecção por livro.
///
/// Sai a detecção cuja silhueta tem pelo menos `threshold` da sua área dentro
/// da silhueta de outra **mais confiante**. É o mesmo livro visto duas vezes —
/// caixas de lombadas finas e inclinadas se cruzam pouco, e o NMS por caixa as
/// deixa passar; as silhuetas se cobrem quase inteiras.
///
/// **Não filtra.** Diz quem cobriu cada instância e quanto; quem chama decide:
/// o `InferenceEngine` tira as cobertas, a coleta as grava como cobertas (R61).
///
/// A silhueta é a do `MaskCompose` e a do formato da coleta: coeficientes ×
/// protótipos em 160×160, recortada à caixa (`floor` no início, `ceil` no fim),
/// positiva onde o logit passa de zero (R62). Calculada só dentro da caixa de
/// cada instância — o recorte já descartava o resto —, o que custa uma fração
/// do produto de matrizes inteiro e não guarda estado: pode rodar em qualquer
/// fila, ao mesmo tempo.
enum MaskCover {

  struct Cover {
    /// Índice, na lista recebida, de quem cobre mais; `nil` se ninguém cobre.
    var coveredBy: Int?
    /// Fração da silhueta coberta por `coveredBy`; 0 quando ninguém cobre.
    var coverage: Float
  }

  /// A silhueta recortada à caixa, em pixels dos protótipos.
  private struct Silhouette {
    var x0 = 0, y0 = 0, x1 = 0, y1 = 0
    var bits: [Bool] = []
    var area = 0

    func at(_ x: Int, _ y: Int) -> Bool { bits[(y - y0) * (x1 - x0) + (x - x0)] }
  }

  /// - Parameters:
  ///   - instances: as que saíram do `Decode`, com `coefficients`
  ///   - protos: `[1, 32, H, W]`
  ///   - imageSide: lado da entrada do modelo (640), para levar as caixas aos protótipos
  ///   - threshold: `coverThreshold` da sessão, em (0, 1]
  /// - Returns: uma `Cover` por instância, na mesma ordem.
  static func assess(
    _ instances: [Instance], protos: MLMultiArray?, imageSide: Int, threshold: Float
  ) -> [Cover] {
    var covers = [Cover](repeating: Cover(coveredBy: nil, coverage: 0), count: instances.count)
    // 0 ou 1 instância: nada a comparar, nenhuma silhueta calculada.
    guard instances.count >= 2, let protos, imageSide > 0 else { return covers }
    // Fora de (0, 1] — o -1 do default, por exemplo — qualquer cruzamento,
    // até o vazio, passaria. A sessão já recusa; isto é a segunda trava.
    guard threshold > 0, threshold <= 1 else { return covers }

    let shape = protos.shape.map { $0.intValue }
    guard shape.count == 4 else { return covers }
    let channels = shape[1], height = shape[2], width = shape[3]
    let pixels = height * width
    // Memória contígua, como o MaskCompose exige. Senão, ninguém sai: é melhor
    // contar uma duplicata do que apagar um livro com dado ilegível.
    let strides = protos.strides.map { $0.intValue }
    guard strides.last == 1, strides[2] == width, strides[1] == pixels else { return covers }
    guard instances.allSatisfy({ $0.coefficients.count == channels }) else { return covers }

    let scale = Float(width) / Float(imageSide)
    var shapes = [Silhouette](repeating: Silhouette(), count: instances.count)

    protos.withUnsafeMutableBufferPointer(ofType: Float32.self) { buf, _ in
      guard let p = buf.baseAddress else { return }
      for (i, inst) in instances.enumerated() {
        var s = Silhouette()
        s.x0 = max(0, Int(inst.x * scale))
        s.y0 = max(0, Int(inst.y * scale))
        s.x1 = min(width, Int(((inst.x + inst.width) * scale).rounded(.up)))
        s.y1 = min(height, Int(((inst.y + inst.height) * scale).rounded(.up)))
        guard s.x1 > s.x0, s.y1 > s.y0 else { shapes[i] = s; continue }
        let w = s.x1 - s.x0
        s.bits = [Bool](repeating: false, count: w * (s.y1 - s.y0))
        let coef = inst.coefficients
        for y in s.y0..<s.y1 {
          for x in s.x0..<s.x1 {
            let offset = y * width + x
            var v: Float = 0
            for c in 0..<channels { v += coef[c] * p[c * pixels + offset] }
            // sigmoid(v) > 0,5  ⟺  v > 0, como no MaskCompose.
            if v > 0 {
              s.bits[(y - s.y0) * w + (x - s.x0)] = true
              s.area += 1
            }
          }
        }
        shapes[i] = s
      }
    }

    for (i, a) in instances.enumerated() {
      let sa = shapes[i]
      // Silhueta vazia: nada a comparar, nunca é coberta.
      guard sa.area > 0 else { continue }
      var best: (index: Int, fraction: Float)?
      for (j, b) in instances.enumerated() where j != i && b.score > a.score {
        let sb = shapes[j]
        guard sb.area > 0 else { continue }
        // Só o cruzamento das duas caixas pode ter pixel em comum.
        let x0 = max(sa.x0, sb.x0), y0 = max(sa.y0, sb.y0)
        let x1 = min(sa.x1, sb.x1), y1 = min(sa.y1, sb.y1)
        guard x1 > x0, y1 > y0 else { continue }
        var inter = 0
        for y in y0..<y1 {
          for x in x0..<x1 where sa.at(x, y) && sb.at(x, y) { inter += 1 }
        }
        let fraction = Float(inter) / Float(sa.area)
        guard fraction >= threshold else { continue }
        // Quem cobre mais; no empate de fração, o mais confiante.
        if let current = best {
          if fraction > current.fraction
            || (fraction == current.fraction && b.score > instances[current.index].score) {
            best = (j, fraction)
          }
        } else {
          best = (j, fraction)
        }
      }
      if let best { covers[i] = Cover(coveredBy: best.index, coverage: best.fraction) }
    }
    return covers
  }

  /// As instâncias que ficam, na ordem recebida.
  static func kept(_ instances: [Instance], _ covers: [Cover]) -> [Instance] {
    zip(instances, covers).compactMap { $1.coveredBy == nil ? $0 : nil }
  }
}
