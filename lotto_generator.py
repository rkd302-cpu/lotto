import tkinter as tk
from tkinter import ttk, messagebox
import json
import os
import random
import threading
import urllib.request
from collections import Counter
from datetime import date
from concurrent.futures import ThreadPoolExecutor, as_completed

CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lotto_cache.json")
# 공식 API 대신 GitHub 미러 사용 (단일 요청으로 전체 데이터)
ALL_URL    = "https://smok95.github.io/lotto/results/all.json"
LATEST_URL = "https://smok95.github.io/lotto/results/latest.json"


# ─────────────────────────── 데이터 관리 ───────────────────────────

class LottoDataManager:
    def __init__(self):
        self.draws = []

    def load_cache(self):
        if not os.path.exists(CACHE_FILE):
            return False
        with open(CACHE_FILE, "r", encoding="utf-8") as f:
            self.draws = json.load(f)
        return bool(self.draws)

    def save_cache(self):
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump(self.draws, f, ensure_ascii=False)

    def _get(self, url):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode("utf-8"))

    def _parse(self, item):
        return {
            "drwNo":    item["draw_no"],
            "drwNoDate": item["date"][:10],
            "numbers":  sorted(item["numbers"]),
            "bonus":    item["bonus_no"],
        }

    def fetch_all(self, progress_callback=None):
        existing = {d["drwNo"] for d in self.draws}

        # 최신 회차 확인
        if progress_callback:
            progress_callback(0, 100, "최신 회차 확인 중...")
        latest_item = self._get(LATEST_URL)
        latest_no = latest_item["draw_no"]

        # 캐시가 최신이면 스킵
        if existing and max(existing) >= latest_no:
            return len(self.draws), 0

        # 전체 데이터 한번에 다운로드
        if progress_callback:
            progress_callback(30, 100, "전체 데이터 다운로드 중...")
        all_data = self._get(ALL_URL)

        if progress_callback:
            progress_callback(80, 100, "데이터 파싱 중...")

        new_draws = [self._parse(item) for item in all_data
                     if item["draw_no"] not in existing]

        self.draws.extend(new_draws)
        self.draws.sort(key=lambda x: x["drwNo"])
        if new_draws:
            self.save_cache()

        if progress_callback:
            progress_callback(100, 100, "완료")

        return len(self.draws), len(new_draws)


# ─────────────────────────── 분석 엔진 ───────────────────────────

