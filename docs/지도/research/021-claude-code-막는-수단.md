# Claude Code가 위험한 일을 막는 수단 — 공식 문서 조사

조사일: 2026-12-01. 근거는 공식 문서(code.claude.com/docs)뿐이다.
문서 주소는 앞부분 `https://code.claude.com/docs/en/`을 줄여 `…/`로 쓴다. 쪽 이름 뒤 `#`은 그 쪽 안의 절이다.
문서에 안 적힌 것은 「문서에 없음」, 읽다가 잘려 못 본 것은 「확인 못함」이라 적는다.

## 1. 자동 모드(auto)와 권한 건너뛰기(bypassPermissions)

- auto는 일상 물음 없이 돈다. 셸 명령·네트워크 요청 같은 일은 실행 전에 뒤에서 도는 분류기가 「사용자 요청에 맞는가」를 본다.
  출처: `…/permissions.md` 「Permission modes」 표.
- Claude Code v2.1.283 이상이면 auto가 터미널·VS Code 세션의 기본 시작 모드다. 그 전 판에서는 Pro·Max·Ultra·Team 요금제에서만 기본이었다.
  출처: `…/permission-modes.md` 첫머리와 「Which mode a session starts in」.
- auto에는 지원 모델이 필요하다. 클라우드 공급자(Bedrock 등) 위에서는 Sonnet 5 이상, Opus 4.7 이상, Haiku 5.5, Fable만 된다. 다른 모델이면 수동(Manual)으로 시작한다.
  출처: `…/permission-modes.md` (「supported on these providers」 문단). 직접 API 계정의 모델 조건 전체는 확인 못함.
- 조직(Team·Enterprise)은 관리 설정에서 `permissions.disableAutoMode: "disable"`로 auto를 끌 수 있다.
  출처: `…/permission-modes.md` 「Organization」 문단.
- `.claude/settings.json`(프로젝트)과 `.claude/settings.local.json`에 `defaultMode: "auto"`나 `"bypassPermissions"`를 적어도 효과가 없다. bypass는 수동 모드로 시작하고, auto는 내장 기본값을 쓴다.
  출처: `…/permission-modes.md` 「Which mode a session starts in」. 프로젝트 설정으로 시작 모드를 못 박는 길은 이 둘에 한해 막혀 있다.
- bypass는 시작할 때만 켠다. 이미 켜지 않고 시작한 세션 안에서는 들어갈 수 없다. 켜는 길은 `--permission-mode bypassPermissions`, `--dangerously-skip-permissions`, `--allow-dangerously-skip-permissions`, 또는 user·`--settings`·관리 설정의 `permissions.defaultMode: "bypassPermissions"`다.
  출처: `…/permission-modes.md` 「Skip all checks with bypassPermissions mode」.
- bypass는 권한 물음과 안전 검사를 끈다. `.git`·`.claude` 같은 보호 경로 쓰기도 막지 않는다. 문서는 「컨테이너·VM처럼 피해가 번지지 않는 격리 환경에서만」 쓰라고 한다.
  출처: `…/permissions.md` 「Permission modes」의 경고 상자, `…/permission-modes.md` 표.
- Linux·macOS에서는 root나 `sudo`로 돌면 bypass 시작을 거부한다. 무인 실행 권장 줄에도 「컨테이너·VM·샌드박스 런타임 필수, root 아닌 사용자」라고 적혀 있다.
  출처: `…/permission-modes.md` 「Skip all checks…」와 모드 비교 표.
- bypass에서도 아무 모드도 자동 승인하지 않는 동작 목록이 있다(`AskUserQuestion`, 위험한 `rm` 물음, 세션 간 메시지 안전장치 등). `rm` 물음은 끌 수 있다.
  출처: `…/permission-modes.md` 「Actions no mode auto-approves」.
- 관리 설정에서 `permissions.disableBypassPermissionsMode: "disable"`로 bypass를 막을 수 있다.
  출처: `…/permission-modes.md`, `…/permissions.md` 「Permission modes」.
