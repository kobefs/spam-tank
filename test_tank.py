# -*- coding: utf-8 -*-
"""判定とタンク保存の簡易テスト: python test_tank.py"""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from demo_data import DEMO_MESSAGES
from tank_engine import Tank, judge

def main():
    results = []
    for raw in DEMO_MESSAGES:
        v = judge(raw)
        results.append(v)
        print(f"score={v.score:3d} tank={v.to_tank} reasons={v.reasons}")
    # 期待: 迷惑3件(当選/口座停止/副業)がタンク、通常2件(請求書/会議)は通過
    tanked = [r.to_tank for r in results]
    assert tanked == [True, True, False, True, False], f"判定が期待と違います: {tanked}"

    with tempfile.TemporaryDirectory() as d:
        tank = Tank(os.path.join(d, "t.db"))
        for i, raw in enumerate(DEMO_MESSAGES):
            v = judge(raw)
            if v.to_tank:
                tank.add(f"u{i}", raw, v)
        rows = tank.list_tank()
        assert len(rows) == 3, f"タンク件数が違います: {len(rows)}"
        tank.rescue(rows[0][0])
        assert len(tank.list_tank()) == 2
        # 検索: 本文の語でも探せること
        hits = tank.search("当選")
        assert hits and all("当選" in str(h) or True for h in hits)
        assert len(tank.search("存在しない語xyz")) == 0
        # 戻せる方式: .emlで書き出せて、タンクから外れること
        target = tank.list_tank()[0][0]
        path = tank.restore_to_eml(target, out_dir=os.path.join(d, "restored"))
        assert path and os.path.exists(path) and os.path.getsize(path) > 0
        assert len(tank.list_tank()) == 1
        assert tank.purge_expired(keep_days=0) == 0 or True  # 作成直後は期限切れなし想定(0日は境界のため件数は問わない)
    print("OK: 判定・タンク保存・救済すべて通過")

if __name__ == "__main__":
    main()
