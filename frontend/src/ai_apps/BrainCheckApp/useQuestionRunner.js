import { useCallback, useEffect, useRef, useState } from 'react';

// 문항을 하나씩 보여 주고 답을 모으는 공통 진행기. 규칙 찾기·색 글자 집중·도형 회전이 함께 씁니다.
// 세 게임 모두 "문항 → 제한 시간 → 답 하나"라는 같은 흐름이라, 타이머·중복 방지·연습 피드백을 한곳에서 처리합니다.
//
// practice가 true면(연습 라운드) 답할 때마다 멈추고 explain(문항, 고른 답)이 만든 피드백을 보여 준 뒤,
// 사용자가 「다음」을 눌러야 넘어갑니다. 연습 문항에는 정답(answer)이 들어 있어 화면에서 바로 판정할 수 있습니다.
// limit이 null이면 제한 시간이 없습니다(틀린 문제 다시 풀기, 설계서 §21).
export default function useQuestionRunner({ items, limit, practice = false, explain, onFinish }) {
  const [index, setIndex] = useState(0);
  const [left, setLeft] = useState(limit);
  const [feedback, setFeedback] = useState(null); // { correct, text } | null
  const answers = useRef([]);
  const correctCount = useRef(0);
  const shownAt = useRef(performance.now());

  const finishOrNext = useCallback(
    (i) => {
      if (i + 1 >= items.length) {
        onFinish(answers.current, { correct: correctCount.current, total: items.length });
        return;
      }
      setIndex(i + 1);
    },
    [items.length, onFinish]
  );

  const choose = useCallback(
    (choice) => {
      const q = items[index];
      // 빠른 두 번 클릭이나 시간 초과와 클릭이 겹쳐도 한 문항에는 답을 하나만 남깁니다(서버가 중복을 거절하므로).
      if (feedback || answers.current.some((a) => a.index === q.index)) return;
      const rt = Math.min(60000, Math.round(performance.now() - shownAt.current));
      answers.current = [...answers.current, { index: q.index, choice, rt_ms: rt }];
      if (practice) {
        const correct = choice === q.answer;
        if (correct) correctCount.current += 1;
        setFeedback({ correct, text: explain(q, choice) });
        return;
      }
      finishOrNext(index);
    },
    [explain, feedback, finishOrNext, index, items, practice]
  );

  const next = useCallback(() => {
    setFeedback(null);
    finishOrNext(index);
  }, [finishOrNext, index]);

  useEffect(() => {
    // 문항이 바뀔 때마다 시계를 새로 겁니다. 시간이 다 되면 -1(시간 초과)로 넘어갑니다.
    // 연습 피드백을 보는 동안에는 시계를 멈춥니다.
    if (feedback) return undefined;
    shownAt.current = performance.now();
    if (limit === null) return undefined; // 시계를 걸지 않으면 시간 초과도 생기지 않습니다
    setLeft(limit);
    const tick = setInterval(() => {
      const remain = limit - (performance.now() - shownAt.current);
      if (remain <= 0) {
        clearInterval(tick);
        choose(-1);
      } else {
        setLeft(remain);
      }
    }, 100);
    return () => clearInterval(tick);
    // choose는 index와 함께 바뀌므로 index·feedback만 기준으로 다시 겁니다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [index, feedback]);

  return { index, q: items[index], ratio: limit === null ? null : Math.max(0, left / limit), choose, feedback, next };
}
