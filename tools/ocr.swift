// Floor-plan OCR via Apple Vision. Usage: ocr <image> [<image> ...]
// Prints one JSON line per image: {"path":..., "w":..,"h":.., "lines":[{"t":text,"x":..,"y":..,"w":..,"h":..,"c":conf}]}
import Foundation
import Vision
import AppKit

func ocr(_ path: String) -> [String: Any] {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return ["path": path, "error": "unreadable"]
    }
    var lines: [[String: Any]] = []
    let req = VNRecognizeTextRequest { r, _ in
        for o in (r.results as? [VNRecognizedTextObservation]) ?? [] {
            guard let c = o.topCandidates(1).first else { continue }
            let b = o.boundingBox
            lines.append(["t": c.string, "x": b.origin.x, "y": 1 - b.origin.y - b.height, "w": b.width, "h": b.height, "c": c.confidence])
        }
    }
    req.recognitionLevel = .accurate
    req.usesLanguageCorrection = false
    req.minimumTextHeight = 0.006
    try? VNImageRequestHandler(cgImage: cg, options: [:]).perform([req])
    return ["path": path, "w": cg.width, "h": cg.height, "lines": lines]
}

for p in CommandLine.arguments.dropFirst() {
    let d = try! JSONSerialization.data(withJSONObject: ocr(p))
    print(String(data: d, encoding: .utf8)!)
    fflush(stdout)
}
