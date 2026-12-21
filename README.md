# 문서·이미지 → 키워드 추출 (터미널 버전)

파일을 넣으면 **분야 키워드 3개 / 날짜 / 프로그램 내용**을 터미널에 출력합니다.

- 문서(PDF, DOCX, TXT): 파서로 글자 추출
- 이미지(JPG, PNG 등): EasyOCR로 글자 인식 (한국어+영어)
- 정리: Qwen (기본은 Ollama 로컬 `qwen2.5:7b-instruct`)

## 1. 설치 (한 번만)

```bash
# 파이썬 3.10 이상
python -m venv .venv
# Windows: .venv\Scripts\activate    Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt       # EasyOCR이 PyTorch를 같이 받아서 수 GB, 시간이 좀 걸립니다

# Qwen (Ollama) — https://ollama.com 에서 설치 후
ollama pull qwen2.5:7b-instruct
```

## 2. 실행

```bash
python extract_keywords.py 안내문.pdf
python extract_keywords.py 포스터.jpg 기록.docx 메모.txt   # 여러 개 한 번에
python extract_keywords.py 포스터.jpg --show-text          # OCR로 읽은 원문도 같이 보기
python extract_keywords.py 포스터.jpg --json               # JSON으로 출력
```

출력 예시:

```
============================================================
파일: 포스터.jpg
------------------------------------------------------------
분야: AI, 해커톤, 팀프로젝트
날짜: 2026-07-10 ~ 2026-07-11
프로그램 내용: 교내에서 열리는 1박 2일 AI 해커톤으로 ...
============================================================
```

처음 이미지를 읽을 때 EasyOCR 모델(약 100MB)을 자동으로 내려받아서 1~2분 걸립니다.

## 3. 설정 (선택, 환경변수)

| 변수 | 기본값 | 설명 |
|---|---|---|
| `QWEN_BASE_URL` | `http://localhost:11434/v1` | OpenAI 호환 주소 (Ollama, vLLM, DashScope 모두 가능) |
| `QWEN_MODEL` | `qwen2.5:7b-instruct` | 모델 이름 |
| `QWEN_API_KEY` | `ollama` | 클라우드 쓸 때만 실제 키 |
| `OCR_LANGS` | `ko,en` | EasyOCR 언어 |
| `OCR_MIN_CONFIDENCE` | `0.3` | 이 값보다 신뢰도 낮은 OCR 줄은 버림 |
| `OCR_GPU` | `off` | NVIDIA GPU가 있으면 `on` |

예: `QWEN_MODEL=qwen2.5:3b python extract_keywords.py a.pdf` (PC가 느리면 작은 모델)
