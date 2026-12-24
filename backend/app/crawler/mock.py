"""演示通道：不访问抖音，构造结构一致的评论数据。

用途是让「建任务 → 采集 → 看评论」这条链路在本地和 CI 里能完整跑通。
字段结构与真实接口保持一致，方便验证解析与入库逻辑。
"""

import random
import time

_NICKNAMES = [
    "路过的风",
    "小城故事",
    "夜航船",
    "一只柠檬",
    "山楂树下",
    "半糖去冰",
    "南方的雨",
    "老茶客",
]

_CONTENTS = [
    "这个镜头语言太舒服了，反复看了三遍",
    "求出处，背景音乐叫什么名字",
    "讲得比我上课听的还清楚",
    "评论区比视频还精彩",
    "已经在路上了，等我打卡",
    "第三遍才看懂那个细节",
    "这波操作属实没想到",
    "收藏了，慢慢研究",
    "有没有同款链接，想入手",
    "看完肚子饿了是怎么回事",
]

_IP_LABELS = ["广东", "浙江", "北京", "四川", "江苏", "山东", "湖北", "上海"]

_SIGNATURES = [
    "记录生活里的小确幸",
    "热爱可抵岁月漫长",
    "一个爱看评论的人",
    "慢慢来，比较快",
    "今天也要开心呀",
]

_TOTAL_COMMENTS = 65


def _user_payload(uid: str, nickname: str) -> dict:
    """构造与抖音接口一致的评论用户结构。"""
    return {
        "uid": uid,
        "nickname": nickname,
        "unique_id": f"dy_{uid}",
        "sec_uid": f"MS4wLjABAAAA{uid}",
        "signature": _SIGNATURES[len(uid) % len(_SIGNATURES)],
        "avatar_thumb": {
            "url_list": [f"https://p3-pc.douyinpic.com/aweme/100x100/mock_{uid}.jpeg"]
        },
    }


def comment_page(aweme_id: str, cursor: int = 0, count: int = 20, parent_id: str | None = None) -> dict:
    """按 cursor 返回一页构造数据，has_more 与真实接口保持同样语义。"""
    if parent_id is not None:
        return _reply_page(aweme_id, cursor, count, parent_id)

    total = _TOTAL_COMMENTS
    start = max(cursor, 0)
    end = min(start + count, total)
    now = int(time.time())

    comments = []
    for index in range(start, end):
        uid = f"user_{index % 37}"
        item = {
            "cid": f"{aweme_id}{index:05d}",
            "text": _CONTENTS[index % len(_CONTENTS)],
            "digg_count": (total - index) * 7 % 480,
            "reply_comment_total": 2 if index % 9 == 0 else 0,
            "create_time": now - index * 1800,
            "ip_label": _IP_LABELS[index % len(_IP_LABELS)],
            "is_author": index == 2,
            "is_hot": index % 11 == 0,
            "user": _user_payload(
                uid, f"{_NICKNAMES[index % len(_NICKNAMES)]}{index % 5 or ''}"
            ),
        }
        if index % 7 == 3:
            item["image_list"] = [
                {"url_list": [f"https://p3-pc.douyinpic.com/aweme/100x100/mock_img_{index}.jpeg"]}
            ]
        comments.append(item)

    return {"comments": comments, "has_more": end < total, "cursor": end}


def _reply_page(aweme_id: str, cursor: int, count: int, parent_id: str) -> dict:
    total = 4
    start = max(cursor, 0)
    end = min(start + count, total)
    now = int(time.time())

    replies = []
    for index in range(start, end):
        replies.append(
            {
                "cid": f"{parent_id}r{index:03d}",
                "text": random.choice(_CONTENTS),
                "digg_count": index * 3,
                "reply_comment_total": 0,
                "create_time": now - index * 900,
                "ip_label": _IP_LABELS[(index + 3) % len(_IP_LABELS)],
                "user": _user_payload(f"user_r{index}", f"回复者{index}"),
                "reply_to_user": {"nickname": "路过的风", "uid": "user_0"},
                "reply_comment": {"cid": parent_id},
            }
        )

    return {"comments": replies, "has_more": end < total, "cursor": end}
