"""抖音 Web 端评论接口地址。

接口路径与参数名属于平台侧契约，一旦调整只改这里，不动上层逻辑。
"""

COMMENT_LIST = "https://www.douyin.com/aweme/v1/web/comment/list/"
COMMENT_REPLY = "https://www.douyin.com/aweme/v1/web/comment/list/reply/"
VIDEO_DETAIL = "https://www.douyin.com/aweme/v1/web/aweme/detail/"
VIDEO_PAGE = "https://www.douyin.com/video/{aweme_id}"
REFERER = "https://www.douyin.com/"
