# -*- coding: utf-8 -*-
"""只读审计词库重复情况，不写任何数据。

    python scripts/audit_word_duplicates.py

输出三类候选：
1. 强键重复：规范化后完全相同的词（会自动合并）；
2. 弱键变体：去掉空格/连字符才相同（只提示，不合并）；
3. 词形同源：经本地词典反查指向同一 headword（只提示，不合并）。
"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    from app import dict_db
    from app.database import SessionLocal
    from app.models import Word
    from app.services import dict_local
    from app.services.word_merge import loose_key, norm_key

    db = SessionLocal()
    try:
        words = (
            db.query(Word.id, Word.word, Word.list_no, Word.seq)
            .filter(Word.deleted_at == "")
            .order_by(Word.list_no, Word.id)
            .all()
        )
    finally:
        db.close()

    print(f"词库共 {len(words)} 条（未删除）")

    strong = defaultdict(list)
    loose = defaultdict(set)
    for word_id, word, list_no, seq in words:
        key = norm_key(word)
        if not key:
            continue
        strong[key].append((word_id, word, list_no, seq))
        loose[loose_key(word)].add(key)

    print("\n[1] 强键重复（会自动合并）")
    strong_groups = {k: v for k, v in strong.items() if len(v) > 1}
    if not strong_groups:
        print("    无")
    for key, items in strong_groups.items():
        print(f"    {key}: " + ", ".join(f"#{wid} {w}(List {ln}.{sq})" for wid, w, ln, sq in items))

    print("\n[2] 弱键变体（空格/连字符写法差异，只提示）")
    loose_groups = {k: v for k, v in loose.items() if len(v) > 1}
    if not loose_groups:
        print("    无")
    for key, keys in loose_groups.items():
        forms = [strong[k][0][1] for k in sorted(keys)]
        print(f"    {key}: " + " / ".join(forms))

    print("\n[3] 词形同源（经本地词典反查，只提示）")
    if not dict_db.available():
        print("    跳过：本地词典不可用")
    else:
        lemmas = defaultdict(set)
        try:
            with dict_db.connection() as conn:
                for _wid, word, _list_no, _seq in words:
                    entry = dict_local.lookup(word, conn=conn)
                    if entry and entry.get("matched_form"):
                        lemmas[entry["word"]].add(word)
        except Exception as exc:  # noqa: BLE001 - 审计脚本不应中断
            print(f"    跳过：词典查询失败（{type(exc).__name__}: {exc}）")
        else:
            groups = {k: v for k, v in lemmas.items() if len(v) > 1}
            if not groups:
                print("    无")
            for lemma, forms in sorted(groups.items()):
                print(f"    {lemma}: " + " / ".join(sorted(forms)))

    print("\n审计完成（只读，未修改任何数据）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
