// Reads the text on a photo with Apple's Vision framework, on the Mac itself: no network, no cost.
// ai.py compiles it once (swiftc -O ocr_mac.swift -o .bin/ocr_mac) and runs it for every payslip photo.
//
//   ocr_mac <image path>
//
// Prints one JSON object per line: {"t": text, "x": left, "y": top, "w": width, "h": height, "c": confidence}
// with x, y, w, h as fractions of the image (0..1, y measured from the top). ai.py puts the pieces back
// into rows, left to right, so a table reads like "Basic Pay | Over Time | Total".
import Foundation
import Vision
import ImageIO

func fail(_ msg: String) -> Never {
    FileHandle.standardError.write((msg + "\n").data(using: .utf8)!)
    exit(1)
}

let args = CommandLine.arguments
guard args.count == 2 else { fail("usage: ocr_mac <image path>") }
let url = URL(fileURLWithPath: args[1])
guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
      let image = CGImageSourceCreateImageAtIndex(src, 0, nil) else { fail("cannot open image") }
// Phone photos carry their rotation in EXIF; Vision needs it to read sideways shots.
var orientation = CGImagePropertyOrientation.up
if let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
   let raw = props[kCGImagePropertyOrientation] as? UInt32,
   let o = CGImagePropertyOrientation(rawValue: raw) {
    orientation = o
}

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false  // payslips are numbers and names: don't "correct" them
request.recognitionLanguages = ["en-US"]

do {
    try VNImageRequestHandler(cgImage: image, orientation: orientation, options: [:]).perform([request])
} catch {
    fail("vision failed: \(error)")
}

for obs in request.results ?? [] {
    guard let best = obs.topCandidates(1).first else { continue }
    let b = obs.boundingBox  // origin bottom-left, normalised
    let row: [String: Any] = ["t": best.string, "x": b.minX, "y": 1 - b.maxY, "w": b.width, "h": b.height,
                              "c": best.confidence]
    let data = try! JSONSerialization.data(withJSONObject: row)
    print(String(data: data, encoding: .utf8)!)
}