- 물음이 뜰 상황을 대신 거부해서 무인 세션이 계속 돌게 하는 `permissions.denyInsteadOfPrompting: true`가 있다(user 또는 관리 설정). 자세한 동작은 설정 참조 쪽에 있고 이번에 읽지 못했다(확인 못함).
  출처: `…/permissions.md` 「Permission modes」 아래 문단.

## 2. 거부 규칙(deny)

- 규칙은 `settings.json`의 `permissions` 아래 `allow`·`ask`·`deny` 목록에 쓴다. `/permissions` 창에서 보고 고칠 수도 있다.
  출처: `…/permissions.md` 「Manage permissions」.
- 평가 순서는 deny → ask → allow, 먼저 맞은 것이 이긴다. 더 구체적인 allow가 넓은 deny의 예외가 될 수 없다.
  출처: `…/permissions.md` 「Manage permissions」.
- 어느 층(관리·명령줄·로컬·프로젝트·사용자)에서든 deny면 다른 층이 허용할 수 없다.
  출처: `…/permissions.md` 「Settings precedence」. 층 순서는 관리 > 명령줄 > 프로젝트 로컬 > 프로젝트 공유 > 사용자이고, 목록은 합쳐진다(요약, 쪽 이름 `…/settings.md`).
- 모드와의 관계: 「Deny rules block in every mode, including `bypassPermissions`.」
  출처: `…/permission-modes.md` 위쪽 문단. auto에서도 ask·deny 규칙이 적용된다(`git clean *` ask 예: auto에서도 물음).
  출처: `…/permissions.md` 「Compound commands」.
- 도구 이름만 쓴 deny(`Bash`)는 그 도구를 Claude 눈앞에서 아예 치운다. `Bash(rm *)`처럼 패턴을 쓰면 도구는 두고 맞는 호출만 막는다.
  출처: `…/permissions.md` 「Manage permissions」.
- Bash 규칙은 명령 전체 글자에 맞추고 `*`는 아무 글자다. `&&`, `||`, `;`, `|`, `|&`, `&`, 줄바꿈으로 나눠, deny·ask는 하위 명령 중 하나만 맞아도 걸린다. 서브셸·명령 치환·`for` 본문 안도 포함한다.
  출처: `…/permissions.md` 「Compound commands」.
- 정해진 래퍼(`timeout`, `time`, `nice`, `nohup`, `stdbuf`, `command`, `builtin`, `noglob`, 플래그 없는 `xargs`)는 벗기고 맞춘다. deny·ask는 앞에 붙은 환경변수 대입(`FOO=bar rm …`)도 넘어서 맞춘다. 목록은 바꿀 수 없다. `npx`, `docker exec`, `devbox run` 같은 실행기는 벗기지 않는다.
  출처: `…/permissions.md` 「Wrappers」.
- **Bash deny의 한계(문서 자신의 말)**: 「보안 경계가 아니다」. `Bash(curl *)`은 `/usr/bin/curl …`, `sh -c 'curl …'`을 못 막고, `Bash(rm *)`은 `/bin/rm`, `bash -c 'rm …'`을 못 막고, `Bash(git push *)`는 `git -C . push`, `git -c … push`를 못 막는다.
  출처: `…/permissions.md` 「What a Bash rule doesn't match」. 문서가 권하는 보완: 샌드박스(글자와 무관한 강제), 또는 PreToolUse 훅(명령 전체를 직접 검사).
- 파일 규칙: `Read` deny는 `Edit`·`Write` 도구도 같은 경로에서 막는다. `Edit` 규칙은 파일을 고치는 모든 내장 도구에 걸린다. 다만 Grep·Glob 등에 대한 `Read` deny는 「최선 노력(best-effort)」이다. NotebookEdit은 `Read` deny로 안 막히니 `Edit` deny를 따로 쓴다.
  출처: `…/permissions.md` 「What Read and Edit rules cover」.
