import argparse
import json
import os
import sys
from pathlib import Path

from midway_assistant.app import main


def ocr_self_test(argv: list[str]) -> int:
    from PIL import Image

    from midway_assistant.round_ocr import RoundOcr

    parser = argparse.ArgumentParser(description="Check the bundled RapidOCR backend with an image.")
    parser.add_argument("image", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args(argv)
    # A windowed executable has no console streams. RapidOCR logs to stderr.
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")

    ocr = RoundOcr()
    texts = []
    error = None
    try:
        with Image.open(args.image) as image:
            result = ocr._rapid_recognize(image)
        if result is None:
            error = "RapidOCR could not process the image."
        else:
            texts = result[0]
            if not texts:
                error = "RapidOCR found no text."
    except (OSError, ValueError) as exc:
        error = str(exc)
    finally:
        ocr.close()

    report = {"backend": "RapidOCR", "texts": texts, "error": error}
    args.report.write_text(json.dumps(report, ensure_ascii=False) + "\n", encoding="utf-8")
    return int(error is not None)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--ocr-self-test"]:
        raise SystemExit(ocr_self_test(sys.argv[2:]))
    raise SystemExit(main())
