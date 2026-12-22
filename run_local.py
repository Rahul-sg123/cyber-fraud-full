"""Run both local services in one process, with one Ctrl+C lifecycle."""
import socket
import threading
from contextlib import closing

import uvicorn
from werkzeug.serving import make_server

from cloud_api import app as api
from cyberguard import app, initialize


def main(web_port=5173, api_port=8080):
    host = "127.0.0.1"
    with closing(socket.socket()) as listener:
        try:
            listener.bind((host, api_port))
        except OSError as exc:
            raise SystemExit(f"Cannot start API on port {api_port}. Stop any existing API first. {exc}")
        with make_server(host, web_port, app, threaded=True) as web:
            initialize(app.config["DATABASE"])
            server = uvicorn.Server(uvicorn.Config(api, host=host, port=api_port))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                while not server.started and thread.is_alive():
                    thread.join(0.1)
                if not server.started:
                    raise SystemExit("Intelligence API failed to start. Check the error above.")
                print(f"Website: http://127.0.0.1:{web_port}", flush=True)
                print(f"API:     http://127.0.0.1:{api_port}/docs", flush=True)
                print("Press Ctrl+C to stop both services.", flush=True)
                web.timeout = 0.5
                while thread.is_alive():
                    web.handle_request()
                raise SystemExit("Intelligence API stopped unexpectedly.")
            except KeyboardInterrupt:
                print("Stopping CyberGuard...")
            finally:
                server.should_exit = True
                thread.join(15)


if __name__ == "__main__":
    main()