- 파일 deny가 못 막는 것: 파일 이름을 대지 않고 읽는 명령(`grep -r pattern .`), 파이썬·노드 스크립트처럼 스스로 파일을 여는 임의의 하위 프로세스. `cat`·`head`·`tail`·`sed`·`tee`와 리다이렉션(`>`, `>>`, `<`) 대상은 검사한다. OS 수준 강제가 필요하면 샌드박스를 켜고 「안 되면 샌드박스 밖에서 재시도」를 끈다.
  출처: `…/permissions.md` 「What Read and Edit rules cover」의 경고, 「Redirections」.
- 경로 앵커(`//` 절대, `~/` 홈, `/` 프로젝트 기준 등)와 심볼릭 링크 처리 규칙이 있다. 이번에 일부만 읽었다. 세부는 `…/permissions.md` 「How path patterns match」, 「Symlinks」(부분 확인).
- 훅과의 순서: 훅이 exit 2로 막으면 권한 규칙 평가 전에 도구 호출이 멈춘다. 반대로 PreToolUse 훅이 「allow」를 내도 deny 규칙을 넘지 못한다.
  출처: `…/permissions.md` 「Extend permissions with hooks」, 「Precedence among rules, hooks, and mods」(절 제목 확인, 원문 문장은 앞선 조사에서 확인).
- 규칙은 모델이 아니라 Claude Code가 강제한다. CLAUDE.md 글은 모델이 하려는 일에 영향을 줄 뿐 이 규칙을 바꾸지 못한다.
  출처: `…/permissions.md` 「Manage permissions」의 NOTE.
- 프로젝트의 allow 규칙은 작업 폴더 신뢰(workspace trust)를 거친다는 절이 있다. 세부는 확인 못함.
  출처: `…/permissions.md` 「Project allow rules and workspace trust」(절 제목만).

## 3. 샌드박스

- 무엇을 가두나: **셸 명령(Bash)과 그 하위 프로세스**다. Read·Edit·Write·WebFetch·WebSearch 같은 내장 도구는 샌드박스가 아니라 권한 규칙을 따른다. 그래서 `filesystem.denyRead` 항목은 Read 도구를 막지 못한다.
  출처: `…/sandboxing.md` 표 아래 문단(「Built-in file and web tools」).
- 파일: 쓰기는 작업 폴더, 사용자별 임시 폴더, 추가한 폴더만. 읽기는 기본으로 기계 대부분(`~/.ssh`, `~/.aws/credentials` 포함)이 열려 있고 `filesystem.denyRead`로 좁힌다. 쓰기 허용 추가는 `filesystem.allowWrite`. 여러 설정 층의 배열은 합쳐진다.
  출처: `…/sandboxing.md` 첫 표, 「Writes」 절.
- 네트워크: 직접 길이 없다. 컴퓨터 안의 프록시가 호스트마다 허용 도메인 목록(처음엔 빔)과 대조한다. Linux·WSL2에서는 명령이 연결 없는 별도 네트워크 네임스페이스에서 돈다.
  출처: `…/sandboxing.md` 첫 표, 네트워크 절.
- 켜는 법: Claude Code 안에서 `/sandbox`. 명령줄에서는 `--settings '{"sandbox": {"enabled": true, "allowUnsandboxedCommands": false}}'` 꼴. 두 모드가 있다. 샌드박스 안 명령을 자동 승인하는 모드(auto-allow)와 하나씩 허락받는 모드이며, 둘 다 제한은 같다.
  출처: `…/sandboxing.md` 「/sandbox」 안내, 「Sandbox modes」.
- 플랫폼: macOS(Seatbelt), Linux, **WSL2**(bubblewrap, Linux와 같음). `bubblewrap`과 `socat` 패키지가 필요하다. WSL1은 「Sandboxing needs WSL2」로 거부한다. 네이티브 Windows는 샌드박스 없이 명령을 실행한다.
  출처: `…/sandboxing.md` 첫머리, 「Set up Linux and WSL2」.
- WSL2 주의: `cmd.exe`·`powershell.exe`·`/mnt/c/` 아래 윈도 실행 파일은 유닉스 소켓으로 윈도 쪽에 넘어가므로, 샌드박스 안에서 되느냐는 `sandbox.network.allowUnixSockets` 설정을 따른다.
  출처: `…/sandboxing.md` 「WSL2 notes」. 세부 값은 확인 못함.
