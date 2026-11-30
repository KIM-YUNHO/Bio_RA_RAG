# Bio RA RAG

[![tests](https://github.com/KIM-YUNHO/Bio_RA_RAG/actions/workflows/tests.yml/badge.svg)](https://github.com/KIM-YUNHO/Bio_RA_RAG/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**한국어** | [English](README.en.md)

**바이오시밀러 개발을 위한, 공개 규제 문서 기반 근거 인용형 질의응답 시스템**

<!-- TODO: 메인 RA 질의응답 화면 캡처 (답변 · 인용 · 근거가 강조된 원문 페이지) -->

바이오시밀러 개발사의 인허가(RA) 팀은 선행 사례를 읽는 데 많은 시간을 씁니다. 먼저 허가받은 제품을 EMA·FDA·Health Canada가 어떻게 심사했는지, 그 제품들이 어떤 시험·용량·PK 동등성 기준을 썼는지, 기관이 무엇을 질의했고 허가까지 얼마나 걸렸는지를 알아야 합니다. 그 답은 수백 쪽의 평가 보고서, 심사 자료, 제품 라벨에 흩어져 있고, 상당수는 표 안에 있습니다.

Bio RA RAG는 이 자료를 조사 도구로 바꿉니다. 사용자가 한국어로 이렇게 물으면:

> *"EMA SB17-1001과 ABP 654 20190230의 건강인 PK 시험을 비교해줘. 각 시험의 용량·경로·비교약·설계·추적 기간을 쓰고, 체중과 BMI는 실제 분포인지 선정 기준인지 구분해줘."*

**답변의 모든 주장이 공식 문서의 특정 페이지에 있는 인용 구간(문장 또는 표 셀)에 연결된 채** 돌아옵니다. 인용한 페이지는 근거 영역이 강조된 상태로 답변 옆에 표시됩니다. 근거로 뒷받침할 수 없는 주장은 추측하지 않고 답변에서 뺍니다.

첫 대상은 **우스테키누맙**(오리지널 Stelara)과 바이오시밀러 5종입니다: SB17(Pyzchiva), ABP 654(Wezenla / Wezlana), CT-P43(Steqeyma), Bmab 1200(Yesintek), BAT2206(Usymro / Starjemza).

## 핵심 성과

- **코퍼스:** EMA·FDA·Health Canada·ClinicalTrials.gov의 규제 문서 111건을 1,024차원 벡터 15,682개 청크로 색인했고, 기관 지침 21건을 따로 두었습니다.
- **모델이 꾸며낼 수 없는 인용.** LLM은 인용 ID만 고릅니다. 인용문·문서 버전·페이지는 코드가 원문에서 복원하고, 숫자·단위·표 셀·시험 경계를 검사합니다.
- **100문항 골든셋으로 검색 개선.** 크로스 인코더 리랭킹을 더해 Recall@8을 0.664에서 0.817로 올렸습니다.
- **답변 품질:** 29문항 루브릭(문항당 2회 실행)에서 384점 만점 중 278점 → 317점.
- **사람이 승인하는 에이전트형 수집.** 새 제품 추가를 자연어로 요청할 수 있습니다. LLM은 요청을 해석만 하고, 이름 확인·허가 상태·수집 계획은 코드가 검사합니다. 승인 없이는 아무것도 등록되지 않습니다.
- **모든 것을 버전 관리.** 색인 릴리스마다 매니페스트와 SHA-256 해시가 있고, 서비스 중인 릴리스는 PostgreSQL + pgvector 안의 포인터로 지정합니다.

## 아키텍처

```mermaid
flowchart LR
  subgraph offline_build["오프라인: 버전 관리되는 색인 구축"]
    A["수집 에이전트<br/>요청 → 계획 → 스테이징 → 승인"] --> B["수집<br/>EMA · FDA · Health Canada · CT.gov"]
    B --> C["전처리 (pipeline H)<br/>native 텍스트 · Docling · TableFormer<br/>선별 PaddleOCR-VL"]
    C --> D["구조 인식 청킹<br/>BGE-M3 임베딩"]
    D --> E[("PostgreSQL + pgvector<br/>릴리스 버전 관리")]
  end
  subgraph online_answer["온라인: 질문에 답하기"]
    Q["질문 (한국어)"] --> P["LLM 계획기<br/>사실 × 제품 × 기관"]
    P --> R["그룹별 하이브리드 검색<br/>dense + BM25 → RRF"]
    R --> RR["BGE 리랭커"]
    RR --> K["근거 패킹<br/>연결된 표 · 같은 시험 문맥"]
    K --> G["LLM 생성<br/>주장 + 인용 구간 ID"]
    G --> V["검증<br/>숫자 · 단위 · 표 · 경계<br/>LLM 검토"]
    V --> UI["3단 웹 화면<br/>범위 · 답변 · 원문 페이지"]
  end
  E --> R
```

## 동작 방식

### 1. 수집과 수집 에이전트

- `collection/`은 EMA·FDA·Health Canada·ClinicalTrials.gov의 공개 문서를 수집합니다. 원본 파일을 SHA-256 해시와 함께 저장하고, 페이지 텍스트를 파싱해 카탈로그(228건, PostgreSQL에 동기화)를 만듭니다.
- `ingestion/`은 새 제품을 추가하는 대화형 에이전트입니다. `gpt-4o-mini`는 요청을 Pydantic 계약으로 바꾸는 일만 하고, 나머지는 코드가 처리합니다.
  - **이름 확인:** 공식 제품 목록으로 만든 사전과 대조합니다.
  - **허가 상태:** 관할별로 확인합니다.
  - **수집 계획과 스테이징:** 수집 계획을 세우고 파일을 임시 영역에 받아 둡니다.
  - **승인:** 사람이 확인표를 승인하고, 승인은 그 확인표의 해시에 묶입니다. 등록할 때는 대상 계약을 다시 검사한 뒤에야 파일을 복사합니다.
  - **예외 상황:** 처리할 수 없는 요청은 이유와 함께 거절합니다. 예를 들어 오리지널보다 바이오시밀러를 먼저 요청한 경우, 오리지널이 둘인 성분인 경우입니다.
- 세션·대화·모델 호출·승인·이벤트는 PostgreSQL에 기록합니다.

### 2. 전처리: pipeline H

규제 PDF에는 깨끗한 텍스트층, 깨진 글꼴 인코딩, 스캔 페이지, 빽빽한 통계표가 섞여 있습니다. pipeline H(`pipelines/pipeline_h/`, `preprocess/`)는 다음과 같이 처리합니다.

- **텍스트:** PDF의 native 텍스트층을 먼저 씁니다. 깨진 글리프 인코딩을 복구하고, 필요한 곳에만 OCR(RapidOCR / PP-OCRv6)을 씁니다.
- **레이아웃과 표:** 레이아웃은 Docling Heron, 표 구조는 TableFormer로 인식합니다.
- **VLM 선별 사용:**
  - PP-DocLayoutV3와 테두리 검출로 빠졌거나 불완전한 표를 찾고, 그 영역만 PaddleOCR-VL로 보냅니다.
  - VLM 결과는 구조·숫자·라벨을 90% 이상 보존할 때만 원래 표를 대체합니다. 그렇지 않으면 원래 표를 유지합니다.
- **그림:** 캡션과 인쇄된 글자만 보존합니다. 그림 설명이나 그래프 수치를 생성하지 않으므로, 원문에 인쇄되지 않은 숫자는 색인에 들어가지 않습니다.
- **HTML 문서:** Health Canada 결정 문서는 별도의 DOM 경로로 처리합니다.

pipeline H는 고정된 15쪽 표본에서 9개 구성(A~H)을 비교해 골랐습니다. 고정 표 셀 88/90, 숫자 구절 32/34, 표 18/18, 그림 4/4를 맞혔고, VLM을 쓰지 않은 구성 중 가장 좋은 것은 셀 73/90이었습니다.

### 3. 색인

- **청킹:**
  - 청크는 절·시험·분석 단위를 따릅니다.
  - 본문은 768토큰을 목표로 하고(최대 1,024), 같은 절 안에서 96토큰씩 겹칩니다.
  - 표와 그림은 최대 2,048토큰까지 씁니다.
  - 표 헤더, 닫힌 행 묶음, 각주는 해당 행과 함께 둡니다.
- **임베딩:** 로컬에서 계산하는 `BAAI/bge-m3` dense 임베딩(1,024차원, L2 정규화)입니다. 입력 텍스트와 모델 리비전이 완전히 같을 때만 벡터를 재사용합니다.
- **릴리스:** 색인은 매니페스트와 해시를 갖춘 릴리스로 게시하고, `storage.publish_release`로 pgvector에 올립니다. 서비스는 DB에서 현재 릴리스를 읽습니다.

### 4. 검색

- **계획:** LLM 계획기가 질문을 답에 필요한 사실로 나눕니다. 사실마다 적응증·시험 번호 같은 한정어를 유지한 영어 검색어를 하나씩 만들고, 제품·기관 범위도 정합니다.
- **그룹별 검색:** *작업 × 제품 × 기관* 그룹마다 따로 검색합니다. 그래서 "5제품 × 3기관" 비교 질문이 한 제품의 문서에 쏠리지 않습니다.
- **순위:** 그룹마다 dense 상위 40개와 BM25 상위 40개(SQLite FTS5)를 RRF(reciprocal rank fusion)로 합칩니다. `BAAI/bge-reranker-v2-m3`가 후보를 다시 채점하고, 그 순위를 RRF로 한 번 더 결합합니다. 그룹별 상위 8개가 생성 단계로 넘어갑니다.

### 5. 생성과 검증

- **근거 패킹:**
  - 원문에서 절 제목과 시험 제목을 복원합니다.
  - 본문이 참조하는 표·그림을 붙이고, 같은 시험의 앞뒤 본문을 더합니다.
  - 인쇄된 시험 번호가 상속된 제목과 충돌하는 표는 뺍니다.
  - 원문 구간을 중간에서 자르지 않습니다. 65,536토큰 예산을 넘으면 근거 묶음 단위로 빼고 그 사실을 기록합니다.
- **인용:** 모델은 주장과 인용 구간 ID를 돌려주고, 코드가 원문에서 인용문을 다시 만듭니다. 그래서 인용문을 이어 붙이거나 지어낼 수 없습니다.
- **코드 검사:**
  - 숫자·날짜·단위가 인용 구간에 있어야 합니다.
  - 표 값은 헤더·투여군·단위·통계량과 맞아야 합니다.
  - 용량·경로·시점·비교약 조건을 확인합니다.
  - 문서·제품·시험·시험 파트의 경계를 지킵니다.
  - 기관의 판단과 신청자의 설명을 구분합니다.
- **검토:** 두 번째 LLM 호출이 각 주장을 인용과 대조합니다.
- **출력:** 검증을 통과한 주장만 답변에 나옵니다. 질문마다 `answered`·`partial`·`not_found`로 판정하고, 검토 메모와 기관 미팅 질문 초안을 만듭니다. 질문 하나에 LLM 호출은 최대 3회(계획·생성·검토)입니다.

### 6. 서비스

서비스는 FastAPI와 순수 JavaScript로 만들었습니다(`rag_service/`).

- **왼쪽:** 검색 범위(성분 → 제품 → 문서, 기관, 지침).
- **가운데:** 멀티턴 채팅과 개발 단계별 메모 보드(가교 검토, CMC, 비임상, 임상 1~3상 등).
- **오른쪽:** 원문 뷰어. 페이지 이미지, 근거 강조, 잘라낸 영역, PDF를 보여줍니다.
- **그 밖에:** 답변별 추가 전용 검토 기록, Markdown 내보내기, 수집 에이전트 창, OpenAPI 문서 페이지.

업무 공간 데모는 같은 근거 규칙을 사내 문서에 적용합니다. 가상의 협력사 이름을 쓴 합성 데이터입니다. 기준일을 고르면 요청·합의·보고서 상태를 다시 계산하고, 협력사 미팅과 기관 질의 대응 초안을 작성합니다.

<p align="center"><img src="docs/demo/internal_pipeline_v4/img/03_ai_draft_T4.png" width="720" alt="업무 공간 데모: 기관 질의 대응 AI 초안. 판단·근거·공백·다음 행동이 각각 원문 단위에 연결되어 있다"></p>

## 평가

모든 수치는 팀이 개발 중에 만든 고정 평가 세트에서 나왔습니다. 자세한 내용은 [07_EVALUATION](docs/current/07_EVALUATION.md)과 [서빙 구성 비교 보고서](docs/evaluation/CURRENT_SERVING_COMPARISON_2026-10-19.md)에 있습니다.

**검색 골든셋.** 100문항, 주 정답 묶음 235개입니다. 계획·질문·범위·정답을 고정하고 1·2차 검색을 채점했습니다.

| 구성 (같은 후보 풀) | Recall@8 | nDCG@8 | MRR |
| :-- | --: | --: | --: |
| 하이브리드(dense + BM25, RRF), 리랭커 없음 | 0.664 | 0.501 | 0.466 |
| + BGE 리랭커, RRF로 결합 **(서비스 중)** | **0.817** | **0.664** | **0.619** |
| + BGE 리랭커, 리랭커 순위만 사용 | 0.834 | 0.700 | 0.659 |

후보 풀의 Recall@40은 dense 0.821, BM25 0.864, 하이브리드 0.889입니다. 평균은 리랭커 순위만 쓰는 쪽이 더 높습니다. 다만 서비스 중인 RRF 결합은 리랭커 단독이 놓치는 허가일·첨가제 정답 일부를 상위 8개에 남기므로, 둘 중 무엇을 쓸지는 아직 정하지 않았습니다.

**답변 end-to-end.** 29문항 × 2회, 384점 만점 루브릭으로 채점했고, 주 LLM은 `gpt-5.6-luna`입니다.

| 구성 | 점수 / 384 | 검증에서 탈락한 주장 | 처리 시간 중앙값 / 최대 |
| :-- | --: | --: | :-- |
| 리랭킹 도입 전 | 278 | 86 | 17.5초 / 52초 |
| + 리랭커(질문 단위) + RRF | 311 | 85 | 18.1초 / 75초 |
| + 리랭커(사실 검색어 단위) | 305 | 72 | 20.3초 / 99초 |
| + 사실당 영어 검색어 1개, 한정어 유지 **(서비스 중)** | **317** | 71 | 18.5초 / 78초 |

**진단.**

- **손실 위치 분석:** 놓친 정답 항목마다 어느 단계(검색·순위·생성·검증·앞 단계)에서 빠졌는지 추적했습니다. 현재 구성에서 잃은 점수는 생성 22점, 순위 16점, 검증 12점이고, 검색 단계는 4점뿐입니다.
- **계획 안정성:** 사실 질문 39개마다 계획을 4번씩 새로 만들었습니다. 최저 사실 recall은 0.824 → 0.941로 올랐고, 계획에 따라 찾았다 못 찾았다 하는 정답 비율은 9.8% → 0%로 줄었습니다.

**수치를 읽을 때 주의할 점.**

- 29문항은 개발 내내 쓴 문항이라, 답변 점수가 이 문항들에 과적합됐을 수 있습니다.
- 골든셋 일부는 실버 정답이고, 도메인 전문가가 독립적으로 정답을 만들지 않았습니다.
- 인용 대조와 코드 검사는 전문가 검증이 아닙니다. 서비스도 `numeric_accuracy_certified: false`로 보고합니다.

## 측정으로 내린 결정

- **리랭커 질의 단위:** 리랭킹에 쓸 질의 단위를 골든셋으로 골랐습니다. 사실 단위 질의가 질문 단위보다 나았습니다(고정 계획 세트에서 Recall@8 0.843 대 0.804).
- **재청킹 후보 기각.** 절 제목 기준으로 다시 청킹한 릴리스 05를 끝까지 만들어 비교한 뒤 채택하지 않았습니다.
- **계획기 검색어에 한정어 유지.** 한정어를 빼면 검색 안정성 지표는 좋아졌지만, 답변 점수는 317 → 302로 떨어졌습니다.
- **날짜는 조회 계층으로.** 손실 분석 결과 남은 오류의 대부분이 허가일 타임라인에 있었습니다. 그래서 공식 목록에 있는 사실은 RAG 대신 조회로 답하는 [구조화 사실 계층 설계](docs/project/STRUCTURED_FACT_LAYER_DESIGN_2026-10-25.md)로 이어졌습니다.

## 기술 스택

| 영역 | 도구 |
| :-- | :-- |
| 언어·런타임 | Python 3.12, uv |
| 문서 처리 | PyMuPDF, pdfplumber, pypdfium2, Docling (Heron, TableFormer), RapidOCR, PP-OCRv6, PP-DocLayoutV3, PaddleOCR-VL |
| 검색 | BGE-M3 (dense), BM25 (SQLite FTS5), RRF, BGE-reranker-v2-m3, sentence-transformers, PyTorch (CUDA) |
| LLM | OpenAI API (계획·생성·검토 `gpt-5.6-luna`, 수집 에이전트 `gpt-4o-mini`), 선택적으로 Ollama |
| 데이터 | PostgreSQL 17 + pgvector 0.8 (Docker), psycopg, Pydantic 계약 |
| 서비스 | FastAPI, uvicorn, 순수 JavaScript |
| 품질 | `unittest` 약 1,100개 (GitHub Actions), 골든셋 검색 평가, 루브릭 기반 end-to-end 평가 |

## 저장소 구조

```text
collection/        문서 수집: 카탈로그, 다운로드, 파싱, 검증
ingestion/         수집 에이전트, PostgreSQL 접속과 마이그레이션
product_search/    에이전트가 쓰는 스테이징 수집 (discover → collect → promote)
pipelines/         pipeline_h: 표준 전처리 파이프라인
preprocess/        공용 전처리 라이브러리 (extraction, source, ocr, tables, visual)
rag/               청킹, 임베딩, 검색, 생성, 검증
  ├─ ra/           RA 답변 파이프라인: 계획, 검색, 읽기, 생성, 검토
  ├─ evidence/     근거 선택과 원문 대조
  ├─ index/        청킹, 임베딩, 릴리스
  ├─ retrieval/    하이브리드 검색, 리랭커, 범위
  └─ llm/          모델 클라이언트
rag_service/       FastAPI 서비스와 웹 화면
storage/           pgvector 적재와 릴리스 게시
eval/ · gold/      평가 스크립트와 정답 세트
tests/             영역별 단위 테스트
configs/ · data/   수집 규칙, 카탈로그, 릴리스 매니페스트 (구축된 색인은 git에 없음)
docs/              상세 문서
```

## 시작하기

전체 시스템을 돌리려면 로컬 모델, GPU, 구축된 색인이 필요합니다. 대부분은 1번으로 충분합니다.

### 1. 둘러보기 (설치 없음)

[평가](#평가) 절, [업무 공간 데모 안내](docs/demo/internal_pipeline_v4/README.md), 단계별 문서 [`docs/current/`](docs/current/README.md)부터 보세요.

### 2. 구축된 색인으로 서비스 실행

**필요한 것:**
- Windows와 PowerShell (보조 스크립트가 PowerShell입니다)
- Python 3.12와 [uv](https://docs.astral.sh/uv/)
- Docker
- CUDA 12.6을 지원하는 NVIDIA GPU (로컬 임베딩 모델과 리랭커용, 권장)
- OpenAI API 키

구축된 릴리스와 DB 덤프는 git에 없고, 팀 안에서 따로 공유합니다([`storage/HANDOFF.md`](storage/HANDOFF.md) 참고).

```powershell
# .env 생성, PostgreSQL + pgvector 실행, 덤프 복원, uv sync, 데이터 묶음 풀기, BGE-M3 내려받기
.\scripts\setup_local.ps1 -Dump <path\to\biosim.dump> -DataZip <path\to\biosim_data.zip>

# .env에 OPENAI_API_KEY를 넣은 뒤 서비스 시작: http://127.0.0.1:8897/
.\scripts\start_ra_service.ps1
```

### 3. 전체 워크플로우: 수집 → 전처리 → 색인 → 서빙

실제 사용자가 따르는 흐름입니다. GPU, 별도의 Docling/Paddle 환경(`pipelines/pipeline_h/vendor/compare_study_standalone/setup.ps1`, `download_models.py`), 그리고 전체 실행에 몇 시간이 필요합니다. 수집이 끝나도 색인 구축이 자동으로 이어지지 않으므로 단계마다 직접 실행합니다.

```powershell
# 1. 자연어로 제품 추가를 요청하고, 스테이징된 수집 결과를 에이전트(또는 서비스의 자료 수집 창)에서 승인
uv run python -m ingestion.agent

# 2. pipeline H로 전처리·청킹·임베딩
#    (먼저 pipelines/pipeline_h/config.example.json을 config.local.json으로 복사)
uv run python -X utf8 -m pipelines.pipeline_h.run --run pipelines/pipeline_h/runs/<run_name>

# 3. 릴리스를 pgvector에 게시하고 서비스 색인으로 지정한 뒤, 서비스 재시작
uv run python -m storage.publish_release data/versions/<release_id>/embedded/release --serve
```

기존 릴리스에 문서를 더할 때는 `prepare_supplement` → `run --supplement` → `merge_release` 순서로 실행합니다. 자세한 내용은 [02_PREPROCESSING](docs/current/02_PREPROCESSING.md)에 있습니다.

### 테스트

`uv sync`로 로컬 모델 스택까지 설치한 환경에서 전체 테스트:

```powershell
uv run python -X utf8 -B -m unittest discover -s tests -t .
uv run python -X utf8 -B -m unittest pipelines.pipeline_h.test_policy pipelines.pipeline_h.test_batch pipelines.pipeline_h.test_html_source
```

CI는 GPU 모델 스택·로컬 모델·데이터 없이 Linux에서 같은 테스트를 돌립니다. [`configs/env/requirements-ci.txt`](configs/env/requirements-ci.txt)를 설치하고, [`scripts/run_ci_tests.py`](scripts/run_ci_tests.py)에 적힌 6개(로컬 리랭커, Ollama 모델, 지침 원본 파일이 필요한 테스트)만 건너뜁니다. 나머지(약 1,070개)는 모두 통과해야 합니다.

```bash
pip install -r configs/env/requirements-ci.txt
python -X utf8 -B scripts/run_ci_tests.py
```

## 한계와 다음 단계

- **색인 구축이 수동입니다.** 수집한 제품은 전처리, 게시, 서비스 재시작을 거쳐야 검색됩니다. 자동 연결은 아직 없습니다.
- **범위가 좁습니다.** 색인은 성분 하나만 다룹니다. 오리지널(Stelara)과 PMDA 문서는 수집만 하고 색인하지 않았습니다.
- **독립 정답이 없습니다.** 평가 세트는 팀이 만들었고, 출력은 조사 보조 자료일 뿐 인증된 규제 자료가 아닙니다.
- **타임라인 질문이 가장 약합니다.** [구조화 사실 계층](docs/project/STRUCTURED_FACT_LAYER_DESIGN_2026-10-25.md)(설계만 하고 구현 전)은 허가일·MAH·유효기간 같은 공식 목록 사실을 조회로 답하게 합니다.
- **Windows 중심 도구입니다.** 예전 데이터 매니페스트에는 원래 작업 폴더의 절대 경로가 남아 있고, 실행 중에 `rag/index/portable_paths.py`가 이 저장소의 경로로 바꿉니다.

## 팀과 담당 역할

2026년 10월에 진행한 팀 프로젝트입니다. <!-- TODO: 팀 인원과 구성 -->

**담당: 팀장 · 엔드투엔드 시스템 설계 및 통합**

- RA 업무 조사로 문제를 정의하고, 첫 도메인(EMA·FDA·Health Canada의 우스테키누맙 바이오시밀러)을 정했습니다.
- 수집 에이전트부터 전처리, 색인, 검색, 검증된 생성, 웹 서비스까지 전체 워크플로우를 설계하고, 각 단계를 버전 관리되는 하나의 파이프라인으로 통합했습니다.
- 평가 체계(골든셋, 손실 위치 분석, 계획 안정성)를 만들고 설계 결정에 활용했습니다.
- 공유 코드베이스를 PR 리뷰 방식으로 운영했습니다.

## 상세 문서

| 문서 | 내용 |
| :-- | :-- |
| [docs/current/](docs/current/README.md) | 현재 서빙 상태를 단계별로 정리: 수집, 전처리, 색인, 검색, 생성, 서비스, 평가 |
| [docs/README.md](docs/README.md) | 전체 문서 목차 |
| [팀 운영 안내](docs/project/TEAM_GUIDE.md) | 이전 README: 폴더 구조, 데이터 버전, 로컬 설치, 변경 이력 |
| [RA 업무와 PoC 검토](docs/project/BIOSIMILAR_WORKFLOW_AND_POC_REVIEW_2026-10-04.md) | 문제 정의: 바이오시밀러 RA 업무가 실제로 어떻게 진행되는가 |
| [전처리 최종 선정](docs/preprocessing/FINAL_PREPROCESSING_DECISION_2026-10-14.md) | A~H 구성 비교와 H를 고른 이유 |
| [RAG 파이프라인 가이드](docs/rag/RAG_PIPELINE_CHUNK_EMBEDDING_GUIDE_2026-10-14.md) | 청킹·임베딩·검색·검증 상세 (2026-10-14 기준) |
| [질의 처리 변경 기록](docs/RA_QUERY_HANDLING_LOG.md) | 검색·생성 실험별 변경 기록 |
| [수집 에이전트 계획](docs/collection/INGESTION_AGENT_DB_PLAN_2026-10-14.md) | 에이전트 설계, DB 스키마, 구현 기록 |

## 라이선스와 데이터

- 코드는 [MIT 라이선스](LICENSE)로 공개합니다.
- 원문은 EMA·FDA·Health Canada·ClinicalTrials.gov의 공개 문서이며, 각 기관의 이용 조건을 따릅니다. 원본 PDF와 구축된 색인은 이 저장소에 없습니다.
- 사내 문서 데모는 합성 데이터와 가상의 회사명을 씁니다.
- 연구용 프로토타입이며, 규제·의학적 조언을 제공하지 않습니다.
