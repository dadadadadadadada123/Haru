"""Visual Studio에서 F5로 Streamlit 앱을 실행하기 위한 시작 스크립트."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> int:
    project_root = Path(__file__).resolve().parent
    os.chdir(project_root)

    # Streamlit CLI에 `streamlit run app.py`와 동일한 인자를 전달한다.
    sys.argv = ["streamlit", "run", "app.py"]

    from streamlit.web import cli as stcli

    return stcli.main()


if __name__ == "__main__":
    raise SystemExit(main())