- 샌드박스가 못 켜지면 기본은 **조용히 샌드박스 없이 실행**한다. 대신 `sandbox.failIfUnavailable: true`면 시작을 거부한다.
  출처: `…/sandboxing.md` 시작 안내 상자, 「Strict…」 예시.
- 탈출구: 명령이 샌드박스에서 실패하면 Claude가 `dangerouslyDisableSandbox` 매개변수로 샌드박스 밖에서 다시 시도할 수 있다. `sandbox.allowUnsandboxedCommands: false`로 끄면(엄격 모드) 그 매개변수가 무시된다. 사용자가 `!`로 직접 치는 명령은 대부분의 세션에서 샌드박스 밖이다(백그라운드 세션은 예외로 엄격 모드가 적용).
  출처: `…/sandboxing.md` 「Turn off the retry with strict sandbox mode」.
- `allowNestedUserNamespaces`를 true로 하면 샌드박스 명령의 코드가 샌드박스 밖에서 돌 수 있으니 보호 경로를 믿지 말라고 한다.
  출처: `…/sandboxing.md` 「Protected paths」 안 상자.
- 사람 쪽 모드 표에서 문서가 권하는 조합: 「수동 모드 + 샌드박스 auto-allow」는 분류기 없이 물음을 줄이는 길(deny 규칙은 계속 적용). 「auto 모드」는 샌드박스가 필수는 아니며 있으면 방어가 한 겹 늘어난다.
  출처: `…/permission-modes.md` 모드 비교 표.

## 4. 훅

### 4(a). PreToolUse로 막기

- 두 길이 있다. (1) 종료 코드 2로 끝내면 도구 호출이 멈추고 stderr가 Claude에게 간다. (2) 종료 코드 0으로 끝내며 JSON `hookSpecificOutput`에 `permissionDecision: "deny"`와 `permissionDecisionReason`을 낸다.
  출처: `…/hooks.md` 「PreToolUse」 예시와 「Exit code 2」 절. 옛 최상위 `decision`·`reason`은 이 이벤트에서 쓰지 말라고 되어 있다.
- 종료 코드 1이나 그 밖의 코드는 **막지 못한다**. 블록하려면 2를 써야 한다. JSON을 쓰려면 반드시 0으로 끝낸다. 「0·2 이외 코드는 JSON이 allow여도 실패로 센다」.
  출처: `…/hooks.md` 종료 코드 설명(「Exit code other than 0 or 2」).
- 종료 코드 2인 PreToolUse는 JSON에 `allow`나 `continue:false`가 있어도 막힌 채다.
  출처: `…/hooks.md` 「Exit code 2」.
- 훅이 깨지거나 시간 초과면 **기본은 동작을 그대로 진행**한다(경로 오타인 정책 훅이 전부를 통과시킬 수 있다). `"onFailure": "block"`을 훅에 주면 실패 시 막는다(v2.1.295 이상).
  출처: `…/hooks.md` 「On most events, when a hook fails…」 문단.
- 훅은 프로젝트·로컬·사용자 설정에서 서로 합쳐진다. 관리 설정의 훅은 다른 층이 없앨 수 없고 `disableAllHooks`도 관리 층에서만 먹힌다.
  출처: `…/hooks.md` 설정 층 설명, 「disable-or-remove-hooks」.
- bypassPermissions 아래에서 훅이 도는가: 한 곳에서만 「bypassPermissions 모드에서도 돈다」(스킬 안 명령 주입 검사 뒤 스크립트)고 적혀 있다. PreToolUse 훅 일반에 대한 명시 문장은 **문서에 없음**(확인 못함). 반대로 위 4(a)의 「권한 규칙 평가 전에 멈춘다」는 모드를 가리지 않는 서술이다.
  출처: `…/hooks.md`(스킬 주입 문장), `…/permissions.md` 「Extend permissions with hooks」.

### 4(b). Stop·SubagentStop으로 실패 시험을 모델에게 돌려보내기

