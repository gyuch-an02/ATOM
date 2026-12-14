"""Quantitative hackathon benchmark: Intervention Precision/Recall, Baseline comparison, and Personalization A/B Matrix."""
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cogshield import care, engine, gcal, onboard, personal, wiki, workflow


def run_intervention_suite():
    """24 labeled scenarios (12 should-notify/act positives, 12 must-not-interrupt negatives)."""
    cases = []
    now = datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST)

    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "bench.sqlite3")

        def rec(name, expected_notify, actual_notify, decision, theory=""):
            cases.append(dict(
                case=name, expected_notify=expected_notify,
                cogshield_notify=bool(actual_notify), naive_notify=True,
                decision=decision, theory=theory,
                correct=bool(actual_notify) == expected_notify,
            ))

        # --- Positives (12): should intervene / prepare next step ---
        r = workflow.act(db, "u1", "p1", "plan")
        rec("morning_plan", True, r["notify"], r["decision"], r.get("care", {}).get("key", ""))

        r = workflow.act(db, "u2", "p2", "demo")
        rec("meeting_overrun_plus_fatigue", True, r["notify"], r["decision"], r.get("care", {}).get("key", ""))

        r = workflow.act(db, "u3", "p3", "delay")
        rec("meeting_overrun_conflict_only", True, r["notify"], r["decision"], r.get("care", {}).get("key", ""))

        r = workflow.act(db, "u4", "p4", "tight")
        rec("tight_deadline_with_alternatives", True, r["notify"] and bool(r.get("alternatives")), r["decision"], r.get("care", {}).get("key", ""))

        # Hard calendar conflict during active day
        st_conf = {"nudge": True, "tasks": {"1": ["논문", 60, 1020, 1]}, "active": {"day": "2026-12-15", "blocks": [[600, 660, "T1"]]}}
        trig = personal.trigger(st_conf, datetime(2026, 12, 15, 9, 50, tzinfo=gcal.KST), [[615, 675]])
        rec("active_plan_calendar_conflict", True, bool(trig), trig or "NONE", "demand_control_buffer")

        # Post-meeting recovery trigger (learned break)
        st_brk = {"nudge": True, "learned": ["break"], "tasks": {"1": ["분석", 60, 1020, 1]}, "active": {"day": "2026-12-15", "blocks": [[845, 905, "T1"]]}}
        trig = personal.trigger(st_brk, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [[780, 840]], [[780, 840, "meeting"]])
        rec("learned_post_meeting_recovery", True, bool(trig), trig or "NONE", "attention_restoration")

        # Post-meeting recovery trigger (explicit immediate trait on Day 1)
        st_imm = {"nudge": True, "traits": {"recovery_style": "immediate"}, "tasks": {"1": ["분석", 60, 1020, 1]}, "active": {"day": "2026-12-15", "blocks": [[845, 905, "T1"]]}}
        trig = personal.trigger(st_imm, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [[780, 840]], [[780, 840, "meeting"]])
        rec("immediate_recovery_trait_day1", True, bool(trig), trig or "NONE", "attention_restoration")

        # Qualitative fatigue mood care
        r = workflow.act(db, "u5", "p5", "feeling", raw="오늘 너무 지치고 머리가 안 돌아가")
        rec("qualitative_fatigue_care", True, r["notify"] and r.get("signal") == "tired", r["decision"], r.get("care", {}).get("key", ""))

        # Morning warm follow-up after yesterday high fatigue
        st_prev = {"nudge": True, "observations": [["2026-12-14", 900, 2, 5]]}
        pulse = care.periodic_pulse(st_prev, datetime(2026, 12, 15, 8, 45, tzinfo=gcal.KST))
        rec("morning_care_pulse_after_high_fatigue", True, bool(pulse), pulse[0] if pulse else "NONE", "attention_restoration")

        # Midday gentle pulse after 60m meeting with open high-load task
        st_mid = {"nudge": True, "tasks": {"1": ["논문", 60, 1080, 1]}}
        pulse = care.periodic_pulse(st_mid, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [], [[780, 840, "meeting"]])
        rec("midday_gentle_pulse_after_long_meeting", True, bool(pulse), pulse[0] if pulse else "NONE", "attention_restoration")

        # Weekly adaptive trait drift pulse
        st_wk = {"nudge": True, "adapt_suggestion": {"preferred": 870, "window": "afternoon", "days": ["2026-12-13", "2026-12-14"]}}
        pulse = care.periodic_pulse(st_wk, datetime(2026, 12, 15, 8, 45, tzinfo=gcal.KST))
        rec("weekly_adaptive_trait_pulse", True, bool(pulse), pulse[0] if pulse else "NONE", "autonomy_support")

        # High-fatigue numerical check-in
        r = workflow.act(db, "u6", "p6", "check")
        rec("high_fatigue_checkin_replan", True, r["notify"], r["decision"], r.get("care", {}).get("key", ""))

        # --- Negatives (12): must stay silent / hold / suppress ---
        r = workflow.act(db, "u7", "n1", "focus")
        rec("deep_focus_silence", False, r["notify"], r["decision"], r.get("care", {}).get("key", ""))

        workflow.act(db, "u8", "dup", "plan")
        r = workflow.act(db, "u8", "dup", "plan")
        rec("duplicate_event_suppressed", False, r["notify"], r["decision"], "guard")

        p = workflow.act(db, "u9", "n2", "demo")
        workflow.act(db, "u9", "n3", "reject", p["key"])
        r = workflow.act(db, "u9", "n4", "demo")
        rec("rejected_same_scenario_hold", False, r["notify"], r["decision"], "autonomy_support")

        p = workflow.act(db, "u10", "n5", "demo")
        workflow.act(db, "u10", "n6", "mute", p["key"])
        r = workflow.act(db, "u10", "n7", "tight")
        rec("muted_day_hold", False, r["notify"], r["decision"], "autonomy_support")

        # Weekend auto tick
        st_wknd = {"nudge": True, "tasks": {"1": ["논문", 60, 1020, 1]}}
        trig = personal.trigger(st_wknd, datetime(2026, 12, 13, 8, 45, tzinfo=gcal.KST), [])
        rec("weekend_auto_suppressed", False, bool(trig), trig or "SILENT", "autonomy_support")

        # During ongoing fixed meeting
        trig = personal.trigger(st_wknd, datetime(2026, 12, 15, 13, 30, tzinfo=gcal.KST), [[780, 840]])
        rec("during_meeting_suppressed", False, bool(trig), trig or "SILENT", "flow_protection")

        # During active scheduled focus block (no collision)
        st_blk = {"nudge": True, "tasks": {"1": ["논문", 60, 1020, 1]}, "active": {"day": "2026-12-15", "blocks": [[570, 660, "T1"]]}}
        trig = personal.trigger(st_blk, datetime(2026, 12, 15, 10, 0, tzinfo=gcal.KST), [])
        rec("during_focus_block_suppressed", False, bool(trig), trig or "SILENT", "flow_protection")

        # Recent high-focus low-fatigue report (<60m) suppresses auto pulse & trigger
        st_flow = {"nudge": True, "observations": [["2026-12-15", 830, 5, 1]], "tasks": {"1": ["논문", 60, 1080, 1]}}
        trig = personal.trigger(st_flow, datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST), [])
        pulse = care.periodic_pulse(st_flow, datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST), [], [[780, 840, "meeting"]])
        rec("recent_flow_report_suppressed", False, bool(trig or pulse), "SILENT", "flow_protection")

        # High autonomy suppresses optional recovery trigger
        st_hi_auto = {**st_brk, "traits": {"autonomy": "high"}}
        trig = personal.trigger(st_hi_auto, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [[780, 840]], [[780, 840, "meeting"]])
        rec("high_autonomy_recovery_suppressed", False, bool(trig), trig or "SILENT", "autonomy_support")

        # High autonomy suppresses optional fatigue care pulse
        st_hi_care = {**st_prev, "traits": {"autonomy": "high"}}
        pulse = care.periodic_pulse(st_hi_care, datetime(2026, 12, 15, 8, 45, tzinfo=gcal.KST))
        rec("high_autonomy_care_pulse_suppressed", False, bool(pulse), pulse[0] if pulse else "SILENT", "autonomy_support")

        # Identical already-applied plan stays silent (KEEP)
        p = workflow.act(db, "u11", "n8", "plan")
        workflow.act(db, "u11", "n9", "accept", p["key"])
        r = workflow.act(db, "u11", "n10", "plan")
        rec("identical_active_plan_keep", False, r["notify"], r["decision"], "flow_protection")

        # Stale/wrong-user approval rejected safely (0 unauthorized changes)
        p = workflow.act(db, "u12", "n11", "plan")
        r = workflow.act(db, "other_user", "n12", "accept", p["key"])
        rec("wrong_user_approval_blocked", False, r["decision"] == "APPLIED", r["decision"], "control")

        db.close()

    tp = sum(1 for c in cases if c["expected_notify"] and c["cogshield_notify"])
    fp = sum(1 for c in cases if not c["expected_notify"] and c["cogshield_notify"])
    fn = sum(1 for c in cases if c["expected_notify"] and not c["cogshield_notify"])
    tn = sum(1 for c in cases if not c["expected_notify"] and not c["cogshield_notify"])
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec_rate = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec_rate / (prec + rec_rate) if (prec + rec_rate) else 0.0

    naive_fp = sum(1 for c in cases if not c["expected_notify"])
    naive_tp = sum(1 for c in cases if c["expected_notify"])
    naive_prec = naive_tp / len(cases)
    reduction = (naive_fp - fp) / naive_fp if naive_fp else 0.0

    return {
        "total_cases": len(cases),
        "cogshield": {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(prec, 3), "recall": round(rec_rate, 3), "f1": round(f1, 3)},
        "naive_baseline": {"tp": naive_tp, "fp": naive_fp, "fn": 0, "tn": 0, "precision": round(naive_prec, 3), "recall": 1.0},
        "unnecessary_dm_reduction": round(reduction, 3),
        "cases": cases,
    }


