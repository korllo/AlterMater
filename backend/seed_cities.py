# -*- coding: utf-8 -*-
"""一次性脚本：批量抓取城市码写入 core/cities.json，之后解析走本地缓存。"""

import json
import os
import re
import time
import urllib.parse
import urllib.request

CITIES = ["北京", "上海", "广州", "深圳", "杭州", "成都", "重庆", "天津", "南京", "武汉",
          "西安", "苏州", "郑州", "长沙", "青岛", "沈阳", "大连", "厦门", "福州", "济南",
          "合肥", "昆明", "南宁", "贵阳", "太原", "石家庄", "哈尔滨", "长春", "南昌", "兰州",
          "乌鲁木齐", "呼和浩特", "银川", "西宁", "拉萨", "海口", "三亚", "宁波", "无锡", "佛山",
          "东莞", "珠海", "中山", "惠州", "温州", "嘉兴", "绍兴", "常州", "徐州", "烟台"]

HDR = {"Referer": "http://www.weather.com.cn/", "Accept": "*/*", "User-Agent": "curl/8.4.0"}


def lookup(name):
    url = "http://toy1.weather.com.cn/search?cityname=" + urllib.parse.quote(name)
    for _ in range(4):
        try:
            req = urllib.request.Request(url, headers=HDR)
            with urllib.request.urlopen(req, timeout=6) as r:
                text = r.read().decode("utf-8", "ignore").strip()
            m = re.search(r'"ref":"([^"]+)"', text)
            if m:
                p = m.group(1).split("~")
                if len(p) >= 3:
                    return p[0], p[2]
        except Exception:
            pass
        time.sleep(1.0)
    return None, None


def main():
    out = {}
    for name in CITIES:
        code, official = lookup(name)
        if code:
            out[name] = {"code": code, "official": official}
            print("OK  ", name, code, official, flush=True)
        else:
            print("FAIL", name, flush=True)
        time.sleep(0.8)

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "core", "cities.json")
    json.dump(out, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved", len(out), "cities ->", path)


if __name__ == "__main__":
    main()