- Stop(턴이 끝날 때)과 SubagentStop(하위 에이전트가 끝날 때)은 종료 코드 2 또는 최상위 `decision: "block"` + `reason`으로 끝남을 막고 Claude가 계속 일하게 한다. 피드백만 더하려면 `hookSpecificOutput.additionalContext`도 쓸 수 있다.
  출처: `…/hooks.md` 「Decision control」 표(1214째 줄 근처), 「Exit code 2 behavior per event」. 1583째 줄 표에는 `reason`이 「사용자에게 보인다, 컨텍스트에 더해지지 않는다」는 칸이 있는데 이벤트별로 다른지 이번에 대조하지 못했다(확인 못함). 종료 코드 2 + stderr 길이 가장 확실하다고 문서가 직접 말하지는 않는다.
- 같은 훅 JSON에 `continue: false`가 있으면 종료 코드 2보다 우선해 Claude가 턴을 끝낸다. 계속 일하게 하려면 그 필드를 빼야 한다.
  출처: `…/hooks.md` 「Exit code 2」 둘째 불릿.
- 훅 스크립트가 아예 없을 때(stderr에 `No such file`)는 종료 코드 2를 막기가 아닌 실패로 본다.
  출처: `…/hooks.md` 「Exit code 2」 앞 절.

### 4(c). 무한 반복 피하기

- Stop·SubagentStop 입력에 `stop_hook_active`가 있다. Stop 훅 때문에 이미 이어 가는 중이면 `true`다. 「풀리지 않을 조건에서 계속 막지 않도록 이 값을 확인하라」.
  출처: `…/hooks.md` 「Stop input」(2943째 줄 근처), 「SubagentStop input」.
- 안전망: 연속 8번 이어 가면 그다음 block은 무시되고 턴이 끝난다. Claude가 도구를 부르면 연속 횟수는 0으로 돌아간다. 한도는 `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP` 환경변수로 올린다.
  출처: `…/hooks.md` Stop 절.

### PostToolUse 피드백 꼴

- PostToolUse(도구가 끝난 뒤)도 최상위 `decision: "block"` + `reason`을 받는다. 이 이벤트는 이미 실행된 도구를 되돌리지 못한다는 점은 문서 표에서 직접 확인하지 못했다(확인 못함). `updatedToolOutput`으로 도구 결과를 바꿀 수도 있다.
  출처: `…/hooks.md` 「Decision control」 표, 1233째 줄 근처.

## 5. 플러그인이 실을 수 있는 것

- 구성 요소: 스킬, 커맨드, 에이전트(하위 에이전트), 훅(`hooks/hooks.json` 또는 `plugin.json` 안 인라인), MCP 서버, LSP 서버, 모니터, `bin` 실행 파일, mod(화면·훅 모듈), 채널, `userConfig`(사용자에게 값을 묻는 칸).
  출처: `…/plugins/components.md`, `…/plugins-reference.md` 매니페스트 표.
- 플러그인 훅은 사용자 전권으로 돌며 샌드박스 밖이다. 훅은 이 플러그인의 유일한 「강제」 수단이다.
  출처: `…/plugins/components.md`(「It runs with your full user permissions and outside the sandbox」, 모니터·명령 절).
- **deny 규칙, 샌드박스 설정, 기본 권한 모드(`defaultMode`)를 싣는 칸은 매니페스트 표에 없다.** 표에 있는 가장 가까운 것은 `network.hosts`(플러그인이 닿는 호스트를 `sandbox.network.allowedDomains` 문법으로 적는 목록)인데, 「어떤 호스트도 허용하거나 막지 않는다」고 적혀 있고 `claude plugin validate`가 나열만 한다. 플러그인에 `settings.json`을 실을 수 있는지는 이번에 읽은 쪽에 **문서에 없음**(확인 못함).
  출처: `…/plugins-reference.md` 매니페스트 표.
- 플러그인 루트의 `CLAUDE.md`는 읽히지 않는다. 지침을 싣는 길은 스킬이다.
  출처: `…/plugins/components.md`.
