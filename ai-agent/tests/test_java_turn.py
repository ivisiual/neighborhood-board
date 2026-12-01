"""Internal HTTP contract with a synthetic Java peer; no Java deployment required."""
import json
import os
import threading
import unittest
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from agent_api import create_app


class InternalHTTP(unittest.TestCase):
    def test_draft_resume_and_revoke_over_http(self):
        observed = []
        confirmed = False
        revoked = False
        now = datetime.now(timezone.utc)
        item = dict(offerId="o1",title="番茄牛腩饭",slots=["dinner"],
                    unitPriceFen=1800,remainingQty=8,serviceDate=now.date().isoformat(),
                    cutoffAt=(now+timedelta(hours=2)).isoformat())

        class Peer(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_tool(self):
                observed.append((self.command,self.path,self.headers.get("Authorization"),
                                 self.headers.get("X-Delegation-Token"),self.headers.get("Idempotency-Key")))
                status = 200
                if revoked:
                    status, payload = 403, {"code":"MEMBER_REVOKED"}
                elif self.path == "/internal/tools/offers":
                    payload = {"items":[item]}
                elif self.path == "/internal/tools/order-drafts" and self.command == "POST":
                    fields = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    payload = {**item, **fields, "draftId":"d1", "totalFen":3600,
                               "expiresAt":(now+timedelta(minutes=10)).isoformat(),
                               "pickupNote":"演示公共地点", "source":"agent","termsVersion":1}
                elif self.path == "/internal/tools/my-orders?draftId=d1":
                    orders = [{"draftId":"d1","orderId":"ord-1","status":"SUBMITTED",
                               "totalFen":3600,"memberPrivateNote":"never forward"}] if confirmed else []
                    payload = {"items":orders}
                else:
                    status, payload = 404, {}
                self.send_response(status)
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(json.dumps(payload).encode())

            do_GET = handle_tool
            do_POST = handle_tool

        with TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1",0), Peer) as server:
            worker = threading.Thread(target=server.serve_forever,daemon=True)
            worker.start()
            try:
                settings = {"AGENT_MODE":"java","AGENT_DATA_DIR":tmp,"LLM_PROVIDER":"mock",
                            "JAVA_BASE_URL":f"http://127.0.0.1:{server.server_port}",
                            "JAVA_SERVICE_TOKEN":"outbound-for-java-test","AGENT_SERVICE_TOKEN":"inbound-for-agent-test"}
                with patch.dict(os.environ, settings, clear=True), TestClient(create_app()) as client:
                    def turn(mid, **args):
                        return client.post("/internal/v1/turns", json={"communityId":"c","memberId":"m",
                            "conversationId":"thread","messageId":mid,**args},
                            headers={"Authorization":"Bearer inbound-for-agent-test","X-Delegation-Token":"delegated"})

                    first = turn("1",text="帮我订番茄牛腩饭两份")
                    self.assertEqual(first.json()["draft"]["totalFen"],3600)
                    self.assertEqual(turn("1",text="帮我订番茄牛腩饭两份").json()["draft"], first.json()["draft"])
                    self.assertEqual(turn("2",event="order_result",draftId="d1").json()["orders"],[])
                    confirmed = True  # Simulate the resident confirming in Java, independently of Python.
                    order = turn("3",event="order_result",draftId="d1").json()["orders"][0]
                    self.assertEqual(order["orderId"],"ord-1")
                    self.assertNotIn("memberPrivateNote",order)
                    revoked = True
                    self.assertEqual(turn("4",event="order_result",draftId="d1").json()["code"],"MEMBER_REVOKED")
                    writes = [r for r in observed if r[0]=="POST"]
                    self.assertEqual([r[1] for r in writes],["/internal/tools/order-drafts"]*2)
                    self.assertEqual(writes[0][4],writes[1][4])
                    self.assertTrue(all(r[2:4]==("Bearer outbound-for-java-test","delegated") for r in observed))
            finally:
                server.shutdown()
                worker.join()
