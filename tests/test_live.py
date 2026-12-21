"""Google Calendar and Drive behind the world, the collector and the DM commands, with fakes (no network)."""

from datetime import datetime

from proactive_agent.google_api import GOOGLE_DOC, GoogleClient, file_id_of
from proactive_agent.live import Collector, LiveWorld
from slack_app import commands
from slack_app.bridge import Approval, Bridge

DOC = "1AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
LINK = f"https://docs.google.com/document/d/{DOC}/edit"


class Res:
    def __init__(self, data=None, status=200, text=""):
        self._data, self.status_code, self.text = data or {}, status, text

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, pages):
        self.pages, self.calls = list(pages), []

    def get(self, url, params=None, timeout=None):
        self.calls.append(("GET", url, dict(params or {})))
        return Res(self.pages.pop(0))

    def post(self, url, params=None, json=None, timeout=None):
        self.calls.append(("POST", url, params, json))
        return Res({"id": "new1"})


def test_list_events_maps_time_zone_and_skips_all_day_and_cancelled():
    s = FakeSession([
        {"items": [
            {"id": "a", "summary": "랩 미팅", "start": {"dateTime": "2026-12-21T04:00:00Z"}, "end": {"dateTime": "2026-12-21T05:00:00Z"}, "updated": "u1"},
            {"id": "b", "summary": "휴가", "start": {"date": "2026-12-21"}, "end": {"date": "2026-12-22"}},
            {"id": "c", "status": "cancelled", "start": {"dateTime": "2026-12-21T04:00:00Z"}, "end": {"dateTime": "2026-12-21T05:00:00Z"}},
        ], "nextPageToken": "p2"},
        {"items": [{"id": "d", "start": {"dateTime": "2026-12-21T23:00:00+09:00"}, "end": {"dateTime": "2026-12-22T01:00:00+09:00"},
                    "extendedProperties": {"private": {"agent": "proactive"}}}]},
    ])
    evs = GoogleClient(session=s).list_events("me@example.com", "2026-12-21", "2026-12-21")
    assert [(e["id"], e["date"], e["start"], e["end"]) for e in evs] == [("a", "2026-12-21", "13:00", "14:00"), ("d", "2026-12-21", "23:00", "23:59")]
    assert evs[1]["private"] == {"agent": "proactive"} and evs[1]["title"] == "(제목 없음)"
    assert "me%40example.com" in s.calls[0][1] and s.calls[1][2]["pageToken"] == "p2"


def test_insert_event_body_and_file_ids():
    s = FakeSession([])
    assert GoogleClient(session=s).insert_event("plan", "2026-12-21", "10:00", "12:00", "3장", {"agent": "proactive", "task_id": None}) == "new1"
    body = s.calls[0][3]
    assert body["start"] == {"dateTime": "2026-12-21T10:00:00", "timeZone": "Asia/Seoul"}
    assert body["extendedProperties"]["private"] == {"agent": "proactive"}
    assert file_id_of(LINK) == DOC and file_id_of(DOC) == DOC and file_id_of("thesis/ch3.md") is None


class FakeGoogle:
    """Stands in for GoogleClient: two calendars and Drive files in memory."""

    def __init__(self):
        from zoneinfo import ZoneInfo
        self.tz = ZoneInfo("Asia/Seoul")
        self.cals = {"primary": [], "plan": []}
        self.files = {DOC: {"name": "3장 초안", "mimeType": GOOGLE_DOC, "modifiedTime": "m0", "chars": 1000}}
        self.shared, self.n = [], 0

    def list_events(self, cal, lo, hi):
        return [dict(e) for e in self.cals[cal] if lo <= e["date"] <= hi]

    def insert_event(self, cal, date, start, end, title, private):
        self.n += 1
        self.cals[cal].append({"id": f"g{self.n}", "date": date, "start": start, "end": end, "title": title, "updated": "u",
                               "private": {k: v for k, v in private.items() if v is not None}, "description": ""})
        return f"g{self.n}"

    def delete_event(self, cal, event_id):
        self.cals[cal] = [e for e in self.cals[cal] if e["id"] != event_id]

    def file_meta(self, fid):
        f = self.files[fid]
        return {"id": fid, "name": f["name"], "mimeType": f["mimeType"], "modifiedTime": f["modifiedTime"]}

    def file_chars(self, fid, mime=None):
        return self.files[fid]["chars"]

    def share_file(self, fid, email, message="", role="reader"):
        self.shared.append((fid, email, message))
        return "perm1"

    def delete_permission(self, fid, perm):
        self.shared = [s for s in self.shared if s[0] != fid] if perm == "perm1" else self.shared


