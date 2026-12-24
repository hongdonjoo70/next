// =========================================================
// CareerMate 계산 · 그림 (원래 CareerMate 앱과 같은 방식)
// - 점수 계산 → 6가지 유형 % (합계 100)
// - 1순위 유형의 직업 20개에 '맞는 정도(%)' 매기기
// - 육각형 그래프(SVG 글자), 어울리는 이유, 결과 복사 글, 결과 이미지(PNG)
// =========================================================

import { JOBS, QUESTIONS, TYPES, TYPE_ORDER, jobImg, typeImg } from './data.js';

// 답(1~5점) 36개 → 유형별 % 와 순위
export function scoreAnswers(answers) {
  const raw = { R: 0, I: 0, A: 0, S: 0, E: 0, C: 0 };
  QUESTIONS.forEach((q, i) => {
    raw[q.type] += answers[i] || 0;
  });

  // 퍼센트로 바꾸기 (6개를 합치면 100%)
  const sum = TYPE_ORDER.reduce((a, t) => a + raw[t], 0) || 1;
  const pct = {};
  let used = 0;
  const parts = TYPE_ORDER.map((t) => {
    const exact = (raw[t] / sum) * 100;
    pct[t] = Math.floor(exact);
    used += pct[t];
    return { t, rest: exact - pct[t] };
  });
  // 반올림 때문에 100%가 안 되면 남은 만큼 나눠주기
  parts.sort((a, b) => b.rest - a.rest);
  for (let i = 0; i < 100 - used; i += 1) pct[parts[i].t] += 1;

  // 점수 높은 순서 (같으면 R-I-A-S-E-C 순)
  const ranking = [...TYPE_ORDER].sort((a, b) => raw[b] - raw[a]);
  return buildResult(pct, ranking.join(''));
}

// % 와 순위만 있으면 결과 전체를 다시 만들 수 있어요 (저장된 기록 다시 보기에도 써요)
export function buildResult(pct, rankingText) {
  const ranking = rankingText.split('');
  const top1 = ranking[0];
  const top2 = ranking[1];
  const best = (pct[top1] + pct[top2]) || 1;
  const jobs = JOBS.filter((j) => j.code[0] === top1)
    .map((j) => {
      const mine = pct[j.code[0]] + pct[j.code[1]];
      const match = Math.min(99, Math.round(60 + (mine / best) * 39));
      return { ...j, match };
    })
    .sort((a, b) => b.match - a.match);
  return { pct, ranking, top1, top2, jobs };
}

// 이 직업이 나와 어울리는 이유
export function whyText(result, job) {
  const { pct, ranking, top1, top2 } = result;
  const a = job.code[0];
  const b = job.code[1];
  let why = a === top1
    ? `나의 1순위인 ${TYPES[a].name}(${pct[a]}%)이 이 직업의 중심 성향과 같아요. `
    : `이 직업의 중심 성향은 ${TYPES[a].name}이에요. 나의 ${TYPES[a].name}은 ${pct[a]}%예요. `;
  if (b === top2) {
    why += `2순위인 ${TYPES[b].name}(${pct[b]}%)까지 맞아서 아주 잘 어울리는 조합이에요.`;
  } else if (b === ranking[2]) {
    why += `3순위인 ${TYPES[b].name}(${pct[b]}%) 성향도 함께 쓰이는 직업이에요.`;
  } else {
    why += `이 직업은 ${TYPES[b].name} 성향도 필요해요. 나의 ${TYPES[b].name}은 ${pct[b]}%라서, 이 부분을 키우면 더 잘 맞을 수 있어요.`;
  }
  return why;
}

// 육각형 그래프의 점 위치들
export function radarShape(pct) {
  const size = 320;
  const cx = 160;
  const cy = 160;
  const R = 105;
  const maxV = Math.max(30, Math.ceil(Math.max(...TYPE_ORDER.map((t) => pct[t])) / 5) * 5);
  const point = (i, r) => {
    const a = (Math.PI * 2 * i) / 6;
    return [cx + r * Math.sin(a), cy - r * Math.cos(a)];
  };
  return { size, cx, cy, R, maxV, point };
}

// 결과 복사 글
export function shareText(result) {
  const { pct, top1, top2, jobs } = result;
  return (
    `[CareerMate] 나의 직업 흥미 유형은 ${TYPES[top1].name}!\n` +
    `2순위: ${TYPES[top2].name}\n` +
    TYPE_ORDER.map((t) => `${TYPES[t].name} ${pct[t]}%`).join(' · ') +
    '\n' +
    `추천 직업: ${jobs.slice(0, 5).map((j) => j.name).join(', ')}`
  );
}

