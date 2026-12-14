import unittest
from unittest.mock import patch,MagicMock
from pathlib import Path
import os, sys
from scripts import activate
from cogshield.transport import APP,TEAM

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
        with patch.dict(sys.modules,{"requests":req,"websocket":ws}),patch.dict(os.environ,{},clear=True),patch("cogshield.engine.decide",return_value={"mode":"deepagents","decision":"PROPOSE","plan":{"id":"rest"},"calls":["routine","tasks","profile","calendar","candidates"]}) as model:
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

    def test_model_validation(self):
        from cogshield.engine import decide, sample, ProposalError
        module=MagicMock()
        def agent(*,tools,**kwargs):
            for tool in tools[:count]:
                tool()
            return MagicMock(invoke=lambda *args: {"messages":[MagicMock(content=raw)]})
        module.create_deep_agent.side_effect=agent
        with patch.dict(sys.modules,{"deepagents":module}),patch.dict(os.environ,COG_MODEL="openai:gpt-5.4-mini"):
            for count,raw,error in [
                (4,"{}","missing tools: compare_plans"),
                (5,"secret","invalid model JSON"),
                (5,'{"candidate_id":"secret"}',"invalid candidate_id"),
            ]:
                with self.assertRaisesRegex(ProposalError,"^"+error+"$"):
                    decide(sample("demo"),True)

    def test_first_setup_survives_model_failure(self):
        from tempfile import TemporaryDirectory
        from cogshield.engine import ProposalError
        with TemporaryDirectory() as directory:
            env=Path(directory)/"bot.env"
            env.write_text("COG_MODEL=openai:gpt-5.4-mini\nOPENAI_API_KEY=\n")
            env.chmod(0o600)
            unit=Path(directory)/"service"
            unit.write_text(f"ExecStart={activate.ROOT}/.venv/bin/python -u -m cogshield.transport --deep")
            with patch.multiple(activate,CONFIG=env,UNIT=unit), \
                 patch.dict(os.environ,{},clear=True),patch("sys.stdin.isatty",return_value=True), \
                 patch("os.umask"),patch("os.chdir"),patch("subprocess.run",return_value=MagicMock(returncode=1)), \
                 patch("getpass.getpass",side_effect=["dummy","dummy-bot","dummy-app"]) as prompt, \
                 patch("scripts.activate.verify",side_effect=ProposalError("invalid candidate_id")):
                for _ in range(2):
                    with self.assertRaisesRegex(RuntimeError,"Deep Agents: invalid candidate_id"):
                        activate.main()
                self.assertEqual(prompt.call_count,3)
                self.assertEqual(env.stat().st_mode & 0o777,0o600)
