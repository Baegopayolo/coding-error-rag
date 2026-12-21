"""실행 방법은 python -m streamlit run app.py 입니다."""
from html import escape
import re
from urllib.parse import quote

import streamlit as st

from answer import FactChatError, UNKNOWN, generate, label, provenance
from prepare import prepare
from search import KEYWORD, MODEL, TOP_K, VectorIndex, fallback, signature

st.set_page_config(page_title="CodeFix AI | 코딩 오류 해결 도우미", page_icon=":material/terminal:",
                   layout="centered", initial_sidebar_state="auto")

st.html("""
<style>
.block-container {padding-top:4.6rem !important; padding-bottom:3rem; max-width: 50rem;}
[data-testid="stSidebar"] [data-testid="stSidebarContent"] {border-right:1px solid #dfebe6}
[data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {padding-top:2.25rem;}
.brand {display:flex;align-items:center;gap:.7rem;font-size:1.28rem;letter-spacing:-.04em;
        font-weight:770;margin:.1rem 0 .95rem;color:#173c37}
.mark {background:#096d59;color:white;border-radius:12px;display:grid;place-items:center;
       width:40px;height:40px;font:bold 1.16rem monospace;letter-spacing:-.06em}
.eyebrow {color:#08765e; font-size:.78rem; letter-spacing:.075em; font-weight:700; margin-bottom:.45rem;}
.lead {font-size:clamp(1.8rem,4vw,2.38rem);letter-spacing:-.055em;line-height:1.3;
       font-weight:800;word-break:keep-all; margin:0 0 .55rem;}
.intro {color:#4e6766; line-height:1.75;word-break:keep-all;margin-bottom:.25rem}
.cf-info {display:flex;align-items:center;flex-wrap:wrap;gap:.55rem;font-size:.82rem;
          color:#4e6766;word-break:keep-all;}
.cf-info b {padding:.22rem .62rem;background:#e7f6f0;border-radius:8px;color:#096d59;}
.cf-info b.alt {background:#fff1db;color:#8c5104;}
.small-title {font-size:.84rem; color:#4c6463; font-weight:650;margin:.35rem 0;}
[data-testid="stChatMessage"] {padding:1rem;border-radius:16px;}
.st-key-try button {text-align:left; justify-content:flex-start !important; border-radius:12px;
                    padding:.85rem 1rem; color:#244442; border:1px solid #dae7e4;}
.st-key-try button:hover {background:#f2fbf8; border-color:#08765e;}
.st-key-try button p {text-align:left;word-break:keep-all;line-height:1.6;}
[data-testid="stExpander"] summary p {word-break:keep-all;}
.source-line {line-height:1.75; margin:.25rem 0 .46rem;overflow-wrap:anywhere;}
.source-line b {color:#086652;margin-right:.55rem}
.cf-answer {line-height:1.75;overflow-wrap:anywhere;white-space:pre-wrap;}
.cf-answer code {white-space:pre-wrap; color:#11685b;background:#edf5f2;padding:.08rem .25rem;}
.cf-answer a {color:#08765e;text-decoration:underline;text-underline-offset:3px;font-size:.92em}
</style>
""")


@st.cache_resource(show_spinner=False, max_entries=3)
def open_index(digest, _rows):
    # Streamlit은 밑줄 인자를 해시하지 않는다. digest는 전체 레코드와 모델에 의존한다.
    return VectorIndex(_rows)


def get_key():
    try:
        return str(st.secrets.get("OPENAI_API_KEY", "")).strip()
    except FileNotFoundError:
        return ""


def source_url(doc):
    meta = doc["metadata"]
    return ("https://github.com/Baegopayolo/coding-error-rag/blob/main/notes/"
            f"{quote(meta['source_file'])}?plain=1#L{meta['원문시작행']}")


def formatted(text, docs):
    # 답변에서 원격 이미지나 임의의 HTML을 실행하지 않고, 인용만 원문 링크로 연결한다.
    def cite(match):
        number = int(match.group(1))
        doc = docs[number - 1]
        return (f'<a href="{source_url(doc)}" target="_blank" rel="noopener noreferrer" '
                f'title="{escape(label(doc))}">{match.group(0)}</a>')

    safe = re.sub(r"\*\*([^*\n]+)\*\*", r"<b>\1</b>", escape(text))
    safe = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", safe)
    safe = re.sub(r"\[문서 (\d+)\]", cite, safe)
    return f'<div class="cf-answer">{safe}</div>'


def sources(docs, expanded):
    if not docs:
        return
    ids = " · ".join(doc["id"] for doc in docs)
    with st.expander(f"검색 근거 {len(docs)}개  | {ids}", expanded=expanded):
        for i, doc in enumerate(docs, 1):
            if i > 1:
                st.divider()
            meta = doc["metadata"]
            st.markdown(f"**[문서 {i}] {label(doc)}**")
            info = f"{provenance(doc)} · {meta['원문시작행']}행"
            if doc["distance"] is not None:
                info += f" · 코사인 거리 {doc['distance']:.4f}"
            st.caption(f"{info} · [원문 열기]({source_url(doc)})")
            for field in doc["page_content"].splitlines():
                name, _, body = field.partition(" | ")
                st.html(f'<div class="source-line"><b>{escape(name)}</b>{escape(body)}</div>')


def render(turn):
    with st.chat_message("user", avatar=":material/person:"):
        st.text(turn["question"])
    with st.chat_message("assistant", avatar=":material/terminal:"):
        st.caption(f"{turn['mode']} · {turn['status']}")
        if turn.get("answer"):
            st.html(formatted(turn["answer"], turn["docs"]))
        if turn.get("error"):
            st.warning(turn["error"])
        sources(turn["docs"], expanded=bool(turn.get("error")))


