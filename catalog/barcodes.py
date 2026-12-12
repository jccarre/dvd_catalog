"""Barcode decoding for DVD back covers (EAN-13 / UPC-A)."""

ACCEPTED_FORMATS = {"EAN13", "UPCA", "EAN8", "UPCE"}


def valid_codes(results):
    """Keep only product barcodes from (text, format_name) pairs."""
    codes = []
    for text, format_name in results:
        if format_name in ACCEPTED_FORMATS and text.isdigit():
            if text not in codes:
                codes.append(text)
    return codes


def decode_barcodes(path):
    try:
        import zxingcpp
        from PIL import Image
    except ImportError:
        raise RuntimeError(
            "Barcode decoding needs the zxing-cpp package (pip install zxing-cpp)."
        )

    try:
        results = zxingcpp.read_barcodes(Image.open(path))
    except Exception:
        return []

    return valid_codes([(r.text, r.format.name) for r in results])
