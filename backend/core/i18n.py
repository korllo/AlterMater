# -*- coding: utf-8 -*-
"""中英文案表：后台界面与设备屏幕共用同一套来源。

设备不参与翻译——它在每次 sync 里拿到当前语言的文案，
所以切换语言不需要重新编译固件。
"""

import re

LOCALES = ("zh-CN", "en-US")

_HAN = re.compile(r"[\u3400-\u9fff]")
_CITY_EN = {
    "上海": "Shanghai", "北京": "Beijing", "天津": "Tianjin", "重庆": "Chongqing",
    "广州": "Guangzhou", "深圳": "Shenzhen", "杭州": "Hangzhou", "南京": "Nanjing",
    "西安": "Xi'an", "武汉": "Wuhan", "成都": "Chengdu", "苏州": "Suzhou",
    "长沙": "Changsha", "郑州": "Zhengzhou", "青岛": "Qingdao", "济南": "Jinan",
    "宁波": "Ningbo", "厦门": "Xiamen", "福州": "Fuzhou", "香港": "Hong Kong",
    "澳门": "Macao", "台北": "Taipei", "纽约": "New York", "洛杉矶": "Los Angeles",
    "旧金山": "San Francisco", "芝加哥": "Chicago", "西雅图": "Seattle",
    "休斯敦": "Houston", "休斯顿": "Houston", "波士顿": "Boston",
    "伦敦": "London", "东京": "Tokyo", "首尔": "Seoul", "新加坡": "Singapore",
}
_WEATHER_EN = tuple((re.compile(pattern), text) for pattern, text in (
    ("雷", "Thunderstorms"), ("冰雹", "Hail"), ("冻雨", "Freezing rain"),
    ("雨夹雪", "Rain and snow"), ("雪", "Snow"), ("暴雨|大雨", "Heavy rain"),
    ("阵雨", "Rain showers"), ("小雨|毛毛雨", "Light rain"), ("雨", "Rain"),
    ("雾", "Fog"), ("霾", "Haze"), ("沙|尘", "Dust"), ("多云|间晴", "Partly cloudy"),
    ("阴", "Overcast"), ("晴", "Clear"), ("风", "Windy"),
))
_TIMER_EN = {"专注": "Focus", "倒计时": "Timer"}


def english_device_data(payload):
    """Translate provider and built-in strings on the wire, without changing stored state."""
    if payload.get("locale") != "en-US":
        return
    weather = payload.get("weather")
    if weather:
        city = weather.get("city") or ""
        text = weather.get("text") or ""
        if _HAN.search(city):
            city = _CITY_EN.get(city.strip().removesuffix("特别行政区").removesuffix("市"), "")
        if _HAN.search(text):
            text = next((label for pattern, label in _WEATHER_EN if pattern.search(text)), "")
        payload["weather"] = dict(weather, city=city, text=text)
    for timer in payload.get("timers", []):
        if timer.get("label") in _TIMER_EN:
            timer["label"] = _TIMER_EN[timer["label"]]
    item = payload.get("next_reminder")
    if item and item.get("kind") == "timer" and item.get("label") in _TIMER_EN:
        payload["next_reminder"] = dict(item, label=_TIMER_EN[item["label"]])

