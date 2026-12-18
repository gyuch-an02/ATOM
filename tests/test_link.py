"""Linking the user's own Google Calendar in the DM (old ATOM gcal.link / transport.calendar_link)."""

from datetime import datetime, timedelta

from slack_app import setup

NOW = datetime(2026, 12, 18, 10, 0, tzinfo=setup.KST)
ME, OTHER = "U1", "U2"


class Res:
    def __init__(self, status=200, body=None):
        self.status_code, self.body = status, body or {}

    def json(self):
        return self.body

    def raise_for_status(self):
        if self.status_code >= 300:
            raise RuntimeError(self.status_code)


class FakeGoogle:
    """Calendars the service account can read, with their events; calendars and ACLs it made."""

    def __init__(self):
        self.shared: dict[str, list] = {}
        self.made: dict[str, list] = {}

    def get(self, url, params=None, timeout=None):
        if url.endswith("/users/me/calendarList"):
            return Res(body={"items": [{"id": c, "summary": setup.PLAN_NAME} for c in self.made]})
        if url.endswith("/acl"):
            cid = url.split("/calendars/")[1].split("/")[0].replace("%40", "@")
            return Res(body={"items": self.made.get(cid, [])})
        cid = url.split("/calendars/")[1].split("/")[0].replace("%40", "@")
        if cid not in self.shared:
            return Res(404)
        return Res(body={"items": self.shared[cid]})

    def post(self, url, params=None, json=None, timeout=None):
        if url.endswith("/calendars"):
            cid = f"plan{len(self.made)}@group.calendar.google.com"
            self.made[cid] = []
            return Res(body={"id": cid})
        cid = url.split("/calendars/")[1].split("/")[0].replace("%40", "@")
        self.made[cid].append(json)
        return Res(body={})


def linker(tmp_path, g, now=NOW):
    clock = {"now": now}
    lk = setup.Linker(g, "atom@sa.iam.gserviceaccount.com", tmp_path / "links.json", lambda: clock["now"])
    return lk, clock


def test_slack_address_needs_only_the_share(tmp_path):
    g = FakeGoogle()
    lk, _ = linker(tmp_path, g)
    text, buttons = lk.connect(ME, "", "me@school.ac.kr")
    assert "atom@sa.iam.gserviceaccount.com" in text and buttons[0][0] == "atom_link_start"
    assert lk.linked(ME) is None
    g.shared["me@school.ac.kr"] = [{"summary": "랩미팅"}]
    text, buttons = lk.connect(ME, "", "me@school.ac.kr")  # 공유했어요
    assert "연결했어요" in text and "7일 일정 1개" in text and buttons[0][0] == "atom_plan_create"
    assert lk.linked(ME)["calendar"] == "me@school.ac.kr"


def test_typed_address_needs_an_event_the_calendar_made(tmp_path):
    g = FakeGoogle()
    lk, _ = linker(tmp_path, g)
    assert setup.link_request("<mailto:me@gmail.com|me@gmail.com>") and setup.link_request("캘린더 연결해 주세요")
    assert not setup.link_request("me@gmail.com에게 보내줘")
    text, buttons = lk.connect(ME, "<mailto:me@gmail.com|me@gmail.com>", None)
    code = text.split("`")[1]
    assert code.startswith("ATOM-") and buttons[0][0] == "atom_link_verify"
    assert "읽을 수 없어요" in lk.verify(ME)[0]  # not shared yet
    g.shared["me@gmail.com"] = [{"summary": code, "organizer": {"self": False}}]  # an invitation can carry any title
    assert "찾지 못했어요" in lk.verify(ME)[0]
    g.shared["me@gmail.com"].append({"summary": code, "organizer": {"self": True}})
    assert "연결했어요" in lk.verify(ME)[0]
    assert lk.linked(ME)["calendar"] == "me@gmail.com"
    assert "이미 다른 분이" in lk.connect(OTHER, "me@gmail.com", None)[0]


def test_code_expires_after_15_minutes(tmp_path):
    g = FakeGoogle()
    lk, clock = linker(tmp_path, g)
    code = lk.connect(ME, "me@gmail.com", None)[0].split("`")[1]
    g.shared["me@gmail.com"] = [{"summary": code, "organizer": {"self": True}}]
    clock["now"] = NOW + timedelta(minutes=16)
    assert "확인 시간이 지났어요" in lk.verify(ME)[0]
    assert lk.linked(ME) is None


def test_plan_calendar_made_once_and_shared_with_the_user(tmp_path):
    g = FakeGoogle()
    lk, _ = linker(tmp_path, g)
    assert "먼저 내 캘린더를" in lk.plan_reply(ME)[0]
    g.shared["me@school.ac.kr"] = []
    lk.connect(ME, "", "me@school.ac.kr")
    assert "공유했어요" in lk.plan_reply(ME)[0]
    plan = lk.linked(ME)["plan"]
    assert g.made[plan] == [{"role": "owner", "scope": {"type": "user", "value": "me@school.ac.kr"}}]
    lk.connect(ME, "", "me@school.ac.kr")  # read again: the link is redone, the plan calendar is reused
    lk.plan_reply(ME)
    assert lk.linked(ME)["plan"] == plan and len(g.made) == 1
    assert (tmp_path / "links.json").stat().st_mode & 0o777 == 0o600


def test_survey_modal_gives_the_same_record_as_the_chat(tmp_path):
    import json

    from proactive_agent.onboarding import ITEMS, PREF_CHOICES, USERS, VOICE_CHOICES, write_user

    view = setup.survey_view()
    assert len(view["blocks"]) <= 100 and len(view["title"]["text"]) <= 24
    for b in view["blocks"]:
        for o in b.get("element", {}).get("options", []):
            assert len(o["text"]["text"]) <= 75 and o["value"]
    rec = json.loads((USERS / "seo_jiwon" / "onboarding.json").read_text(encoding="utf-8"))
    kinds = {str(it.no): it.kind for it in ITEMS}

    def pick(v):
        return {"val": {"selected_option": {"value": v}}}

    state = {k: {"val": {"value": rec[k]}} for k in ("name", "role", "goal")}
    for k, a in rec["answers"].items():
        if kinds[k] == "sleep":
            state[k], state[k + "_wake"] = {"val": {"selected_time": a["sleep"]}}, {"val": {"selected_time": a["wake"]}}
        elif kinds[k] in ("pref", "voice"):
            keys = [c for c, _ in (PREF_CHOICES if kinds[k] == "pref" else VOICE_CHOICES)]
            state[k] = pick(str(keys.index(a) + 1))
        elif kinds[k] == "yesno":
            state[k] = pick("1" if a else "2")
        elif kinds[k] == "peak":
            state[k] = pick(f"{a['start']} {a['end']}")
        else:
            state[k] = pick(str(a))
    s, errors = setup.survey_take(state)
    assert errors == {} and s.done
    assert s.record("me")["answers"] == rec["answers"]
    assert write_user(s.record("me"), tmp_path)["dims"] == json.loads((USERS / "seo_jiwon" / "profile.json").read_text(encoding="utf-8"))["dims"]

    del state["38"]  # the peak window may be left empty
    assert setup.survey_take(state)[0].values["38"] is None
    state["34_wake"] = {"val": {"selected_time": "23:10"}}  # 20 minutes of sleep
    assert "34" in setup.survey_take(state)[1]
