# -*- coding: utf-8 -*-
"""预热音频与音标缓存，供部署流程在启动服务前调用。

    python scripts/prewarm.py

运行前需先执行 scripts/init_db.py，确保表结构已就绪。
"""
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import config  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Word  # noqa: E402


def prewarm_audio() -> None:
    from app.services.audio import generate_missing_audio, generate_missing_example_audio

    db = SessionLocal()
    try:
        words = [row[0] for row in db.query(Word.word).all()]
        cns = [row[0] for row in db.query(Word.cn).all()]
    finally:
        db.close()
    generate_missing_audio(words)
    generate_missing_example_audio(cns, voice=config.TTS_VOICE_ZH)


def prewarm_ipa() -> None:
    from app.services.phonetic import backfill_missing_ipa

    db = SessionLocal()
    try:
        backfill_missing_ipa(db)
    finally:
        db.close()


def main() -> int:
    threads = [
        threading.Thread(target=prewarm_audio, name="prewarm-audio"),
        threading.Thread(target=prewarm_ipa, name="prewarm-ipa"),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    print("音频与音标预热完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
