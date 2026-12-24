// =========================================================
// Pickit 계산 · 이미지 저장 (화면과 상관없는 부분)
// 원래 Pickit app.js 의 규칙을 그대로 옮겼어요.
// =========================================================

import { TAGS, FOODS } from './data/food.js';
import { MOVIE_TAGS, MOVIES } from './data/movie.js';
import { BOOK_TAGS, BOOKS } from './data/book.js';
import { TRAVEL_TAGS, TRAVELS } from './data/travel.js';

// ---------- 주제 설정 (음식 · 영화 · 책 · 여행) ----------
export const TOPICS = {
  food: {
    emoji: '🍜', name: '음식', folder: 'foods',
    tags: TAGS, items: FOODS,
    hero: ['tteokbokki', 'sushi', 'malatang', 'jjamppong', 'budaejjigae'],
    winLabel: '👑 나의 최애 음식은',
    tasteWord: '맛',
    recTitle: '💡 이것도 좋아할 거예요',
    unit: '음식',
  },
  movie: {
    emoji: '🎬', name: '영화', folder: 'movie',
    tags: MOVIE_TAGS, items: MOVIES,
    hero: ['space', 'romance', 'zombie', 'comedy', 'fantasy'],
    winLabel: '👑 나의 최애 장르는',
    tasteWord: '취향',
    recTitle: '🎬 이 장르도 좋아할 거예요',
    unit: '장르',
    pickLabel: '🎬 추천 영화',
  },
  book: {
    emoji: '📚', name: '책', folder: 'book',
    tags: BOOK_TAGS, items: BOOKS,
    hero: ['sf', 'romance', 'mystery', 'fantasy', 'poem'],
    winLabel: '👑 나의 최애 장르는',
    tasteWord: '취향',
    recTitle: '📚 이 장르도 좋아할 거예요',
    unit: '장르',
    pickLabel: '📚 추천 책',
  },
  travel: {
    emoji: '✈️', name: '여행', folder: 'travel',
    tags: TRAVEL_TAGS, items: TRAVELS,
    hero: ['paris', 'jeju', 'maldives', 'tokyo', 'santorini'],
    winLabel: '👑 나의 최애 여행지는',
    tasteWord: '스타일',
    recTitle: '✈️ 여기도 좋아할 거예요',
    unit: '여행지',
  },
};

export const TOPIC_KEYS = ['food', 'movie', 'book', 'travel'];
export const ROUND_SIZE = 32;                 // 항상 32강 (31번 고르면 끝나요)

// 그림 주소: frontend/public/pickit/{폴더}/{id}.png
export const imgUrl = (topicKey, id) => `/pickit/${TOPICS[topicKey].folder}/${id}.png`;
export const titlesOf = (item) => item.films || item.books;   // 영화는 films, 책은 books
export const roundName = (size) => (size === 2 ? '결승' : `${size}강`);

