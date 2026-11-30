import os
import re
import copy
import pandas as pd
import streamlit as st
from datetime import datetime, timedelta, timezone
from supabase import create_client, Client

st.set_page_config(page_title="키노사다리 2중 분석기", page_icon="⚡", layout="centered")

@st.cache_resource
def init_supabase() -> Client:
    url = st.secrets.get("SUPABASE_URL") or os.environ.get("SUPABASE_URL")
    key = st.secrets.get("SUPABASE_KEY") or os.environ.get("SUPABASE_KEY")
    if not url or not key:
        return None
    try:
        return create_client(url, key)
    except Exception:
        return None

supabase = init_supabase()

st.markdown("""
<style>
    html, body { overscroll-behavior-y: contain !important; }
    .stApp { overscroll-behavior-y: none !important; }
    .block-container { padding: 0.8rem 0.3rem 80px 0.3rem !important; }
    h1, h2, h3 { display: none !important; }
    p, div, span { font-size: 0.8rem !important; line-height: 1.3 !important; }

    div[data-testid="stSegmentedControl"] { width: 100% !important; }
    div[data-testid="stSegmentedControl"] > div {
        display: flex !important; flex-direction: row !important;
        width: 100% !important; gap: 2px !important;
    }
    div[data-testid="stSegmentedControl"] button {
        flex: 1 1 25% !important; width: 25% !important;
        max-width: 25% !important; min-width: 0px !important;
        padding: 0.3rem 0rem !important; font-size: 0.85rem !important;
        font-weight: bold !important; height: 38px !important;
    }

    .ctrl-container .stButton { width: 100% !important; margin-bottom: 0.2rem !important; }
    .ctrl-container .stButton>button {
        padding: 0.5rem 0.1rem !important; font-size: 0.88rem !important;
        font-weight: bold !important; width: 100% !important;
    }

    .ctrl-container div[data-testid="stDownloadButton"] { width: 100% !important; margin-bottom: 0.2rem !important; }
    .ctrl-container div[data-testid="stDownloadButton"]>button {
        padding: 0.5rem 0.1rem !important; font-size: 0.88rem !important;
        font-weight: bold !important; width: 100% !important;
        background-color: #28a745 !important; color: white !important; border: none !important;
    }

    hr { margin: 0.3rem 0 !important; border-color: #ddd !important; }
</style>
""", unsafe_allow_html=True)

if "records" not in st.session_state:
    st.session_state.records = []
if "history_store" not in st.session_state:
    st.session_state.history_store = {}
if "history_stack" not in st.session_state:
    st.session_state.history_stack = []
if "show_bulk" not in st.session_state:
    st.session_state.show_bulk = False
if "manual_target_round" not in st.session_state:
    st.session_state.manual_target_round = None

MAX_DATA_SIZE = 500
ALL_COMBOS = ['우삼', '우사', '좌삼', '좌사']

# 엔진 분석 및 추천 조합 매핑 (기존 그대로 유지)
ITEM_FULL_MAP = {
    '우사': '우사홀',
    '우삼': '우삼짝',
    '좌사': '좌사짝',
    '좌삼': '좌삼홀'
}

ITEM_MAP = {
    '우사': ('우', '사', '홀'),
    '우삼': ('우', '삼', '짝'),
    '좌사': ('좌', '사', '짝'),
    '좌삼': ('좌', '삼', '홀')
}

# 실제 결과 화면 표기 및 단폴 적중 판정 전용 매핑: 우사짝, 우삼홀, 좌사홀, 좌삼짝
ACTUAL_FULL_MAP = {
    '우사': '우사짝',
    '우삼': '우삼홀',
    '좌사': '좌사홀',
    '좌삼': '좌삼짝'
}

ACTUAL_ITEM_MAP = {
    '우사': ('우', '사', '짝'),
    '우삼': ('우', '삼', '홀'),
    '좌사': ('좌', '사', '홀'),
    '좌삼': ('좌', '삼', '짝')
}

# 정반대 조합 매핑 (추천 조합의 완전 반대 조합이 나왔을 때만 실패, 나머지 3개는 성공)
OPPOSITE_COMBO_MAP = {
    '우삼': '좌사',
    '좌사': '우삼',
    '우사': '좌삼',
    '좌삼': '우사'
}

OPPOSITE_SINGLE_MAP = {
    '우': '좌', '좌': '우',
    '삼': '사', '사': '삼',
    '홀': '짝', '짝': '홀'
}

WEEKDAYS = ['월요일', '화요일', '수요일', '목요일', '금요일', '토요일', '일요일']