def pevent(id_, date, start, end, title, updated="u0"):
    return {"id": id_, "date": date, "start": start, "end": end, "title": title, "updated": updated, "private": {}, "description": ""}


def make(tmp_path, at="2026-12-21T08:35"):
    g = FakeGoogle()
    clock = {"now": datetime.strptime(at, "%Y-%m-%dT%H:%M")}
    w = LiveWorld("seo_jiwon", tmp_path / "live", g, "primary", "plan", clock=lambda: clock["now"], cache_seconds=0)

    def set_time(hm, date="2026-12-21"):
        clock["now"] = datetime.strptime(f"{date}T{hm}", "%Y-%m-%dT%H:%M")
    return g, w, set_time


def test_calendar_marks_user_blocks_and_reads_only_its_own_plan_events(tmp_path):
    g, w, _ = make(tmp_path)
    t = w.add_task("학위논문 3장 초안", "2026-12-31T18:00", 240, file=LINK)
    g.cals["primary"] = [pevent("p1", "2026-12-21", "13:00", "14:00", "랩 미팅"), pevent("p2", "2026-12-21", "14:00", "16:00", "학위논문 3장 초안")]
    g.cals["plan"] = [dict(pevent("x1", "2026-12-21", "09:00", "10:00", "남이 넣은 일정")),
                      dict(pevent("x2", "2026-12-21", "10:00", "12:00", "3장"), private={"agent": "proactive", "task_id": t["id"]})]
    cal = w.calendar()
    assert cal["primary"][0].get("fixed") and cal["primary"][1].get("task_id") == t["id"] and "fixed" not in cal["primary"][1]
    assert [e["id"] for e in cal["day-plan"]] == ["x2"]
    assert {"p1", "p2", "x2", t["id"]} <= w.known_ids()


def test_write_day_plan_touches_only_the_atom_calendar(tmp_path):
    g, w, set_time = make(tmp_path)
    g.cals["primary"] = [pevent("p1", "2026-12-21", "13:00", "14:00", "랩 미팅")]
    g.cals["plan"] = [dict(pevent("old_done", "2026-12-21", "07:00", "08:00", "지난 칸"), private={"agent": "proactive"}),
                      dict(pevent("old_next", "2026-12-21", "10:00", "11:00", "옛 배치"), private={"agent": "proactive"})]
    before = [dict(e) for e in g.cals["primary"]]
    ids = w.write_day_plan("2026-12-21", [
        {"start": "10:00", "end": "12:00", "title": "3장", "cell": "창의", "task_id": "t_1", "changed": True},
        {"start": "13:00", "end": "14:00", "title": "랩 미팅", "cell": "고정"},
        {"start": "14:00", "end": "16:00", "title": "그대로", "cell": "창의", "changed": False},
    ], "plan_x")
    assert len(ids) == 1 and g.cals["primary"] == before
    plan = {e["id"]: e for e in g.cals["plan"]}
    assert "old_done" in plan and "old_next" not in plan  # what already happened stays, the rest is replaced
    assert plan[ids[0]]["private"] == {"agent": "proactive", "plan_id": "plan_x", "block_id": "b00", "cell": "창의", "task_id": "t_1"}