export function shuffle(list) {
  const a = [...list];
  for (let i = a.length - 1; i > 0; i -= 1) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

// ---------- 새 월드컵 ----------
export function newGame(topicKey) {
  const entrants = shuffle(TOPICS[topicKey].items).slice(0, ROUND_SIZE);
  return { entrants, current: [...entrants], winners: [], matchIndex: 0, picks: [], history: [] };
}

// ---------- 하나 고르기 → 다음 상태 ----------
// 돌려주는 값: { game, finished, roundStarted }
export function applyPick(game, side) {
  const a = game.current[game.matchIndex * 2];
  const b = game.current[game.matchIndex * 2 + 1];
  const winner = side === 'A' ? a : b;
  const loser = side === 'A' ? b : a;

  const history = [
    ...game.history,
    { current: game.current, winners: game.winners, matchIndex: game.matchIndex, picks: game.picks },
  ];
  const picks = [...game.picks, { round: game.current.length, a, b, winner, loser }];
  let current = game.current;
  let winners = [...game.winners, winner];
  let matchIndex = game.matchIndex + 1;
  let finished = false;
  let roundStarted = null;

  if (matchIndex * 2 >= current.length) {      // 이번 라운드 끝
    if (winners.length === 1) {
      finished = true;                          // 우승자가 나왔어요
    } else {
      current = winners;
      winners = [];
      matchIndex = 0;
      roundStarted = current.length;
    }
  }
  return { game: { ...game, current, winners, matchIndex, picks, history }, finished, roundStarted };
}

// ---------- 되돌리기 ----------
export function undoPick(game) {
  if (!game.history.length) return game;
  const last = game.history[game.history.length - 1];
  return { ...game, ...last, history: game.history.slice(0, -1) };
}

// ---------- 결과 계산 ----------
export function calcResult(topicKey, game) {
  const t = TOPICS[topicKey];
  const { picks, entrants } = game;
  const TAG_ORDER = Object.keys(t.tags);       // 태그 순서 (점수가 같을 때 이 순서로)
  const final = picks[picks.length - 1];
  const champion = final.winner;
  const runnerUp = final.loser;
  const semi = picks.filter((p) => p.round === 4).map((p) => p.loser);

  // 고를 때마다 이긴 항목의 태그를 1점씩 세요
  const total = picks.length;
  const count = {};
  TAG_ORDER.forEach((tag) => { count[tag] = 0; });
  picks.forEach((p) => p.winner.tags.forEach((tag) => { count[tag] += 1; }));

  // 취향 % = 그 태그를 고른 횟수 ÷ 전체 고른 횟수
  const pct = {};
  TAG_ORDER.forEach((tag) => { pct[tag] = Math.round((count[tag] / total) * 100); });
  const taste = TAG_ORDER
    .filter((tag) => count[tag] > 0)
    .sort((x, y) => count[y] - count[x] || TAG_ORDER.indexOf(x) - TAG_ORDER.indexOf(y));
  const topTag = taste[0];

  // 추천: 이번 대진에 안 나온 항목 중에서, 내 취향 %와 가장 잘 맞는 3개
  const inCup = new Set(entrants.map((f) => f.id));
  const scored = t.items
    .filter((f) => !inCup.has(f.id))
    .map((f) => ({ ...f, score: f.tags.reduce((s, tag) => s + pct[tag], 0) / f.tags.length }))
    .sort((x, y) => y.score - x.score);
  const best = scored[0] ? scored[0].score || 1 : 1;
  const recs = scored.slice(0, 3).map((f) => ({ ...f, match: Math.min(99, Math.round(60 + (f.score / best) * 39)) }));

  return { champion, runnerUp, semi, total, pct, taste, topTag, recs, picks };
}

// ---------- 결과 이미지로 저장 (1080 x 1350) ----------
function loadImage(src) {
  return new Promise((resolve) => {
    const im = new Image();
    im.onload = () => resolve(im);
    im.onerror = () => resolve(null);
    im.src = src;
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

export async function saveResultImage(topicKey, result, fontFamily = 'sans-serif') {
  const t = TOPICS[topicKey];
  const { champion, runnerUp, pct, taste, topTag } = result;
  const W = 1080;
  const H = 1350;
  const canvas = document.createElement('canvas');
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext('2d');
  if (document.fonts?.ready) await document.fonts.ready;
  const font = (size, weight = 700) => `${weight} ${size}px ${fontFamily}`;

  // 1) 핑크 바탕 + 흰 카드
  const g = ctx.createLinearGradient(0, 0, W, H);
  g.addColorStop(0, '#FF6A97');
  g.addColorStop(1, '#DB2E66');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, W, H);
  roundRect(ctx, 60, 60, W - 120, H - 120, 48, '#FFFFFF');

  // 2) 로고 (Pick + it)
  ctx.font = font(56, 900);
  const wPick = ctx.measureText('Pick').width;
  const wAll = ctx.measureText('Pickit').width;
  ctx.textAlign = 'left';
  ctx.fillStyle = '#2E1A22';
  ctx.fillText('Pick', W / 2 - wAll / 2, 160);
  ctx.fillStyle = '#F0457A';
  ctx.fillText('it', W / 2 - wAll / 2 + wPick, 160);

  // 3) 안내 문구 + 우승 그림
  ctx.textAlign = 'center';
  ctx.fillStyle = '#8A6B76';
  ctx.font = font(30, 500);
  ctx.fillText(`${roundName(ROUND_SIZE)} ${t.name} 월드컵 · ${t.winLabel.replace('👑 ', '')}`, W / 2, 222);
  const pic = await loadImage(imgUrl(topicKey, champion.id));
  if (pic) ctx.drawImage(pic, W / 2 - 230, 245, 460, 460);

  // 4) 우승 이름 + 준우승(또는 추천 제목) + 취향 이름
  ctx.fillStyle = '#F0457A';
  ctx.font = font(champion.name.length > 6 ? 80 : 96, 900);
  ctx.fillText(champion.name, W / 2, 790);
  ctx.fillStyle = '#8A6B76';
  if (titlesOf(champion)) {
    const line = `${t.emoji} ${titlesOf(champion).join(' · ')}`;
    let size = 30;
    ctx.font = font(size, 700);
    while (ctx.measureText(line).width > 880 && size > 20) {
      size -= 2;
      ctx.font = font(size, 700);
    }
    ctx.fillText(line, W / 2, 845);
  } else {
    ctx.font = font(30, 500);
    ctx.fillText(`🥈 준우승 ${runnerUp.name}`, W / 2, 845);
  }
  ctx.fillStyle = '#2E1A22';
  ctx.font = font(42, 900);
  ctx.fillText(t.tags[topTag].type, W / 2, 920);

  // 5) 취향 막대 3개
  taste.slice(0, 3).forEach((tag, i) => {
    const y = 980 + i * 62;
    ctx.textAlign = 'left';
    ctx.fillStyle = '#2E1A22';
    ctx.font = font(30, 700);
    ctx.fillText(tag, 190, y + 22);
    roundRect(ctx, 330, y, 520, 26, 13, '#FCE6EE');
    ctx.globalAlpha = 1 - i * 0.15;
    roundRect(ctx, 330, y, Math.max(26, (520 * pct[tag]) / 100), 26, 13, '#F0457A');
    ctx.globalAlpha = 1;
    ctx.textAlign = 'right';
    ctx.fillStyle = '#2E1A22';
    ctx.font = font(30, 900);
    ctx.fillText(`${pct[tag]}%`, 905, y + 24);
  });

  // 6) 아래 문구
  ctx.textAlign = 'center';
  ctx.fillStyle = '#B59AA4';
  ctx.font = font(24, 500);
  ctx.fillText('Pickit · 둘 중 하나만 고르면, 내 취향이 보여요', W / 2, 1238);

  // 7) 파일로 내려받기
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
  if (!blob) throw new Error('이미지를 만들지 못했어요.');
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `pickit-${champion.name.replace(/\s/g, '')}.png`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
