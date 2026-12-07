"""trust_gate: verified-evidence rules. Synthetic runs; the tree is a temp dir."""
import json, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import trust_gate as G

O = {"assert_votes": 2, "max_comments": 30}


def tree(tmp_path):
    (tmp_path / "a.py").write_text("def f(n, cap):\n    if n > cap:\n        return None\n    return n\n")
    return str(tmp_path)


def cand(cid, **k):
    return {"candidate_id": cid, "path": "a.py", "line": 2, "title": "t " + cid, "body": "body " + cid, "scenario": "s", "evidence": "e", **k}


def dec(cid, verdict="confident", fc="bug", dup=""):
    return {"candidate_id": cid, "verdict": verdict, "reason": "", "evidence": "", "duplicate_of": dup, "finding_class": fc, "confidence": "latent", "impact_today": False}


def run(cids, votes, fc="bug", claims=None, exch=None, rewrites=None, **ck):
    """votes: number of the 3 judges that are confident in each candidate (the rest are doubtful)."""
    judges = {n: {"decisions": [dec(c, "confident" if i < votes else "doubtful", fc) for c in cids]} for i, n in enumerate(("loose", "strict", "maint"))}
    return {"label": "L", "candidates": [cand(c, **ck) for c in cids], "judges": judges, "claims": claims if claims is not None else {c: {"claims": []} for c in cids},
            "exchanges": exch if exch is not None else {}, "rewrites": rewrites or {c: {"question_text": f"Is {c} intended?"} for c in cids}}


AGREE = [{"role": "critic", "round": 1, "verdict": "AGREE"}]
GOOD = {"quote_path": "a.py", "quote_text": "if n > cap:"}
BAD = {"quote_path": "a.py", "quote_text": "this text is not in the file"}


def one(tmp_path, r):
    out = G.decide(r, tree(tmp_path), O)
    return out, {p["candidate_id"]: p for p in out["publish"]}, {d["candidate_id"]: d["reason"] for d in out["dropped"]}


def test_quote_verification(tmp_path):
    t = tree(tmp_path)
    assert G.verify_quote(t, "a.py", "if n >   cap:") and not G.verify_quote(t, "a.py", "") and not G.verify_quote(t, "b.py", "x")
    assert not G.verify_quote(t, "../outside.py", "x")  # cannot leave the tree


def test_agreeing_critic_and_enough_votes_publishes_an_assertion(tmp_path):
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": AGREE}))
    assert pub["c"]["mode"] == "assert"


def test_bare_objection_never_drops_a_major_finding_it_makes_a_question(tmp_path):
    conc = [{"role": "critic", "round": 1, "verdict": "DISAGREE_CONCERN", "concern": "maybe guarded"}]
    _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": conc}))
    assert "c" in pub and pub["c"]["mode"] == "question" and not dropped


def test_verified_critic_evidence_drops_unless_the_advocate_answers_with_verified_code(tmp_path):
    crit = {"role": "critic", "round": 1, "verdict": "DISAGREE_EVIDENCE", **GOOD}
    _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": [crit]}))
    assert "c" not in pub and "no verified answer" in dropped["c"]
    ans = {"role": "advocate", "round": 1, "response": "MAINTAIN", **GOOD}
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": [crit, ans]}))
    assert pub["c"]["mode"] == "question"                       # both sides have evidence: contested, not lost
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": [crit, {**ans, **BAD}]}))
    assert "c" not in pub                                        # a made-up rebuttal does not save it


def test_fabricated_critic_quote_does_not_kill_a_finding(tmp_path):
    crit = {"role": "critic", "round": 1, "verdict": "DISAGREE_EVIDENCE", **BAD}
    _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": [crit]}))
    assert pub["c"]["mode"] == "question" and not dropped


def test_advocate_withdrawal_needs_a_verified_quote_to_count(tmp_path):
    crit = {"role": "critic", "round": 1, "verdict": "DISAGREE_CONCERN", "concern": "x"}
    _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": [crit, {"role": "advocate", "round": 1, "response": "WITHDRAW", **GOOD}]}))
    assert "c" not in pub and "withdrew" in dropped["c"]
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": [crit, {"role": "advocate", "round": 1, "response": "WITHDRAW", **BAD}]}))
    assert "c" in pub                                            # backing down without code is not accepted


