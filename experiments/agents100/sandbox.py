import json
import subprocess
import sys
import tempfile
from pathlib import Path


def execute(source, variables):
    tool = Path(__file__).with_name("python_tool.py").resolve()
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryFile() as out:
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(tool)],
                cwd=work,
                env={"LC_ALL": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1"},
                input=json.dumps(dict(source=source, variables=variables)).encode(),
                stdout=out,
                stderr=subprocess.PIPE,
                timeout=10,
                close_fds=True,
            )
        except subprocess.TimeoutExpired:
            return {"error": "Python time limit"}
        if result.returncode:
            if result.returncode < 0:
                return {"error": "Python resource limit"}
            raise RuntimeError(result.stderr.decode(errors="replace")[-400:])
        out.seek(0)
        try:
            data = json.loads(out.read(32769))
            if type(data) is dict and set(data) in ({"answer"}, {"error"}):
                return data
        except (ValueError, RecursionError):
            pass
        return {"error": "invalid Python tool output"}


if __name__ == "__main__":
    for code in [
        "import itertools, math; answer=[math.sqrt(4)]",
        'answer=open("/etc/hosts").read()',
        'import os; answer=os.listdir("/")',
        "import os; answer=os.fork()",
        "answer=6+foo",
    ]:
        print(execute(code, {"foo": 3}))