- 그러면 누가 어디에 쓰나: deny 규칙·샌드박스·`defaultMode`는 **사용자(또는 조직 관리자)가 직접** `~/.claude/settings.json`(사용자), `.claude/settings.json`(프로젝트, 커밋됨), `.claude/settings.local.json`(로컬), 또는 관리 설정에 적는다. 조직 전체를 못 박으려면 관리 설정이고, 그 층은 다른 층이 덮지 못한다. 앞 1번처럼 프로젝트 설정의 `defaultMode: "auto"`·`"bypassPermissions"`는 먹히지 않는다.
  출처: `…/permissions.md` 「Settings precedence」, 「Managed settings」, `…/permission-modes.md`. 관리 설정 파일의 정확한 위치(OS별 경로)는 이번에 확인 못함.
- 플러그인 `userConfig`로 값을 받아 훅 스크립트가 그 값을 쓰는 것은 가능하다. 단, 이것은 규칙이 아니라 훅 입력이다.
  출처: `…/plugins-reference.md` 「User configuration」.

## 6. 하위 에이전트의 모델·노력 수준, 한 세션이 여러 세션을 감독하기

- 하위 에이전트 정의 파일의 머리말(frontmatter)에 `model`과 `effort`가 있다.
  - `model`: `sonnet`, `opus`, `haiku`, `fable`, 전체 모델 ID(예 `claude-opus-5-5`), `inherit`. 생략하면 아래 순서로 정한다.
  - `effort`: `low`, `medium`, `high`, `xhigh`, `max`(모델마다 가능한 단계가 다름). 세션 노력 수준을 덮어쓰되 `CLAUDE_CODE_EFFORT_LEVEL` 환경변수는 못 덮는다.
  출처: `…/sub-agents.md` 「Supported frontmatter fields」 표.
- 모델 순서(위가 우선): ① Claude가 호출할 때 주는 매개변수(별칭만, 전체 ID·`inherit` 안 됨) ② 정의의 `model` ③ 이어지는 항목들(환경변수 `CLAUDE_CODE_SUBAGENT_MODEL` 등, 마지막은 부모 대화 모델). 한 환경변수로 모든 하위 에이전트를 한 모델로 강제하는 법도 있다(`…#run-every-subagent-on-one-model`).
  출처: `…/sub-agents.md` 「Choose a model」. 순서 ③ 이하의 정확한 문장은 부분 확인.
- 확인: `/tasks`가 하위 에이전트 줄에 모델과 설정된 노력 수준을 보여준다(v2.1.242 이상).
  출처: `…/sub-agents.md` 「Choose a model」 끝.
- 내장 하위 에이전트 중 `Explore`는 기본으로 Haiku다. 같은 이름의 사용자·프로젝트 정의가 덮어쓴다.
  출처: `…/sub-agents.md` 내장 에이전트 설명.
- **에이전트 팀(agent teams)**: 한 세션이 팀장이 되어 다른 Claude Code 세션(팀원)에게 작업을 나눠 주고 서로 메시지를 주고받는다. 문서는 「실험 기능이며 기본 꺼짐」이라 하고 `CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS=1`로 켠다. 세션 재개·작업 조율·종료에 알려진 한계가 있다. 팀원 모델은 ① 생성 지시에서 지정한 것 ② 하위 에이전트 정의의 `model` ③ `CLAUDE_CODE_SUBAGENT_MODEL` ④ 팀장 현재 모델 순서다.
  출처: `…/agent-teams.md` 첫머리 경고, 「Specify teammates and models」.
- **에이전트 뷰·백그라운드 세션**: `claude agents`로 여러 백그라운드 세션을 한 화면에서 보내고(dispatch) 지켜본다. 문서는 「research preview, 화면과 단축키가 바뀔 수 있다」고 적는다. 사람이 각 세션을 보내는 방식이다.
  출처: `…/agent-view.md` 첫머리.
- 가벼운 길: 같은 세션의 하위 에이전트, 또는 사용자가 돌리는 세션끼리 Claude가 결과를 전달하는 세션 간 메시지(cross-session messaging). 팀 문서가 팀을 쓰기 전에 이 둘을 먼저 검토하라고 한다.
  출처: `…/agent-teams.md` 첫 문단. 세션 간 메시지의 안정도는 쪽을 읽지 못해 확인 못함(문서 안내: 안전장치가 bypass에서도 적용).
