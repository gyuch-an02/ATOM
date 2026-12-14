import unittest
from datetime import datetime
from unittest.mock import patch, MagicMock

from cogshield import gcal
from cogshield.engine import conflicts
from cogshield.transport import APP, TEAM, handle
from cogshield.workflow import database


class GoogleCalendar(unittest.TestCase):
    def test_busy(self):
        start = datetime(2026,12,15,tzinfo=gcal.KST)
        calendar = {"busy":[
            {"start":"2026-12-14T14:30:00Z","end":"2026-12-14T16:00:00Z"},
            {"start":"2026-12-15T00:30:01Z","end":"2026-12-15T01:59:01Z"}]}
        data = {"calendars":{"id":calendar}}
        self.assertEqual(gcal.busy_minutes(data,"id",start),[[0,60],[570,660]])
        calendar["errors"] = [{"reason":"notFound"}]
        with self.assertRaises(ValueError):
            gcal.busy_minutes(data,"id",start)

    def test_slack_calendar(self):
        db = database(":memory:")
        self.addCleanup(db.close)
        payload = dict(api_app_id=APP,team_id=TEAM,user_id="U1",trigger_id="1",
                       command="/cogshield",text="calendar")
        env = dict(type="slash_commands",payload=payload)
        private = MagicMock()
        (private/"calendar.json").read_text.return_value = gcal.json.dumps(
            {"calendar_id":"id","slack_user_id":"U1"})
        with patch.object(gcal,"PRIVATE",private), patch("google.oauth2.service_account.Credentials.from_service_account_file") as credentials, \
             patch("google.auth.transport.requests.AuthorizedSession") as session, patch.dict("os.environ",COG_MODE="offline",COG_ALLOWED_CALENDAR="id"):
            payload["user_id"]="U2"
            self.assertIn("조회할 수 없습니다",handle(db,env)["text"])
            credentials.assert_not_called()
            payload["user_id"]="U1"
            with patch.dict("os.environ",COG_ALLOWED_CALENDAR="other"):
                with self.assertRaises(PermissionError):
                    gcal.calendar_plan("U1")
                credentials.assert_not_called()
                session.assert_not_called()
            response=session.return_value.__enter__.return_value.post.return_value
            response.json.return_value={"calendars":{"id":{"busy":[]}}}
            with patch("cogshield.gcal.busy_minutes",return_value=[[540,720]]) as busy:
                result=handle(db,env)
                busy.assert_called_once()
            self.assertIn("Google Calendar",result["text"])
            self.assertNotIn("회의",result["text"])
            trace=gcal.json.loads(db.execute("SELECT payload FROM traces").fetchone()[0])
            for block in trace["plan"]["blocks"]:
                self.assertFalse(conflicts(block,[540,720]))
