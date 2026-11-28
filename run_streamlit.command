#!/usr/bin/env bash
# 파워링크 노출순위 RPA — macOS 더블클릭 실행 파일
#
# Finder 에서 이 파일을 더블클릭하면 터미널이 열리고 앱이 뜹니다(브라우저 자동으로 열림).
# 끄려면 열린 터미널 창에서 Ctrl+C 를 누르거나 창을 닫으세요.
#
# 실제 실행은 run_streamlit.sh 가 합니다. 이 파일은 그걸 불러 주기만 합니다 —
# 실행 방식을 고칠 때는 run_streamlit.sh 만 고치면 됩니다.
#
# 처음 더블클릭할 때 "확인되지 않은 개발자" 경고가 뜨면: 파일을 우클릭 → 열기 → 열기.
# (인터넷에서 받은 파일에 붙는 macOS 보안 표시 때문이며, 한 번만 하면 됩니다.)

cd "$(dirname "$0")" || exit 1

chmod +x run_streamlit.sh 2>/dev/null   # 압축을 풀면 실행 권한이 빠지는 경우가 있다
./run_streamlit.sh
status=$?

# 오류로 끝났으면 메시지를 읽을 수 있게 창을 바로 닫지 않는다.
if [ "$status" -ne 0 ]; then
    echo
    read -r -p "오류로 종료됐습니다. 위 메시지를 확인한 뒤 Enter 를 누르면 창이 닫힙니다." _
fi
exit "$status"