def get_current_realtime_round():
    kst = timezone(timedelta(hours=9))
    now = datetime.now(kst)
    total_minutes = now.hour * 60 + now.minute
    current_round = (total_minutes // 5) + 1
    if current_round > 288:
        current_round = 288
    return now.strftime("%Y-%m-%d"), current_round

def load_data():
    if not supabase: 
        return []
    try:
        res = supabase.table("ladder_records").select("date, round, result, id").order("id", desc=True).limit(MAX_DATA_SIZE).execute()
        if res and res.data:
            sorted_records = sorted(res.data, key=lambda x: int(x['id']))
            return [
                {
                    'date': str(r['date']).strip(),
                    'round': int(r['round']),
                    'result': str(r['result']).strip()
                }
                for r in sorted_records
            ]
        return []
    except Exception: 
        return []

def sync_all_records_db(records):
    if not supabase: return
    try:
        trimmed_records = records[-MAX_DATA_SIZE:] if records else []
        fetch_ids = supabase.table("ladder_records").select("id").execute()
        if fetch_ids and fetch_ids.data:
            id_list = [r['id'] for r in fetch_ids.data]
            for i in range(0, len(id_list), 200):
                supabase.table("ladder_records").delete().in_("id", id_list[i:i + 200]).execute()

        if trimmed_records:
            bulk_list = [{"date": str(r['date']).strip(), "round": int(r['round']), "result": str(r['result']).strip()} for r in trimmed_records]
            for i in range(0, len(bulk_list), 100):
                supabase.table("ladder_records").insert(bulk_list[i:i + 100]).execute()
    except Exception: pass

def add_single_record_db(date_str, round_num, result_str):
    if supabase:
        try:
            supabase.table("ladder_records").insert({"date": str(date_str), "round": int(round_num), "result": str(result_str)}).execute()
        except Exception: pass

def delete_last_record_db():
    if supabase:
        try:
            res = supabase.table("ladder_records").select("id").order("id", desc=True).limit(1).execute()
            if res and res.data:
                supabase.table("ladder_records").delete().eq("id", res.data[0]['id']).execute()
        except Exception: pass

def push_backup():
    st.session_state.history_stack.append(copy.deepcopy(st.session_state.records))
    if len(st.session_state.history_stack) > 10: st.session_state.history_stack.pop(0)

# 추천 조합의 '정반대 조합'이 실제 결과로 나왔을 때만 실패(False), 나머지 3개 조합이 나오면 성공(True)
def is_3marking_success(rec_combo, actual_code):
    if rec_combo not in OPPOSITE_COMBO_MAP or actual_code not in ALL_COMBOS:
        return False
    return actual_code != OPPOSITE_COMBO_MAP[rec_combo]

# 단폴 판정: 실제 결과(우사짝, 우삼홀, 좌사홀, 좌삼짝)의 3성분 기준으로 단폴 구멍 적중 여부 확인
def is_single_hole_hit(hole_val, actual_code):
    if not hole_val or actual_code not in ACTUAL_ITEM_MAP:
        return False
    return hole_val in ACTUAL_ITEM_MAP[actual_code]

# 🎯 순수 3축 패턴 규칙 + 연속 장줄/칼퐁당 가속 가중치 + 최근 10회차 편향 보정
def analyze_pure_rule_axis(stream, val1, val2):
    n = len(stream)
    if n < 3: return val1, 70

    last, prev, prev2 = stream[-1], stream[-2], stream[-3]

    if prev2 != prev and prev != last:
        pong_len = 2
        for k in range(n - 3, -1, -1):
            if stream[k] != stream[k + 1]:
                pong_len += 1
            else:
                break
        pick = prev
        weight = min(85 + (pong_len - 2) * 3, 94)
    elif prev == last:
        streak_len = 2
        for k in range(n - 3, -1, -1):
            if stream[k] == last:
                streak_len += 1
            else:
                break
        pick = last
        weight = min(82 + (streak_len - 2) * 3, 93)
    else:
        pick, weight = last, 78

    recent_window = stream[-10:]
    freq_bonus = (recent_window.count(pick) / len(recent_window)) * 2.5
    return pick, round(weight + freq_bonus, 2)

def score_pure_rule_axis(stream, val1, val2):
    pick, weight = analyze_pure_rule_axis(stream, val1, val2)
    other_val = OPPOSITE_SINGLE_MAP[pick]
    return {pick: weight, other_val: round(100 - weight, 2)}

# 🎯 [3번 전략: 고엔트로피(불확실성) 혼조 구간 판별]
# 3축 중 2개 축 이상이 82점 미만(장줄/퐁당 관성 이탈 구간)이면 True 반환
def check_high_entropy_zone(records_tuple):
    valid = [r[2] for r in records_tuple if r[2] in ALL_COMBOS]
    if len(valid) < 3:
        return True
    _, w_s = analyze_pure_rule_axis([ITEM_MAP[r][0] for r in valid], '우', '좌')
    _, w_l = analyze_pure_rule_axis([ITEM_MAP[r][1] for r in valid], '삼', '사')
    _, w_o = analyze_pure_rule_axis([ITEM_MAP[r][2] for r in valid], '홀', '짝')
    weak_axes = sum(1 for w in (w_s, w_l, w_o) if w < 82.0)
    return weak_axes >= 2

# 🎯 [1번 + 2번 + 3번 통합 단폴 선별]
# 1) 오늘 적중률 하위 1개 축(함정 축) 배제 후 상위 2개 축 유지 (2번 베이지안)
# 2) 기대점수(패턴점수 × 오늘 적중률) 및 저엔트로피(확률 격차) 기준으로 정렬 (2번 + 3번)
# 3) 선점 엔진 축 제외 후 남은 1개 축을 정방향 분할 점유 (1번 비둘기집 원리)
def select_hole_within_combo(combo_code, s_scores, l_scores, o_scores, axis_acc=(0.5, 0.5, 0.5), exclude_axis_idx=None):
    c_s, c_l, c_o = ITEM_MAP[combo_code]
    w_s = max(axis_acc[0], 0.01)
    w_l = max(axis_acc[1], 0.01)
    w_o = max(axis_acc[2], 0.01)

    s_spread = abs(s_scores.get(c_s, 50) - s_scores.get(OPPOSITE_SINGLE_MAP[c_s], 50))
    l_spread = abs(l_scores.get(c_l, 50) - l_scores.get(OPPOSITE_SINGLE_MAP[c_l], 50))
    o_spread = abs(o_scores.get(c_o, 50) - o_scores.get(OPPOSITE_SINGLE_MAP[c_o], 50))

    combo_elements = [
        (0, c_s, axis_acc[0], s_scores.get(c_s, 50) * w_s, s_spread),
        (1, c_l, axis_acc[1], l_scores.get(c_l, 50) * w_l, l_spread),
        (2, c_o, axis_acc[2], o_scores.get(c_o, 50) * w_o, o_spread)
    ]

    # 2번 전략: 오늘 적중률이 가장 낮은 하위 1개 축(함정 축) 배제 -> 상위 2개 축만 후보 유지
    sorted_by_acc = sorted(combo_elements, key=lambda x: x[2], reverse=True)
    top_two_axes = sorted_by_acc[:2]

    # 1번 전략: 선점 엔진 축 제외 후 남은 축 분할 점유
    available_elements = [el for el in top_two_axes if el[0] != exclude_axis_idx]
    if not available_elements:
        available_elements = [el for el in combo_elements if el[0] != exclude_axis_idx] or combo_elements

    # 기대점수(패턴점수 × 오늘 적중률) 우선, 동률 시 저엔트로피(확률 격차) 순 정렬
    sorted_els = sorted(available_elements, key=lambda x: (x[3], x[4]), reverse=True)
    return sorted_els[0][1], sorted_els[0][0]

# 🎯 [엔진 2] 4가지 완성형 중 최고 확률 1순위 + 1·2·3 통합 정방향 단폴 선택
def get_engine2_picks(records_tuple, axis_acc=(0.5, 0.5, 0.5), exclude_axis_idx=None):
    valid = [r[2] for r in records_tuple if r[2] in ALL_COMBOS]
    if len(valid) < 3: return '우삼', '우', 0

    s_scores = score_pure_rule_axis([ITEM_MAP[r][0] for r in valid], '우', '좌')
    l_scores = score_pure_rule_axis([ITEM_MAP[r][1] for r in valid], '삼', '사')
    o_scores = score_pure_rule_axis([ITEM_MAP[r][2] for r in valid], '홀', '짝')

    combo_scores = {
        '우삼': s_scores.get('우', 50) + l_scores.get('삼', 50) + o_scores.get('짝', 50),
        '우사': s_scores.get('우', 50) + l_scores.get('사', 50) + o_scores.get('홀', 50),
        '좌삼': s_scores.get('좌', 50) + l_scores.get('삼', 50) + o_scores.get('홀', 50),
        '좌사': s_scores.get('좌', 50) + l_scores.get('사', 50) + o_scores.get('짝', 50)
    }

    sorted_combos = sorted(combo_scores.items(), key=lambda x: x[1], reverse=True)
    top_combo = sorted_combos[0][0]
    single_hole, ax_idx = select_hole_within_combo(
        top_combo, s_scores, l_scores, o_scores, axis_acc=axis_acc, exclude_axis_idx=exclude_axis_idx
    )

    return top_combo, single_hole, ax_idx

# 🎯 [엔진 1] 4가지 완성형 중 최저 확률 4순위 + 1·2·3 통합 정방향 단폴 선택
def get_engine1_picks(records_tuple, axis_acc=(0.5, 0.5, 0.5), exclude_axis_idx=None):
    valid = [r[2] for r in records_tuple if r[2] in ALL_COMBOS]
    if len(valid) < 3: return '좌사', '좌', 0

    s_scores = score_pure_rule_axis([ITEM_MAP[r][0] for r in valid], '우', '좌')
    l_scores = score_pure_rule_axis([ITEM_MAP[r][1] for r in valid], '삼', '사')
    o_scores = score_pure_rule_axis([ITEM_MAP[r][2] for r in valid], '홀', '짝')

    combo_scores = {
        '우삼': s_scores.get('우', 50) + l_scores.get('삼', 50) + o_scores.get('짝', 50),
        '우사': s_scores.get('우', 50) + l_scores.get('사', 50) + o_scores.get('홀', 50),
        '좌삼': s_scores.get('좌', 50) + l_scores.get('삼', 50) + o_scores.get('홀', 50),
        '좌사': s_scores.get('좌', 50) + l_scores.get('사', 50) + o_scores.get('짝', 50)
    }

    sorted_combos = sorted(combo_scores.items(), key=lambda x: x[1], reverse=True)
    avoid_combo = sorted_combos[-1][0]
    single_hole, ax_idx = select_hole_within_combo(
        avoid_combo, s_scores, l_scores, o_scores, axis_acc=axis_acc, exclude_axis_idx=exclude_axis_idx
    )

    return avoid_combo, single_hole, ax_idx

# 🎯 [통합 분석 - 1번(비둘기집 2축 분할) + 2번(베이지안 함정축 배제) + 3번(고엔트로피 패스)]
def analyze_dual_system(records_tuple, rate1=0.0, rate2=0.0, axis_acc=(0.5, 0.5, 0.5)):
    valid = [r[2] for r in records_tuple if r[2] in ALL_COMBOS]
    if len(valid) < 3:
        return {
            'avoid1': '좌사', 'hole1': '좌',
            'avoid2': '우삼', 'hole2': '사',
            'is_pass': True,
            'rate1': 0.0, 'rate2': 0.0,
            'pattern_str': '-', 'bet_guide': '⛔ 패스 추천 (데이터 부족)'
        }

    r1_cmp = round(rate1, 1)
    r2_cmp = round(rate2, 1)

    if r1_cmp > r2_cmp:
        avoid1, hole1, ax1 = get_engine1_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=None)
        avoid2, hole2, _ = get_engine2_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=ax1)
        lead_str = f"오늘 3축 엔진1 선점({r1_cmp:.1f}% > {r2_cmp:.1f}%)"
    elif r2_cmp > r1_cmp:
        avoid2, hole2, ax2 = get_engine2_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=None)
        avoid1, hole1, _ = get_engine1_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=ax2)
        lead_str = f"오늘 3축 엔진2 선점({r2_cmp:.1f}% > {r1_cmp:.1f}%)"
    else:
        avoid2, hole2, ax2 = get_engine2_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=None)
        avoid1, hole1, _ = get_engine1_picks(records_tuple, axis_acc=axis_acc, exclude_axis_idx=ax2)
        lead_str = f"오늘 3축 동률({r1_cmp:.1f}% == {r2_cmp:.1f}%)"

    pattern_display = " ➔ ".join(valid[-4:]) if valid else "-"
    is_high_entropy = check_high_entropy_zone(records_tuple)
    is_pass = (r1_cmp == r2_cmp) or is_high_entropy

    if r1_cmp == r2_cmp:
        bet_guide = f"⛔ [오늘 3축 승률 동률({r1_cmp:.1f}%) ➔ 통합단폴 패스] 엔진1:`[{hole1}]` / 엔진2:`[{hole2}]`"
    elif is_high_entropy:
        bet_guide = f"⛔ [고엔트로피 혼조구간(82점 미만 2축↑) ➔ 통합단폴 패스] 엔진1:`[{hole1}]` / 엔진2:`[{hole2}]`"
    else:
        bet_guide = f"🎯 [{lead_str} | 1·2·3 통합 GO] 엔진1:`[{hole1}]` / 엔진2:`[{hole2}]`"

    return {
        'avoid1': avoid1, 'hole1': hole1,
        'avoid2': avoid2, 'hole2': hole2,
        'is_pass': is_pass,
        'rate1': r1_cmp, 'rate2': r2_cmp,
        'pattern_str': pattern_display,
        'bet_guide': bet_guide
    }

