// Check the actual rendered simulator screen without uploading screenshots or OCR text.
import Foundation
import Vision

let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.recognitionLanguages = ["en-US"]
let url = URL(fileURLWithPath: CommandLine.arguments[1])
try VNImageRequestHandler(url: url, options: [:]).perform([request])
let words = (request.results ?? [])
    .compactMap { $0.topCandidates(1).first?.string }
    .joined(separator: " ").lowercased()
let home = words.contains("what do you supply") && words.contains("search or add")
exit(home ? 0 : 1)
