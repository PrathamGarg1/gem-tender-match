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
let home = words.contains("choose my products") && words.contains("skip to search")
exit(home ? 0 : 1)
