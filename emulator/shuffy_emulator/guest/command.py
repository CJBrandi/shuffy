"""Stands in for systemctl, pinctrl and the like: asks the emulator, prints its answer."""

import json
import os
import socket
import sys


def main() -> int:
    port, token = os.environ["SHUFFY_EMU"].split(":")
    size = len(sys.stdin.buffer.read()) if sys.argv[1] == "aplay" and sys.argv[-1] == "-" else 0
    with socket.create_connection(("127.0.0.1", int(port))) as s:
        s.sendall(json.dumps({"token": token, "op": "command", "argv": sys.argv[1:], "size": size}).encode() + b"\n")
        answer = json.loads(s.makefile("rb").readline())
    print(answer["text"], end="", file=sys.stderr if answer["code"] else sys.stdout)
    return answer["code"]


if __name__ == "__main__":
    sys.exit(main())
