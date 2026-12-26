#!/bin/zsh
cd "$(dirname "$0")" || exit 1
python3 ./save_bench_results.py "$@"
status=$?
echo
if [[ $status -eq 0 ]]; then
  echo "벤치 결과 저장이 끝났습니다."
elif [[ $status -eq 2 ]]; then
  echo "저장할 벤치 결과가 아직 없습니다."
else
  echo "저장 중 오류가 발생했습니다. (종료 코드: $status)"
fi
echo "아무 키나 누르면 창이 닫힙니다."
read -k 1 -s
echo
exit $status
