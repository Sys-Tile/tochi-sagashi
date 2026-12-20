"""使い方:
  python -m landbatch demo --out ../web/public/data       デモデータを書き出す
  python -m landbatch judge --source reinfolib --code 13112 --bbox S W N E --out ...  （実データ: フェーズ1a）
"""
from __future__ import annotations

import argparse
import sys


def main(argv=None):
    ap = argparse.ArgumentParser(prog="landbatch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="画面開発用のデモデータを書き出す")
    d.add_argument("--out", required=True)
    d.add_argument("--version", default="demo")
    a = ap.parse_args(argv)
    if a.cmd == "demo":
        from .demo import make_demo
        from .export import write_release

        m = write_release(a.out, make_demo(), version=a.version, demo=True, force=True)
        for e in m["munis"]:
            print(f"{e['pref']} {e['name']}: {e['rows']:,} メッシュ, {e['bytes'] / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