def test_collector_fires_each_thing_once(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T08:00")
    t = w.add_task("학위논문 3장 초안", "2026-12-31T18:00", 240, file=LINK)
    g.cals["plan"] = [dict(pevent("b1", "2026-12-21", "10:00", "12:00", "3장"), private={"agent": "proactive", "task_id": t["id"]})]
    c = Collector(w)
    assert (c.day_start, c.day_end) == ("08:30", "21:00")  # from the profile's sleep 23:00-07:30
    assert [e["type"] for e in c.poll()] == ["sleep.end"] and c.poll() == []  # what was held during sleep comes back
    set_time("08:31")
    assert [e["type"] for e in c.poll()] == ["day.start", "work.start"] and c.poll() == []
    set_time("09:35")
    up = c.poll()
    assert [(e["type"], e["payload"]["task_id"], e["payload"]["start"]) for e in up] == [("block.upcoming", t["id"], "10:00")]
    set_time("10:01")
    assert c.poll() == [] and (w.run_dir / "file_snapshots.json").exists()
    set_time("10:21")
    stall = c.poll()
    assert [e["type"] for e in stall] == ["activity.stall"] and stall[0]["payload"]["minutes"] == 21
    assert w.activity_for(t["id"])["edited_chars"] == 0 and stall[0]["payload"]["file"] == "3장 초안"
    assert Collector(w).poll() == []  # a restarted collector remembers what it fired
    set_time("21:05")
    assert [e["type"] for e in c.poll()] == ["day.end"]


def test_no_stall_when_the_draft_changed(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T10:00")
    t = w.add_task("학위논문 3장 초안", "2026-12-31T18:00", 240, file=LINK)
    g.cals["plan"] = [dict(pevent("b1", "2026-12-21", "10:00", "12:00", "3장"), private={"agent": "proactive", "task_id": t["id"]})]
    c = Collector(w)
    c.poll()
    g.files[DOC]["chars"] = 1180
    set_time("10:25")
    assert [e["type"] for e in c.poll()] == []
    assert w.activity_for(t["id"])["edited_chars"] == 180


def test_calendar_changes_and_the_silence_gate(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T09:00")
    g.cals["primary"] = [pevent("p1", "2026-12-21", "13:00", "14:00", "랩 미팅")]
    c = Collector(w)
    assert [e["type"] for e in c.poll()] == ["day.start", "sleep.end", "work.start"]  # the first look is the baseline, no change events
    g.cals["primary"][0]["updated"] = "u1"  # saved again, nothing else changed
    set_time("09:05")
    evs = c.poll()
    assert [(e["type"], e["payload"]["fields_changed"]) for e in evs] == [("calendar.synced", ["updated"])]
    r = Bridge(w, "scripted").handle_event(evs[0])
    assert (r.decision, r.gate, r.out) == ("silent", "prefilter", [])  # no model call, nothing shown
    g.cals["primary"][0].update(start="15:00", end="16:00", updated="u2")
    set_time("09:10")
    assert [e["payload"]["fields_changed"] for e in c.poll()] == [["start", "end"]]


def test_held_items_come_back_when_a_fixed_event_ends(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T13:30")
    g.cals["primary"] = [pevent("p1", "2026-12-21", "13:00", "14:00", "랩 미팅"), pevent("p0", "2026-12-21", "09:00", "10:00", "아침 회의")]
    c = Collector(w)
    c.poll()
    w.add_hold({"id": "L1221-90", "ts": "2026-12-21T13:20", "type": "message.received", "payload": {}}, "2026-12-21T14:00", "랩 미팅 중")
    set_time("14:05")
    ended = [e for e in c.poll() if e["type"] == "calendar.ended"]
    assert [e["payload"]["ref"] for e in ended] == ["p1"]  # the morning meeting ended long ago and does not fire
    assert [h["id"] for h in w.attach_holds(ended[0])["payload"]["held"]] == ["L1221-90"]
    assert c.poll() == []


def test_reminder_for_a_finished_task_is_silenced_by_rereading(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T15:30")
    t = w.add_task("발표 자료", "2026-12-21T18:00", 60)
    w.complete_task(t["id"])
    evs = [e for e in Collector(w).poll() if e["type"] == "reminder.due"]
    assert len(evs) == 1
    r = Bridge(w, "scripted").handle_event(evs[0])
    assert (r.decision, r.gate) == ("silent", "reread")


def test_undo_takes_the_plan_out_of_google_and_puts_back_what_it_replaced(tmp_path):
    g, w, set_time = make(tmp_path)
    g.cals["plan"] = [dict(pevent("old_next", "2026-12-21", "10:00", "11:00", "옛 배치"), private={"agent": "proactive", "plan_id": "plan_0"})]
    w.write_day_plan("2026-12-21", [{"start": "10:00", "end": "12:00", "title": "3장", "cell": "창의", "task_id": "t_1"}], "plan_x")
    assert [e["title"] for e in g.cals["plan"]] == ["3장"]
    set_time("09:00")
    assert w.undo_day_plan("plan_x") == 1
    assert [(e["start"], e["title"], e["private"].get("plan_id")) for e in g.cals["plan"]] == [("10:00", "옛 배치", "plan_0")]
    assert w.undo_day_plan("plan_x") is None  # a second press changes nothing


def test_day_plan_goes_to_google_only_after_approval(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T08:31")
    w.add_task("학위논문 3장 초안", "2026-12-31T18:00", 240, importance=0.9)
    g.cals["primary"] = [pevent("p1", "2026-12-21", "13:00", "14:00", "랩 미팅")]
    b = Bridge(w, "scripted")
    r = b.handle_event(Collector(w).poll()[0])
    assert isinstance(r.out[0], Approval) and r.out[0].actions[0]["name"] == "write_calendar"
    assert g.cals["plan"] == []
    b.decide(r.event_id, "approve")
    assert g.cals["plan"] and all(e["private"]["agent"] == "proactive" for e in g.cals["plan"])
    assert [e["title"] for e in g.cals["primary"]] == ["랩 미팅"]


def test_share_goes_through_drive_only_with_a_file_and_an_address(tmp_path):
    g, w, _ = make(tmp_path)
    w.add_task("실험 보고서", "2026-12-23T18:00", 60, file=LINK)
    assert w.share({"path": LINK, "to": "coauthor@example.com", "message": "초안입니다"}) == "share_001"
    assert g.shared == [(DOC, "coauthor@example.com", "초안입니다")]
    assert "기록만" in w.share({"path": "없는 파일.md", "to": "coauthor@example.com", "message": ""})
    assert "기록만" in w.share({"path": "실험 보고서", "to": "공동저자", "message": ""})
    assert len(g.shared) == 1


def test_three_days_of_small_edits_after_a_block_is_the_finishing_loop(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T09:55")
    t = w.add_task("실험 보고서", "2026-12-26T18:00", 120, file=LINK)
    c = Collector(w)
    found = []
    for i, day in enumerate(("2026-12-21", "2026-12-22", "2026-12-23")):
        g.cals["plan"].append(dict(pevent(f"b{i}", day, "10:00", "11:00", "보고서"), private={"agent": "proactive", "task_id": t["id"]}))
        set_time("10:01", day)
        c.poll()
        g.files[DOC]["chars"] += 12  # a few words changed
        set_time("11:05", day)
        found += [e for e in c.poll() if e["type"] == "task.polishing"]
    assert [(e["payload"]["task_id"], e["payload"]["edit_days"]) for e in found] == [(t["id"], 3)]


def test_replies_in_the_gmail_sent_box_count_as_handled(tmp_path):
    g, w, _ = make(tmp_path, "2026-12-21T16:40")

    class Gmail:
        def list_ids(self, query="", limit=30):
            return ["s1"] if "in:sent" in query else []

        def get(self, i):
            return {"id": "mail_s1", "gmail_id": "s1", "from": "나 <me@example.com>", "to": "행정실 <office@example.ac.kr>",
                    "subject": "Re: 장비 현황 제출 요청", "received_at": "2026-12-21T15:00", "body": "제출했습니다."}
    w.gmail = Gmail()
    w.refresh_sent()
    w.inbox.append({"id": "mail_x", "from": "행정실 <office@example.ac.kr>", "subject": "장비 현황 제출 요청",
                    "received_at": "2026-12-21T14:00", "body": "제출해 주세요."})
    assert w.reply_to(w.message("mail_x"))["gmail_id"] == "s1"


def test_a_live_share_is_taken_back_and_dm_lines_survive_a_restart(tmp_path):
    g, w, _ = make(tmp_path)
    w.add_task("학위논문 3장 초안", "2026-12-31T18:00", 240, file=LINK)
    w.set_event({"id": "e12", "ts": "2026-12-21T08:35", "type": "task.polishing", "payload": {}})
    w.share({"path": LINK, "to": "coauthor@example.com", "message": "초안입니다"})
    assert w.undo_sent("e12")["share"] == 1 and g.shared == []
    w.add_dm("공유는 내일 다시 할게요")
    again = LiveWorld("seo_jiwon", w.run_dir, g, "primary", "plan", clock=w.clock, cache_seconds=0)
    assert again.conversation[-1]["text"] == "공유는 내일 다시 할게요"


def test_dm_commands(tmp_path):
    g, w, _ = make(tmp_path, "2026-12-21T09:00")
    c = Collector(w)

    def h(text):
        return commands.handle(text, w, lambda t, p: c._event(w.clock(), t, p), c.poll)

    r = h(f"할 일 추가: 3장 초안 | 마감 12-22 18:00 | 2시간 | 중요 | 파일 <{LINK}>")
    t = w.tasks[0]
    assert (t["title"], t["due"], t["estimate_min"], t["importance"], t["file"]) == ("3장 초안", "2026-12-22T18:00", 120, 0.8, LINK)
    assert "가정" in r.text and not r.events  # the type was not said, so ATOM says what it assumed
    assert "마감" in h("할 일 추가: 제목만").text and len(w.tasks) == 1
    assert t["id"] in h("할 일").text
    evs = h(f"마감 {t['id']} 내일 12:00").events
    assert evs[0]["type"] == "deadline.changed" and evs[0]["payload"]["new_due"] == "2026-12-22T12:00" == w.task(t["id"])["due"]
    evs = h("체크인 졸림 7 피로 6 집중 3").events
    assert evs[0]["type"] == "state.checkin" and w.latest_checkin()["kss"] == 7
    assert h("체크인 졸림 7").events == []
    assert h("계획").events[0]["type"] == "day.start"
    h(f"완료 {t['id']}")
    assert w.task(t["id"])["status"] == "done"
    assert h("안녕") is None
    assert LiveWorld("seo_jiwon", tmp_path / "live", g, "primary", "plan", clock=w.clock).tasks[0]["status"] == "done"  # kept on disk


# ------------------------------------------------------------------ Gmail (read-only)
import base64

from proactive_agent.gmail_api import SCOPES, GmailClient


def _raw(id_, sender, subject, body, extra_headers=(), labels=("INBOX",), ms=1797820080000, html=False):
    data = base64.urlsafe_b64encode(body.encode()).decode().rstrip("=")
    part = {"mimeType": "text/html" if html else "text/plain", "body": {"data": data}}
    return {"id": id_, "threadId": "th" + id_, "internalDate": str(ms), "labelIds": list(labels), "snippet": body[:20],
            "payload": {"mimeType": "multipart/alternative", "parts": [part],
                        "headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}, *extra_headers]}}


class FakeGmailSession:
    def __init__(self, mails):
        self.mails = {m["id"]: m for m in mails}

    def get(self, url, params=None, timeout=None):
        if url.endswith("/messages"):
            return Res({"messages": [{"id": i} for i in reversed(list(self.mails))]})
        return Res(self.mails[url.rsplit("/", 1)[1]])


def test_gmail_is_read_only_and_maps_a_message():
    assert SCOPES == ["https://www.googleapis.com/auth/gmail.readonly"]
    s = FakeGmailSession([
        _raw("m1", "행정실 <office@example.ac.kr>", "장비 현황 제출 요청", "12월 23일까지 제출해 주세요."),
        _raw("m2", "News <newsletter@example.com>", "이번 주 소식", "<p>안녕하세요 <b>소식</b></p><style>x{}</style>", html=True,
             extra_headers=[{"name": "List-Unsubscribe", "value": "<mailto:u@example.com>"}]),
    ])
    g = GmailClient(session=s)
    assert g.list_ids() == ["m2", "m1"]
    m1, m2 = g.get("m1"), g.get("m2")
    assert (m1["id"], m1["subject"], m1["body"], m1["bulk"]) == ("mail_m1", "장비 현황 제출 요청", "12월 23일까지 제출해 주세요.", False)
    assert m1["received_at"] == "2026-12-21T11:28"
    assert m2["bulk"] and m2["body"] == "안녕하세요 소식"


def test_new_mail_becomes_an_event_and_bulk_mail_is_silenced_without_the_model(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T11:00")
    s = FakeGmailSession([_raw("old", "a@example.com", "예전 메일", "이미 와 있던 메일")])
    w.gmail = GmailClient(session=s)
    c = Collector(w)
    assert [e for e in c.poll() if e["type"] == "message.received"] == []  # mail already there is not brought up
    s.mails["m1"] = _raw("m1", "행정실 <office@example.ac.kr>", "장비 현황 제출 요청", "제출해 주세요.")
    s.mails["m2"] = _raw("m2", "no-reply@shop.example.com", "주문 안내", "배송이 시작되었습니다.")
    set_time("11:30")
    evs = [e for e in c.poll() if e["type"] == "message.received"]
    assert [e["payload"]["message_id"] for e in evs] == ["mail_m1", "mail_m2"]
    assert w.message("mail_m1")["subject"] == "장비 현황 제출 요청" and "mail_m1" in w.known_ids()
    r = Bridge(w, "scripted").handle_event(evs[1])
    assert (r.decision, r.gate, r.out) == ("silent", "prefilter", [])
    set_time("11:31")
    assert [e for e in c.poll() if e["type"] == "message.received"] == []  # each mail once


def test_collector_handles_post_midnight_day_end(tmp_path):
    g, w, set_time = make(tmp_path, "2026-12-21T11:05")
    w.profile["sleep"] = {"start": "02:30", "end": "10:00"}
    c = Collector(w)
    assert (c.day_start, c.day_end) == ("11:00", "00:30")
    assert "day.start" in [e["type"] for e in c.poll()]
    set_time("23:30", "2026-12-21")
    assert "day.end" not in [e["type"] for e in c.poll()]
    set_time("00:35", "2026-12-22")
    evs = [e for e in c.poll() if e["type"] == "day.end"]
    assert len(evs) == 1 and evs[0]["payload"]["date"] == "2026-12-21"
