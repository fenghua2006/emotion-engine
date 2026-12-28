"""构建可直接复制的 emotion_game Python 包。只收录运行所需模块。"""

import argparse
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "game_api", "game_server", "engine", "core", "expression", "tolerance",
    "atmosphere", "contagion", "meta_emotion", "jev", "noul", "text_cues", "llm_client",
)
# 主仓库沿用扁平导入。打包时只对列出的同级模块加点，避免与宿主的 core 等冲突。
LOCAL_IMPORT = re.compile(r"^([ \t]*from )(" + "|".join(MODULES) + r") import ", re.M)


def build(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(target, "x", compression=ZIP_DEFLATED) as archive:
        archive.writestr("emotion_game/__init__.py",
                         "from .game_api import EVENTS, VERSION, step\n")
        archive.writestr("emotion_game/__main__.py",
                         "from .game_server import main\n\nmain()\n")
        for name in MODULES:
            source = (ROOT / f"{name}.py").read_text(encoding="utf-8")
            source = LOCAL_IMPORT.sub(r"\1.\2 import ", source)
            compile(source, f"{name}.py", "exec")
            archive.writestr(f"emotion_game/{name}.py", source)
        archive.write(ROOT / "LICENSE", "emotion_game/LICENSE")
        archive.write(ROOT / "docs/GAME_API.md", "GAME_API.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path, help="新 zip 文件的路径")
    build(parser.parse_args().target)

