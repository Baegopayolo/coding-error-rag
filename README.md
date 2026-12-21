# CodeFix AI | 코딩 오류 해결 도우미

[공개 앱에서 질문하기](https://baegopayolo-codefix-ai.streamlit.app/) · [앱 소스](app.py) · [실습 노트](notes/)

오류 메시지나 증상을 한국어로 질문하면 관련 실습 사례를 검색합니다. FactChat이 원인, 해결 방법, 확인 방법을 설명하고 인용 번호를 붙입니다. 예를 들어 `배포 후 ModuleNotFoundError가 떠요`라고 입력한 뒤 **검색 근거**를 펼쳐 직접 대조할 수 있습니다.

## 어떤 기록을 찾나요?

검색 자료는 `rag-practice.zip`의 Markdown 네 파일입니다. 13주차 학칙 원문이나 다른 JSONL은 검색하지 않습니다.

| 원문 | 사례 | 구분 | 다루는 문제 |
|---|---|---|---|
| [01_data.md](notes/01_data.md) | A01~A04 | 연습 4건 | 등록 0개, JSON 형식, 본문 추출, 입력 길이 |
| [02_answers.md](notes/02_answers.md) | B01~B04 | 연습 4건 | 키워드 전환, 유사 사례, 생성 실패, 근거 부족 |
| [03_cloud.md](notes/03_cloud.md) | C01~C04 | 연습 4건 | 실행 파일, 패키지, 접근 범위, 갱신 |
| [04_week13.md](notes/04_week13.md) | W01~W05 | 13주차 과제 점검·배포에서 실제 관찰한 5건 | Git 경로와 소유권, 비공개 저장소 조회, FactChat 키, 공개 링크 검증 |

당시 상황과 해결 결과는 W01~W05를 기준으로 읽습니다. W04의 161개는 당시 규정 앱의 등록 수입니다. 이 프로젝트는 17개 사례를 사용합니다. C01에 나온 실행 파일명도 옛 실습에 해당하며 이 앱의 진입점은 `app.py`입니다.

## 실행하기

로컬에서는 Python 3.13, Streamlit Community Cloud에서는 Python 3.14로 실행했습니다. 저장소 루트에서 아래 명령을 사용하세요. Windows PowerShell 예시입니다.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe prepare.py
.\.venv\Scripts\python.exe -m streamlit run app.py
```

첫 실행에 Hugging Face에서 [jhgan/ko-sroberta-multitask](https://huggingface.co/jhgan/ko-sroberta-multitask) 토크나이저와 ONNX 가중치를 내려받습니다. 로컬에서 답변을 생성하려면 `.streamlit/secrets.toml`에 아래 이름으로 FactChat 키를 설정합니다. 키가 없으면 검색과 원문 확인만 가능합니다.

```toml
OPENAI_API_KEY = "여기에 본인의 FactChat 키 입력"
```

[Streamlit Community Cloud](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy)에서는 `Baegopayolo/coding-error-rag` → `main` → `app.py`로 배포하고 앱의 Secrets에 같은 설정을 저장합니다. 키는 Git에 넣지 않습니다. 공개 앱에서 방문자가 질문하면 키 소유자의 크레딧이 사용될 수 있습니다. 질문과 검색 원문이 FactChat에 전송되므로 개인정보와 키를 질문에 넣지 마세요.

## 한 질문을 처리하는 과정

1. **파싱과 청킹** · [prepare.py](prepare.py)가 `## 사례번호 제목` 단위로 증상, 원인, 해결, 확인을 묶습니다. 네 필드의 누락·중복과 전체 ID 중복을 검사해 [data/notes.jsonl](data/notes.jsonl)에 한 사례를 한 줄로 저장합니다. `id`는 사례 번호, `page_content`는 네 필드, `metadata`는 노트명·번호·제목·파일명·시작 행입니다. 수업 호환 필드 `규정명/조번호/조제목`은 각각 노트명/사례 번호/제목을 뜻합니다.
2. **색인** · [search.py](search.py)가 제목과 본문을 최대 512토큰으로 인코딩하고 패딩을 뺀 토큰 벡터를 평균냅니다. 입력과 메타데이터, 모델 리비전 등을 SHA-256으로 요약합니다. 같은 값이면 메모리 또는 `.codefix/`의 동일 컬렉션을 재사용합니다. 바뀌면 별도 컬렉션을 생성해 이전 문서가 섞이지 않게 합니다. 로컬 DB가 사라져도 다시 구축할 수 있습니다.
3. **검색** · 질문에도 같은 인코더를 적용하고 ChromaDB에서 코사인 거리가 작은 순으로 가져옵니다. 기본 3개이며 화면에서 1~8개로 조절합니다. 모델 또는 DB 장애가 발생하면 SQLite FTS5 키워드 검색으로 전환하고 화면에 명시합니다. 한글 두 글자와 영문 단어를 검색하고, 인접한 검색어가 함께 나오는 사례를 우선한 뒤 BM25 순위를 씁니다.
4. **생성** · [answer.py](answer.py)는 현재 질문과 순위별 원문, 사례 유형·위치를 FactChat의 `gpt-5.5`에 전달합니다. 직접적인 근거가 없으면 “제공된 노트에서 확인할 수 없습니다”라고 답하도록 지시합니다. 생성 실패나 잘못된 인용 번호는 별도로 표시합니다. 번호 검사만으로 답변의 사실성이 보장되지는 않습니다.
5. **대조** · [app.py](app.py)의 [문서 1]은 이번 검색의 첫 결과입니다. 인용을 누르면 GitHub 원문으로 이동합니다. 검색 근거에서는 사례 ID, 파일명, 시작 행, 실제 기록 여부와 본문을 볼 수 있습니다. 대화는 현재 세션에만 보관하며 이전 질문을 다음 검색에 섞지 않습니다.

원문을 고치려면 `notes/*.md`를 수정한 뒤 `python prepare.py`를 실행하고 변경한 원문과 JSONL을 함께 커밋합니다. 앱도 실행할 때 원문과 변환본을 대조합니다. JSONL만 고치면 다음 실행에서 Markdown 내용으로 복구됩니다.

## 동작 점검

위 가상환경에서 `python -m unittest -v`로 출처 복원, 누락·중복 거부, 검색 결과 전달, 인용 번호 검사, 키워드 검색, 실제 ChromaDB 조회와 입력 갱신을 점검합니다. 생성 함수의 단위 테스트는 모의 응답을 씁니다. 실제 FactChat 성공 여부는 공개 앱에서 **FactChat 생성** 표시와 인용 원문을 함께 확인해야 합니다.

## 설계 참고

- 수업의 `rag-demo-with-data.zip`에서 JSONL 읽기, 마스크 평균, 코사인 검색과 Streamlit 대화 구조를 참고했습니다. 첨부본은 미리 준비한 DB를 엽니다.
- [13주차 GitHub 배포본](https://github.com/Baegopayolo/rag-demo)의 [색인 구축](https://github.com/Baegopayolo/rag-demo/blob/main/chromaDB_build.py)과 [생성 코드](https://github.com/Baegopayolo/rag-demo/blob/main/chromaDB_RAG.py)에서 ONNX 모델 리비전, 자동 준비, 키워드 대체와 FactChat 호출 방식을 참고했습니다. 새 앱은 별도 저장소와 DB를 씁니다.
