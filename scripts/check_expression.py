"""在内存里独立回放 L1 事件，比较完整引擎的主导情绪门槛。无需 API 或存档。"""

from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from characters.columbina import columbina_personality  # noqa: E402
from characters.furina import furina_personality  # noqa: E402
from characters.kokomi import kokomi_personality  # noqa: E402
from engine import (  # noqa: E402
    EmotionEngine, EmotionalState, MemoryStore, Personality, SensitizationStore,
)
from expression import DOMINANT_EXCESS, _dominant_channel  # noqa: E402
from jev import analyze  # noqa: E402
from l1_events import EVENTS  # noqa: E402


def fresh(personality: Personality) -> EmotionEngine:
    values = {ch.value: value for ch, value in personality.baseline().items()}
    return EmotionEngine(
        EmotionalState(**values, _last_update=0.0), personality,
        MemoryStore(), SensitizationStore(),
    )


def compare(personality: Personality, gaps: tuple) -> None:
    # 不让前一事件的情绪、记忆或伤疤影响下一个样本。
    rows = []
    for event in EVENTS:
        engine = fresh(personality)
        engine.tick(event.appraisal, now=600.0)
        rows.append((event.appraisal.goal_conduciveness, engine.state))

    for gap in gaps:
        labels = Counter()
        for score, state in rows:
            label = (_dominant_channel(state) if gap is None else
                     _dominant_channel(state, personality, min_excess=gap))
            direction = "neg" if score < 0 else "pos" if score > 0 else "zero"
            labels[direction, label] += 1
        name = "旧规则" if gap is None else f"Δ>{gap:.2f}"
        counts = [
            f"{labels[direction, 'joy_dominant']}/{labels[direction, 'neutral']}"
            for direction in ("neg", "pos", "zero")
        ]
        print(f"  {name}    负向 {counts[0]}    正向 {counts[1]}    零效价 {counts[2]}")


def main() -> None:
    signs = [event.appraisal.goal_conduciveness for event in EVENTS]
    print(f"独立事件 {len(signs)} 条，负向 {sum(x < 0 for x in signs)}，"
          f"正向 {sum(x > 0 for x in signs)}，效价为零 {signs.count(0)}。")
    print("每组为喜悦次数/平静次数。未列出其他标签。正负方向仅供诊断，无人工标签。")
    profiles = {
        "默认": Personality(),
        "高外向": Personality(extraversion=1.0),
        "低外向": Personality(extraversion=0.0),
        "furina": furina_personality,
        "kokomi": kokomi_personality,
        "columbina": columbina_personality,
    }
    for name, personality in profiles.items():
        print(name)
        gaps = (None, DOMINANT_EXCESS)
        if name == "默认":
            gaps = (None, *sorted({0.03, 0.04, DOMINANT_EXCESS, 0.06, 0.08, 0.10}))
        compare(personality, gaps)

    engine = fresh(Personality())
    control = fresh(Personality())
    for minute in range(1, 31):
        engine.tick(analyze("稍等一下").appraisal, now=minute * 60)
        control.tick(now=minute * 60)
    idle = control.state.to_dict()
    diff = max(abs(value - idle[key]) for key, value in engine.state.to_dict().items())
    print(f"30 轮无信号文本与空闲组最终十通道的最大绝对差为 {diff:.8f}")


if __name__ == "__main__":
    main()
