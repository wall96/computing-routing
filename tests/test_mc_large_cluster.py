"""验证大规模成簇 MC 业务(1→1000~2000 目的 / 1000~2000 源→1 目的)的生成、覆盖聚合与求解。"""
from contextlib import redirect_stdout
import copy
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import yaml
from models import BizType
from network import build_snapshot, attach_terminals, attach_mc_clusters, terminals_of
from simulator import Simulator
from solvers import make_solver
from tasks import TaskGenerator

ROOT = Path(__file__).resolve().parents[1]


def mc_large_cfg():
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    cfg["traffic"]["arrival_rate_per_slot"]["MC"] = 9
    cfg["traffic"]["qos"]["MC"]["k_dst"] = [1000, 2000]
    cfg["traffic"]["qos"]["MC"]["mc_directions"] = ["one_to_many", "many_to_one"]
    return cfg


class LargeScaleMCTest(unittest.TestCase):
    def test_generation_directions_and_counts(self):
        cfg = mc_large_cfg()
        gen = TaskGenerator(cfg["traffic"], [], 30, seed=42, end_time_sec=3600)
        tasks = [tk for i in range(120) for tk in gen.gen_for_slot(i * 30, i)]
        mc = [tk for tk in tasks if tk.biz == BizType.MC]
        self.assertGreater(len(mc), 1000)
        dirs = {tk.mc_direction for tk in mc}
        self.assertEqual(dirs, {"one_to_many", "many_to_one"})
        for tk in mc:
            self.assertTrue(1000 <= tk.mc_terminal_count <= 2000)
            self.assertEqual(tk.mc_cluster_ecef.shape, (tk.mc_terminal_count, 3))

    def test_cluster_aggregation_and_solvers(self):
        cfg = mc_large_cfg()
        sim = Simulator(cfg, scenario=1)
        snap = build_snapshot(0, sim.all_nodes, cfg, 1)
        tasks = [tk for i in range(5) for tk in sim.gen.gen_for_slot(i * 30, i)]
        attach_terminals(snap, terminals_of(tasks), cfg)
        attach_mc_clusters(snap, tasks, cfg)
        mc_one = next(tk for tk in tasks if tk.mc_direction == "one_to_many")
        mc_many = next(tk for tk in tasks if tk.mc_direction == "many_to_one")
        # 1→N: 逻辑目的群组终端数之和 = N,覆盖卫星数为 1~6 颗
        self.assertEqual(sum(mc_one.mc_group_weights.values()), mc_one.mc_terminal_count)
        self.assertTrue(1 <= len(mc_one.dst_set) <= 8)
        # N→1: 逻辑源挂接的覆盖卫星承载终端数之和 = N
        self.assertEqual(sum(mc_many.mc_group_weights.values()), mc_many.mc_terminal_count)
        self.assertTrue(1 <= len(snap.coverage[mc_many.src]) <= 8)
        for name in ("S0", "S6", "S7"):
            sol = make_solver(name, cfg)
            for st in ("latency", "energy", "balance"):
                if name == "S0" and st != "latency":
                    continue
                for tk in (mc_one, mc_many):
                    a = sol.solve(snap, tk, st)
                    self.assertIsNotNone(a, (name, st, tk.mc_direction))
                    self.assertLessEqual(a.max_delay_ms, tk.delay_budget_ms + 1e-6)
                    # 验证成簇 1→N 末跳能耗 / N→1 首跳能耗均按 N 终端放大
                    self.assertGreater(a.energy_tx_J, 0.5)

    def test_short_simulation_full_constellation(self):
        cfg = mc_large_cfg()
        cfg["simulation"].update(t_end_sec=90, solver="S6", strategy="latency")
        sim = Simulator(cfg, scenario=1)
        with redirect_stdout(io.StringIO()):
            m = sim.run()
        mc = [t for t in m.attempts if t.biz == BizType.MC]
        self.assertTrue(mc)
        self.assertEqual(len(m.rejects), 0)
        self.assertEqual(len(m.dropped_ids), 0)


if __name__ == "__main__":
    unittest.main()