def test_claims_refuted_unverifiable_and_missing(tmp_path):
    ref = {"c": {"claims": [{"claim": "x", "status": "refuted", "evidence_path": "a.py", "evidence_quote": "return None"}]}}
    _, pub, dropped = one(tmp_path, run(["c"], 3, claims=ref, exch={"c": AGREE}))
    assert "c" not in pub and "claim refuted" in dropped["c"]
    unv = {"c": {"claims": [{"claim": "x", "status": "unverifiable", "evidence_path": "", "evidence_quote": ""}]}}
    _, pub, _ = one(tmp_path, run(["c"], 3, claims=unv, exch={"c": AGREE}))
    assert pub["c"]["mode"] == "question"
    r = run(["c"], 3, exch={"c": AGREE}); r["claims"] = {}
    _, pub, _ = one(tmp_path, r)
    assert pub["c"]["mode"] == "question"


def test_vote_count_alone_neither_drops_nor_asserts(tmp_path):
    _, pub, dropped = one(tmp_path, run(["c"], 1, exch={"c": AGREE}))
    assert pub["c"]["mode"] == "question"                        # one judge keeps it: asked, not asserted, not lost
    _, pub, dropped = one(tmp_path, run(["c"], 0, exch={"c": AGREE}))
    assert pub["c"]["mode"] == "question" and not dropped       # every judge doubts it: judges cannot reject, so it is asked


def test_legacy_keep_verdicts_still_count_as_confident(tmp_path):
    r = run(["c"], 3, exch={"c": AGREE})
    for j in r["judges"].values(): j["decisions"][0]["verdict"] = "keep"
    _, pub, _ = one(tmp_path, r)
    assert pub["c"]["mode"] == "assert"


def two_dup(r, cid, target, n=2):
    for j in list(r["judges"].values())[:n]:
        for d in j["decisions"]:
            if d["candidate_id"] == cid: d["verdict"], d["duplicate_of"] = "duplicate", target
    return r


def test_duplicate_folds_only_when_two_judges_name_the_same_target(tmp_path):
    _, pub, dropped = one(tmp_path, two_dup(run(["a", "b"], 3, exch={"a": AGREE, "b": AGREE}), "b", "a", n=2))
    assert "b" not in pub and dropped["b"] == "duplicate of a" and "a" in pub
    _, pub, dropped = one(tmp_path, two_dup(run(["a", "b"], 3, exch={"a": AGREE, "b": AGREE}), "b", "a", n=1))
    assert "b" in pub and not dropped                              # one judge's duplicate mark folds nothing


def test_mutual_or_chained_duplicates_never_lose_everything(tmp_path):
    r = two_dup(two_dup(run(["a", "b"], 3, exch={"a": AGREE, "b": AGREE}), "a", "b"), "b", "a")
    _, pub, dropped = one(tmp_path, r)
    assert set(pub) == {"a", "b"} and not dropped                  # a mutual mark is ambiguous: both stay
    r = two_dup(two_dup(run(["a", "b", "c"], 3, exch={x: AGREE for x in "abc"}), "a", "b"), "b", "c")
    _, pub, dropped = one(tmp_path, r)
    assert set(pub) == {"a", "c"} and dropped == {"b": "duplicate of c"}   # a points at b, which is itself folded, so a stays


def test_cross_file_without_edge_is_a_question_not_a_drop(tmp_path):
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": AGREE}, cross_file=True, neighbor_edge_ids=[]))
    assert pub["c"]["mode"] == "question"


def test_question_without_a_valid_rewrite_is_reported_not_silently_lost(tmp_path):
    r = run(["c"], 1, exch={"c": AGREE}, rewrites={"c": {"question_text": "This is wrong."}})
    out, pub, _ = one(tmp_path, r)
    assert "c" not in pub and out["problems"][0]["candidate_id"] == "c"


def test_every_kept_finding_gets_adversarial_review_including_nits(tmp_path):
    crit = {"role": "critic", "round": 1, "verdict": "DISAGREE_EVIDENCE", **GOOD}
    _, pub, dropped = one(tmp_path, run(["n"], 3, fc="docs", finding_class="docs", exch={"n": [crit]}))
    assert "n" not in pub and "no verified answer" in dropped["n"]      # a nit is not routed around the exchange
    _, pub, _ = one(tmp_path, run(["n"], 3, fc="docs", finding_class="docs"))
    assert pub["n"]["mode"] == "question"                                # no exchange ran: asked, never asserted


def test_reviewer_class_is_only_a_label_on_the_comment(tmp_path):
    for cls, prefix in (("bug", ""), ("latent_bug", ""), ("docs", "nit: "), ("hardening", "hardening: "), ("test_gap", "test: ")):
        _, pub, _ = one(tmp_path, run(["c"], 3, finding_class=cls, exch={"c": AGREE}))
        assert pub["c"]["body"] == prefix + "body c" and "tier" not in pub["c"] and "rank" not in pub["c"]
    _, pub, _ = one(tmp_path, run(["c"], 3, fc="docs", finding_class="bug", exch={"c": AGREE}))
    assert pub["c"]["body"] == "body c"                                  # follows the reviewer's class, not the judges'


