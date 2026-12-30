# -*- coding: utf-8 -*-
"""vision-venv (python3.12) 里运行：对 manifest 的图片跑 NudeNet，输出分类 genital 分数。

输出 JSON 数组（与输入顺序一致），每项:
  [female_score, female_area, anus_score, anus_area, male_score, male_area]
分数取该类最高置信度；area 是框面积 / 画面面积。
"""
import json
import sys


def main():
    manifest = sys.argv[1]
    with open(manifest, "r", encoding="utf-8") as f:
        paths = json.load(f)
    from nudenet import NudeDetector
    from PIL import Image
    det = NudeDetector()
    out = []
    for p in paths:
        rec = {"FEMALE_GENITALIA_EXPOSED": [0.0, 0.0],
               "ANUS_EXPOSED": [0.0, 0.0],
               "MALE_GENITALIA_EXPOSED": [0.0, 0.0]}
        try:
            w, h = Image.open(p).size
            rr = det.detect(p)
            for x in rr:
                c = str(x.get("class", "")).upper()
                if c in rec:
                    sc = float(x.get("score", 0) or 0)
                    if sc > rec[c][0]:
                        b = x.get("box") or [0, 0, 0, 0]
                        rec[c] = [sc, float(b[2]) * float(b[3]) / max(1, w * h)]
        except Exception:
            pass
        out.append([round(rec["FEMALE_GENITALIA_EXPOSED"][0], 3), round(rec["FEMALE_GENITALIA_EXPOSED"][1], 4),
                    round(rec["ANUS_EXPOSED"][0], 3), round(rec["ANUS_EXPOSED"][1], 4),
                    round(rec["MALE_GENITALIA_EXPOSED"][0], 3), round(rec["MALE_GENITALIA_EXPOSED"][1], 4)])
    sys.stdout.write("\n" + json.dumps(out) + "\n")


if __name__ == "__main__":
    main()