T = {
    "zh-CN": {
        "name": "简体中文",
        # ---- 控制台 ----
        "web": {
            "app_title": "小屏控制台",
            "lang": "语言",
            "device": "设备",
            "online": "在线",
            "offline": "离线",
            "preview": "设备画面 · 240×240",
            "preview_hint": "点击页面即可实时切换",
            "faces": "表盘库",
            "face_hint": "点选即时切换，设备同步更新",
            "gesture_hint": "设备操作：轻触翻页 · 双击换表盘 · 长按 3 秒配网",
            "city_ph": "输入城市名，如 深圳",
            "apply": "应用",
            "weather_src": "数据源",
            "page": "页面",
            "page_agent": "状态",
            "page_clock": "时钟",
            "page_calendar": "日历",
            "page_weather": "天气",
            "page_market": "行情",
            "page_todo": "待办",
            "page_timer": "倒计时",
            "agent": "Agent 状态",
            "title_ph": "任务标题，如：遥控器项目三",
            "detail_ph": "副标题，如：正在生成页面",
            "s_idle": "待机",
            "s_thinking": "思考中",
            "s_writing": "编写中",
            "s_running": "运行中",
            "s_done": "已完成",
            "s_error": "出错",
            "s_confirm": "等待确认",
            "s_off": "息屏",
            "todos": "待办清单",
            "todo_ph": "新增一条…",
            "add": "添加",
            "del": "删",
            "empty": "暂无待办",
            "timer": "专注倒计时",
            "minutes": "分钟",
            "start": "开始",
            "pause": "暂停",
            "reset": "重置",
            "alarms": "闹钟",
            "alarm_ph": "闹钟标签",
            "alarm_add": "添加闹钟",
            "alarm_every": "每天",
            "alarm_off": "关闭",
            "alarm_on": "开启",
            "timezone": "时区与位置",
            "tz_source": "来源",
            "tz_source_ip": "IP 自动识别",
            "tz_source_manual": "手动设置",
            "detect_now": "重新识别",
            "detecting": "识别中…",
            "detect_failed": "识别失败，保持当前设置",
            "utc_offset": "UTC 偏移",
            "city": "城市",
            "net": "设备与网络",
            "mac": "MAC",
            "fw": "固件",
            "rssi": "信号",
            "heartbeat": "最后心跳",
            "cur_page": "当前页面",
            "selftest": "屏幕自检",
            "settings": "设备设置",
            "brightness": "屏幕亮度",
            "volume": "音量",
            "weather": "天气",
            "market": "行情",
            "market_code_ph": "代码或公司名，如 NVDA / Apple",
            "market_range": "区间",
            "market_src": "数据源",
            "market_stale": "缓存",
            "market_none": "输入代码或公司名添加标的",
            "market_hint": "美股/ETF/指数/加密，经本机代理直连一手源",
            "scheme": "涨跌配色",
            "scheme_us": "绿涨红跌（美国）",
            "scheme_cn": "红涨绿跌（中国）",
            "update": "刷新",
            "backend_hint": "固件里写入的后台地址",
            "save": "保存",
            "just_now": "刚刚",
            "seconds_ago": "{n} 秒前",
            "minutes_ago": "{n} 分钟前",
        },
        # ---- 设备屏幕 ----
        "device": {
            "states": {
                "idle": "待机", "thinking": "思考中", "writing": "编写中",
                "running": "运行中", "done": "已完成", "error": "出错了",
                "confirm": "等待确认", "off": "已息屏",
            },
            "weekdays": ["一", "二", "三", "四", "五", "六", "日"],
            "weekdays_full": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"],
            "months": ["1月", "2月", "3月", "4月", "5月", "6月",
                       "7月", "8月", "9月", "10月", "11月", "12月"],
            "labels": {
                "waiting_task": "等待任务",
                "no_todo": "暂无待办",
                "no_wifi": "未连接 WiFi",
                "long_press_hint": "长按触摸键进入配网",
                "online": "在线",
                "offline": "离线",
                "focus": "专注",
                "paused": "已暂停",
                "not_started": "未开始",
                "running_timer": "计时中",
                "open_todos": "{n} 项未完成",
                "today": "今天",
                "alarm": "闹钟",
                "humidity": "湿度",
                "market_empty": "暂无行情",
                "market_warming": "采样中",
            },
        },
    },
    "en-US": {
        "name": "English",
        "web": {
            "app_title": "Display Console",
            "lang": "Language",
            "device": "Device",
            "online": "Online",
            "offline": "Offline",
            "preview": "Device screen · 240×240",
            "preview_hint": "Click a page to switch instantly",
            "faces": "Watch faces",
            "face_hint": "Click to apply, device follows",
            "gesture_hint": "On device: tap to page · double-tap for face · hold 3s to configure",
            "city_ph": "City name, e.g. Shenzhen",
            "apply": "Apply",
            "weather_src": "Source",
            "page": "Page",
            "page_agent": "Status",
            "page_clock": "Clock",
            "page_calendar": "Calendar",
            "page_weather": "Weather",
            "page_market": "Markets",
            "page_todo": "To-do",
            "page_timer": "Timer",
            "agent": "Agent status",
            "title_ph": "Task title, e.g. Remote project 3",
            "detail_ph": "Subtitle, e.g. Generating page",
            "s_idle": "Idle",
            "s_thinking": "Thinking",
            "s_writing": "Writing",
            "s_running": "Running",
            "s_done": "Done",
            "s_error": "Error",
            "s_confirm": "Waiting",
            "s_off": "Off",
            "todos": "To-do list",
            "todo_ph": "Add an item…",
            "add": "Add",
            "del": "Del",
            "empty": "No to-dos",
            "timer": "Focus timer",
            "minutes": "min",
            "start": "Start",
            "pause": "Pause",
            "reset": "Reset",
            "alarms": "Alarms",
            "alarm_ph": "Alarm label",
            "alarm_add": "Add alarm",
            "alarm_every": "Every day",
            "alarm_off": "Off",
            "alarm_on": "On",
            "timezone": "Time zone & location",
            "tz_source": "Source",
            "tz_source_ip": "Auto by IP",
            "tz_source_manual": "Manual",
            "detect_now": "Re-detect",
            "detecting": "Detecting…",
            "detect_failed": "Detection failed, keeping current settings",
            "utc_offset": "UTC offset",
            "city": "City",
            "net": "Device & network",
            "mac": "MAC",
            "fw": "Firmware",
            "rssi": "Signal",
            "heartbeat": "Last seen",
            "cur_page": "Current page",
            "selftest": "Screen test",
            "settings": "Device settings",
            "brightness": "Brightness",
            "volume": "Volume",
            "weather": "Weather",
            "market": "Markets",
            "market_code_ph": "Ticker or name, e.g. NVDA / Apple",
            "market_range": "Range",
            "market_src": "Source",
            "market_stale": "cached",
            "market_none": "Add a ticker to start",
            "market_hint": "US stocks / ETFs / indices / crypto, direct via local proxy",
            "scheme": "Colors",
            "scheme_us": "Green up / red down (US)",
            "scheme_cn": "Red up / green down (CN)",
            "update": "Refresh",
            "backend_hint": "Backend endpoint baked into firmware",
            "save": "Save",
            "just_now": "just now",
            "seconds_ago": "{n}s ago",
            "minutes_ago": "{n}m ago",
        },
        "device": {
            "states": {
                "idle": "IDLE", "thinking": "THINKING", "writing": "WRITING",
                "running": "RUNNING", "done": "DONE", "error": "ERROR",
                "confirm": "WAITING", "off": "OFF",
            },
            "weekdays": ["M", "T", "W", "T", "F", "S", "S"],
            "weekdays_full": ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"],
            "months": ["JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                       "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"],
            "labels": {
                "waiting_task": "Waiting",
                "no_todo": "No to-dos",
                "no_wifi": "No WiFi",
                "long_press_hint": "Hold touch to configure",
                "online": "ONLINE",
                "offline": "OFFLINE",
                "focus": "FOCUS",
                "paused": "PAUSED",
                "not_started": "NOT SET",
                "running_timer": "RUNNING",
                "open_todos": "{n} open",
                "today": "TODAY",
                "alarm": "ALARM",
                "humidity": "Humidity",
                "market_empty": "No data",
                "market_warming": "sampling",
            },
        },
    },
}


def get(locale: str, section: str) -> dict:
    loc = locale if locale in T else "zh-CN"
    return T[loc].get(section, {})


def device_payload(locale: str) -> dict:
    d = get(locale, "device")
    return {
        "locale": locale if locale in T else "zh-CN",
        "states": d.get("states", {}),
        "weekdays": d.get("weekdays", []),
        "weekdays_full": d.get("weekdays_full", []),
        "months": d.get("months", []),
        "labels": d.get("labels", {}),
    }


# 常用时区（手动模式下拉选择）
COMMON_ZONES = [
    ("UTC-12:00", -43200), ("UTC-11:00", -39600), ("UTC-10:00", -36000),
    ("UTC-09:00", -32400), ("UTC-08:00", -28800), ("UTC-07:00", -25200),
    ("UTC-06:00", -21600), ("UTC-05:00", -18000), ("UTC-04:00", -14400),
    ("UTC-03:00", -10800), ("UTC-02:00", -7200), ("UTC-01:00", -3600),
    ("UTC+00:00", 0),
    ("UTC+01:00", 3600), ("UTC+02:00", 7200), ("UTC+03:00", 10800),
    ("UTC+04:00", 14400), ("UTC+05:00", 18000), ("UTC+05:30", 19800),
    ("UTC+06:00", 21600), ("UTC+07:00", 25200), ("UTC+08:00", 28800),
    ("UTC+09:00", 32400), ("UTC+09:30", 34200), ("UTC+10:00", 36000),
    ("UTC+11:00", 39600), ("UTC+12:00", 43200), ("UTC+13:00", 46800),
]


# 表盘注册表（id, 中文名, 英文名）
FACES = [
    ("flip",    "翻页钟", "Flip"),
    ("analog",  "仪表",   "Instrument"),
    ("rings",   "轨道",   "Orbit"),
    ("minimal", "极简",   "Minimal"),
    ("modular", "模块",   "Modular"),
    ("pixel",   "琥珀",   "Amber"),
]


def faces_payload(locale: str):
    zh = locale.startswith("zh")
    return [{"id": f[0], "name": f[1] if zh else f[2]} for f in FACES]
