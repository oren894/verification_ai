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
        self.assertIn("<div class='big'>50%", page)
        self.assertIn("<div class='big s'>1<small>of 4", page)
        left = page.split("id='missing'", 1)[1].split("Fully covered rules", 1)[0]
        order = [left.index(x) for x in ("Never happened", "CNT-03", "Not measured", "CNT-04",
                                         "Partly covered", "CNT-02")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("CNT-01", left)
        self.assertIn("wrap &lt;twice&gt;", left)

    # Real layout (Xcelium 25.09): groups, coverpoints and bins on lines of one level.
    FLAT_SV = ("covergroup cg_cnt;\n  cp_cnt_01 : coverpoint item.up { // AL: CNT-01\n    bins b_only_b = {1};\n  }\n"
               "  cp_cnt_02 : coverpoint item.wrap { // AL: CNT-02\n    bins b_one = {1};\n"
               "    bins b_second_aw_waits = {2}; // two writes <back to back>\n    bins b_only_b = {3};\n  }\n"
               "  cp_free : coverpoint item.x {\n    bins b_free = {1};\n  }\nendgroup\n")
    FLAT = ("coverage_subscriber 99.61% / 99.74% (3519/3528)\ncg_cnt 60.00% (3/5)\n"
            "cp_cnt_01 100.00% (1/1)\ncp_cnt_02 33.33% (1/3)\ncp_free 0.00% (0/1)\n"
            "b_only_b 100.00% (1/1)\nb_one 100.00% (1/1)\nb_second_aw_waits 0.00% (0/1)\nb_only_b 0.00% (0/1)\n"
            "b_free 0.00% (0/1)\n")

    def flat(self):
        self.write(self.project.al_file(), AL)
        self.write(self.project.path("sv", "components", "coverage", "cnt_cov.sv"), self.FLAT_SV)
        self.report = self.write(self.project.path("runspace", "logs", "coverage_detail_1.txt"), self.FLAT)
        self.write(self.project.path(".vai", "sim_calls.jsonl"), json.dumps(
            {"cmd": "coverage", "rc": 0, "start": 1, "reports": {
                "detail": {"path": self.report, "sha256": imc_report.sha256(self.report)}}}) + "\n")

    def test_a_flat_report_is_enough_without_a_closure_run(self):
        self.flat()
        page = web.coverage_page(self.project, self.state)
        self.assertIn("<div class='big'>99.61%", page)
        self.assertIn("3,519 of 3,528 planned cases", page)
        self.assertIn("99.61%", web.progress_page(self.project, self.state))
        row = page.split(">CNT-02</a>", 1)[1].split("class='cv-row'", 1)[0]
        self.assertIn("Second aw waits <code>b_second_aw_waits</code>"
                      "<span>two writes &lt;back to back&gt;</span>", row)
        self.assertIn("b_only_b", row)                       # not on CNT-01, which is at 100%
        self.assertIn("1 of 3 cases", row)
        self.assertEqual(page.count("b_second_aw_waits"), 1)  # each missing case once
        self.assertIn("b_free", page.split("Missing cases with no rule", 1)[1])
        self.assertNotIn("cg_cnt 60", page)

    def test_the_attribute_list_shows_the_newest_report(self):
        self.write(self.project.al_file(), AL)
        before = web.doc_page(self.project, "al")
        self.assertIn("✗ Not yet", before)                    # the file's own column until there is a report
        self.assertNotIn("class='alcov'", before)
        self.flat()
        page = web.doc_page(self.project, "al")
        self.assertIn("99.61%", page.split("class='alcov'", 1)[1])
        self.assertIn("Show only the 3 not fully covered", page)
        row = page.split("id='al-CNT-02'", 1)[1].split("</tbody>", 1)[0]
        self.assertIn("<span class='tag part'>33.33%</span>", row)
        self.assertIn("<li>Second aw waits</li>", row)
        self.assertIn("✓ Covered", page.split("id='al-CNT-01'", 1)[1].split("</tbody>", 1)[0])
        self.assertIn("Not measured", page.split("id='al-CNT-04'", 1)[1].split("</tbody>", 1)[0])
        self.assertIn("href='/doc?name=al#al-CNT-02'", web.coverage_page(self.project, self.state))

    def test_a_changed_report_is_not_used(self):
        self.flat()
        with open(self.report, "a") as f:
            f.write("b_fake 0.00% (0/1)\n")
        page = web.coverage_page(self.project, self.state)
        self.assertNotIn("b_fake", page)
        self.assertIn("No coverage run yet", page)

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