def test_output_is_in_file_order_not_ranked(tmp_path):
    r = run(["a", "b", "c"], 3, exch={x: AGREE for x in "abc"})
    for cd, ln in zip(r["candidates"], (30, 10, 20)): cd["line"] = ln
    out, _, _ = one(tmp_path, r)
    assert [p["line"] for p in out["publish"]] == [10, 20, 30]


def test_safety_cap_reports_what_it_cut_and_prefers_assertions(tmp_path):
    ids = [f"c{i}" for i in range(5)]
    r = run(ids, 3, exch={i: AGREE for i in ids[:2]})                    # c0, c1 assertions; c2..c4 questions
    out = G.decide(r, tree(tmp_path), {**O, "max_comments": 3})
    assert out["funnel"]["cut_by_safety_cap"] == 2 and out["funnel"]["published"] == 3
    assert {p["candidate_id"] for p in out["publish"]} >= {"c0", "c1"}
    assert sum(1 for d in out["dropped"] if d["reason"] == "over the safety cap") == 2


def test_funnel_counts_every_stage(tmp_path):
    r = run(["a", "b", "c"], 3, exch={"a": AGREE})
    two_dup(r, "c", "a", n=2)
    f = G.decide(r, tree(tmp_path), O)["funnel"]
    assert f["candidates"] == 3 and f["folded_duplicates"] == 1 and f["adversarially_reviewed"] == 2
    assert f["published"] == 2 and f["assertions"] == 1 and f["questions"] == 1 and f["dropped_by_evidence"] == 0


def test_cli(tmp_path):
    tdir = tmp_path / "t"; tdir.mkdir(); tree(tdir)
    rf = tmp_path / "run.json"; rf.write_text(json.dumps(run(["c"], 3, exch={"c": AGREE})))
    r = subprocess.run([sys.executable, "-I", str(ROOT / "tools/trust_gate.py"), "--run", str(rf), "--tree-root", str(tdir),
                        "--out", str(tmp_path / "g.json"), "--eval-candidates", str(tmp_path / "e.json")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "e.json").read_text())["L"][0]["published"] is True


def test_conceding_intent_or_scenario_makes_a_question_not_a_drop(tmp_path):
    crit = {"role": "critic", "round": 1, "verdict": "DISAGREE_EVIDENCE", **GOOD}
    for kind in ("intent", "scenario_only"):
        wd = {"role": "advocate", "round": 1, "response": "WITHDRAW", "withdraw_kind": kind, **GOOD}
        _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": [crit, wd]}))
        assert pub["c"]["mode"] == "question" and "conceded" in pub["c"]["why"] and not dropped
    wd = {"role": "advocate", "round": 1, "response": "WITHDRAW", "withdraw_kind": "false_premise", **GOOD}
    _, pub, dropped = one(tmp_path, run(["c"], 3, exch={"c": [crit, wd]}))
    assert "c" not in pub and "withdrew" in dropped["c"]          # a false premise still drops it
    wd = {"role": "advocate", "round": 1, "response": "WITHDRAW", "withdraw_kind": "intent", **BAD}
    bare = {"role": "critic", "round": 1, "verdict": "DISAGREE_CONCERN", "concern": "x"}
    _, pub, _ = one(tmp_path, run(["c"], 3, exch={"c": [bare, wd]}))
    assert pub["c"]["mode"] == "question"                         # unverified quote still counts for nothing


def test_refuted_incidental_claim_flags_but_load_bearing_drops(tmp_path):
    def cl(lb):
        return {"c": {"claims": [{"claim": "x", "status": "refuted", "evidence_path": "a.py", "evidence_quote": "return None", **({} if lb is None else {"load_bearing": lb})}]}}
    _, pub, dropped = one(tmp_path, run(["c"], 3, claims=cl(False), exch={"c": AGREE}))
    assert pub["c"]["mode"] == "question" and "incidental claim refuted" in pub["c"]["why"] and not dropped
    _, pub, dropped = one(tmp_path, run(["c"], 3, claims=cl(True), exch={"c": AGREE}))
    assert "c" not in pub and "claim refuted" in dropped["c"]
    _, pub, dropped = one(tmp_path, run(["c"], 3, claims=cl(None), exch={"c": AGREE}))
    assert "c" not in pub                                          # runs without the field keep the old behaviour