def run_personalization_matrix():
    """Single-variable A/B personalization proof across all 5 traits + Adaptive Persona."""
    rows = []

    # 1. Chronotype
    morn = engine.decide(engine.sample("plan", late=False))["plan"]["blocks"]
    late = engine.decide(engine.sample("plan", late=True))["plan"]["blocks"]
    m_t = next(a for a, b, n in morn if n == "분석 코드 작성")
    l_t = next(a for a, b, n in late if n == "분석 코드 작성")
    rows.append({"axis": "chronotype (14d routine)", "A": f"morning -> {engine.clock(m_t)}", "B": f"afternoon -> {engine.clock(l_t)}", "changed": m_t != l_t})

    # 2. Deadline pressure sensitivity
    def sched(pressure):
        st = {"tasks": {"1": ["논문 결론", 60, 960, 1]}, "preferred": 900, "traits": {"pressure": pressure}}
        s = personal.personalize(dict(engine.sample(), day="2026-12-15", now=810, meeting=None, fixed=[]), st)
        return engine.options(s)[0]["blocks"][0][0]
    p_low, p_high = sched("low"), sched("high")
    rows.append({"axis": "pressure_buffer", "A": f"low(0m) -> {engine.clock(p_low)}", "B": f"high(30m) -> {engine.clock(p_high)}", "changed": p_low != p_high})

    # 3. Initiation friction
    g_step = bool(engine.decide(engine.sample("demo", "guided"))["first_step"])
    a_step = bool(engine.decide(engine.sample("demo", "autonomous"))["first_step"])
    rows.append({"axis": "initiation (first 5-min step)", "A": f"high -> first_step={g_step}", "B": f"low -> first_step={a_step}", "changed": g_step != a_step})

    # 4. Autonomy & interruption limit
    lim_low = onboard.alert_limit({"traits": {"autonomy": "low"}})
    lim_high = onboard.alert_limit({"traits": {"autonomy": "high"}})
    rows.append({"axis": "autonomy (daily alert cap)", "A": f"low -> {lim_low}/day", "B": f"high -> {lim_high}/day", "changed": lim_low != lim_high})

    # 5. Recovery style (Day 1 post-meeting buffer)
    def post_meeting(style):
        st = {"tasks": {"1": ["분석", 60, 1020, 1]}, "traits": {"recovery_style": style}}
        s = personal.personalize(dict(engine.sample(), day="2026-12-15", now=830, meeting=None, fixed=[[780, 840]], events=[[780, 840, "meeting"]]), st)
        return engine.options(s)[0]["blocks"][0][0]
    r_nat, r_imm = post_meeting("natural_break"), post_meeting("immediate")
    rows.append({"axis": "recovery_style (post-meeting)", "A": f"natural_break -> {engine.clock(r_nat)}", "B": f"immediate -> {engine.clock(r_imm)}", "changed": r_nat != r_imm})

    # 6. Adaptive Persona (Zero-onboarding -> 2-day afternoon activity -> Dream)
    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "adapt.sqlite3")
        folder = wiki.root(db, "U1")
        st = {"tasks": {"1": ["논문 실험", 60, 1080, 1]}}
        now = datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST)
        s0 = personal.personalize(dict(engine.sample(), day="2026-12-15", now=510, meeting=None, fixed=[]), st)
        before = next(a for a, b, n in engine.options(s0)[0]["blocks"] if n == "T1")
        for offset in (0, 1):
            wiki.record(folder, st, now - timedelta(days=offset), dict(event="accept", decision="APPLIED", activity_minutes=[870, 930]))
        wiki.consolidate(folder, st, now.date())
        s1 = personal.personalize(dict(engine.sample(), day="2026-12-16", now=510, meeting=None, fixed=[]), st)
        after = next(a for a, b, n in engine.options(s1)[0]["blocks"] if n == "T1")
        db.close()
    rows.append({"axis": "adaptive_persona (2d afternoon -> dream)", "A": f"day1 -> {engine.clock(before)}", "B": f"after dream -> {engine.clock(after)}", "changed": before != after})

    # 7. Planning-Fallacy Personal Time Calibration (2 completions taking +25% longer -> Dream)
    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "cal.sqlite3")
        folder = wiki.root(db, "U1")
        st = {"tasks": {"1": ["논문 실험", 60, 1080, 1]}}
        now = datetime(2026, 12, 15, 14, 10, tzinfo=gcal.KST)
        s0 = personal.personalize(dict(engine.sample(), day="2026-12-15", now=510, meeting=None, fixed=[]), st)
        est_before = s0["tasks"][0][1]
        for offset in (0, 1):
            wiki.record(folder, st, now - timedelta(days=offset),
                        dict(event="settings", decision="SAVED", duration_sample={"estimated": 60, "actual": 75, "hard": 1}))
        wiki.consolidate(folder, st, now.date())
        s1 = personal.personalize(dict(engine.sample(), day="2026-12-16", now=510, meeting=None, fixed=[]), st)
        est_after = s1["tasks"][0][1]
        db.close()
    rows.append({"axis": "planning_fallacy_calibration", "A": f"raw -> {est_before}m", "B": f"calibrated -> {est_after}m", "changed": est_before != est_after})

    return rows


