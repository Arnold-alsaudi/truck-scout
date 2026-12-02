"""Reads text on the screen locally (no AI, no internet): Windows' built-in OCR on Windows, Apple Vision on Mac.

read(img) -> list of (text, (x0, y0, x1, y1)) lines, positions in 0-1000 of the image. Returns [] if OCR is not
available, so callers can fall back to the AI."""
import io
import sys

_engine = None
_failed = False


def _to_pil(img):
    from PIL import Image
    if isinstance(img, (bytes, bytearray)):
        img = Image.open(io.BytesIO(img))
    return img.convert("RGB")


def available():
    try:
        return _get_engine() is not None
    except Exception:
        return False


def read(img, scale=1.0):
    """OCR lines of an image (PIL image or JPEG bytes). scale > 1 enlarges small text first (better accuracy)."""
    global _failed
    if _failed:
        return []
    try:
        im = _to_pil(img)
        if scale != 1.0:
            from PIL import Image
            im = im.resize((int(im.width * scale), int(im.height * scale)), Image.LANCZOS)
        if sys.platform == "darwin":
            return _read_mac(im)
        return _read_win(im)
    except Exception:
        return []


# ------------------------------------------------------------------ Windows (Windows.Media.Ocr)

def _get_engine():
    global _engine, _failed
    if _engine is not None or _failed:
        return _engine
    if sys.platform == "darwin":
        try:
            import Vision  # noqa: F401
            _engine = "vision"
        except Exception:
            _failed = True
        return _engine
    try:
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.globalization import Language
        _engine = OcrEngine.try_create_from_language(Language("en-US")) or \
            OcrEngine.try_create_from_user_profile_languages()
        if _engine is None:
            _failed = True
    except Exception:
        _failed = True
    return _engine


def _read_win(im):
    import asyncio
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat, BitmapAlphaMode
    from winrt.windows.storage.streams import DataWriter

    engine = _get_engine()
    if engine is None:
        return []
    W, H = im.size
    writer = DataWriter()
    writer.write_bytes(im.convert("RGBA").tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.BGRA8, W, H,
                                                    BitmapAlphaMode.PREMULTIPLIED)

    async def run():
        return await engine.recognize_async(bitmap)

    result = asyncio.run(run())
    out = []
    for line in result.lines:
        xs0, ys0, xs1, ys1 = [], [], [], []
        for w in line.words:
            r = w.bounding_rect
            xs0.append(r.x); ys0.append(r.y); xs1.append(r.x + r.width); ys1.append(r.y + r.height)
        if not xs0:
            continue
        out.append((line.text, (int(min(xs0) * 1000 / W), int(min(ys0) * 1000 / H),
                                int(max(xs1) * 1000 / W), int(max(ys1) * 1000 / H))))
    return out


# ------------------------------------------------------------------ Mac (Apple Vision)

def _read_mac(im):
    import Vision
    from Foundation import NSData

    if _get_engine() is None:
        return []
    b = io.BytesIO()
    im.save(b, "PNG")
    data = NSData.dataWithBytes_length_(b.getvalue(), len(b.getvalue()))
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    req.setUsesLanguageCorrection_(False)
    ok, _ = handler.performRequests_error_([req], None)
    if not ok:
        return []
    out = []
    for obs in req.results() or []:
        cand = obs.topCandidates_(1)
        if not cand:
            continue
        box = obs.boundingBox()  # normalized, origin bottom-left
        x0, y0 = box.origin.x, 1 - box.origin.y - box.size.height
        out.append((str(cand[0].string()), (int(x0 * 1000), int(y0 * 1000),
                                            int((x0 + box.size.width) * 1000), int((y0 + box.size.height) * 1000))))
    return out