class LottoAnalyzer:
    def __init__(self, draws):
        self.draws = draws

    def frequency(self, recent_n=None):
        src = self.draws[-recent_n:] if recent_n else self.draws
        nums = []
        for d in src:
            nums.extend(d["numbers"])
        freq = Counter(nums)
        # 한 번도 안 나온 번호도 포함
        for n in range(1, 46):
            if n not in freq:
                freq[n] = 0
        return freq

    def _weighted_sample(self, pool, weights, k):
        """가중치 기반 비복원 샘플링"""
        pool = list(pool)
        weights = list(weights)
        result = []
        for _ in range(min(k, len(pool))):
            total = sum(weights)
            if total == 0:
                break
            probs = [w / total for w in weights]
            idx = random.choices(range(len(pool)), weights=probs, k=1)[0]
            result.append(pool[idx])
            pool.pop(idx)
            weights.pop(idx)
        return result

    def generate_frequency(self, mode="weighted", recent_n=None):
        freq = self.frequency(recent_n)
        all_nums = list(range(1, 46))

        if mode == "hot":
            pool = [n for n, _ in freq.most_common(20)]
            return sorted(random.sample(pool, 6))

        if mode == "cold":
            pool = [n for n, _ in sorted(freq.items(), key=lambda x: x[1])[:20]]
            if len(pool) < 6:
                pool = all_nums
            return sorted(random.sample(pool, 6))

        # weighted: 가중치 비복원 샘플링 (빈도 0인 번호는 최솟값 0.5 부여)
        weights = [max(freq[n], 0.5) for n in all_nums]
        return sorted(self._weighted_sample(all_nums, weights, 6))

    def pattern_stats(self):
        odd_even = Counter()
        sum_list = []
        for d in self.draws:
            odd = sum(1 for n in d["numbers"] if n % 2 == 1)
            odd_even[odd] += 1
            sum_list.append(sum(d["numbers"]))
        avg = sum(sum_list) / len(sum_list) if sum_list else 135
        std = (sum((s - avg) ** 2 for s in sum_list) / len(sum_list)) ** 0.5 if sum_list else 30
        return {"odd_even": odd_even, "avg_sum": avg, "sum_std": std}

    def generate_pattern(self, target_odd=None, recent_n=None):
        stats = self.pattern_stats()
        if target_odd is None:
            target_odd = stats["odd_even"].most_common(1)[0][0]
        target_even = 6 - target_odd

        freq = self.frequency(recent_n)
        odds = [n for n in range(1, 46) if n % 2 == 1]
        evens = [n for n in range(1, 46) if n % 2 == 0]

        selected = (
            self._weighted_sample(odds, [max(freq[n], 0.5) for n in odds], target_odd)
            + self._weighted_sample(evens, [max(freq[n], 0.5) for n in evens], target_even)
        )
        return sorted(selected)

    def full_stats_text(self):
        freq = self.frequency()
        stats = self.pattern_stats()
        total = len(self.draws)
        lines = []

        lines.append(f"══════════════════════════════════════")
        lines.append(f" 전체 통계  (총 {total}회차 분석)")
        lines.append(f"══════════════════════════════════════\n")

        lines.append("▶ 최다 출현 번호 TOP 15")
        top15 = freq.most_common(15)
        lines.append("  " + "  ".join(f"{n:02d}번({c}회)" for n, c in top15))
        lines.append("")

        lines.append("▶ 최소 출현 번호 BOTTOM 15")
        bottom15 = sorted(freq.items(), key=lambda x: x[1])[:15]
        lines.append("  " + "  ".join(f"{n:02d}번({c}회)" for n, c in bottom15))
        lines.append("")

        lines.append("▶ 홀짝 비율 분포 (전체 회차 기준)")
        for odd in range(7):
            cnt = stats["odd_even"].get(odd, 0)
            pct = cnt / total * 100
            bar = "█" * int(pct / 2)
            lines.append(f"  홀{odd}/짝{6-odd} : {cnt:4d}회 ({pct:5.1f}%)  {bar}")
        lines.append("")

        lines.append(f"▶ 당첨번호 합계")
        lines.append(f"  평균 {stats['avg_sum']:.1f}  |  표준편차 {stats['sum_std']:.1f}")
        lines.append(f"  통상 범위: {stats['avg_sum']-stats['sum_std']:.0f} ~ {stats['avg_sum']+stats['sum_std']:.0f}")
        lines.append("")

        lines.append("▶ 번호별 출현 빈도 (1~45)")
        row = []
        for n in range(1, 46):
            row.append(f"{n:02d}({freq[n]:3d})")
            if n % 9 == 0:
                lines.append("  " + "  ".join(row))
                row = []
        if row:
            lines.append("  " + "  ".join(row))

        return "\n".join(lines)


# ─────────────────────────── GUI ───────────────────────────

C = {
    "bg":       "#0d0d1a",
    "panel":    "#16162a",
    "card":     "#1e1e35",
    "border":   "#2a2a4a",
    "accent":   "#e94560",
    "accent2":  "#533483",
    "success":  "#4ecca3",
    "text":     "#eaeaea",
    "sub":      "#7c8ba0",
    "btn":      "#533483",
    "btn_h":    "#6b42a8",
    # 로또볼
    "b1":  "#f7c948",   # 1-10  노랑
    "b11": "#4ecdc4",   # 11-20 청록
    "b21": "#ff6b6b",   # 21-30 빨강
    "b31": "#a8e6cf",   # 31-40 연두
    "b41": "#c084fc",   # 41-45 보라
}

FONT = "맑은 고딕"


def ball_color(n):
    if n <= 10:  return C["b1"]
    if n <= 20:  return C["b11"]
    if n <= 30:  return C["b21"]
    if n <= 40:  return C["b31"]
    return C["b41"]