def ask(question, docs, mode, key):
    turn = {"question": question, "docs": docs, "mode": mode}
    if not docs:
        return dict(turn, answer=UNKNOWN, status="검색 결과 없음 · 생성 생략")
    if not key:
        return dict(turn, error="키가 없어 검색한 원문만 표시합니다.", status="FactChat 미연결")
    try:
        with st.spinner("FactChat이 검색한 노트와 질문을 대조하고 있어요…"):
            text = generate(question, docs, key)
        return dict(turn, answer=text, status="FactChat 답변 보류" if text == UNKNOWN else "FactChat 생성")
    except FactChatError as exc:
        return dict(turn, error=str(exc), status="FactChat 생성 실패")


if "turns" not in st.session_state:
    st.session_state.turns = []
with st.sidebar:
    st.html('<div class="brand"><div class="mark">&gt;_</div>CodeFix AI</div>')
    if st.button("대화 초기화", icon=":material/restart_alt:", width="stretch"):
        st.session_state.turns = []
    st.divider()

st.html("""
<div class="eyebrow">CodeFix AI &nbsp; / &nbsp; 실습 노트 검색</div>
<div class="lead" role="heading" aria-level="1">코딩 오류 해결 도우미</div>
<div class="intro">오류 메시지나 증상을 적어 주세요. 실습 노트에서 비슷한 사례를 찾아
원인과 해결 방법, 해결됐는지 확인하는 방법을 알려 드려요.</div>
""")
try:
    rows = prepare()
except (OSError, ValueError) as exc:
    st.error(f"노트 변환에 실패했습니다. {exc}" if isinstance(exc, ValueError) else "노트 파일을 읽을 수 없습니다.")
    st.stop()

digest = signature(rows)
if st.session_state.get("fallback_digest") != digest:
    st.session_state.pop("fallback_index", None)
with st.spinner("한국어 모델과 사례 색인을 준비하고 있어요. 첫 실행은 시간이 조금 걸려요."):
    if "fallback_index" in st.session_state:
        index = st.session_state.fallback_index
    else:
        try:
            index = open_index(digest, rows)
        except Exception as exc:
            index = st.session_state.fallback_index = fallback(rows, exc)
            st.session_state.fallback_digest = digest

key = get_key()
with st.sidebar:
    st.subheader("검색 설정")
    k = st.slider("검색할 사례 수", 1, min(8, len(rows)), min(TOP_K, len(rows))) if len(rows) > 1 else 1
    st.markdown(f"**등록된 청크 {index.count}개**")
    actual = sum(provenance(r) == "13주차 실제 기록" for r in rows)
    st.caption(f"13주차 실제 기록 {actual}개 · 연습 사례 {len(rows) - actual}개")
    if index.mode == KEYWORD:
        st.warning("원문 키워드 검색 · 의미 검색을 사용할 수 없어 전환했습니다.")
        if st.button("의미 검색 다시 연결", width="stretch"):
            st.session_state.pop("fallback_index", None)
            open_index.clear()
            st.rerun()
    else:
        st.badge(index.mode, color="green", icon=":material/check_circle:")
        st.caption(f"{MODEL} · 코사인 거리")
    st.caption("FactChat 키 등록됨" if key else "FactChat 키 미등록")
    st.divider()
    st.markdown("**근거 읽는 법**")
    st.caption("답변의 [문서 1]은 이번 검색의 첫 번째 사례예요. 검색 근거를 펼치면 사례 번호와 원문 위치를 볼 수 있어요.")
    st.caption("질문과 검색한 사례가 FactChat에 전송됩니다. 개인 정보나 비밀키는 입력하지 마세요.")

st.html(f'<div class="cf-info"><b class="{"alt" if index.mode == KEYWORD else ""}">{index.mode}</b>'
        f'<span>청크 {index.count}개 · 상위 {k}개 검색</span></div>')
if not key:
    st.info("현재는 원문 검색만 가능합니다. 앱 관리자가 Streamlit Secrets에 OPENAI_API_KEY를 등록하면 FactChat 답변이 표시됩니다.")

for turn in st.session_state.turns:
    render(turn)

example = None
placeholder = "어떤 오류가 발생했나요? 실행한 작업과 오류 메시지를 적어 주세요."
if not st.session_state.turns:
    # 짧은 화면에서도 첫 방문 때 대화창 쪽으로 자동 스크롤되지 않게 한다.
    with st.container():
        typed = st.chat_input(placeholder, max_chars=600, key="first_question")
    with st.container(key="try"):
        st.html('<div class="small-title">이런 질문으로 시작해 보세요</div>')
        for icon, sample in [
            ("terminal", "git status를 실행했는데 not a git repository가 떠요."),
            ("data_object", "JSONL을 읽을 때 여러 줄에서 파싱 오류가 나요."),
            ("cloud_off", "로컬에서는 되는데 배포하면 ModuleNotFoundError가 나요."),
        ]:
            if st.button(sample, icon=f":material/{icon}:", width="stretch"):
                example = sample
        st.caption("노트로 확인하기 어려운 내용은 추측하지 않아요.")

else:
    typed = st.chat_input(placeholder, max_chars=600, key="next_question")
question = (typed or example or "").strip()
if question:
    with st.chat_message("user", avatar=":material/person:"):
        st.text(question)
    with st.spinner("관련 사례를 찾고 있어요…"):
        try:
            docs = index.search(question, k)
        except Exception as exc:
            index = st.session_state.fallback_index = fallback(rows, exc)
            st.session_state.fallback_digest = digest
            docs = index.search(question, k)
    st.session_state.turns.append(ask(question, docs, index.mode, key))
    st.rerun()
