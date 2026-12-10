"""產生 repo 根目錄的 zh-conv.js（簡繁轉換表）。

用法：先下載 OpenCC 的四個字典檔到同一個資料夾，再執行
    python gen_zh_conv.py <字典資料夾> ../zh-conv.js
字典：https://github.com/BYVoid/OpenCC/tree/master/data/dictionary 的
STCharacters.txt、STPhrases.txt、TSCharacters.txt、TWVariants.txt（Apache License 2.0）
"""
import json, sys
D = sys.argv[1]; OUT = sys.argv[2]
def load(name):
    m = {}
    for line in open(f"{D}/{name}.txt", encoding="utf-8"):
        if line.startswith("#") or "\t" not in line: continue
        k, v = line.rstrip("\n").split("\t"); m[k] = v.split(" ")[0]
    return m
st, ph, ts, tw = load("STCharacters"), load("STPhrases"), load("TSCharacters"), load("TWVariants")
def char_conv(s): return "".join(tw.get(st.get(c, c), st.get(c, c)) for c in s)
# 只留逐字轉會轉錯的詞，最長 4 個字（歌詞夠用），檔案才不會太大
phr = {k: "".join(tw.get(c, c) for c in v) for k, v in ph.items() if len(k) <= 4 and char_conv(k) != "".join(tw.get(c, c) for c in v)}
s2t_map = {k: tw.get(v, v) for k, v in st.items() if len(k) == 1 and len(v) == 1}
# OpenCC 的標準繁體保留「着」等字，台灣用字（著）只在 TWVariants，沒被簡轉繁表轉到的字也要套
for k, v in tw.items():
    if len(k) == 1 and len(v) == 1 and k not in s2t_map:
        s2t_map[k] = v
s2t = "".join(k + v for k, v in s2t_map.items() if k != v)
t2s = "".join(k + v for k, v in ts.items() if len(k) == 1 and len(v) == 1 and k != v)
js = ("// 簡繁轉換表，從 OpenCC（https://github.com/BYVoid/OpenCC ，Apache License 2.0）的字典產生：\n"
      "// STCharacters、TWVariants 逐字表，STPhrases 只留逐字轉會錯的詞（最長 4 字），TSCharacters 繁轉簡（搜尋歌詞用）。\n"
      "// 重新產生：app/gen_zh_conv.py\n"
      f"window.ZH_CONV = {{ s2t: {json.dumps(s2t, ensure_ascii=False)}, t2s: {json.dumps(t2s, ensure_ascii=False)}, phrases: {json.dumps(phr, ensure_ascii=False, separators=(',', ':'))} }};\n")
open(OUT, "w", encoding="utf-8").write(js)
print(len(phr), "phrases,", len(s2t)//2, "s2t,", len(t2s)//2, "t2s,", len(js.encode()), "bytes")
