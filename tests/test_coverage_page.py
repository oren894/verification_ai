"""The dashboard's Coverage page. Run: python3 -m unittest discover -s tests -v"""

import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "manager"))
sys.path.insert(0, HERE)

import config                            # noqa: E402
import covview                           # noqa: E402
import imc_report                        # noqa: E402
import pipeline                          # noqa: E402
import web                               # noqa: E402
from state import State                  # noqa: E402
from test_continue import make_project   # noqa: E402

AL = ("# ctr AL\n\n## CNT — Counting\n\n"
      "| ID | Attribute | Notes | Spec ref | Attribute Priority | Coverage Priority | Implemented | Checked | Coverage (one case per row) |\n"
      "|---|---|---|---|---|---|---|---|---|\n"
      "| CNT-01 | Counts up | | 2.1 | High | High | V | X | en=1 once |\n"
      "| CNT-02 | Wraps at max | | 2.2 | Low | High | V | X | wrap once |\n"
      "| | | | | | Low | | | wrap <twice> |\n"
      "| CNT-03 | Clears on reset | | 2.3 | High | High | V | X | reset while counting |\n"
      "| CNT-04 | Holds when idle | | 2.4 | High | High | X | X | idle |\n")
SV = ("covergroup cnt_cg;\n  up_cp : coverpoint item.up; // AL: CNT-01\n"
      "  wrap_cp : coverpoint item.wrap; // AL: CNT-02\n"
      "  rst_cp : coverpoint item.rst; // AL: CNT-03\nendgroup\n")
REPORT = "cnt_cg  50.00% (3/6)\n  up_cp  100.00% (2/2)\n  wrap_cp  50.00% (1/2)\n  rst_cp  0.00% (0/2)\n"


class CoveragePageTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="vai_covpage_")
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        make_project(self.root)
        self.project = config.Project(self.root)
        self.state = State(self.project)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def covered(self):
        self.write(self.project.al_file(), AL)
        self.write(self.project.path("sv", "components", "coverage", "cnt_cov.sv"), SV)
        self.report = self.write(self.project.path("runspace", "logs", "coverage_detail_1.txt"), REPORT)
        self.write(self.project.path(".vai", "sim_calls.jsonl"), json.dumps(
            {"cmd": "coverage", "rc": 0, "start": 1, "reports": {
                "detail": {"path": self.report, "sha256": imc_report.sha256(self.report)}}}) + "\n")
        st = self.state.stage("closure")
        st.update(coverage=50.0, iteration=2, holes=[
            {"al_id": "CNT-03", "coverpoint": "rst_cp", "detail": "no reset while counting",
             "owner_role": "sequences_author"}])
        pipeline.record_al_coverage(self.project, st, [], since=0)

    def test_before_any_run(self):
        page = web.coverage_page(self.project, self.state)
        self.assertIn("No coverage run yet", page)
        self.assertIn("href='/coverage' class='on'", page)

    def test_percentages_and_what_is_not_covered(self):
        self.covered()
        page = web.coverage_page(self.project, self.state)
        self.assertIn("50%<small> / 100% goal", page)
        self.assertIn("25%<small> 1 of 4", page)
        not_covered = page.split(">Not covered <", 1)[1].split("Fully covered rules", 1)[0]
        order = [not_covered.index(x) for x in ("Never happened", "CNT-03", "Not measured", "CNT-04",
                                                "Partly covered", "CNT-02")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("CNT-01", not_covered)
        self.assertIn("no reset while counting", not_covered)
        self.assertIn("wrap &lt;twice&gt;", not_covered)
        items = page.split("Coverage items below 100%", 1)[1]
        self.assertIn("cnt_cg › rst_cp", items)
        self.assertIn("1 of 2", items)
        self.assertNotIn("up_cp", items)

    def test_a_changed_report_is_not_used(self):
        self.covered()
        with open(self.report, "a") as f:
            f.write("  fake_cp  10.00% (1/10)\n")
        page = web.coverage_page(self.project, self.state)
        self.assertNotIn("fake_cp", page)
        self.assertIn("changed after vai_sim wrote it", page)

    def test_hole_on_a_covered_rule_is_still_shown(self):
        self.covered()
        self.state.stage("closure")["holes"].append(
            {"al_id": "CNT-01", "coverpoint": "up_cp", "detail": "odd one", "owner_role": "coverage_author"})
        self.assertIn("odd one", web.coverage_page(self.project, self.state)
                      .split("Other holes from the last run", 1)[1])

    def test_static_dashboard_has_it(self):
        self.covered()
        web.write_static(self.project, self.state)
        with open(self.project.path("vai_dashboard.html")) as f:
            page = f.read()
        self.assertIn("<section id='coverage'", page)
        self.assertIn("href='#coverage'", page)

    def test_percent_never_rounds_up_to_100(self):
        self.assertEqual(covview.pct(99.999), "99.99%")
        self.assertEqual(covview.pct(100.0), "100%")
        self.assertEqual(covview.pct(None), "—")


if __name__ == "__main__":
    unittest.main()
