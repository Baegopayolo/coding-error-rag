"""실습 기록과 연습 노트를 사례별 JSONL로 바꾼다. 별도 설치 불필요."""
from pathlib import Path
import json
import re
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parent
NOTES = ROOT / "notes"
DEST = ROOT / "data" / "notes.jsonl"
FIELDS = ["증상", "원인", "해결", "확인"]


def parse_note(path: Path):
    """1. 문서 제목과 각 소제목, 네 가지 필드를 추출한다."""
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
        raise ValueError(f"{path.name} 첫 줄에 # 문서 제목이 필요합니다.")
    title = lines[0][2:].strip()
    starts = [i for i, line in enumerate(lines) if line.startswith("## ")]
    if not starts or any(x.strip() for x in lines[1:starts[0]]):
        raise ValueError(f"{path.name} 제목 다음에는 ## B03 사례 제목 형식을 사용하세요.")

    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(lines)
        header = re.fullmatch(r"## ([A-Z][0-9]{2,})\s+(.+)", lines[start].strip())
        if not header:
            raise ValueError(f"{path.name} {start + 1}행의 사례 번호나 제목을 확인하세요.")
        code, heading = header.groups()
        fields = {}
        for row, line in enumerate(lines[start + 1:end], start + 2):
            if not line.strip():
                continue
            label, sep, value = line.partition("|")
            label = label.strip()
            if not sep or label not in FIELDS or not value.strip() or label in fields:
                raise ValueError(f"{path.name} {row}행에서 필드 이름, 구분자, 중복, 빈 값을 확인하세요.")
            fields[label] = value.strip()
        missing = set(FIELDS) - fields.keys()
        if missing:
            raise ValueError(f"{code} 누락 항목 {sorted(missing)}")
        yield title, code, heading, fields, start + 1


def make_chunks(path: Path):
    """2. 사례 하나를 한 청크로 묶고 수업 코드가 읽는 필드에 맞춘다."""
    for title, code, heading, fields, row in parse_note(path):
        body = "\n".join(f"{label} | {fields[label]}" for label in FIELDS)
        yield {
            "id": code,
            "page_content": body,
            # 기존 배포본의 source_label과 호환되도록 문서명, 번호, 제목을 매핑한다.
            "metadata": {
                "규정명": title, "조번호": code, "조제목": heading,
                "source_file": path.name, "원문시작행": row
            },
        }


def prepare(notes=NOTES, dest=DEST):
    """3. Markdown을 기준으로 검사하고 필요한 경우에만 JSONL을 원자적으로 교체한다."""
    files = sorted(notes.glob("*.md"))
    records = [item for file in files for item in make_chunks(file)]
    if not records:
        raise ValueError("notes 폴더에 .md 예시 파일을 넣으세요.")
    ids = [r["id"] for r in records]
    if len(ids) != len(set(ids)):
        raise ValueError("사례 번호가 중복됩니다. 자료 전체에서 각각 다르게 지정하세요.")
    output = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records)
    if not dest.exists() or dest.read_text(encoding="utf-8") != output:
        dest.parent.mkdir(exist_ok=True, parents=True)
        with NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=dest.parent,
                                suffix=".tmp", delete=False) as fp:
            fp.write(output)
        Path(fp.name).replace(dest)
    rows = [json.loads(line) for line in dest.read_text(encoding="utf-8").splitlines()]
    if rows != records:
        raise ValueError("변환 도중 원문이 바뀌었습니다. 다시 실행하세요.")
    return rows


def main():
    records = prepare()
    files = list(NOTES.glob("*.md"))
    print(f"원문 {len(files)}개 → 청크 {len(records)}개 → data/notes.jsonl")
    for item in records:
        print(item["id"], item["metadata"]["조제목"])


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        raise SystemExit(f"원문을 확인하세요. {exc}") from None