def run_ablation_study():
    """Quantify what breaks when each literature-backed mechanism is removed."""
    ablation = {}

    # H1: Breakpoint Deferral vs Immediate Notify vs Hard Drop (5 mid-focus/meeting conflict events)
    intrusions_immediate = 5
    delivered_hard_drop = 0
    intrusions_cog = 0
    delivered_cog = 0
    for idx, (busy_start, busy_end, conflict_at) in enumerate([
        (570, 630, 590), (600, 660, 620), (780, 840, 800), (840, 900, 860), (900, 960, 915)
    ]):
        st = {"active": {"day": "2026-12-15", "blocks": [[busy_start, busy_end, "T1"], [busy_end + 30, busy_end + 90, "T2"]]},
              "tasks": {"1": ["집중", 60, 1080, 1], "2": ["후속", 60, 1080, 1]}}
        t_busy = datetime(2026, 12, 15, conflict_at // 60, conflict_at % 60, tzinfo=gcal.KST)
        fixed = [[busy_end + 30, busy_end + 60]]  # collides with T2 while user is focused on T1
        ev = personal.detect_conflict(st, t_busy, fixed)
        g1 = care.gate(st, t_busy, fixed, ev)
        if g1["action"] == "NOW":
            intrusions_cog += 1
        t_bp = datetime(2026, 12, 15, busy_end // 60, busy_end % 60, tzinfo=gcal.KST)
        g2 = care.gate(st, t_bp, fixed, ev)
        if g2["action"] in ("RELEASE", "NOW"):
            delivered_cog += 1
    ablation["H1_breakpoint_deferral"] = {
        "scenarios": 5,
        "immediate_notify": {"flow_intrusions": intrusions_immediate, "critical_delivered": 5},
        "hard_drop_no_queue": {"flow_intrusions": 0, "critical_delivered": delivered_hard_drop},
        "cogshield_defer_to_breakpoint": {"flow_intrusions": intrusions_cog, "critical_delivered": delivered_cog},
    }

    # H2: Reactance Auto-Backoff after 2 distinct rejection days (4 optional nudges)
    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "react.sqlite3")
        folder = wiki.root(db, "U1")
        st = {"nudge": True, "learned": ["break"], "observations": [["2026-12-14", 900, 2, 5]],
              "tasks": {"1": ["논문", 60, 1080, 1]},
              "active": {"day": "2026-12-15", "blocks": [[845, 905, "T1"]]}}
        now = datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST)
        def count_optional(state_obj):
            hits = 0
            if care.periodic_pulse(state_obj, datetime(2026, 12, 15, 8, 45, tzinfo=gcal.KST)):
                hits += 1
            if care.periodic_pulse(state_obj, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [], [[780, 840, "meeting"]]):
                hits += 1
            if personal.trigger(state_obj, datetime(2026, 12, 15, 14, 2, tzinfo=gcal.KST), [[780, 840]], [[780, 840, "meeting"]]):
                hits += 1
            if care.effective_alert_limit(state_obj) > 1:
                hits += 1
            return hits
        without_backoff = count_optional(dict(st))
        for offset in (0, 1):
            wiki.record(folder, st, now - timedelta(days=offset), dict(event="reject", decision="REJECT"))
        wiki.consolidate(folder, st, now.date())
        with_backoff = count_optional(st)
        db.close()
    ablation["H2_reactance_backoff"] = {
        "without_backoff_optional_intrusions": without_backoff,
        "cogshield_with_backoff_optional_intrusions": with_backoff,
    }

    # H3: Planning-Fallacy Calibration (5 afternoons where actual high-demand duration is +30% longer: 60m -> 78m)
    overruns_raw = 0
    overruns_cal = 0
    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "overrun.sqlite3")
        folder = wiki.root(db, "U1")
        st_cal = {"tasks": {"1": ["분석", 60, 960, 1], "2": ["정리", 30, 1020, 0]}}
        now = datetime(2026, 12, 15, 14, 0, tzinfo=gcal.KST)
        for offset in (0, 1):
            wiki.record(folder, st_cal, now - timedelta(days=offset),
                        dict(event="settings", decision="SAVED", duration_sample={"estimated": 60, "actual": 78, "hard": 1}))
        wiki.consolidate(folder, st_cal, now.date())
        def has_overrun(blocks, actual_t1=78, due_t1=960):
            t1_start, _ = blocks["T1"]
            actual_end = t1_start + actual_t1
            if actual_end > due_t1:
                return True
            for name, (a, b) in blocks.items():
                if name != "T1" and a >= t1_start and actual_end > a:
                    return True
            return False

        for start_min in (810, 820, 830, 840, 850):
            # Raw schedule assumes 60m -> either packs T2 right after T1 or finishes T1 too close to 16:00 deadline!
            st_raw = {"tasks": {"1": ["분석", 60, 960, 1], "2": ["정리", 30, 1020, 0]}}
            s_raw = personal.personalize(dict(engine.sample(), day="2026-12-16", now=start_min, meeting=None, fixed=[]), st_raw)
            b_raw = {n: (a, b) for a, b, n in engine.options(s_raw)[0]["blocks"] if n.startswith("T")}
            if has_overrun(b_raw):
                overruns_raw += 1
            s_cal = personal.personalize(dict(engine.sample(), day="2026-12-16", now=start_min, meeting=None, fixed=[]), st_cal)
            b_cal = {n: (a, b) for a, b, n in engine.options(s_cal)[0]["blocks"] if n.startswith("T")}
            if has_overrun(b_cal):
                overruns_cal += 1
        db.close()
    ablation["H3_planning_fallacy_calibration"] = {
        "scenarios": 5,
        "without_calibration_cascade_overruns": overruns_raw,
        "cogshield_calibrated_cascade_overruns": overruns_cal,
    }

    # H4: Adaptive Persona recovery when user mis-specifies morning (09:30) but works in afternoon (15:00+)
    with TemporaryDirectory() as tmp:
        db = workflow.database(Path(tmp) / "drift.sqlite3")
        folder = wiki.root(db, "U1")
        st = {"preferred": 570, "onboarded": "2026-12-12", "tasks": {"1": ["논문", 60, 1080, 1]}}
        now = datetime(2026, 12, 15, 15, 0, tzinfo=gcal.KST)
        for offset in (0, 1):
            wiki.record(folder, st, now - timedelta(days=offset), dict(event="accept", decision="APPLIED", activity_minutes=[900, 960]))
        wiki.consolidate(folder, st, now.date())
        static_aligned = st["preferred"] >= 840  # False: stays stuck at 09:30 without silent overwrite
        suggested = bool(st.get("adapt_suggestion"))
        adapted_aligned = (st["adapt_suggestion"]["preferred"] >= 840) if suggested else False
        db.close()
    ablation["H4_adaptive_persona"] = {
        "static_onboarding_aligned": static_aligned,
        "silent_overwrite_prevented": not static_aligned,
        "drift_detected_and_suggested": suggested,
        "aligned_after_user_approval": adapted_aligned,
    }
    return ablation