- 백그라운드 세션에서 bypass를 쓰려면 먼저 대화형 세션에서 동의 창을 승인해야 한다.
  출처: `…/permission-modes.md` 「Skip all checks…」.

## 7. CLAUDE.md·메모리 파일을 짧게 두는 법

- 크기: 「CLAUDE.md 한 파일은 200줄 아래를 목표로」. 길수록 컨텍스트를 더 쓰고 지킴이 떨어진다.
  출처: `…/memory.md` 「Write effective instructions」의 Size 항목.
- 일부 코드베이스에만 필요한 지침은 경로 한정 규칙(`.claude/rules/*.md`의 `paths` 머리말)으로 옮긴다. 이 규칙은 맞는 파일을 열 때만 읽힌다. `paths` 없는 규칙은 시작 때 항상 읽힌다.
  출처: `…/memory.md` Size 항목, 「Path-specific rules」.
- `@경로` 가져오기는 정리에는 좋지만 컨텍스트 비용을 줄이지 못한다. 가져온 파일도 같이 읽힌다. 깊이는 최대 4단.
  출처: `…/memory.md` Size 항목, 「Import additional files」.
- 때만 필요한 절차는 스킬로 옮긴다. 스킬은 부르거나 Claude가 관련 있다고 볼 때만 읽힌다.
  출처: `…/memory.md` 「Organize rules」 아래 상자.
- 더 구체적이고 짧을수록 Claude가 더 일관되게 따른다. CLAUDE.md는 컨텍스트일 뿐 강제 설정이 아니다. 어떤 일을 무슨 일이 있어도 막으려면 PreToolUse 훅을 쓰라고 문서가 직접 쓴다. 도구·명령·경로 차단은 관리 설정 `permissions.deny`로 안내한다.
  출처: `…/memory.md` 앞부분 설명, 「Deploy organization-wide CLAUDE.md」 표.
- 자동 메모리(`MEMORY.md`)는 앞 200줄 또는 25KB까지만 읽힌다.
  출처: `…/memory.md` 비교 표.
- 큰 모노레포에서 남의 CLAUDE.md를 거르려면 `claudeMdExcludes`. 층마다 배열이 합쳐지고 관리형 CLAUDE.md는 못 거른다.
  출처: `…/memory.md` 「Exclude specific CLAUDE.md files」.
- 「무엇을 남기고 무엇을 버려라」를 항목별로 나열한 문장은 이번에 읽은 범위에 **문서에 없음**으로 보인다. 위 크기·분리 기준만 확인했다(전체 쪽을 끝까지 정독한 것은 아님).

## 확인하지 못한 것

- 훅이 bypassPermissions에서 도는가: PreToolUse 훅 일반에 대한 명시 문장을 못 찾았다.
- 플러그인이 루트에 `settings.json`을 실을 수 있는가: 읽은 쪽에는 없다(있는지 없는지 단정 못함).
- `permissions.denyInsteadOfPrompting`의 정확한 동작, 관리 설정 파일의 OS별 위치, 경로 앵커·심볼릭 링크 세부.
- Stop 훅의 `reason`이 Claude에게 전달되는 정확한 경로(표의 「사용자에게만 보임」 칸이 어느 이벤트의 것인지 대조 못함). 가장 안전한 것은 종료 코드 2와 stderr이지만 문서가 그렇게 못 박지는 않았다.
- 세션 간 메시지(cross-session messaging)의 안정도 표기, 에이전트 팀·에이전트 뷰 외의 감독 수단.
- 직접 API 계정에서 auto 모드를 쓸 수 있는 모델의 전체 조건.
- CLAUDE.md의 「남길 것·버릴 것」 항목 목록.
- 문서는 판 번호가 자주 바뀐다(조사 시점 최신 번호는 v2.1.29x~v2.1.32x대 언급). 위 내용은 2026-12-01 조회본이다.
