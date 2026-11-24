# Skill Switch

Claude Code의 스킬·명령·플러그인·커넥터를 한 화면에서 보고 스위치로 켜고 끄는 앱.

## 실행
- **`~/Applications/Skill Switch.app`** 더블클릭 (Spotlight에서 "Skill Switch")
- 또는 터미널: `python3 server.py` → http://127.0.0.1:47821
- 창을 닫으면 3분 뒤 서버가 알아서 꺼짐

## 사용법
- 카드 스위치 = 켜기/끄기 · 우클릭(또는 ⋯) = 그룹 바꾸기
- `/` 검색 · `⌘Z` 되돌리기 · 상단 "한 번에 바꾸기" = 프리셋 (적용 전 미리보기)
- 변경은 **Claude Code를 새로 열면** 적용

## 켜고 끄는 방식 (지우지 않음)
| 종류 | 끌 때 |
|---|---|
| 스킬 | `~/.claude/skills/이름` 링크 → `~/.claude/skills-off/` |
| 명령 | `~/.claude/commands/x.md` → `~/.claude/commands-off/` |
| 플러그인 | `settings.json`의 값만 `false`로 (다른 내용·서식 그대로) |
| MCP | `~/.claude.json` → `~/.claude/skill-switch/mcp-off.json` 보관함 (켜면 원래 순서로 복귀) |
| 클라우드·계정 스킬 | 보기 전용 (claude.ai 설정) |

설정 파일을 고치기 전 `~/.claude/skill-switch/backup/`에 자동 백업(최근 10개), 고친 뒤 다시 읽어 확인하고 깨졌으면 즉시 복구.

## 새로 설치한 스킬 자동 정리
- 스킬·플러그인·커넥터를 새로 설치하면 제목 옆에 **🆕 새 항목 N개 정리하기** 버튼과 카드에 NEW 표시가 생김
- 누르면 이름·설명을 보고 고른 그룹·모드를 보여주고, **정리하기** → 그룹 고정 + 해당 모드 버튼에 포함
- 분류 규칙은 `meta.json`의 `auto_rules` (그룹별·모드별 키워드). 이름에 있는 단어가 설명보다 3배 중요
- 기록 위치: `~/.claude/skill-switch/known.json`(본 항목), `presets-extra.json`(모드에 추가된 항목)

## 업데이트
- 새 버전이 나오면 제목 옆에 **⬆ 업데이트** 버튼이 생김 (1시간마다 확인, 버전 글자를 누르면 바로 확인)
- 누르면 바뀐 점을 보여주고 → 설치 → 자동 재시작. 이전 버전은 `~/.claude/skill-switch/app-backup/`에 보관(최근 3개)
- 비공개 저장소라서 `gh auth login`(GitHub CLI 로그인)이 되어 있어야 확인 가능

## 새 버전 내보내기 (개발자용)
1. 코드 수정 → `python3 -m unittest discover tests`
2. `VERSION` 숫자 올리기 (예: 1.0.0 → 1.1.0), `CHANGELOG.md` 맨 위에 `## v1.1.0 — 날짜` + 바뀐 점
3. `python3 tools/publish.py -m "설명" --release` → GitHub에 올라가고, 사용 중인 앱에 업데이트 버튼이 뜸
   (git 없이 GitHub API로 올림. `--release` 없이 올리면 코드만 올라가고 버튼은 안 뜸)

## 고치기
- 이름·아이콘·설명·그룹: `meta.json`
- 프리셋: `~/.claude/skill-switch/presets.json`을 만들면 `meta.json`의 기본값 대신 사용 (형식 동일)
- 테스트: `python3 -m unittest discover tests` (가짜 HOME에서만 동작)

## 파일
`core.py` 스캐너+토글 엔진 · `updater.py` 업데이트 · `tools/publish.py` GitHub 올리기 · `server.py` 로컬 서버(표준 라이브러리만) · `static/` 화면 · `Skill Switch.app` 실행기