def calculate_stats(records_tuple, history_store, target_date=None):
    n = len(records_tuple)
    if n < 4: return None, {}, {}

    daily_tracker = {}

    tot_all = 0
    combo_tot = 0
    pass_cnt = 0
    avoid1_win, avoid2_win = 0, 0
    single1_win, single2_win = 0, 0
    combo_single_win = 0

    history_picks = {}

    for i in range(3, n):
        rec_date = records_tuple[i][0]
        act = records_tuple[i][2]
        past_sub = records_tuple[:i]

        if rec_date not in daily_tracker:
            daily_tracker[rec_date] = {'tot': 0, 'm1': 0, 'm2': 0, 'ax_hits': [0, 0, 0]}

        d_info = daily_tracker[rec_date]
        curr_r1 = (d_info['m1'] / d_info['tot'] * 100.0) if d_info['tot'] > 0 else 0.0
        curr_r2 = (d_info['m2'] / d_info['tot'] * 100.0) if d_info['tot'] > 0 else 0.0
        curr_ax_acc = tuple(
            (d_info['ax_hits'][k] / d_info['tot']) if d_info['tot'] > 0 else 0.5
            for k in range(3)
        )

        res = analyze_dual_system(past_sub, rate1=curr_r1, rate2=curr_r2, axis_acc=curr_ax_acc)
        history_picks[i] = res

        if act not in ALL_COMBOS:
            continue

        m1_hit = is_3marking_success(res['avoid1'], act)
        m2_hit = is_3marking_success(res['avoid2'], act)
        s1_hit = is_single_hole_hit(res.get('hole1'), act)
        s2_hit = is_single_hole_hit(res.get('hole2'), act)

        # 출발(0), 줄(1), 홀짝(2) 3개 축 각각의 오늘 적중률 실시간 집계
        valid_past = [r[2] for r in past_sub if r[2] in ALL_COMBOS]
        if len(valid_past) >= 3:
            p_s, _ = analyze_pure_rule_axis([ITEM_MAP[r][0] for r in valid_past], '우', '좌')
            p_l, _ = analyze_pure_rule_axis([ITEM_MAP[r][1] for r in valid_past], '삼', '사')
            p_o, _ = analyze_pure_rule_axis([ITEM_MAP[r][2] for r in valid_past], '홀', '짝')
            act_s, act_l, act_o = ACTUAL_ITEM_MAP[act]
            if p_s == act_s: d_info['ax_hits'][0] += 1
            if p_l == act_l: d_info['ax_hits'][1] += 1
            if p_o == act_o: d_info['ax_hits'][2] += 1

        d_info['tot'] += 1
        if m1_hit: d_info['m1'] += 1
        if m2_hit: d_info['m2'] += 1

        if not target_date or rec_date == target_date:
            tot_all += 1
            if m1_hit:
                avoid1_win += 1
            if s1_hit:
                single1_win += 1

            if m2_hit:
                avoid2_win += 1
            if s2_hit:
                single2_win += 1

            if res.get('is_pass'):
                pass_cnt += 1
            else:
                combo_tot += 1
                if s1_hit or s2_hit:
                    combo_single_win += 1

    daily_info_map = {}
    for dt_k, val in daily_tracker.items():
        r1 = (val['m1'] / val['tot'] * 100.0) if val['tot'] > 0 else 0.0
        r2 = (val['m2'] / val['tot'] * 100.0) if val['tot'] > 0 else 0.0
        ax_acc = tuple(
            (val['ax_hits'][k] / val['tot']) if val['tot'] > 0 else 0.5
            for k in range(3)
        )
        daily_info_map[dt_k] = (r1, r2, ax_acc)

    stats = {
        'tot_all': tot_all,
        'combo_tot': combo_tot,
        'pass_cnt': pass_cnt,
        'avoid1_win': avoid1_win, 'avoid1_lose': tot_all - avoid1_win, 'avoid1_rate': (avoid1_win/tot_all*100.0) if tot_all > 0 else 0.0,
        'single1_win': single1_win, 'single1_lose': tot_all - single1_win, 'single1_rate': (single1_win/tot_all*100.0) if tot_all > 0 else 0.0,
        'avoid2_win': avoid2_win, 'avoid2_lose': tot_all - avoid2_win, 'avoid2_rate': (avoid2_win/tot_all*100.0) if tot_all > 0 else 0.0,
        'single2_win': single2_win, 'single2_lose': tot_all - single2_win, 'single2_rate': (single2_win/tot_all*100.0) if tot_all > 0 else 0.0,
        'combo_single_win': combo_single_win, 'combo_single_lose': combo_tot - combo_single_win, 'combo_single_rate': (combo_single_win/combo_tot*100.0) if combo_tot > 0 else 0.0,
    }
    return stats, history_picks, daily_info_map