class LottoApp:
    def __init__(self, root):
        self.root = root
        self.root.title("로또 6/45 번호 생성기")
        self.root.geometry("920x780")
        self.root.configure(bg=C["bg"])
        self.root.resizable(True, True)

        self.manager = LottoDataManager()
        self.analyzer = None
        self._fetching = False

        self._setup_styles()
        self._build_ui()
        self.root.after(300, self._auto_load)

    # ── 스타일 ──────────────────────────────────────────────

    def _setup_styles(self):
        s = ttk.Style()
        s.theme_use("clam")

        s.configure("TNotebook",
                    background=C["bg"], borderwidth=0, tabmargins=[0, 0, 0, 0])
        s.configure("TNotebook.Tab",
                    background=C["card"], foreground=C["sub"],
                    padding=[18, 8], font=(FONT, 10))
        s.map("TNotebook.Tab",
              background=[("selected", C["panel"])],
              foreground=[("selected", C["text"])])

        s.configure("TFrame", background=C["panel"])
        s.configure("TLabel", background=C["panel"], foreground=C["text"], font=(FONT, 10))
        s.configure("TProgressbar",
                    background=C["accent"], troughcolor=C["border"],
                    borderwidth=0, thickness=6)
        s.configure("TRadiobutton",
                    background=C["panel"], foreground=C["text"],
                    font=(FONT, 9), focuscolor="")
        s.map("TRadiobutton",
              background=[("active", C["panel"])],
              foreground=[("active", C["text"])])

    # ── 레이아웃 ──────────────────────────────────────────────

    def _build_ui(self):
        root = self.root

        # 헤더
        hdr = tk.Frame(root, bg=C["bg"])
        hdr.pack(fill="x", padx=18, pady=(14, 6))
        tk.Label(hdr, text="로또 6/45  번호 생성기",
                 font=(FONT, 17, "bold"), bg=C["bg"], fg=C["accent"]).pack(side="left")
        self._lbl_status = tk.Label(hdr, text="데이터 없음",
                                    font=(FONT, 8), bg=C["bg"], fg=C["sub"])
        self._lbl_status.pack(side="right", padx=4)

        # 데이터 패널
        dp = tk.Frame(root, bg=C["card"], pady=0)
        dp.pack(fill="x", padx=18, pady=(0, 10))
        self._build_data_panel(dp)

        # 탭
        nb = ttk.Notebook(root)
        nb.pack(fill="x", padx=18, pady=(0, 8))

        t1 = tk.Frame(nb, bg=C["panel"]); nb.add(t1, text="  📊 확률 기반  ")
        t2 = tk.Frame(nb, bg=C["panel"]); nb.add(t2, text="  🔍 패턴 분석  ")
        t3 = tk.Frame(nb, bg=C["panel"]); nb.add(t3, text="  🎲 랜덤  ")
        t4 = tk.Frame(nb, bg=C["panel"]); nb.add(t4, text="  📈 통계  ")

        self._build_freq_tab(t1)
        self._build_pattern_tab(t2)
        self._build_random_tab(t3)
        self._build_stats_tab(t4)

        # 결과
        self._build_results(root)

    def _build_data_panel(self, parent):
        inner = tk.Frame(parent, bg=C["card"])
        inner.pack(fill="x", padx=14, pady=10)

        left = tk.Frame(inner, bg=C["card"])
        left.pack(side="left")
        self._btn(left, "📥 데이터 업데이트", self._start_fetch).pack(side="left", padx=(0, 8))
        self._btn(left, "🔄 캐시 불러오기", self._load_cache).pack(side="left")

        right = tk.Frame(inner, bg=C["card"])
        right.pack(side="right", fill="x", expand=True, padx=(16, 0))

        self._prog_var = tk.DoubleVar()
        ttk.Progressbar(right, variable=self._prog_var, maximum=100).pack(fill="x", pady=(0, 3))
        self._lbl_prog = tk.Label(right, text="", font=(FONT, 8),
                                   bg=C["card"], fg=C["sub"])
        self._lbl_prog.pack(anchor="e")

    def _build_freq_tab(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.pack(fill="both", padx=16, pady=12)

        # 모드
        mf = tk.LabelFrame(f, text=" 생성 모드 ", bg=C["panel"], fg=C["sub"],
                            font=(FONT, 9), bd=1, relief="groove")
        mf.pack(fill="x", pady=(0, 10))
        self._freq_mode = tk.StringVar(value="weighted")
        modes = [("가중치 – 전체 빈도 반영", "weighted"),
                 ("핫넘버 – 자주 나온 번호", "hot"),
                 ("콜드넘버 – 오래 안 나온 번호", "cold")]
        for i, (txt, val) in enumerate(modes):
            tk.Radiobutton(mf, text=txt, variable=self._freq_mode, value=val,
                           bg=C["panel"], fg=C["text"], selectcolor=C["card"],
                           activebackground=C["panel"], font=(FONT, 9)).grid(
                row=0, column=i, padx=14, pady=7)

        # 분석 범위
        rf = tk.Frame(f, bg=C["panel"])
        rf.pack(fill="x", pady=(0, 10))
        tk.Label(rf, text="분석 범위:", bg=C["panel"], fg=C["sub"], font=(FONT, 9)).pack(side="left")
        self._freq_range = tk.StringVar(value="all")
        for txt, val in [("전체", "all"), ("최근 1년(52회)", "52"),
                          ("최근 2년(104회)", "104"), ("최근 100회", "100")]:
            tk.Radiobutton(rf, text=txt, variable=self._freq_range, value=val,
                           bg=C["panel"], fg=C["text"], selectcolor=C["card"],
                           activebackground=C["panel"], font=(FONT, 9)).pack(side="left", padx=8)

        # 게임 수
        cf = tk.Frame(f, bg=C["panel"])
        cf.pack(fill="x", pady=(0, 10))
        tk.Label(cf, text="생성 게임 수:", bg=C["panel"], fg=C["sub"], font=(FONT, 9)).pack(side="left")
        self._freq_cnt = tk.IntVar(value=5)
        tk.Spinbox(cf, from_=1, to=20, textvariable=self._freq_cnt, width=4,
                   bg=C["card"], fg=C["text"], buttonbackground=C["btn"],
                   relief="flat", font=(FONT, 9)).pack(side="left", padx=8)

        self._btn(f, "🎯  번호 생성", self._gen_freq, big=True).pack(pady=(4, 0))

    def _build_pattern_tab(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.pack(fill="both", padx=16, pady=12)

        # 홀짝
        of = tk.LabelFrame(f, text=" 홀짝 비율 ", bg=C["panel"], fg=C["sub"],
                            font=(FONT, 9), bd=1, relief="groove")
        of.pack(fill="x", pady=(0, 10))
        self._odd_ratio = tk.StringVar(value="auto")
        tk.Radiobutton(of, text="자동 (통계 기반)", variable=self._odd_ratio, value="auto",
                       bg=C["panel"], fg=C["text"], selectcolor=C["card"],
                       activebackground=C["panel"], font=(FONT, 9)).grid(
            row=0, column=0, padx=10, pady=6)
        for i in range(7):
            tk.Radiobutton(of, text=f"홀{i}/짝{6-i}", variable=self._odd_ratio, value=str(i),
                           bg=C["panel"], fg=C["text"], selectcolor=C["card"],
                           activebackground=C["panel"], font=(FONT, 8)).grid(
                row=0, column=i + 1, padx=6, pady=6)

        # 게임 수
        cf = tk.Frame(f, bg=C["panel"])
        cf.pack(fill="x", pady=(0, 10))
        tk.Label(cf, text="생성 게임 수:", bg=C["panel"], fg=C["sub"], font=(FONT, 9)).pack(side="left")
        self._pat_cnt = tk.IntVar(value=5)
        tk.Spinbox(cf, from_=1, to=20, textvariable=self._pat_cnt, width=4,
                   bg=C["card"], fg=C["text"], buttonbackground=C["btn"],
                   relief="flat", font=(FONT, 9)).pack(side="left", padx=8)

        self._btn(f, "🔍  패턴 기반 생성", self._gen_pattern, big=True).pack(pady=(4, 0))

    def _build_random_tab(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.pack(fill="both", padx=16, pady=16)

        tk.Label(f, text="과거 당첨 데이터와 무관하게 완전 랜덤으로 번호를 생성합니다.",
                 bg=C["panel"], fg=C["sub"], font=(FONT, 10)).pack(pady=(0, 14))

        cf = tk.Frame(f, bg=C["panel"])
        cf.pack(pady=(0, 12))
        tk.Label(cf, text="생성 게임 수:", bg=C["panel"], fg=C["sub"], font=(FONT, 9)).pack(side="left")
        self._rnd_cnt = tk.IntVar(value=5)
        tk.Spinbox(cf, from_=1, to=20, textvariable=self._rnd_cnt, width=4,
                   bg=C["card"], fg=C["text"], buttonbackground=C["btn"],
                   relief="flat", font=(FONT, 9)).pack(side="left", padx=8)

        self._btn(f, "🎲  랜덤 생성", self._gen_random, big=True).pack()

    def _build_stats_tab(self, parent):
        f = tk.Frame(parent, bg=C["panel"])
        f.pack(fill="both", expand=True, padx=16, pady=12)

        self._stats_txt = tk.Text(
            f, bg=C["card"], fg=C["text"],
            font=("Consolas", 9), wrap="none", height=10,
            bd=0, padx=10, pady=10,
            insertbackground=C["text"],
        )
        sb = ttk.Scrollbar(f, orient="vertical", command=self._stats_txt.yview)
        self._stats_txt.configure(yscrollcommand=sb.set)
        self._stats_txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._btn(parent, "📊  통계 분석 실행", self._show_stats).pack(pady=8)

    def _build_results(self, root):
        lf = tk.LabelFrame(root, text=" 생성된 번호 ",
                            bg=C["bg"], fg=C["sub"], font=(FONT, 9),
                            bd=1, relief="groove")
        lf.pack(fill="both", expand=True, padx=18, pady=(0, 14))

        canvas = tk.Canvas(lf, bg=C["bg"], highlightthickness=0)
        sb = ttk.Scrollbar(lf, orient="vertical", command=canvas.yview)
        self._res_frame = tk.Frame(canvas, bg=C["bg"])

        self._res_frame.bind("<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=self._res_frame, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)

        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self._res_canvas = canvas

        # 마우스 휠 스크롤
        canvas.bind("<MouseWheel>",
            lambda e: canvas.yview_scroll(-1 * (e.delta // 120), "units"))

        tk.Label(self._res_frame, text="번호를 생성하면 여기에 표시됩니다.",
                 bg=C["bg"], fg=C["sub"], font=(FONT, 10)).pack(pady=20)

    # ── 위젯 헬퍼 ──────────────────────────────────────────────

    def _btn(self, parent, text, cmd, big=False):
        fs = 11 if big else 9
        px = 22 if big else 12
        py = 8 if big else 5
        b = tk.Button(parent, text=text, command=cmd,
                      bg=C["btn"], fg="white", activebackground=C["btn_h"],
                      activeforeground="white", relief="flat", cursor="hand2",
                      font=(FONT, fs, "bold"), padx=px, pady=py)
        b.bind("<Enter>", lambda e: b.config(bg=C["btn_h"]))
        b.bind("<Leave>", lambda e: b.config(bg=C["btn"]))
        return b

    def _draw_ball(self, cv, x, y, r, num, color):
        cv.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="")
        cv.create_text(x, y, text=str(num),
                       font=(FONT, 10, "bold"), fill="#111111")

    def _show_results(self, games, label=""):
        for w in self._res_frame.winfo_children():
            w.destroy()

        if label:
            tk.Label(self._res_frame, text=label,
                     bg=C["bg"], fg=C["accent"], font=(FONT, 10, "bold")
                     ).pack(anchor="w", padx=14, pady=(10, 4))

        for i, nums in enumerate(games):
            row = tk.Frame(self._res_frame, bg=C["bg"])
            row.pack(fill="x", padx=14, pady=2)

            tk.Label(row, text=f"{i + 1:2d}게임",
                     bg=C["bg"], fg=C["sub"], font=(FONT, 9), width=5
                     ).pack(side="left")

            cv = tk.Canvas(row, bg=C["bg"], width=252, height=36, highlightthickness=0)
            cv.pack(side="left", padx=4)
            r = 15
            for j, n in enumerate(nums):
                x = r + j * (r * 2 + 6) + 3
                self._draw_ball(cv, x, 18, r, n, ball_color(n))

            tk.Label(row, text="  " + "  ".join(f"{n:02d}" for n in nums),
                     bg=C["bg"], fg=C["text"], font=("Consolas", 11)
                     ).pack(side="left", padx=6)

        self._res_canvas.configure(scrollregion=self._res_canvas.bbox("all"))
        self._res_canvas.yview_moveto(0)

    # ── 데이터 ──────────────────────────────────────────────

    def _auto_load(self):
        if os.path.exists(CACHE_FILE):
            self._load_cache()

    def _load_cache(self):
        if self.manager.load_cache():
            self._on_loaded(f"캐시 로드: {len(self.manager.draws)}회차")
        else:
            self._lbl_status.config(text="캐시 없음 — [데이터 업데이트] 버튼을 눌러주세요")

    def _start_fetch(self):
        if self._fetching:
            return
        self._fetching = True
        threading.Thread(target=self._fetch_thread, daemon=True).start()

    def _fetch_thread(self):
        def prog(cur, tot, msg=""):
            self.root.after(0, lambda: self._prog_var.set(cur))
            self.root.after(0, lambda: self._lbl_prog.config(text=msg))

        try:
            total, new = self.manager.fetch_all(progress_callback=prog)
            msg = (f"총 {total}회차 완료 (신규 {new}회차 추가)"
                   if new else f"이미 최신 상태 ({total}회차)")
            self.root.after(0, lambda: self._on_loaded(msg))
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("오류", str(e)))
        finally:
            self._fetching = False
            self.root.after(0, lambda: self._prog_var.set(0))
            self.root.after(0, lambda: self._lbl_prog.config(text=""))

    def _on_loaded(self, msg):
        self.analyzer = LottoAnalyzer(self.manager.draws)
        self._lbl_status.config(text=f"✅  {msg}", fg=C["success"])

    def _need_data(self):
        if not self.analyzer:
            messagebox.showwarning("데이터 없음",
                                   "먼저 [데이터 업데이트] 또는 [캐시 불러오기]를 실행하세요.")
            return False
        return True

    # ── 생성 ──────────────────────────────────────────────

    def _gen_freq(self):
        if not self._need_data():
            return
        mode = self._freq_mode.get()
        rng = self._freq_range.get()
        recent_n = None if rng == "all" else int(rng)
        count = self._freq_cnt.get()

        games = [self.analyzer.generate_frequency(mode, recent_n) for _ in range(count)]

        mode_kor = {"weighted": "가중치", "hot": "핫넘버", "cold": "콜드넘버"}
        rng_kor = {"all": "전체", "52": "최근1년", "104": "최근2년", "100": "최근100회"}
        self._show_results(games,
            f"📊 확률 기반  [{mode_kor[mode]} / {rng_kor[rng]}]")

    def _gen_pattern(self):
        if not self._need_data():
            return
        val = self._odd_ratio.get()
        target_odd = None if val == "auto" else int(val)
        count = self._pat_cnt.get()

        games = [self.analyzer.generate_pattern(target_odd) for _ in range(count)]

        odd_lbl = "자동" if target_odd is None else f"홀{target_odd}/짝{6-target_odd}"
        self._show_results(games, f"🔍 패턴 기반  [{odd_lbl}]")

    def _gen_random(self):
        count = self._rnd_cnt.get()
        games = [sorted(random.sample(range(1, 46), 6)) for _ in range(count)]
        self._show_results(games, "🎲 랜덤 생성")

    # ── 통계 ──────────────────────────────────────────────

    def _show_stats(self):
        if not self._need_data():
            return
        self._stats_txt.config(state="normal")
        self._stats_txt.delete("1.0", tk.END)
        self._stats_txt.insert("1.0", self.analyzer.full_stats_text())
        self._stats_txt.config(state="disabled")


# ─────────────────────────── 실행 ───────────────────────────

def main():
    root = tk.Tk()
    LottoApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
