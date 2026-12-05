"""可复位示例服务（my-shop）：提供业务首页与只读版本探针 /version。"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

APP_VERSION = os.getenv("APP_VERSION", "v1.0")
GIT_COMMIT = os.getenv("GIT_COMMIT", "unknown")
IMAGE_DIGEST = os.getenv("IMAGE_DIGEST", "unknown")
INSTANCE_ID = os.getenv("INSTANCE_ID", "instance-1")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/version":
            payload = {
                "instance_id": INSTANCE_ID,
                "app_version": APP_VERSION,
                "git_commit": GIT_COMMIT,
                "image_digest": IMAGE_DIGEST,
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"my-shop {APP_VERSION} ({INSTANCE_ID})".encode("utf-8"))

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    port = int(os.getenv("PORT", "8000"))
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
