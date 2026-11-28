"""검증된 단일 기업 연간 계정 JSON으로 재무비율을 계산한다."""
import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from src.analysis import calculate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--bok", action="store_true", help="한국은행식 회전율 추가")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"), parse_float=Decimal)
        ratios = calculate(data["current"], data["opening"], data["previous"],
                           days=data["days"], comparable=data["comparable"], bok=args.bok)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ArithmeticError) as error:
        parser.error(str(error))
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(ratios, ensure_ascii=False, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
