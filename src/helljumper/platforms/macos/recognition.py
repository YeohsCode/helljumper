"""Local Vision OCR. Convert the lower-left origin once at the adapter boundary."""

import re

from helljumper.harness.grounding import Region


def recognize(image, *, label=None):
    import objc
    import Quartz as Q
    import Vision as V

    with objc.autorelease_pool():
        w, h = image.size
        data = image.convert("RGBA").tobytes()
        provider = Q.CGDataProviderCreateWithCFData(data)
        cg = Q.CGImageCreate(
            w,
            h,
            8,
            32,
            4 * w,
            Q.CGColorSpaceCreateDeviceRGB(),
            Q.kCGImageAlphaNoneSkipLast,
            provider,
            None,
            False,
            Q.kCGRenderingIntentDefault,
        )
        request = V.VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(V.VNRequestTextRecognitionLevelAccurate)
        request.setRecognitionLanguages_(["zh-Hans", "en-US", "zh-Hant"])
        request.setUsesLanguageCorrection_(False)
        request.setMinimumTextHeight_(0.002)
        handler = V.VNImageRequestHandler.alloc().initWithCGImage_options_(cg, {})
        ok, error = handler.performRequests_error_([request], None)
        if not ok:
            raise RuntimeError(f"Vision recognition failed: {error}")
        results = []
        for obs in request.results():
            candidates = obs.topCandidates_(1)
            if not candidates:
                continue
            best = candidates[0]
            text = str(best.string())
            rect = obs.boundingBox()
            if label and label.isascii() and text.casefold() != label.casefold():
                # Vision may join checkbox glyphs to a Latin label. Use the
                # recognized range bounds, never the whole line as its target.
                spans = list(
                    re.finditer(
                        r"(?<![a-z0-9_])" + re.escape(label) + r"(?![a-z0-9_])",
                        text,
                        re.IGNORECASE,
                    )
                )
                if len(spans) == 1:
                    match = spans[0]
                    start = len(text[: match.start()].encode("utf-16-le")) // 2
                    sub, error = best.boundingBoxForRange_error_(
                        (start, len(match.group())), None
                    )
                    if sub is not None and error is None:
                        rect = sub.boundingBox()
                        text = match.group()
            (x, y), (width, height) = rect
            bounds = (
                max(0.0, x),
                max(0.0, 1 - y - height),
                min(1.0, x + width),
                min(1.0, 1 - y),
            )
            results.append(Region(text, bounds, float(best.confidence()), "vision"))
        return results
