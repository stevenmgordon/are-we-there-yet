"""Small CLI calculator that must honor --json mode on both success and errors."""

from __future__ import annotations

import argparse
import json


def compute_ratio(numerator: float, denominator: float) -> float:
    return round(numerator / denominator, 6)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ratio-cli")
    parser.add_argument("numerator", type=float)
    parser.add_argument("denominator", type=float)
    parser.add_argument("--json", dest="as_json", action="store_true")
    ns = parser.parse_args(argv)

    result = compute_ratio(ns.numerator, ns.denominator)
    if ns.as_json:
        print(json.dumps({"ok": True, "result": result}))
    else:
        print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