// ---------- 결과 이미지 (1080 x 1350 PNG) ----------
function loadImage(src) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);   // 그림이 없어도 멈추지 않게
    img.src = src;
  });
}

function roundRect(ctx, x, y, w, h, r, fill) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
  ctx.fillStyle = fill;
  ctx.fill();
}

export async function saveResultImage(result, fontFamily) {
  const { pct, ranking, top1, top2, jobs } = result;
  const W = 1080;
  const H = 1350;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');
  ctx.imageSmoothingEnabled = false;   // 도트 그림을 선명하게
  if (document.fonts?.ready) await document.fonts.ready;
  const family = fontFamily || 'sans-serif';
  const font = (size, weight = 700) => `${weight} ${size}px ${family}`;

  ctx.fillStyle = '#E9E0F8';
  ctx.fillRect(0, 0, W, H);
  roundRect(ctx, 60, 60, W - 120, H - 120, 48, '#FFFFFF');

  // 로고
  ctx.font = font(44, 900);
  const logoW = ctx.measureText('CareerMate').width;
  ctx.textAlign = 'left';
  ctx.fillStyle = '#2B2620';
  ctx.fillText('Career', W / 2 - logoW / 2, 150);
  ctx.fillStyle = '#6A44D4';
  ctx.fillText('Mate', W / 2 - logoW / 2 + ctx.measureText('Career').width, 150);

  // 내 유형 + 캐릭터
  ctx.textAlign = 'center';
  ctx.fillStyle = '#6F6680';
  ctx.font = font(32, 500);
  ctx.fillText('나의 직업 흥미 유형은', W / 2, 215);
  const charImg = await loadImage(typeImg(top1));
  if (charImg) ctx.drawImage(charImg, W / 2 - 120, 235, 240, 288);
  ctx.fillStyle = TYPES[top1].color;
  ctx.font = font(96, 900);
  ctx.fillText(TYPES[top1].name, W / 2, 610);
  ctx.fillStyle = '#2B2620';
  ctx.font = font(32, 700);
  ctx.fillText(`2순위 ${TYPES[top2].name} · 3순위 ${TYPES[ranking[2]].name}`, W / 2, 665);

  // 유형별 점수 막대
  const maxPct = pct[ranking[0]] || 1;
  ranking.forEach((t, i) => {
    const y = 730 + i * 52;
    ctx.textAlign = 'left';
    ctx.fillStyle = i < 2 ? TYPES[t].color : '#4E473D';
    ctx.font = font(30, i < 2 ? 900 : 500);
    ctx.fillText(TYPES[t].name, 150, y + 22);
    roundRect(ctx, 290, y, 560, 26, 13, '#F1ECF8');
    ctx.globalAlpha = i < 2 ? 1 : 0.55;
    roundRect(ctx, 290, y, Math.max(26, (560 * pct[t]) / maxPct), 26, 13, TYPES[t].color);
    ctx.globalAlpha = 1;
    ctx.textAlign = 'right';
    ctx.fillStyle = '#2B2620';
    ctx.font = font(30, 700);
    ctx.fillText(`${pct[t]}%`, 930, y + 23);
  });

  // 추천 직업 TOP 3
  ctx.textAlign = 'left';
  ctx.fillStyle = '#2B2620';
  ctx.font = font(34, 900);
  ctx.fillText('추천 직업 TOP 3', 150, 1070);
  const top3 = jobs.slice(0, 3);
  for (let i = 0; i < top3.length; i += 1) {
    const j = top3[i];
    const x = 150 + i * 270;
    roundRect(ctx, x, 1092, 240, 140, 24, '#F3EEFD');
    const img = (await loadImage(jobImg(j.id))) || charImg;
    if (img) ctx.drawImage(img, x + 8, 1099, 90, 108);
    ctx.fillStyle = '#2B2620';
    ctx.font = font(j.name.length > 6 ? 22 : 26, 900);
    ctx.fillText(j.name, x + 102, 1157, 132);
    ctx.fillStyle = '#6A44D4';
    ctx.font = font(26, 900);
    ctx.fillText(`${j.match}%`, x + 102, 1195);
  }

  ctx.textAlign = 'center';
  ctx.fillStyle = '#9A90A8';
  ctx.font = font(24, 500);
  ctx.fillText('CareerMate · 재미와 자기 탐색을 위한 참고용 검사예요', W / 2, 1268);

  await new Promise((resolve) => {
    canvas.toBlob((blob) => {
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `careermate-${TYPES[top1].name}.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      resolve();
    }, 'image/png');
  });
}