if not st.session_state.records:
    st.session_state.records = load_data()

records = st.session_state.records
records_tuple = tuple((r['date'], r['round'], r['result']) for r in records)

if st.session_state.show_bulk:
    st.markdown("**📋 과거 데이터 한 번에 복사/붙여넣기**")
    b_date = st.date_input("입력할 날짜 선택", datetime.now())
    b_start_rd = st.number_input("시작 회차 번호", min_value=1, max_value=288, value=1)
    raw_text = st.text_area("텍스트 붙여넣기", height=180, placeholder="예시:\n우사 우삼 좌사 좌삼 우사")
    col_b1, col_b2 = st.columns(2)
    if col_b1.button("📥 데이터 일괄 추가", use_container_width=True):
        found_items = re.findall(r'우사|우삼|좌사|좌삼', raw_text)
        if found_items:
            push_backup()
            curr_rd, curr_dt = int(b_start_rd), b_date
            for item in found_items:
                st.session_state.records.append({'date': curr_dt.strftime("%Y-%m-%d"), 'round': curr_rd, 'result': item})
                curr_rd += 1
                if curr_rd > 288:
                    curr_rd = 1
                    curr_dt = curr_dt + timedelta(days=1)
            st.session_state.records = st.session_state.records[-MAX_DATA_SIZE:]
            sync_all_records_db(st.session_state.records)
            st.toast(f"총 {len(found_items)}개 일괄 등록 완료!")
            st.session_state.show_bulk = False
            st.session_state.manual_target_round = None
            st.rerun()
    if col_b2.button("❌ 취소", use_container_width=True):
        st.session_state.show_bulk = False
        st.rerun()

