# make_webui.py - 호환 웹 화면(LCA_SERVER와 같은 화면)을 llama-server --path 폴더에 index.html로 만든다.
# 사용: %PY% tools\make_webui.py C:\llm\webui   ->  llama-server ... --path C:\llm\webui
# index.html은 메모장으로 열지 않는다(DRM). 화면이 깨지면 이 명령을 다시 실행해 새로 만든다.
import sys, pathlib

src = pathlib.Path(__file__).resolve().parent / "webui" / "index.html.dat"
data = src.read_bytes()
if b"\x00" in data or not data.lstrip().startswith(b"<!doctype html>"):
    sys.exit(f"원본 화면 파일을 읽을 수 없음 (DRM 암호화 의심): {src}")
out = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "webui")
out.mkdir(parents=True, exist_ok=True)
(out / "index.html").write_bytes(data)
print("ok", out / "index.html")
