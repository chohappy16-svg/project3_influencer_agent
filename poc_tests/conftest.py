"""
[InfluenceOps] poc_tests/conftest.py
==============================================================================
pytest 실행 시 오프라인 테스트 환경에서 불필요한 외부 LangSmith 네트워크 전송 로그가
출력되지 않도록 트레이싱 환경변수를 안전하게 비활성화합니다.
==============================================================================
"""

import os

os.environ["LANGCHAIN_TRACING_V2"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"
