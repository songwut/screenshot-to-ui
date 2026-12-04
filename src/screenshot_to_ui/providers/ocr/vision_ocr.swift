#!/usr/bin/env swift
// OCR using Vision framework on macOS.
// Usage: swift vision_ocr.swift <image_path>

import Vision
import CoreGraphics
import Foundation

struct OCRResult: Encodable {
    let text: String
    let x: Double
    let y: Double
    let width: Double
    let height: Double
    let confidence: Float
}

guard CommandLine.arguments.count > 1 else {
    print("Error: no image path provided")
    exit(1)
}

let imagePath = CommandLine.arguments[1]
let fileURL = URL(fileURLWithPath: imagePath)

guard let imageData = try? Data(contentsOf: fileURL) else {
    print("Error: could not read image")
    exit(1)
}

guard let imageSource = CGImageSourceCreateWithData(imageData as CFData, nil) else {
    print("Error: could not create image source")
    exit(1)
}

guard let cgImage = CGImageSourceCreateImageAtIndex(imageSource, 0, nil) else {
    print("Error: could not create CGImage")
    exit(1)
}

let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false

do {
    try handler.perform([request])
    guard let results = request.results, !results.isEmpty else {
        print("[]")
        exit(0)
    }

    var texts: [OCRResult] = []
    for result in results {
        let observation = result as! VNRecognizedTextObservation
        guard let topCandidate = observation.topCandidates(1).first else {
            continue
        }
        let text = topCandidate.string
        guard !text.isEmpty else { continue }
        let box = observation.boundingBox
        texts.append(OCRResult(
            text: text,
            x: Double(box.origin.x),
            y: Double(box.origin.y),
            width: Double(box.size.width),
            height: Double(box.size.height),
            confidence: observation.confidence
        ))
    }

    let encoder = JSONEncoder()
    encoder.outputFormatting = [.sortedKeys]
    print(String(data: try encoder.encode(texts), encoding: .utf8)!)
} catch {
    print("Error: \(error)")
    exit(1)
}
