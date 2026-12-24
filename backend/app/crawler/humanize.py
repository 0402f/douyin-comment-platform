"""模拟真人操作的随机行为：等待、滚动、鼠标移动。

固定节奏（例如每次精确等 1.5 秒、一步滚到底）很容易被识别为脚本，
这里统一把动作拆成带随机性的小步骤。
"""

import random
import time


def random_delay(low: float = 1.0, high: float = 2.5) -> None:
    """在区间内随机等待。"""
    time.sleep(random.uniform(low, high))


def human_scroll(page, distance: int = 600, steps: int = 4) -> None:
    """把一次滚动拆成多段小步，模拟真人滚轮。"""
    remaining = distance
    for _ in range(steps):
        if remaining <= 0:
            break
        step = random.randint(max(1, distance // steps // 2), max(2, distance // steps + 60))
        page.mouse.wheel(0, min(step, remaining))
        remaining -= step
        page.wait_for_timeout(random.randint(120, 420))


def human_mouse_move(page, width: int, height: int) -> None:
    """在页面内随机移动鼠标，制造自然的指针轨迹。"""
    for _ in range(random.randint(2, 4)):
        page.mouse.move(
            random.randint(100, max(101, width - 100)),
            random.randint(100, max(101, height - 100)),
            steps=random.randint(8, 18),
        )
        page.wait_for_timeout(random.randint(80, 260))