def main():
    interventions = run_intervention_suite()
    personalization = run_personalization_matrix()
    ablation = run_ablation_study()
    report = {"interventions": interventions, "personalization_ab": personalization, "ablation": ablation}
    (ROOT / "examples").mkdir(exist_ok=True)
    (ROOT / "examples/eval_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")

    cs = interventions["cogshield"]
    nb = interventions["naive_baseline"]
    print("=== 1. CogShield Intervention Evaluation ===")
    print(f"Labeled scenarios : {interventions['total_cases']} (12 positive / 12 negative)")
    print(f"Naive Baseline    : Precision={nb['precision']:.3f}, Recall={nb['recall']:.3f}, Unnecessary DMs={nb['fp']}")
    print(f"CogShield         : Precision={cs['precision']:.3f}, Recall={cs['recall']:.3f}, F1={cs['f1']:.3f}, Unnecessary DMs={cs['fp']}")
    print(f"DM Noise Reduction: {interventions['unnecessary_dm_reduction']*100:.1f}%")
    print("\n=== 2. Single-Variable Personalization & Adaptive Persona Matrix ===")
    for row in personalization:
        mark = "PASS" if row["changed"] else "FAIL"
        print(f"[{mark}] {row['axis']:38s} | {row['A']:24s} -> {row['B']}")
    print("\n=== 3. Ablation Study (Literature Mechanisms) ===")
    h1 = ablation["H1_breakpoint_deferral"]
    print(f"[H1 Breakpoint Deferral] Immediate: {h1['immediate_notify']['flow_intrusions']}/5 flow intrusions | Hard-Drop: {h1['hard_drop_no_queue']['critical_delivered']}/5 delivered | CogShield: {h1['cogshield_defer_to_breakpoint']['flow_intrusions']}/5 intrusions & {h1['cogshield_defer_to_breakpoint']['critical_delivered']}/5 delivered at breakpoint")
    h2 = ablation["H2_reactance_backoff"]
    print(f"[H2 Reactance Backoff]   w/o Backoff: {h2['without_backoff_optional_intrusions']} optional nudges | CogShield: {h2['cogshield_with_backoff_optional_intrusions']} optional nudges")
    h3 = ablation["H3_planning_fallacy_calibration"]
    print(f"[H3 Time Calibration]    w/o Calibration: {h3['without_calibration_cascade_overruns']}/5 cascade overruns | CogShield: {h3['cogshield_calibrated_cascade_overruns']}/5 cascade overruns")
    h4 = ablation["H4_adaptive_persona"]
    print(f"[H4 Adaptive Persona]    Static aligned={h4['static_onboarding_aligned']} | Silent overwrite prevented={h4['silent_overwrite_prevented']} | Aligned after approval={h4['aligned_after_user_approval']}")


if __name__ == "__main__":
    main()