elif not records:
    st.markdown("**⚙️ 최초 환경 설정**")
    init_date = st.date_input("날짜 선택", datetime.now())
    init_round = st.number_input("시작 회차 번호", min_value=1, max_value=288, value=1)
    sel = st.segmented_control(label="첫 결과 선택", options=ALL_COMBOS, selection_mode="single", label_visibility="collapsed", key="init_seg_ctrl")
    if sel:
        push_backup()
        dt_s, rd_n = init_date.strftime("%Y-%m-%d"), int(init_round)
        st.session_state.records.append({'date': dt_s, 'round': rd_n, 'result': sel})
        add_single_record_db(dt_s, rd_n, sel)
        st.rerun()

else:
    real_date_str, real_round_num = get_current_realtime_round()
    last_rec = records[-1]
    
    col_info, col_sync = st.columns([2, 1])
    with col_info:
        st.markdown(f"**현재 실제 시각: {real_date_str} / {real_round_num}회차 진행 중**")
        st.markdown(f"**DB 마지막 입력: {last_rec['date']} / {last_rec['round']}회차**")
    
    with col_sync:
        if st.button("⏰ 현재 회차로 점프", use_container_width=True):
            st.session_state.manual_target_round = real_round_num
            st.toast(f"오늘 ({real_date_str}) {real_round_num}회차로 이동했습니다!")
            st.rerun()

    if st.session_state.manual_target_round is not None:
        next_round = st.session_state.manual_target_round
        curr_date = real_date_str
    else:
        if last_rec['round'] >= 288:
            next_round = 1
            curr_date = (datetime.strptime(last_rec['date'], "%Y-%m-%d") + timedelta(days=1)).strftime("%Y-%m-%d")
        else:
            next_round = last_rec['round'] + 1
            curr_date = last_rec['date']

    if st.button("📋 텍스트 대량 추가", use_container_width=True):
        st.session_state.show_bulk = True
        st.rerun()

    st.markdown("---")

    recent_stat, history_picks, daily_info_map = calculate_stats(records_tuple, st.session_state.get("history_store", {}))
    recent_cnt = len(records)
    st.markdown(f"**누적 엔진 성적 (최근 {recent_cnt}개 기준)**")
    if recent_stat:
        st.markdown(f"🔥 **통합 단폴 : {recent_stat['combo_single_win']}승 {recent_stat['combo_single_lose']}패 ({recent_stat['combo_single_rate']:.1f}%) | 패스 {recent_stat['pass_cnt']}회**")
        st.markdown(f"🎯 **엔진1 : 3마킹 {recent_stat['avoid1_win']}승 {recent_stat['avoid1_lose']}패 ({recent_stat['avoid1_rate']:.1f}%) | 단폴 {recent_stat['single1_win']}승 {recent_stat['single1_lose']}패 ({recent_stat['single1_rate']:.1f}%)**")
        st.markdown(f"🎯 **엔진2 : 3마킹 {recent_stat['avoid2_win']}승 {recent_stat['avoid2_lose']}패 ({recent_stat['avoid2_rate']:.1f}%) | 단폴 {recent_stat['single2_win']}승 {recent_stat['single2_lose']}패 ({recent_stat['single2_rate']:.1f}%)**")

    st.markdown("---")

    try: dt_obj = datetime.strptime(curr_date, "%Y-%m-%d"); w_str = WEEKDAYS[dt_obj.weekday()]
    except Exception: w_str = ""
    today_stat, _, _ = calculate_stats(records_tuple, st.session_state.get("history_store", {}), target_date=curr_date)
    st.markdown(f"**오늘 누적 엔진 성적 ({curr_date} {w_str})**")
    if today_stat:
        st.markdown(f"🔥 **통합 단폴 : {today_stat['combo_single_win']}승 {today_stat['combo_single_lose']}패 ({today_stat['combo_single_rate']:.1f}%) | 패스 {today_stat['pass_cnt']}회**")
        st.markdown(f"🎯 **엔진1 : 3마킹 {today_stat['avoid1_win']}승 {today_stat['avoid1_lose']}패 ({today_stat['avoid1_rate']:.1f}%) | 단폴 {today_stat['single1_win']}승 {today_stat['single1_lose']}패 ({today_stat['single1_rate']:.1f}%)**")
        st.markdown(f"🎯 **엔진2 : 3마킹 {today_stat['avoid2_win']}승 {today_stat['avoid2_lose']}패 ({today_stat['avoid2_rate']:.1f}%) | 단폴 {today_stat['single2_win']}승 {today_stat['single2_lose']}패 ({today_stat['single2_rate']:.1f}%)**")

    st.markdown("---")

    if len(records_tuple) >= 4 and history_picks:
        last_idx = len(records_tuple) - 1
        prev_res = history_picks.get(last_idx)
        prev_actual = last_rec['result']
        st.markdown(f"**직전회차 결과 ( {last_rec['round']}회차 )**")
        if prev_actual == "PASS":
            st.markdown("결과 : **수동 패스(PASS)**")
        else:
            act_full = ACTUAL_FULL_MAP.get(prev_actual, prev_actual)
            s1_hit = prev_res and is_single_hole_hit(prev_res.get('hole1'), prev_actual)
            s2_hit = prev_res and is_single_hole_hit(prev_res.get('hole2'), prev_actual)
            avoid1_ok = "3마킹승 🎯" if prev_res and is_3marking_success(prev_res['avoid1'], prev_actual) else "3마킹패 ❌"
            single1_ok = "단폴승 🔥" if s1_hit else "단폴패"
            avoid2_ok = "3마킹승 🎯" if prev_res and is_3marking_success(prev_res['avoid2'], prev_actual) else "3마킹패 ❌"
            single2_ok = "단폴승 🔥" if s2_hit else "단폴패"

            if prev_res and prev_res.get('is_pass'):
                combo_ok = "통합단폴 패스 ⛔"
            else:
                combo_ok = "통합단폴 승 🔥" if (s1_hit or s2_hit) else "통합단폴 패 ❌"

            st.markdown(f"실제 결과 : **{act_full}** ➔ **{combo_ok}**")
            if prev_res:
                e1_full = f"{ITEM_FULL_MAP.get(prev_res['avoid1'], prev_res['avoid1'])} / 단폴[{prev_res.get('hole1','-')}]"
                e2_full = f"{ITEM_FULL_MAP.get(prev_res['avoid2'], prev_res['avoid2'])} / 단폴[{prev_res.get('hole2','-')}]"
                st.markdown(f"🎯 **엔진1 : {e1_full}** ➔ {avoid1_ok} / {single1_ok}")
                st.markdown(f"🎯 **엔진2 : {e2_full}** ➔ {avoid2_ok} / {single2_ok}")

    st.markdown("---")

    today_r1, today_r2, today_ax_acc = daily_info_map.get(curr_date, (0.0, 0.0, (0.5, 0.5, 0.5)))
    curr_res = analyze_dual_system(records_tuple, rate1=today_r1, rate2=today_r2, axis_acc=today_ax_acc)

    if curr_res:
        next_rd_key = f"{curr_date}_{next_round}"
        st.session_state.history_store[next_rd_key] = curr_res

    st.markdown(f"**이번회차 엔진 분석 ( {next_round}회차 )**")
    st.markdown(f"📢 **[배팅 가이드]: {curr_res['bet_guide']}**")
    st.markdown(f"📊 **최근 진행 흐름**: `{curr_res['pattern_str']}`")
    
    e1_disp = f"{ITEM_FULL_MAP.get(curr_res['avoid1'], curr_res['avoid1'])} / 단폴[{curr_res['hole1']}]"
    e2_disp = f"{ITEM_FULL_MAP.get(curr_res['avoid2'], curr_res['avoid2'])} / 단폴[{curr_res['hole2']}]"
    
    st.markdown(f"🎯 **[엔진 1]: `{e1_disp}`** `[반대 {ITEM_FULL_MAP[OPPOSITE_COMBO_MAP[curr_res['avoid1']]]} 제외]`")
    st.markdown(f"🎯 **[엔진 2]: `{e2_disp}`** `[반대 {ITEM_FULL_MAP[OPPOSITE_COMBO_MAP[curr_res['avoid2']]]} 제외]`")

    st.markdown("---")
    st.markdown("**결과 입력**")

    input_val = st.segmented_control(
        label="결과 선택",
        options=ALL_COMBOS,
        selection_mode="single",
        label_visibility="collapsed",
        key=f"seg_ctrl_{len(records)}_{records[-1]['round'] if records else 0}"
    )

    if input_val:
        push_backup()
        st.session_state.records.append({'date': curr_date, 'round': next_round, 'result': input_val})
        if len(st.session_state.records) > MAX_DATA_SIZE:
            st.session_state.records = st.session_state.records[-MAX_DATA_SIZE:]
            sync_all_records_db(st.session_state.records)
        else: add_single_record_db(curr_date, next_round, input_val)
        
        if st.session_state.manual_target_round is not None:
            st.session_state.manual_target_round += 1
            if st.session_state.manual_target_round > 288:
                st.session_state.manual_target_round = 1
        st.rerun()

    st.markdown("---")

    st.markdown('<div class="ctrl-container">', unsafe_allow_html=True)
    if st.button("패스", use_container_width=True, key="btn_pass"):
        push_backup()
        st.session_state.records.append({'date': curr_date, 'round': next_round, 'result': "PASS"})
        if len(st.session_state.records) > MAX_DATA_SIZE:
            st.session_state.records = st.session_state.records[-MAX_DATA_SIZE:]
            sync_all_records_db(st.session_state.records)
        else: add_single_record_db(curr_date, next_round, "PASS")
        
        if st.session_state.manual_target_round is not None:
            st.session_state.manual_target_round += 1
            if st.session_state.manual_target_round > 288:
                st.session_state.manual_target_round = 1
        st.toast(f"{next_round}회차 패스")
        st.rerun()

    if st.button("⬅ 직전회차로 이동", use_container_width=True, key="btn_prev_round"):
        curr_target = next_round
        if curr_target > 1:
            st.session_state.manual_target_round = curr_target - 1
            st.toast(f"{curr_target - 1}회차로 이동했습니다.")
            st.rerun()

    if st.button("초기화", use_container_width=True, key="btn_reset"):
        push_backup()
        st.session_state.records = []
        st.session_state.history_stack = []
        st.session_state.history_store = {}
        st.session_state.manual_target_round = None
        sync_all_records_db([])
        st.rerun()

    if st.button("되돌리기", use_container_width=True, key="btn_undo"):
        if st.session_state.history_stack:
            st.session_state.records = st.session_state.history_stack.pop()
            st.session_state.manual_target_round = None
            sync_all_records_db(st.session_state.records)
            st.rerun()

    export_lines = [f"{r['date']}|{r['round']}|{r['result']}" for r in records]
    export_bytes = "\n".join(export_lines).encode("utf-8-sig")
    st.download_button(label="📥 현재 누적 데이터 TXT 다운로드 (백업)", data=export_bytes, file_name=f"ladder_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt", mime="text/plain", use_container_width=True, key="btn_download")
    st.markdown('</div>', unsafe_allow_html=True)

    st.markdown("---")

    st.markdown("**오늘 세부 결과 (엔진 대조 리스트)**")
    if len(records_tuple) >= 4 and history_picks:
        rows = []
        today_indices = [idx for idx, r in enumerate(records_tuple) if r[0] == curr_date]
        for i in reversed(today_indices):
            if i < 3: continue
            res_prev = history_picks.get(i)
            act_item, rd_num = records_tuple[i][2], records_tuple[i][1]
            if act_item == "PASS": continue
            act_full = ACTUAL_FULL_MAP.get(act_item, act_item)

            if res_prev:
                m1 = "3마킹승" if is_3marking_success(res_prev['avoid1'], act_item) else "3마킹패"
                s1 = "단폴승 🔥" if is_single_hole_hit(res_prev.get('hole1'), act_item) else "단폴패"
                m2 = "3마킹승" if is_3marking_success(res_prev['avoid2'], act_item) else "3마킹패"
                s2 = "단폴승 🔥" if is_single_hole_hit(res_prev.get('hole2'), act_item) else "단폴패"

                if res_prev.get('is_pass'):
                    combo_mark = "패스 ⛔"
                else:
                    combo_mark = "승 🎯" if (is_single_hole_hit(res_prev.get('hole1'), act_item) or is_single_hole_hit(res_prev.get('hole2'), act_item)) else "패 ❌"

                e1_txt = f"{ITEM_FULL_MAP.get(res_prev['avoid1'], '-')}[{res_prev.get('hole1', '-')}] ({m1}/{s1})"
                e2_txt = f"{ITEM_FULL_MAP.get(res_prev['avoid2'], '-')}[{res_prev.get('hole2', '-')}] ({m2}/{s2})"
            else:
                e1_txt, e2_txt, combo_mark = "-", "-", "-"

            rows.append({
                "회차": f"{rd_num}회",
                "실제 결과": act_full,
                "통합단폴": combo_mark,
                "엔진1": e1_txt,
                "엔진2": e2_txt
            })
        if rows: st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        else: st.markdown("오늘 유효한 회차가 없습니다.")
