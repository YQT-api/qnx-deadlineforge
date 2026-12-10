import math
import unittest

from deadlineforge import Thread, analyze, assign_priorities, check_partitions, response_time
from deadlineforge.codegen import generate_c, generate_mkifs


def brake():
    return [
        Thread("brake_loop", 1000, 180, blocking_us=40, jitter_us=20, core=0, partition="safety"),
        Thread("can_rx", 2000, 300, blocking_us=30, core=0, partition="safety"),
        Thread("wheel_speed", 5000, 600, core=0, partition="safety"),
        Thread("diagnostics", 50000, 8000, core=1, partition="comfort"),
        Thread("telemetry_log", 100000, 15000, core=1, partition="comfort"),
    ]


class TestRTA(unittest.TestCase):
    def test_single_thread_response_is_wcet_plus_blocking(self):
        t = Thread("a", 1000, 200, blocking_us=50)
        self.assertEqual(response_time(t, []), 250)

    def test_interference_fixed_point(self):
        hi = Thread("hi", 1000, 200)
        lo = Thread("lo", 5000, 1000)
        # R = 1000 + ceil(R/1000)*200 -> 1400
        self.assertEqual(response_time(lo, [hi]), 1400)

    def test_jitter_adds_interference(self):
        hi = Thread("hi", 1000, 200, jitter_us=900)
        lo = Thread("lo", 5000, 900)
        self.assertGreater(response_time(lo, [hi]), response_time(lo, [Thread("hi", 1000, 200)]))

    def test_diverging_set_returns_inf(self):
        hi = Thread("hi", 1000, 900)
        lo = Thread("lo", 1000, 900)
        self.assertTrue(math.isinf(response_time(lo, [hi])))

    def test_wcet_over_deadline_rejected(self):
        with self.assertRaises(ValueError):
            Thread("x", 1000, 2000, deadline_us=1000)


class TestOPA(unittest.TestCase):
    def test_brake_set_schedulable_beyond_liu_layland(self):
        threads = assign_priorities(brake())
        result = analyze(threads)
        self.assertTrue(result["schedulable"])
        self.assertFalse(result["passes_liu_layland"])  # 76% > 74.3% bound
        prio = {t.name: t.priority for t in threads}
        self.assertEqual(max(prio, key=prio.get), "brake_loop")

    def test_overloaded_set_refused(self):
        with self.assertRaises(ValueError):
            assign_priorities([Thread("a", 1000, 700), Thread("b", 1000, 700)])

    def test_deadline_shorter_than_period_needs_opa_not_rm(self):
        # Rate-monotonic would rank by period; OPA must still find a
        # feasible ladder when a long-period thread has a tight deadline.
        threads = [
            Thread("tight", 10000, 1000, deadline_us=2000),
            Thread("frequent", 3000, 900),
            Thread("slow", 20000, 4000),
        ]
        assign_priorities(threads)
        self.assertTrue(analyze(threads)["schedulable"])

    def test_priorities_stay_in_unprivileged_qnx_range(self):
        threads = assign_priorities(brake())
        self.assertTrue(all(1 <= t.priority <= 63 for t in threads))

    def test_core_pinning_removes_interference(self):
        a = Thread("a", 1000, 800, core=0, priority=20)
        b = Thread("b", 1000, 800, core=1, priority=10)
        result = analyze([a, b])
        self.assertTrue(result["schedulable"])


class TestQNXRules(unittest.TestCase):
    def test_reserved_priority_warns(self):
        t = Thread("x", 10000, 100, priority=255)
        warnings = analyze([t])["threads"][0]["warnings"]
        self.assertTrue(any("reserved" in w for w in warnings))

    def test_above_63_needs_ability(self):
        t = Thread("x", 10000, 100, priority=100)
        warnings = analyze([t])["threads"][0]["warnings"]
        self.assertTrue(any("PROCMGR_AID_PRIORITY" in w for w in warnings))

    def test_aps_over_budget_flagged(self):
        threads = brake()
        part = check_partitions(threads, {"safety": {"budget_pct": 30},
                                          "comfort": {"budget_pct": 40}})
        self.assertFalse(part["ok"])
        self.assertFalse(part["partitions"]["safety"]["fits"])

    def test_aps_fits(self):
        part = check_partitions(brake(), {"safety": {"budget_pct": 60},
                                          "comfort": {"budget_pct": 40}})
        self.assertTrue(part["ok"])


class TestCodegen(unittest.TestCase):
    def test_c_uses_explicit_sched_and_pi_mutex(self):
        threads = assign_priorities(brake())
        c = generate_c(threads, "brake_ecu")
        self.assertIn("PTHREAD_EXPLICIT_SCHED", c)
        self.assertIn("PTHREAD_PRIO_INHERIT", c)
        self.assertIn("ChannelCreate(0)", c)
        self.assertNotIn("ChannelCreate(_NTO_CHF_FIXED_PRIORITY)", c)
        self.assertIn('"brake_loop", 1000, 1000, 30', c)

    def test_mkifs_uses_instrumented_kernel_and_on_priority(self):
        threads = assign_priorities(brake())
        mk = generate_mkifs(threads, "brake_ecu")
        self.assertIn("procnto-smp-instr", mk)
        self.assertIn("on -p 30 /proc/boot/brake_ecu", mk)
        self.assertIn("waitfor /dev/slog", mk)


if __name__ == "__main__":
    unittest.main()
