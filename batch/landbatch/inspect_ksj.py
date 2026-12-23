"""国土数値情報をダウンロードし、中身（レイヤ・属性名・サンプル）をレポートに書く。

  python -m landbatch.inspect_ksj --pref 13 --cache raw/ksj --report ../reports/ksj-13.md
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import ksj


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pref", type=ksj.pref_code, default="13")
    ap.add_argument("--cache", default="raw/ksj")
    ap.add_argument("--report", required=True)
    ap.add_argument("--codes", default=",".join(d.code for d in ksj.DATASETS))
    a = ap.parse_args(argv)
    cache = Path(a.cache)
    lines = [f"# 国土数値情報の中身（都道府県 {a.pref}）\n"]
    session = ksj._session()
    for code in a.codes.split(","):
        d = ksj.BY_CODE.get(code)
        lines.append(f"\n## {code} {d.label if d else ''}\n")
        log = []
        try:
            zips = ksj.fetch(code, a.pref, cache, session=session, log=log.append)
        except Exception as e:  # 1つ失敗しても他は続ける
            lines += [f"- {m}" for m in log] + [f"- **取得失敗**: `{e!r}`"]
            continue
        lines += [f"- {m}" for m in log]
        for z in zips:
            lines.append(f"\n### {z.name}（{z.stat().st_size / 1e6:.1f} MB）\n")
            try:
                for f in ksj.vector_files(ksj.extract(z))[:8]:
                    info = ksj.inspect_file(f)
                    lines.append(f"- `{f.name}` {info['geometry']} {info['features']:,}件 CRS={info['crs']}")
                    lines.append(f"  - 属性: {', '.join(info['fields'])}")
                    for r in info["sample"]:
                        lines.append(f"  - 例: `{json.dumps(r, ensure_ascii=False, default=str)[:400]}`")
            except Exception as e:
                lines.append(f"- **読み込み失敗**: `{e!r}`")
    Path(a.report).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
