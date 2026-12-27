"""A server that stands for both models. What it writes shows what it was asked for."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SAID = "um can you send me the report by friday no wait thursday end of day"
ANSWER = "The report goes to Anna on Thursday."  # which is only an answer if it has been dictated
CLEAN = "Can you send me the report by Thursday end of day?"


class Server(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, body, kind="application/json"):
        self.send_response(200)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(b'{"data": []}')

    def do_POST(self):
        asked = self.rfile.read(int(self.headers["content-length"]))
        if self.path.endswith("transcriptions"):
            return self._send(json.dumps({"text": SAID}).encode())
        told, said = (json.loads(asked)["messages"][n]["content"] for n in (0, -1))
        reply = CLEAN
        if said.startswith("<text>"):  # a saved rewrite
            reply = "SHORT" if "make it shorter" in told.lower() else "EDITED " + said.removeprefix("<text>\n").removesuffix("\n</text>").upper()
        if "<instruction>" in said:  # editing by voice: answer with proof of what arrived
            reply = "EDITED " + said.split("<selected_text>\n")[1].split("\n</selected_text>")[0].upper() if "<selected_text>" in said else "WRITTEN"
        if said.startswith("Task: "):  # a question about what was dictated
            reply = "yes" if said.startswith("Task: CHECK") else f"{ANSWER} [1]"
        self._send(b"data: " + json.dumps({"choices": [{"delta": {"content": reply}}]}).encode() + b"\n\ndata: [DONE]\n\n", "text/event-stream")


def serve() -> str:
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}/v1"
