import unittest
from unittest.mock import patch,MagicMock
from pathlib import Path
import os, sys
import activate
from transport import APP,TEAM

class Activation(unittest.TestCase):
    def test_selection(self):
        with patch.object(Path,"exists",return_value=False), patch.dict(os.environ,{},clear=True):
            for option,key in [("1","ANTHROPIC_API_KEY"),("2","GOOGLE_API_KEY")]:
                with patch("builtins.input",return_value=option),patch("getpass.getpass",side_effect=["dummy","dummy-bot","dummy-app"]):
                    conf=activate.config(Path("test.env"))
                    self.assertEqual(conf[key],"dummy")
                    self.assertNotIn("OPENAI_API_KEY",conf)

    def test_handshake(self):
        import json
        req,ws=MagicMock(),MagicMock()
        req.post.return_value.json.side_effect=[dict(ok=True,team_id=TEAM,bot_id="B"),dict(ok=True,url="unused")]
        ws.create_connection.return_value.recv.return_value=json.dumps({"type":"hello","connection_info":{"app_id":APP}})
        with patch.dict(sys.modules,{"requests":req,"websocket":ws}),patch.dict(os.environ,{},clear=True),patch("engine.decide",return_value={"mode":"deepagents","decision":"PROPOSE","plan":{"id":"rest"},"calls":["routine","tasks","profile","calendar","candidates"]}) as model:
            with patch("builtins.print"):
                activate.verify({"SLACK_BOT_TOKEN":"dummy","SLACK_APP_TOKEN":"dummy"})
            model.assert_called_once()
            ws.create_connection.return_value.close.assert_called_once()
    def test_wrong_team(self):
        req,ws=MagicMock(),MagicMock()
        req.post.return_value.json.return_value=dict(ok=True,team_id="wrong",bot_id="B")
        with patch.dict(sys.modules,{"requests":req,"websocket":ws}),self.assertRaisesRegex(RuntimeError,"Unexpected Slack"):
            activate.verify({"SLACK_BOT_TOKEN":"dummy"})
        ws.create_connection.assert_not_called()
