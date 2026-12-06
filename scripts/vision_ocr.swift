import Foundation
import Vision
import AppKit

/// Batch OCR all .jpg/.png frames in a directory using macOS Vision framework.
/// Outputs one JSON object per line: {"frame": "f_0001.jpg", "lines": ["..."]}
guard CommandLine.arguments.count >= 2 else {
    fputs("Usage: vision_ocr <frames_dir>\n", stderr)
    exit(1)
}

let dir = CommandLine.arguments[1]
let fm = FileManager.default
let files = (try? fm.contentsOfDirectory(atPath: dir))?
    .filter { $0.hasSuffix(".jpg") || $0.hasSuffix(".png") }
    .sorted() ?? []

for file in files {
    let path = (dir as NSString).appendingPathComponent(file)
    autoreleasepool {
        guard let img = NSImage(contentsOfFile: path),
              let cgImg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
            return
        }
        var lines: [String] = []
        let req = VNRecognizeTextRequest { request, _ in
            if let obs = request.results as? [VNRecognizedTextObservation] {
                for o in obs {
                    if let top = o.topCandidates(1).first {
                        let s = top.string.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !s.isEmpty { lines.append(s) }
                    }
                }
            }
        }
        req.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US", "ja-JP"]
        req.recognitionLevel = .accurate
        req.usesLanguageCorrection = true
        let handler = VNImageRequestHandler(cgImage: cgImg, options: [:])
        try? handler.perform([req])

        let obj: [String: Any] = ["frame": file, "lines": lines]
        if let data = try? JSONSerialization.data(withJSONObject: obj),
           let str = String(data: data, encoding: .utf8) {
            print(str)
        }
    }
}
