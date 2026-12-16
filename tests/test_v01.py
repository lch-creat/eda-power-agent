#!/usr/bin/env python3
"""V0.1 仓库内部回归测试（只用标准库 unittest，不依赖 pytest）。

运行（在仓库根目录）：
    python -m unittest discover -s tests -v
或直接：
    python tests/test_v01.py

覆盖：
    A 输入校验 / 退出码 / 0 A 无负载 / 四态汇总
    B connectivity 六类反例（06 号报告的两枚隔离 GND 通孔焊盘）
    D 历史案例口径（153 / 154 段，7 条路径 5 条 MARGINAL）
另由 test_widen.js 在 Node 内存模拟中覆盖 C（自动加宽预检与零写入）。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERIFY = os.path.join(ROOT, "verify")
PY = sys.executable
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
sys.path.insert(0, VERIFY)

GEO = "cases/case1-555-lipo/geo.json"
GEO_LIVE = "cases/case1-555-lipo/geo-live.json"
CHAIN = "cases/case1-555-lipo/chain.json"


def run(args, cwd=ROOT):
    return subprocess.run(args, cwd=cwd, env=ENV, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=120)


def proc(script, *args):
    p = run([PY, os.path.join("verify", script), *args])
    return p.returncode, p.stdout, p.stderr


def both(p):
    return p.stdout + "\n" + p.stderr


class TmpGeo:
    """临时目录里写 geo.json（不碰仓库快照）。"""

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="volt_v01_")
        return self

    def __exit__(self, *exc):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, obj):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False)
        return path


def two_pad_geo(extra=None, complete=True, pours=None):
    """06 号报告的两枚孤立 GND 通孔焊盘：层 12、间距 100 mil、无走线。"""
    geo = {
        "board": {"w": 200, "h": 100},
        "nLayers": 2,
        "comps": [],
        "pads": [
            {"d": "J1", "n": "1", "x": 30, "y": 50, "net": "GND", "layer": 12,
             "shape": ["RECT", 10, 10, 0]},
            {"d": "J1", "n": "2", "x": 120, "y": 50, "net": "GND", "layer": 12,
             "shape": ["RECT", 10, 10, 0]},
        ],
        "tracks": [],
        "vias": [],
    }
    if pours is not None:
        geo["pours"] = pours
    if complete is not None:
        geo["pourData"] = {"complete": complete}
    if extra:
        geo.update(extra)
    return geo


class TestAInputValidation(unittest.TestCase):
    """A：四个入口对同一批坏参数必须给字段 + 原因、退出 2、无 Traceback、不报 PASS。"""

    BAD = [
        # (参数, 期望错误编号, 报错里应出现的内容)
        (["--current", "TYPO=1"], "V03", "TYPO"),
        (["--current", "VBUS=0.1", "--current", "TYPO=1"], "V03", "TYPO"),
        (["--current", "VBUS="], "V02", "必须是数值"),
        (["--current", "=1"], "V02", "网络名为空"),
        (["--current", "VBUS=nan"], "V04", "有限数"),
        (["--current", "VBUS=inf"], "V04", "有限数"),
        (["--current", "VBUS=-1"], "V05", "为负"),
        (["--current", "VBUS=1", "--oz", "0"], "V07", "--oz"),
        (["--current", "VBUS=1", "--oz", "-1"], "V07", "--oz"),
        (["--current", "VBUS=1", "--dt", "0"], "V06", "--dt"),
        (["--current", "VBUS=1", "--dt", "-1"], "V06", "--dt"),
        (["--current"], "V10", "--current"),
        (["--current", "VBUS=1", "--bogus", "x"], "V10", "--bogus"),
    ]

    def check_bad(self, rc, out, err, code, needle, label):
        msg = out + "\n" + err
        self.assertEqual(rc, 2, f"{label}: rc={rc}\n{msg}")
        self.assertNotIn("Traceback", msg, f"{label}: 出现 Traceback\n{msg}")
        self.assertIn(code, msg, f"{label}: 缺错误编号 {code}\n{msg}")
        self.assertIn(needle, msg, f"{label}: 缺内容 {needle!r}\n{msg}")
        self.assertIn("ERROR", msg, f"{label}: 未按 ERROR 格式输出\n{msg}")
        if rc == 2:
            self.assertNotIn("PASS:", out, f"{label}: 退出 2 时不应出现 PASS\n{msg}")

    def test_ampacity(self):
        for extra, code, needle in self.BAD:
            rc, out, err = proc("ampacity.py", GEO_LIVE, *extra)
            self.check_bad(rc, out, err, code, needle, "ampacity " + " ".join(extra))

    def test_entity(self):
        for extra, code, needle in self.BAD:
            rc, out, err = proc("entity.py", GEO_LIVE, *extra)
            self.check_bad(rc, out, err, code, needle, "entity " + " ".join(extra))

    def test_report(self):
        for extra, code, needle in self.BAD:
            rc, out, err = proc("report.py", GEO_LIVE, *extra)
            self.check_bad(rc, out, err, code, needle, "report " + " ".join(extra))

    def test_chain(self):
        # chain 的电流写在 --stage 里，其余参数同名
        bad = [
            (["--stage", "TYPO:U5.6>J1.A1B12:1"], "V03", "TYPO"),
            (["--stage", "GND:U5.6>J1.A1B12:1", "--stage", "TYPO:U5.6>J1.A1B12:1"], "V03", "TYPO"),
            (["--stage", "GND:U5.6>J1.A1B12:"], "V02", "空值"),
            (["--stage", "GND:U5.6>J1.A1B12:nan"], "V04", "有限数"),
            (["--stage", "GND:U5.6>J1.A1B12:inf"], "V04", "有限数"),
            (["--stage", "GND:U5.6>J1.A1B12:-1"], "V05", "为负"),
            (["--stage", "GND:U5.6>J1.A1B12:1", "--oz", "0"], "V07", "--oz"),
            (["--stage", "GND:U5.6>J1.A1B12:1", "--dt", "-1"], "V06", "--dt"),
            (["--stage", "GND:bad-format"], "V02", "格式"),
            (["--stage"], "V10", "--stage"),
            (["--stage", "GND:U5.6>J1.A1B12:1", "--bogus", "x"], "V10", "--bogus"),
        ]
        for extra, code, needle in bad:
            rc, out, err = proc("chain.py", GEO, *extra)
            self.check_bad(rc, out, err, code, needle, "chain " + " ".join(extra))

    def test_mixed_valid_and_unknown_lists_all(self):
        rc, out, err = proc("ampacity.py", GEO_LIVE, "--current", "VBUS=0.1",
                            "--current", "TYPO=1", "--current", "NOPE=2")
        msg = out + "\n" + err
        self.assertEqual(rc, 2, msg)
        self.assertIn("TYPO", msg)
        self.assertIn("NOPE", msg)
        self.assertNotIn("PASS:", out)

    def test_missing_geo_file(self):
        for script in ("ampacity.py", "entity.py", "report.py"):
            args = [os.path.join("no-such-dir", "geo.json"), "--current", "VBUS=1"]
            rc, out, err = proc(script, *args)
            msg = out + "\n" + err
            self.assertEqual(rc, 2, f"{script}\n{msg}")
            self.assertIn("V01", msg)

    def test_zero_current_is_no_load(self):
        # ampacity
        rc, out, err = proc("ampacity.py", GEO_LIVE, "--current", "VBUS=0")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("无负载", out)
        self.assertIn("未判载流", out)
        self.assertNotIn("PASS: all checked", out)
        # entity
        rc, out, err = proc("entity.py", GEO_LIVE, "--current", "VBUS=0")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("无负载网络", out)
        self.assertIn("VBUS", out)
        self.assertNotIn("PASS:", out)
        # report 透传 ampacity 输出，保留无负载说明
        rc, out, err = proc("report.py", GEO_LIVE, "--current", "VBUS=0")
        self.assertIn("无负载", out)


class TestAExitCodesAndStates(unittest.TestCase):
    def test_chain_7paths_5marginal_exit1(self):
        rc, out, err = proc("chain.py", GEO, "--chain", CHAIN)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("MARGINAL 5 / FAIL 0", out)
        self.assertIn("OVER: 5/7", out)
        self.assertIn("给定路径试载", out)
        self.assertIn("不代表真实 GND 分流", out)
        self.assertNotIn("PASS: 所有链路", out)
        self.assertNotIn("Traceback", out + err)

    def test_chain_reverse_lookup_not_qualified(self):
        rc, out, err = proc("chain.py", GEO, "--stage", "GND:U5.6>J1.A1B12")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("上限反查", out)
        self.assertIn("反查成功不代表合格", out)
        self.assertNotIn("PASS:", out)

    def test_chain_undetermined_pin(self):
        rc, out, err = proc("chain.py", GEO, "--stage", "GND:ZZ9.1>ZZ9.2:1")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertNotIn("PASS:", out)

    def test_entity_marginal_is_over(self):
        rc, out, err = proc("entity.py", GEO_LIVE)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("MARGINAL: 4 个网络", out)
        self.assertIn("MARGINAL 也计为超目标", out)
        self.assertIn("OVER:", out)
        self.assertNotIn("PASS:", out)

    def test_report_verdict_mapping(self):
        import report
        self.assertEqual(report.verdict(0, "ok", ""), "PASS")
        self.assertEqual(report.verdict(1, "FAIL: x", ""), "FAIL")
        self.assertEqual(report.verdict(1, "", "Traceback..."), "ERROR")
        self.assertEqual(report.verdict(2, "UNDETERMINED: x", ""), "UNDETERMINED")
        self.assertEqual(report.verdict(2, "ERROR [V03] x", ""), "ERROR")

    def test_report_case1_all_states_known(self):
        rc, out, err = proc("report.py", GEO_LIVE, "--json")
        self.assertEqual(rc, 1, out[:300] + err[:300])
        data = json.loads(out)
        self.assertEqual(data["statuses"], ["PASS", "FAIL", "UNDETERMINED", "ERROR"])
        self.assertEqual(data["summary"],
                         {"connectivity": "PASS", "ampacity": "FAIL", "bounds": "FAIL"})
        self.assertTrue(all(r["exit"] in (0, 1, 2) for r in data["results"]))

    def test_report_mixed_keeps_fail_and_exit2(self):
        # case2：铺铜完整性未知 -> connectivity UNDETERMINED；ampacity / bounds 仍为已知 FAIL
        rc, out, err = proc("report.py", "cases/case2-newpower/geo.json", "--json")
        self.assertEqual(rc, 2, out[:300] + err[:300])
        data = json.loads(out)
        s = data["summary"]
        self.assertEqual(s["connectivity"], "UNDETERMINED")
        self.assertEqual(s["ampacity"], "FAIL")
        conn = [r for r in data["results"] if r["check"] == "connectivity"][0]
        self.assertIn("pourData.complete", conn["stdout"])


class TestBConnectivity(unittest.TestCase):
    def test_1_unknown_pour_is_undetermined(self):
        # 完全没有 pours 字段 / 没有 pourData
        with TmpGeo() as t:
            geo = two_pad_geo(complete=None, pours=None)
            geo.pop("pourData", None)
            geo.pop("pours", None)
            p = t.write("geo.json", geo)
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertIn("pourData.complete", out)
        self.assertIn("GND", out)
        self.assertNotIn("PASS:", out)

    def test_1b_empty_pours_is_not_proof_of_complete(self):
        # 空数组本身不能证明采集完整
        with TmpGeo() as t:
            geo = two_pad_geo(complete=None, pours=[])
            geo.pop("pourData", None)
            p = t.write("geo.json", geo)
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertNotIn("PASS:", out)

    def test_1c_incomplete_flag_is_undetermined(self):
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=False, pours=[]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)

    def test_2_complete_no_copper_is_disconnected(self):
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=True, pours=[]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("FAIL", out)
        self.assertIn("GND", out)
        self.assertNotIn("UNDETERMINED", out)
        self.assertNotIn("PASS:", out)

    def test_3_border_only_cannot_prove(self):
        border = {"net": "GND", "layer": 2, "kind": "border",
                  "pts": [[0, 0], [200, 0], [200, 100], [0, 100]]}
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=True, pours=[border]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertIn("仅有铺铜边框", out)
        self.assertNotIn("PASS:", out)

    def test_3b_default_kind_treated_as_border(self):
        border = {"net": "GND", "layer": 2,
                  "pts": [[0, 0], [200, 0], [200, 100], [0, 100]]}
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=True, pours=[border]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("仅有铺铜边框", out)

    def test_4_abnormal_fill_not_used(self):
        fill = {"net": "GND", "layer": 2, "kind": "fill", "geometry": "abnormal",
                "pts": [[0, 0], [200, 0], [200, 100], [0, 100]]}
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=True, pours=[fill]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertIn("几何异常", out)
        self.assertNotIn("PASS:", out)

    def test_4b_fill_outside_board_or_too_few_vertices(self):
        for bad, why in [
            ({"net": "GND", "layer": 2, "kind": "fill",
              "pts": [[-50, 0], [200, 0], [200, 100], [-50, 100]]}, "越出板框"),
            ({"net": "GND", "layer": 2, "kind": "fill", "pts": [[0, 0], [10, 10]]}, "顶点不足"),
        ]:
            with TmpGeo() as t:
                p = t.write("geo.json", two_pad_geo(complete=True, pours=[bad]))
                rc, out, err = proc("connectivity.py", p)
            self.assertEqual(rc, 2, out + err)
            self.assertIn(why, out)

    def test_4c_valid_fill_connects(self):
        fill = {"net": "GND", "layer": 2, "kind": "fill",
                "pts": [[0, 0], [200, 0], [200, 100], [0, 100]]}
        with TmpGeo() as t:
            p = t.write("geo.json", two_pad_geo(complete=True, pours=[fill]))
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("PASS:", out)
        self.assertIn("CONNECTED: 1 个网络", out)

    def test_5_explicit_same_net_same_layer_track_connects(self):
        geo = two_pad_geo(complete=True, pours=[])
        geo["tracks"] = [{"net": "GND", "layer": 1, "x1": 30, "y1": 50,
                          "x2": 120, "y2": 50, "w": 6}]
        with TmpGeo() as t:
            p = t.write("geo.json", geo)
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("PASS:", out)
        self.assertIn("CONNECTED: 1 个网络", out)
        self.assertNotIn("SUSPECT_SHORT", out)

    def test_6_foreign_copper_bridge_is_suspect_short(self):
        # 两段同网 GND 铜只借异网 SIG 铜相接：不能算 GND 连通，异网接触标疑似短路
        geo = two_pad_geo(complete=True, pours=[])
        geo["tracks"] = [
            {"net": "GND", "layer": 1, "x1": 30, "y1": 50, "x2": 70, "y2": 50, "w": 6},
            {"net": "SIG", "layer": 1, "x1": 70, "y1": 50, "x2": 100, "y2": 50, "w": 6},
            {"net": "GND", "layer": 1, "x1": 100, "y1": 50, "x2": 120, "y2": 50, "w": 6},
        ]
        with TmpGeo() as t:
            p = t.write("geo.json", geo)
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("SUSPECT_SHORT: GND <-> SIG", out)
        self.assertIn("FAIL", out)
        self.assertNotIn("CONNECTED: 1 个网络", out)
        self.assertNotIn("PASS:", out)

    def test_7_ellipse_pad_bbox_corner_not_false_short(self):
        # 椭圆焊盘不能按外接矩形判接触（case1 DIS1/VCC_555 误报的根因）
        geo = {
            "board": {"w": 200, "h": 120}, "nLayers": 2, "comps": [],
            "pourData": {"complete": True}, "pours": [], "vias": [],
            "pads": [
                {"d": "U1", "n": "1", "x": 50, "y": 50, "net": "GND", "layer": 12,
                 "shape": ["ELLIPSE", 20, 20, 0]},
                {"d": "U1", "n": "2", "x": 150, "y": 50, "net": "GND", "layer": 1,
                 "shape": ["RECT", 10, 10, 0]},
            ],
            "tracks": [
                {"net": "GND", "layer": 1, "x1": 50, "y1": 50, "x2": 150, "y2": 50, "w": 4},
                # 距圆心 12.02 mil，大于 半径10 + 半宽1；但在外接矩形 (40..60) 的角内
                {"net": "SIG", "layer": 1, "x1": 60, "y1": 57, "x2": 57, "y2": 60, "w": 2},
            ],
        }
        with TmpGeo() as t:
            p = t.write("geo.json", geo)
            rc, out, err = proc("connectivity.py", p)
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("SUSPECT_SHORT", out)
        self.assertIn("PASS:", out)


class TestDHistoricalCaliber(unittest.TestCase):
    def test_case1_screening_153_and_154(self):
        for geo, expect in ((GEO, 153), (GEO_LIVE, 154)):
            rc, out, err = proc("ampacity.py", geo, "--current", "VBUS=1",
                                "--current", "VBAT=1", "--current", "B_NEG=1",
                                "--current", "GND=1")
            self.assertEqual(rc, 1, out + err)
            self.assertIn(f"FAIL: {expect} segment(s) narrower than required", out)
            self.assertNotIn("Traceback", err)
            # 口径标注：逐段试载，不是真实过载数
        # 两份快照的差异在 GND 段数（79 vs 80），不是改动

    def test_case1_connectivity_no_regression(self):
        for geo in (GEO, GEO_LIVE):
            rc, out, err = proc("connectivity.py", geo)
            self.assertEqual(rc, 0, out + err)
            self.assertIn("CONNECTED: 25 个网络", out)
            self.assertNotIn("SUSPECT_SHORT", out)

    def test_case2_connectivity_is_undetermined_not_pass(self):
        rc, out, err = proc("connectivity.py", "cases/case2-newpower/geo.json")
        self.assertEqual(rc, 2, out[:500])
        self.assertIn("UNDETERMINED", out)
        self.assertNotIn("PASS:", out)

    def test_chain_output_has_no_revoked_95mv_claim(self):
        rc, out, err = proc("chain.py", GEO, "--chain", CHAIN)
        self.assertEqual(rc, 1)
        self.assertIn("给定路径试载", out)
        self.assertNotIn("真实路径", out)
        self.assertNotIn("95 mV/路", out)
        self.assertNotIn("7.7", out)
        # 单条路径自己的估算压降（81 mV / 95 mV）是给定 1 A 试载结果，允许保留
        self.assertIn("压降 95 mV", out)


class TestV011Connectivity(unittest.TestCase):
    """11 号单 B 组：真实间隙 / 铺铜完整性时序 / 同层交叉 / 真实形状。"""

    def _run(self, geo):
        with TmpGeo() as t:
            p = t.write("geo.json", geo)
            return proc("connectivity.py", p)

    def _base(self):
        return {
            "board": {"w": 200, "h": 150}, "nLayers": 2, "comps": [],
            "pads": [
                {"d": "J1", "n": "1", "x": 10, "y": 20, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]},
                {"d": "J1", "n": "2", "x": 110, "y": 20, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]},
            ],
            "tracks": [], "vias": [], "pours": [],
            "pourData": {"complete": True},
        }

    def test_fill_requires_complete_true(self):
        for flag, expect_rc in ((True, 0), (False, 2), (None, 2)):
            with self.subTest(complete=flag):
                g = self._base()
                g["pours"] = [{"net": "A", "layer": 1, "kind": "fill",
                               "pts": [[5, 5], [120, 5], [120, 40], [5, 40]]}]
                if flag is None:
                    del g["pourData"]
                else:
                    g["pourData"]["complete"] = flag
                rc, out, err = self._run(g)
                self.assertEqual(rc, expect_rc, out + err)
                if expect_rc:
                    self.assertIn("UNDETERMINED", out)
                    self.assertNotIn("PASS:", out)
                else:
                    self.assertIn("PASS:", out)

    def test_explicit_copper_not_denied_by_missing_pour_metadata(self):
        g = self._base()
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 110, "y2": 20, "w": 2}]
        del g["pourData"]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("CONNECTED: 1 个网络", out)

    def test_real_gap_04_not_connected(self):
        g = self._base()
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 50, "y2": 20, "w": 2},
                       {"net": "A", "layer": 1, "x1": 52.4, "y1": 20, "x2": 110, "y2": 20, "w": 2}]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("FAIL", out)

    def test_precision_boundary_gap_is_undetermined(self):
        # 间隙 0.0005 mil：落在 EPS 与 PRECISION 之间，不能判开也不能判接
        g = self._base()
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 50, "y2": 20, "w": 2},
                       {"net": "A", "layer": 1, "x1": 52.0005, "y1": 20, "x2": 110, "y2": 20, "w": 2}]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("UNDETERMINED", out)
        self.assertIn("精度", out)

    def test_same_layer_x_crossing_connects(self):
        g = self._base()
        g["pads"][1] = {"d": "J1", "n": "2", "x": 60, "y": 70, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]}
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 110, "y2": 20, "w": 2},
                       {"net": "A", "layer": 1, "x1": 60, "y1": 5, "x2": 60, "y2": 70, "w": 2}]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("PASS:", out)

    def test_different_layer_crossing_without_via_is_open(self):
        g = self._base()
        g["pads"][1] = {"d": "J1", "n": "2", "x": 60, "y": 70, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]}
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 110, "y2": 20, "w": 2},
                       {"net": "A", "layer": 2, "x1": 60, "y1": 5, "x2": 60, "y2": 70, "w": 2}]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 1, out + err)
        self.assertIn("FAIL", out)

    def test_circle_corner_outside_radius_not_joined(self):
        g = self._base()
        g["pads"][0] = {"d": "J1", "n": "1", "x": 10, "y": 20, "net": "A", "layer": 1, "shape": ["ELLIPSE", 20, 20]}
        g["pads"][1] = {"d": "J1", "n": "2", "x": 110, "y": 29, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]}
        g["tracks"] = [{"net": "A", "layer": 1, "x1": 19, "y1": 29, "x2": 110, "y2": 29, "w": 2}]
        rc, out, err = self._run(g)
        self.assertEqual(rc, 1, out + err)

    def test_unsupported_or_rotated_pad_shape_is_undetermined(self):
        for shape in (["POLYGON", 10, 10, 0], ["RECT", 10, 10, 45], ["RECT", 10]):
            with self.subTest(shape=shape):
                g = self._base()
                g["pads"][0] = dict(g["pads"][0], shape=shape)
                g["tracks"] = [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 110, "y2": 20, "w": 2}]
                rc, out, err = self._run(g)
                self.assertEqual(rc, 2, out + err)
                self.assertIn("UNDETERMINED", out)
                self.assertNotIn("PASS:", out)
                self.assertIn("无法精确判定", out)


class TestV011MixedResult(unittest.TestCase):
    """11 号单 C 组：ampacity 混合判定保留已知超限；report 的 JSON 与文本同步保留。"""

    def _geo(self):
        return {
            "board": {"w": 150, "h": 150}, "nLayers": 2, "comps": [],
            "pads": [
                {"d": "J1", "n": "1", "x": 10, "y": 20, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]},
                {"d": "J1", "n": "2", "x": 110, "y": 20, "net": "A", "layer": 1, "shape": ["RECT", 4, 4]},
                {"d": "J2", "n": "1", "x": 100, "y": 90, "net": "B", "layer": 1, "shape": ["RECT", 4, 4]},
            ],
            "tracks": [{"net": "A", "layer": 1, "x1": 10, "y1": 20, "x2": 110, "y2": 20, "w": 2}],
            "vias": [], "pours": [], "pourData": {"complete": True},
        }

    def test_ampacity_mixed_keeps_over_limit_and_undetermined(self):
        with TmpGeo() as t:
            p = t.write("geo.json", self._geo())
            rc, out, err = proc("ampacity.py", p, "--current", "A=1", "--current", "B=1")
        msg = out + err
        self.assertEqual(rc, 2, msg)
        self.assertIn("FAIL:", out)
        self.assertIn("A w=2mil", out)
        self.assertIn("UNDETERMINED [U02]", out)
        self.assertIn("未定", out)
        self.assertNotIn("PASS:", out)

    def test_report_mixed_json_and_text_preserve_known_fail(self):
        with TmpGeo() as t:
            p = t.write("geo.json", self._geo())
            rc, out, err = proc("report.py", p, "--current", "A=1", "--current", "B=1", "--json")
            self.assertEqual(rc, 2, out + err)
            data = json.loads(out)
            amp = [r for r in data["results"] if r["check"] == "ampacity"][0]
            self.assertEqual(amp["exit"], 2)
            self.assertEqual(amp["verdict"], "UNDETERMINED")
            self.assertTrue(amp["known_fail"])
            self.assertIn("FAIL:", amp["stdout"])
            self.assertIn("UNDETERMINED", amp["stdout"])
            self.assertIn("ampacity", data["known_failures"])
            rc2, out2, err2 = proc("report.py", p, "--current", "A=1", "--current", "B=1")
            self.assertEqual(rc2, 2, out2 + err2)
            self.assertIn("FAIL: 1 segment", out2)
            self.assertIn("混合结果", out2)


class TestV011ChainValidation(unittest.TestCase):
    """11 号单 D 组：损坏 JSON / 同起终点 / 0 A 无负载。"""

    def test_malformed_geo_json_exit2_without_traceback(self):
        with TmpGeo() as t:
            p = os.path.join(t.dir, "geo.json")
            with open(p, "w", encoding="utf-8") as f:
                f.write("{")
            rc, out, err = proc("chain.py", p, "--stage", "A:J1.1>J2.1:1")
        msg = out + err
        self.assertEqual(rc, 2, msg)
        self.assertNotIn("Traceback", msg)
        self.assertIn("ERROR [V01]", msg)
        self.assertIn("geo", msg)

    def test_same_start_and_end_exit2_without_traceback(self):
        rc, out, err = proc("chain.py", GEO, "--stage", "VBUS:J1.A4B9>J1.A4B9")
        msg = out + err
        self.assertEqual(rc, 2, msg)
        self.assertNotIn("Traceback", msg)
        self.assertIn("起点与终点相同", out)
        self.assertIn("UNDETERMINED", out)
        self.assertNotIn("PASS:", out)

    def test_zero_current_is_no_load_not_pass(self):
        rc, out, err = proc("chain.py", GEO, "--stage", "VBUS:J1.A4B9>U3.4:0")
        msg = out + err
        self.assertEqual(rc, 0, msg)
        self.assertNotIn("Traceback", msg)
        self.assertIn("无负载", out)
        self.assertIn("NO_LOAD", out)
        self.assertIn("未进行带载核算", out)
        self.assertNotIn("PASS:", out)
        self.assertNotIn("全程满足要求", out)

    def test_zero_current_mixed_with_positive_keeps_note(self):
        rc, out, err = proc("chain.py", GEO, "--stage", "VBUS:J1.A4B9>U3.4:0",
                            "--stage", "VBUS:J1.A4B9>U3.4:1")
        msg = out + err
        self.assertEqual(rc, 1, msg)
        self.assertIn("无负载", out)
        self.assertIn("未进行带载核算", out)
        self.assertIn("OVER:", out)


class TestWidenNode(unittest.TestCase):
    def test_node_memory_mock(self):
        if not shutil.which("node"):
            self.skipTest("未安装 Node.js")
        p = run(["node", os.path.join("tests", "test_widen.js")])
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("失败 0", p.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
